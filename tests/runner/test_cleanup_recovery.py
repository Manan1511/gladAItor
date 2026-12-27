"""Fault injection around Docker management calls with real trusted workers."""

import asyncio
import json
import os
import sys
import threading
import zipfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

import gladaitor_engine as ge
from gladaitor_runner import CompetitionPolicy, SubmissionError, SubmissionStore, execution
from gladaitor_runner.match import MatchError, run_match
from gladaitor_runner.tournament import run_tournament

EXAMPLES = Path(__file__).resolve().parents[2] / "runner" / "examples"
PAIR = (EXAMPLES / "charger", EXAMPLES / "idle")
pytestmark = pytest.mark.skipif(os.name != "posix", reason="Docker staging requires a POSIX host")


@pytest.fixture
def daemon(monkeypatch):
    state = SimpleNamespace(
        created={}, active={}, attempts=Counter(), fault="transient", on_retry=None
    )
    lock = threading.Lock()
    spawn = execution._spawn

    def docker(command, *args):
        if command == "ps" and state.on_retry is not None:
            state.on_retry()
        with lock:
            if command == "create":
                container = f"{len(state.created) + 1:064x}"
                label = args[args.index("--label") + 1]
                mount = args[args.index("--mount") + 1]
                stage = Path(mount.split(",")[1].removeprefix("src="))
                state.created[container] = label, stage
                state.active[container] = label
                return container
            if command == "ps":
                assert args[:3] == ("-aq", "--no-trunc", "--filter")
                owner = args[-1].removeprefix("label=")
                return next((key for key, label in state.active.items() if label == owner), "")
            assert command == "rm" and args[0] == "--force"
            container = args[1]
            state.attempts[container] += 1
            if container == next(iter(state.created)) and (
                state.fault == "persistent" or state.attempts[container] == 1
            ):
                if state.fault == "removed":
                    del state.active[container]
                raise execution.BackendError(f"injected remove error {state.attempts[container]}")
            del state.active[container]
            return container

    async def attach(args, buffer, env):
        assert args[:4] == ["docker", "start", "--attach", "--interactive"]
        _, stage = state.created[args[4]]
        command = [
            sys.executable,
            "-I",
            "-B",
            "-u",
            "-m",
            "gladaitor_runner.worker",
            "--bot",
            str(stage),
        ]
        return await spawn(command, buffer, env)

    monkeypatch.setattr(execution, "_docker", docker)
    monkeypatch.setattr(execution, "_spawn", attach)
    return state


@pytest.mark.parametrize("fault", ["transient", "removed", "persistent"])
def test_match_recovers_docker_removal_or_surfaces_ownership(tmp_path, daemon, fault):
    daemon.fault = fault
    replay = tmp_path / "match.json.gz"

    async def play():
        return await run_match(*PAIR, backend="docker", replay=replay)

    if fault == "persistent":
        with pytest.raises(MatchError) as caught:
            asyncio.run(play())
        assert caught.value.cleanup_uncertain
        (container,) = daemon.active
        assert daemon.active[container] in str(caught.value)
        assert container in str(caught.value)
        assert "injected remove error 1" in str(caught.value)
        assert "injected remove error 2" in str(caught.value)
        assert not replay.exists()
    else:
        game = asyncio.run(play())
        assert ge.verify_replay(ge.load_replay(replay)) == game.result
        assert not daemon.active
    assert len(daemon.created) == 2
    assert sorted(daemon.attempts.values()) == ([1, 1] if fault == "removed" else [1, 2])


