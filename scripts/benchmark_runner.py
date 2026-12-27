"""Benchmark the runner in an isolated CLI process. Requires a POSIX host."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import resource
import signal
import statistics
import subprocess
import tempfile
import zipfile
from collections import Counter, defaultdict
from collections.abc import Coroutine, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import monotonic
from typing import Any, TypeVar
from unittest.mock import patch

import gladaitor_engine as ge
from gladaitor_runner import BotProcess, CompetitionPolicy, SubmissionStore, execution
from gladaitor_runner.archive import ArchiveSource
from gladaitor_runner.execution import IMAGE, LABEL, Backend, BotSource, DockerExecution
from gladaitor_runner.match import CompletedMatch, MatchError, run_match
from gladaitor_runner.process import TimedFrame

EXAMPLES = Path(__file__).resolve().parents[1] / "runner" / "examples"
DEFAULT_WORKLOADS = (
    "scripted",
    "stored",
    "cpu",
    "repeat",
    "slow",
    "crash",
    "invalid",
    "scripted",
    "stored",
    "cpu",
)
FAULTS = {"slow": "timeouts", "crash": "crashes", "invalid": "invalid"}
SIDES = ("A", "B")
POLICY = CompetitionPolicy(invalid_limit=3)
_T = TypeVar("_T")


@dataclass(frozen=True)
class Case:
    index: int
    workload: str
    seed: int
    bots: tuple[BotSource, BotSource]
    fault_side: str = ""


@dataclass
class Timing:
    frames_ms: dict[str, list[float]] = field(default_factory=lambda: {"A": [], "B": []})
    startup_s: list[float] = field(default_factory=list)
    shutdown_s: list[float] = field(default_factory=list)


timing: ContextVar[Timing | None] = ContextVar("timing", default=None)


@dataclass
class Ownership:
    workers: list[BotProcess] = field(default_factory=list)
    processes: list[asyncio.subprocess.Process] = field(default_factory=list)
    store: Path | None = None


@contextmanager
def observe(owned: Ownership) -> Iterator[None]:
    # Patch only in this standalone process. Each match task inherits its own
    # timing context, including startup, shutdown and any replacements.
    spawn, start = execution._spawn, BotProcess.start
    shutdown, collect = BotProcess._shutdown, BotProcess.collect_frame

    async def traced_spawn(
        args: list[str], buffer: int, env: dict[str, str] | None
    ) -> asyncio.subprocess.Process:
        proc = await spawn(args, buffer, env)
        owned.processes.append(proc)
        return proc

    async def traced_start(bot: BotProcess) -> ge.Loadout:
        owned.workers.append(bot)
        before = monotonic()
        try:
            return await start(bot)
        finally:
            if sample := timing.get():
                sample.startup_s.append(monotonic() - before)

    async def traced_shutdown(bot: BotProcess) -> None:
        before = monotonic()
        try:
            await shutdown(bot)
        finally:
            if sample := timing.get():
                sample.shutdown_s.append(monotonic() - before)

    async def traced_collect(
        bot: BotProcess, observation: ge.JSONObject, budget_ns: int
    ) -> TimedFrame:
        frame = await collect(bot, observation, budget_ns)
        # Deadlines and EOF are counted in accounting. A missing response
        # has no response latency, and would bias the received-frame quantiles.
        if (sample := timing.get()) and frame.line is not None and not frame.timed_out:
            you = observation["you"]
            assert isinstance(you, dict)
            sample.frames_ms[str(you["side"])].append(frame.elapsed_ns / 1e6)
        return frame

    with (
        patch.object(execution, "_spawn", traced_spawn),
        patch.object(BotProcess, "start", traced_start),
        patch.object(BotProcess, "_shutdown", traced_shutdown),
        patch.object(BotProcess, "collect_frame", traced_collect),
    ):
        yield


def distribution(samples: list[float]) -> dict[str, int | float | None]:
    ordered = sorted(samples)
    if not ordered:
        return {"n": 0, "mean": None, "median": None, "p95": None, "p99": None, "max": None}
    return {
        "n": len(ordered),
        "mean": statistics.fmean(ordered),
        "median": statistics.median(ordered),
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "p99": ordered[math.ceil(0.99 * len(ordered)) - 1],
        "max": ordered[-1],
    }


def docker(*args: str) -> str:
    return subprocess.check_output(
        ["docker", *args], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=10
    ).strip()


def machine(backend: Backend) -> dict[str, Any]:
    info: dict[str, Any] = {
        "os": platform.platform(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "logical_cpus": os.cpu_count(),
    }
    if backend == "docker":
        info["docker"] = json.loads(
            docker(
                "info",
                "--format",
                '{"cpus":{{json .NCPU}},"memory_bytes":{{json .MemTotal}},'
                '"server_version":{{json .ServerVersion}},"os":{{json .OperatingSystem}}}',
            )
        )
        info["docker"]["worker_image_id"] = docker("image", "inspect", IMAGE, "--format", "{{.Id}}")
    return info


def group_alive(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def leftovers(owned: Ownership, staging: Path, backend: Backend) -> dict[str, Any]:
    names = {
        worker._execution.name
        for worker in owned.workers
        if isinstance(worker._execution, DockerExecution)
    }
    containers: list[str] = []
    errors: list[str] = []
    if backend == "docker":
        try:
            running = docker(
                "ps",
                "-a",
                "--filter",
                f"label={LABEL}",
                "--format",
                '{{.ID}} {{.Label "' + LABEL + '"}}',
            )
            containers = [line for line in running.splitlines() if line.split()[-1] in names]
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"could not list Docker workers: {exc}")
    staging_entries = [item.name for item in staging.iterdir()]
    if owned.store is not None:
        staging_entries.extend(
            str(path.relative_to(staging.parent))
            for path in (owned.store / "v1").glob(".pending-*")
        )
    return {
        "containers": containers,
        "unreaped_pids": [proc.pid for proc in owned.processes if proc.returncode is None],
        "live_process_groups": [proc.pid for proc in owned.processes if group_alive(proc.pid)],
        "staging_entries": sorted(staging_entries),
        "audit_errors": errors,
    }


async def audit(owned: Ownership, staging: Path, backend: Backend) -> dict[str, Any]:
    initial = await asyncio.to_thread(leftovers, owned, staging, backend)
    recovery_errors = []
    for bot in owned.workers:
        if bot._execution.needs_cleanup or (bot._proc is not None and bot.returncode is None):
            try:
                await bot.close(retry_uncertain=False)
            except Exception as exc:
                recovery_errors.append(str(exc))
    for proc in owned.processes:
        if proc.returncode is None:
            try:
                proc.kill()
                async with asyncio.timeout(2):
                    await proc.wait()
            except ProcessLookupError:
                pass
            except (OSError, TimeoutError) as exc:
                recovery_errors.append(f"could not reap process {proc.pid}: {exc}")
    remaining = (
        await asyncio.to_thread(leftovers, owned, staging, backend)
        if any(initial.values()) or recovery_errors
        else initial
    )
    return {"initial": initial, "remaining": remaining, "recovery_errors": recovery_errors}


Usage = tuple[resource.struct_rusage, resource.struct_rusage]


def usage() -> Usage:
    return resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)


def resources(before: Usage, after: Usage) -> dict[str, float | int]:
    parent, children = after
    rss_unit = 1 if platform.system() == "Darwin" else 1024
    return {
        "runner_cpu_s": parent.ru_utime + parent.ru_stime - before[0].ru_utime - before[0].ru_stime,
        "reaped_children_cpu_s": (
            children.ru_utime + children.ru_stime - before[1].ru_utime - before[1].ru_stime
        ),
        "runner_process_high_water_rss_bytes": parent.ru_maxrss * rss_unit,
    }


def cpu_bot(output: Path, source: Path, cpu_ms: int) -> Path:
    # Use process CPU time so host scheduling can lengthen wall time but cannot
    # make the fixture do less work. Each inner loop is intentionally bounded.
    output.mkdir()
    body = (
        source.read_text()
        + f"""

