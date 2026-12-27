"""Benchmark scheduling, measurements and lifecycle through the runner CLI."""

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from importlib import import_module
from pathlib import Path

import pytest

from gladaitor_runner.match import Failure

pytest.importorskip("resource")
bench = import_module("scripts.benchmark_runner")
ROOT = Path(__file__).resolve().parents[2]
CLI = [sys.executable, str(ROOT / "scripts" / "benchmark_runner.py")]


def read_results(output):
    return json.loads((output / "results.json").read_text())


def assert_clean(report):
    for audit in [report["preparation_cleanup"], *(b["cleanup"] for b in report["batches"])]:
        assert not any(audit["initial"].values())
        assert not any(audit["remaining"].values())
        assert not audit["recovery_errors"]


def test_distribution_uses_nearest_rank_and_marks_empty_samples():
    assert bench.distribution([])["p99"] is None
    values = list(range(1, 101))
    assert bench.distribution(values) == {
        "n": 100,
        "mean": 50.5,
        "median": 50.5,
        "p95": 95,
        "p99": 99,
        "max": 100,
    }


def test_bounded_scheduler_and_aborted_matches(tmp_path, monkeypatch):
    args = bench.parse(
        [
            "--backend",
            "local",
            "--output",
            str(tmp_path),
            "--matches",
            "5",
            "--concurrency",
            "2",
            "--workload",
            "repeat",
        ]
    )
    active = 0
    peak = 0
    calls = []

    async def aborted(*bots, seed, backend, competition, replay):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        calls.append((bots, seed, backend, competition, replay))
        try:
            await asyncio.sleep(0)
            raise bench.MatchError([Failure("startup", "LaunchError", "injected startup failure")])
        finally:
            active -= 1

    monkeypatch.setattr(bench, "run_match", aborted)
    report = {"batches": []}
    assert asyncio.run(bench.run(args, report)) == 1
    assert peak == 2
    assert len(calls) == 5
    assert len({call[4] for call in calls}) == 5
    assert all(call[:4] == calls[0][:4] for call in calls)
    batch = report["batches"][0]
    assert batch["summary"]["counts"]["runner_failure"] == 5
    assert all(row["failures"][0]["phase"] == "startup" for row in batch["matches"])
    assert_clean(report)


def test_local_benchmark_verifies_replays_and_separates_forfeits(tmp_path):
    output = tmp_path / "results"
    done = subprocess.run(
        [
            *CLI,
            "--backend",
            "local",
            "--output",
            str(output),
            "--matches",
            "8",
            "--concurrency",
            "2",
            "--seed",
            "42",
            "19",
            "--workload",
            "repeat",
            "--workload",
            "slow",
            "--workload",
            "crash",
            "--workload",
            "invalid",
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    result = read_results(output)
    (batch,) = result["batches"]
    assert batch["summary"]["counts"] == {
        "completed": 8,
        "forfeits": 6,
        "replay_verified": 8,
        "replay_failed": 0,
        "fixture_mismatches": 0,
    }
    assert result["reproducibility"] == {
        "compared_groups": 1,
        "compared_replays": 2,
        "divergences": [],
    }
    assert batch["workloads"]["slow"]["accounting_by_side"]["A"]["timeouts"] == 3
    assert batch["workloads"]["slow"]["accounting_by_side"]["B"]["timeouts"] == 3
    assert batch["workloads"]["repeat"]["frame_ms"]["A"]["n"] > 0
    assert batch["summary"]["shutdown_s_per_worker"]["n"] > 0
    assert_clean(result)
    assert not list(output.glob("staging-*"))


@pytest.mark.parametrize(
    "backend",
    [
        "local",
        pytest.param(
            "docker",
            marks=pytest.mark.skipif(
                os.getenv("GLADAITOR_DOCKER_TESTS") != "1",
                reason="requires Docker and the worker image",
            ),
        ),
    ],
)
def test_sigterm_reaps_started_workers_and_writes_partial_report(tmp_path, backend):
    output = tmp_path / "results"
    bot = tmp_path / "bot"
    bot.mkdir()
    marker = bot / "started"
    marker_code = "Path(__file__).with_name('started').touch()\n" if backend == "local" else ""
    (bot / "main.py").write_text(
        "import time\nfrom pathlib import Path\n" + marker_code + "time.sleep(30)\n"
        "LOADOUT = {'weapon':'axe'}\ndef act(obs): return {'type':'wait'}\n"
    )

    def containers():
        return set(bench.docker("ps", "-q", "--filter", f"label={bench.LABEL}").splitlines())

    before = containers() if backend == "docker" else set()

    def started():
        return bool(containers() - before) if backend == "docker" else marker.exists()

    with subprocess.Popen(
        [
            *CLI,
            "--backend",
            backend,
            "--output",
            str(output),
            "--matches",
            "3",
            "--bot",
            str(bot),
            str(bot),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            deadline = time.monotonic() + 8
            while not started() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            assert started(), "bot did not start"
            proc.send_signal(signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=10)
            assert proc.returncode == 143, stdout + stderr
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate(timeout=5)
    result = read_results(output)
    assert result["interrupted_by"] == "SIGTERM"
    counts = result["batches"][0]["summary"]["counts"]
    assert counts["cancelled"] == 1
    assert counts["unstarted"] == 2
    assert_clean(result)
    assert not list(output.glob("staging-*"))