@pytest.mark.parametrize("fault", ["transient", "persistent"])
def test_tournament_stops_only_when_docker_cleanup_is_uncertain(tmp_path, daemon, fault):
    daemon.fault = fault
    out = tmp_path / "cup"
    args = dict(output=out, backend="docker", repetitions=2)
    if fault == "persistent":
        with pytest.raises(MatchError) as caught:
            asyncio.run(run_tournament(PAIR, **args))
        (container,) = daemon.active
        assert daemon.active[container] in str(caught.value)
        assert len(daemon.created) == 2
        assert len(daemon.attempts) == 2 and daemon.attempts[container] == 2
        (game,) = json.loads((out / "results.json").read_text())["matches"]
        assert game["failures"][0]["kind"] == "DockerCleanupError"
        assert daemon.active[container] in game["failures"][0]["message"]
        assert not list(out.glob("*.json.gz"))
    else:
        rows = asyncio.run(run_tournament(PAIR, **args))
        assert all(row.failed == 0 for row in rows)
        report = json.loads((out / "results.json").read_text())
        assert len(report["matches"]) == 2 and len(daemon.created) == 4
        for game in report["matches"]:
            replay = ge.load_replay(out / game["replay"])
            assert replay["seed"] == game["seed"]
            assert ge.verify_replay(replay).to_json() == game["result"]
        assert not daemon.active


@pytest.mark.parametrize("fault", ["transient", "persistent"])
@pytest.mark.parametrize("valid", [True, False])
def test_admission_cleanup_before_publication(tmp_path, daemon, fault, valid):
    daemon.fault = fault
    archive = tmp_path / "bot.zip"
    with zipfile.ZipFile(archive, "w") as upload:
        source = (PAIR[0] / "main.py").read_bytes() if valid else b"raise ValueError('bad import')"
        upload.writestr("main.py", source)
    root = tmp_path / "store"
    store = SubmissionStore(root)
    if valid and fault == "transient":
        admitted = asyncio.run(store.ingest(archive))
        assert store.get(admitted.source.identifier) == admitted
    else:
        with pytest.raises(SubmissionError) as caught:
            asyncio.run(store.ingest(archive))
        assert caught.value.code == (
            "validation_cleanup" if fault == "persistent" else "invalid_bot"
        )
        assert not root.exists()
        if fault == "persistent":
            (label,) = daemon.active.values()
            assert label in str(caught.value)
        if not valid:
            assert "bad import" in str(caught.value)
    assert list(daemon.attempts.values()) == [2]
    assert bool(daemon.active) == (fault == "persistent")


def test_failed_match_preserves_the_original_error_and_bounded_cleanup(tmp_path, daemon):
    daemon.fault = "persistent"
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "main.py").write_text("raise ValueError('bad import')")
    with pytest.raises(MatchError) as caught:
        asyncio.run(run_match(broken, PAIR[0], backend="docker", replay=tmp_path / "none.json"))
    failures = caught.value.failures
    assert sorted(f.kind for f in failures) == ["BotLoadError", "DockerCleanupError"]
    assert "bad import" in str(caught.value) and caught.value.cleanup_uncertain
    assert sorted(daemon.attempts.values()) == [1, 2]


def test_competition_preserves_action_failure_if_worker_removal_is_uncertain(tmp_path, daemon):
    daemon.fault = "persistent"
    replay = tmp_path / "none.json"
    with pytest.raises(MatchError) as caught:
        asyncio.run(
            run_match(
                EXAMPLES / "crash",
                EXAMPLES / "crash",
                backend="docker",
                competition=CompetitionPolicy(action_ms=1000),
                replay=replay,
            )
        )
    assert [(f.phase, f.kind) for f in caught.value.failures] == [
        ("response", "WorkerExecutionError"),
        ("cleanup", "DockerCleanupError"),
    ]
    assert sorted(daemon.attempts.values()) == [1, 2]
    assert not replay.exists()


def test_match_cancellation_waits_for_both_cleanups_and_keeps_ownership_error(tmp_path, daemon):
    daemon.fault = "persistent"
    entered = threading.Event()
    resume = threading.Event()

    def pause():
        entered.set()
        assert resume.wait(5)

    daemon.on_retry = pause

    async def cancel():
        task = asyncio.create_task(
            run_match(*PAIR, backend="docker", replay=tmp_path / "none.json")
        )
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            assert not task.done()
        finally:
            resume.set()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        (label,) = daemon.active.values()
        assert label in str(caught.value.__cause__)
        assert sorted(daemon.attempts.values()) == [1, 2]
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(cancel())
    assert not (tmp_path / "none.json").exists()