import time

_scripted_act = act

def act(observation):
    deadline = time.process_time_ns() + {cpu_ms * 1_000_000}
    while time.process_time_ns() < deadline:
        sum(i * i for i in range(4096))
    return _scripted_act(observation)
"""
    )
    (output / "main.py").write_text(body)
    return output


async def source_for(value: str, backend: Backend, store: SubmissionStore) -> BotSource:
    if value.startswith("id:"):
        if backend != "docker":
            raise ValueError("stored IDs require Docker")
        return store.get(value[3:]).source
    path = Path(value).resolve(strict=True)
    if path.suffix.lower() == ".zip" and path.is_file():
        if backend != "docker":
            raise ValueError("ZIP submissions require Docker")
        admitted = await store.ingest(path)
        return store.get(admitted.source.identifier).source
    if path.is_dir() or (path.is_file() and path.name == "main.py"):
        return path
    raise ValueError(f"expected a bot directory, main.py, ZIP or id:<digest>: {value}")


async def schedule(args: argparse.Namespace) -> list[Case]:
    store = SubmissionStore(args.store or args.output / "store")
    pairs: dict[str, tuple[BotSource, BotSource]] = {}
    if args.bot:
        pairs["custom"] = (
            await source_for(args.bot[0], args.backend, store),
            await source_for(args.bot[1], args.backend, store),
        )
        workloads = ("custom",)
    else:
        workloads = args.workload or tuple(
            name for name in DEFAULT_WORKLOADS if name != "stored" or args.backend == "docker"
        )
        scripted = EXAMPLES / "charger", EXAMPLES / "sentinel"
        pairs.update(scripted=scripted, repeat=scripted)
        if "cpu" in workloads:
            pairs["cpu"] = (
                cpu_bot(args.output / "cpu-charger", scripted[0] / "main.py", args.cpu_ms),
                cpu_bot(args.output / "cpu-sentinel", scripted[1] / "main.py", args.cpu_ms),
            )
        if "stored" in workloads:
            archives = []
            for bot in scripted:
                path = args.output / f"{bot.name}.zip"
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.write(bot / "main.py", "main.py")
                archives.append(await source_for(str(path), args.backend, store))
            pairs["stored"] = archives[0], archives[1]
    cases = []
    for index in range(args.matches):
        workload = workloads[index % len(workloads)]
        seed = args.seed[0] if workload == "repeat" else args.seed[index % len(args.seed)]
        fault_side = ""
        bots: tuple[BotSource, BotSource]
        if workload in FAULTS:
            bad, good = EXAMPLES / workload, EXAMPLES / "charger"
            fault_side = SIDES[(index // len(workloads)) % 2]
            bots = (bad, good) if fault_side == "A" else (good, bad)
        else:
            bots = pairs[workload]
        cases.append(Case(index, workload, seed, bots, fault_side))
    return cases


@dataclass
class Trial:
    case: Case
    timings: Timing = field(default_factory=Timing)
    game: CompletedMatch | None = None
    row: dict[str, Any] = field(default_factory=dict)


@dataclass
class Interrupt:
    # A signal cancels only admission or match work. Audit and result writing
    # can finish even if the first signal comes during those phases.
    received: signal.Signals | None = None
    active: asyncio.Task[Any] | None = None

    def stop(self, signum: signal.Signals) -> None:
        if self.received is None:
            self.received = signum
            if self.active is not None:
                self.active.cancel()

    async def work(self, operation: Coroutine[Any, Any, _T]) -> _T:
        if self.received is not None:
            operation.close()
            raise asyncio.CancelledError
        self.active = task = asyncio.create_task(operation)
        try:
            return await task
        finally:
            self.active = None


async def play(trial: Trial, directory: Path, backend: Backend) -> None:
    case, row = trial.case, trial.row
    started = monotonic()
    token = timing.set(trial.timings)
    try:
        game = await run_match(
            *case.bots,
            seed=case.seed,
            backend=backend,
            competition=POLICY,
            replay=directory / f"match-{case.index:05}.json.gz",
        )
        trial.game = game
        row.update(status="completed", result=game.result.to_json(), accounting=game.accounting)
    except MatchError as exc:
        row.update(status="runner_failure", failures=[asdict(item) for item in exc.failures])
    except asyncio.CancelledError:
        row["status"] = "cancelled"
        raise
    except Exception as exc:
        row.update(
            status="runner_failure",
            failures=[
                {"phase": "harness_match", "kind": type(exc).__name__, "message": str(exc)},
            ],
        )
    finally:
        row["elapsed_s"] = trial.game.elapsed if trial.game else monotonic() - started
        timing.reset(token)


def finalize(trial: Trial, output: Path) -> None:
    case, row, game = trial.case, trial.row, trial.game
    row.update(
        index=case.index,
        workload=case.workload,
        seed=case.seed,
        fault_side=case.fault_side,
        status=row.get("status", "unstarted"),
        timings=timing_summary([trial]),
    )
    if game is None:
        return
    row["replay"] = str(game.replay.relative_to(output))
    try:
        if ge.verify_replay(ge.load_replay(game.replay)) != game.result:
            raise ValueError("saved replay result differs from the completed match")
        row["replay_sha256"] = hashlib.sha256(game.replay.read_bytes()).hexdigest()
        row["replay_verified"] = True
    except Exception as exc:
        row.update(replay_verified=False, replay_error=f"{type(exc).__name__}: {exc}")
    reason = row["result"]["reason"]
    row["forfeit"] = reason in ("forfeit", "double_forfeit")
    if case.workload == "custom":
        return
    expected = {side: dict.fromkeys(FAULTS.values(), 0) for side in SIDES}
    if case.fault_side:
        expected[case.fault_side][FAULTS[case.workload]] = 3
    row["expected_fixture_outcome"] = all(
        row["accounting"][side][key] == value
        for side, counters in expected.items()
        for key, value in counters.items()
    ) and (
        reason == "forfeit" and game.result.winner == ge.Side[case.fault_side].other()
        if case.fault_side
        else not row["forfeit"]
    )


def timing_summary(trials: list[Trial]) -> dict[str, Any]:
    return {
        "frame_ms": {
            side: distribution([x for t in trials for x in t.timings.frames_ms[side]])
            for side in SIDES
        },
        "startup_s_per_worker": distribution([x for t in trials for x in t.timings.startup_s]),
        "shutdown_s_per_worker": distribution([x for t in trials for x in t.timings.shutdown_s]),
    }


def summarize(trials: list[Trial]) -> dict[str, Any]:
    rows = [trial.row for trial in trials]
    completed = [row for row in rows if row["status"] == "completed"]
    counts: dict[str, Any] = dict(Counter(row["status"] for row in rows))
    counts.update(
        forfeits=sum(row["forfeit"] for row in completed),
        replay_verified=sum(row["replay_verified"] for row in completed),
        replay_failed=sum(not row["replay_verified"] for row in completed),
        fixture_mismatches=sum(row.get("expected_fixture_outcome") is False for row in completed),
    )
    by_side = {
        side: {
            key: sum(row["accounting"][side][key] for row in completed)
            for key in ("attempts", "timeouts", "crashes", "invalid", "restarts", "elapsed_ns")
        }
        for side in SIDES
    }
    return {
        "counts": counts,
        "accounting_by_side": by_side,
        "completed_match_s": distribution([row["elapsed_s"] for row in completed]),
        **timing_summary(trials),
    }


async def batch(
    cases: list[Case],
    level: int,
    args: argparse.Namespace,
    staging: Path,
    results: dict[str, Any],
    interrupt: Interrupt,
) -> None:
    directory = args.output / f"concurrency-{level}"
    directory.mkdir()
    trials = [Trial(case) for case in cases]
    pending = iter(trials)
    owned = Ownership()

    async def drive() -> None:
        for trial in pending:
            await play(trial, directory, args.backend)

    async def drive_batch() -> None:
        async with asyncio.TaskGroup() as group:
            for _ in range(min(level, len(cases))):
                group.create_task(drive())

    print(f"Running {len(cases)} matches at concurrency {level}", flush=True)
    start_usage = usage()
    started = monotonic()
    with observe(owned):
        try:
            await interrupt.work(drive_batch())
        finally:
            elapsed = monotonic() - started
            consumed = resources(start_usage, usage())
            cleanup = await audit(owned, staging, args.backend)
            verification_started = monotonic()
            for trial in trials:
                finalize(trial, args.output)
            verification_s = monotonic() - verification_started
            by_workload = defaultdict(list)
            for trial in trials:
                by_workload[trial.case.workload].append(trial)
            summary = summarize(trials)
            results["batches"].append(
                {
                    "concurrency": level,
                    "wall_s": elapsed,
                    "completed_matches_per_s": summary["counts"].get("completed", 0) / elapsed,
                    "verification_and_analysis_s": verification_s,
                    "resources": consumed,
                    "cleanup": cleanup,
                    "summary": summary,
                    "workloads": {name: summarize(subset) for name, subset in by_workload.items()},
                    "matches": [trial.row for trial in trials],
                }
            )
            save(results, args.output)


def reproducibility(batches: list[dict[str, Any]]) -> dict[str, Any]:
    groups = defaultdict(list)
    for lane in batches:
        for row in lane["matches"]:
            if row.get("replay_verified"):
                case = "repeat" if row["workload"] == "repeat" else row["index"]
                groups[(case, row["seed"])].append(
                    (lane["concurrency"], row["index"], row["replay_sha256"])
                )
    compared = {key: rows for key, rows in groups.items() if len(rows) > 1}
    return {
        "compared_groups": len(compared),
        "compared_replays": sum(map(len, compared.values())),
        "divergences": [
            {"case": key[0], "seed": key[1], "runs": rows}
            for key, rows in compared.items()
            if len({entry[2] for entry in rows}) > 1
        ],
    }


def save(results: dict[str, Any], output: Path) -> None:
    results["reproducibility"] = reproducibility(results["batches"])
    temporary = output / "results.json.tmp"
    temporary.write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")
    temporary.replace(output / "results.json")


async def benchmark(
    args: argparse.Namespace, results: dict[str, Any], interrupt: Interrupt
) -> None:
    results["machine"] = await asyncio.to_thread(machine, args.backend)
    prepare = Ownership(store=args.output / "store" if args.store is None else None)
    with tempfile.TemporaryDirectory(prefix="staging-", dir=args.output) as root:
        staging = Path(root)
        with patch.object(tempfile, "tempdir", root):
            with observe(prepare):
                start = monotonic()
                try:
                    cases = await interrupt.work(schedule(args))
                finally:
                    results["preparation_s"] = monotonic() - start
                    results["preparation_cleanup"] = await audit(prepare, staging, args.backend)
            results["schedule"] = [
                {
                    "index": case.index,
                    "workload": case.workload,
                    "seed": case.seed,
                    "bots": [
                        bot.identifier if isinstance(bot, ArchiveSource) else str(bot)
                        for bot in case.bots
                    ],
                    "fault_side": case.fault_side,
                }
                for case in cases
            ]
            for level in args.concurrency:
                if interrupt.received is not None:
                    break
                await batch(cases, level, args, staging, results, interrupt)


def failed(results: dict[str, Any]) -> bool:
    def cleanup_failed(report: dict[str, Any]) -> bool:
        return bool(
            any(report["initial"].values())
            or any(report["remaining"].values())
            or report["recovery_errors"]
        )

    counts = ("runner_failure", "replay_failed", "fixture_mismatches", "cancelled", "unstarted")
    return (
        bool(results.get("error"))
        or cleanup_failed(results["preparation_cleanup"])
        or any(
            cleanup_failed(run["cleanup"]) or any(run["summary"]["counts"].get(k) for k in counts)
            for run in results["batches"]
        )
    )


async def run(args: argparse.Namespace, results: dict[str, Any]) -> int:
    interrupt = Interrupt()
    loop = asyncio.get_running_loop()

    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, interrupt.stop, signum)
    try:
        await benchmark(args, results, interrupt)
    except asyncio.CancelledError:
        if interrupt.received is None:
            raise
    except Exception as exc:
        results["error"] = f"{type(exc).__name__}: {exc}"
        print(results["error"], flush=True)
        return 1
    finally:
        if interrupt.received is not None:
            results["interrupted_by"] = interrupt.received.name
        save(results, args.output)
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(signum)
    return 128 + interrupt.received if interrupt.received is not None else int(failed(results))


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new output directory")
    parser.add_argument(
        "--backend",
        choices=("local", "docker"),
        default="docker",
        help="local executes trusted code only",
    )
    parser.add_argument("--matches", type=int, default=10, help="matches per concurrency level")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1], choices=range(1, 5))
    parser.add_argument("--seed", type=int, nargs="+", default=[42, 43, 44, 45, 46, 47, 48])
    parser.add_argument(
        "--workload",
        choices=sorted(set(DEFAULT_WORKLOADS)),
        action="append",
        help="select a workload, repeat to define a cycle",
    )
    parser.add_argument("--cpu-ms", type=int, default=70, help="process CPU ms per heavy action")
    parser.add_argument(
        "--bot",
        nargs=2,
        metavar=("A", "B"),
        help="custom pair, each a directory, main.py, ZIP or id:<digest>",
    )
    parser.add_argument("--store", type=Path, help="store used for ZIP admission and stored IDs")
    args = parser.parse_args(argv)
    if args.matches <= 0 or any(not 0 <= seed < 2**63 for seed in args.seed):
        parser.error("matches must be positive and seeds must be in [0, 2**63)")
    if len(set(args.concurrency)) != len(args.concurrency):
        parser.error("concurrency levels must be distinct")
    if not 0 < args.cpu_ms < POLICY.action_ms:
        parser.error(f"cpu-ms must be in [1, {POLICY.action_ms - 1}]")
    if args.bot and args.workload:
        parser.error("choose either a custom bot pair or built-in workloads")
    if args.backend == "local" and "stored" in (args.workload or []):
        parser.error("stored workload requires Docker")
    args.output = args.output.resolve()
    return args


def main() -> int:
    args = parse()
    try:
        args.output.mkdir(parents=True)
    except OSError as exc:
        raise SystemExit(f"Could not create new output directory: {exc}") from exc
    results: dict[str, Any] = {
        "schema_version": 1,
        "backend": args.backend,
        "requested_matches_per_level": args.matches,
        "requested_concurrency": args.concurrency,
        "seeds": args.seed,
        "cpu_ms": args.cpu_ms,
        "policy": asdict(POLICY),
        "batches": [],
    }
    return asyncio.run(run(args, results))


if __name__ == "__main__":
    raise SystemExit(main())
