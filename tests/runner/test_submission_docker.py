"""End-to-end ZIP admission and execution against the restricted Docker backend."""

import asyncio
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

import pytest

import gladaitor_engine as ge
from gladaitor_runner import BotProcess, CompetitionPolicy, SubmissionError, SubmissionStore
from gladaitor_runner import execution as execution_module
from gladaitor_runner import submission as submission_module
from gladaitor_runner.match import MatchError, run_match
from gladaitor_runner.tournament import run_tournament

pytestmark = pytest.mark.skipif(
    os.getenv("GLADAITOR_DOCKER_TESTS") != "1", reason="requires Docker and the built worker image"
)
EXAMPLES = Path(__file__).resolve().parents[2] / "runner" / "examples"
WAIT = "LOADOUT={'weapon':'axe'}\ndef act(obs): return {'type':'wait'}\n"


def zip_bot(path, main):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("main.py", main)
    return path


def containers():
    return set(
        subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", f"label={execution_module.LABEL}"],
            text=True,
            timeout=10,
        ).splitlines()
    )


@pytest.fixture
def resources(tmp_path, monkeypatch):
    before = containers()
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(staging))
    processes = []
    spawn = execution_module._spawn

    async def tracked(*args):
        proc = await spawn(*args)
        processes.append(proc)
        return proc

    monkeypatch.setattr(execution_module, "_spawn", tracked)
    yield processes
    assert processes and all(proc.returncode is not None for proc in processes)
    assert not list(staging.iterdir())
    assert containers() <= before


def test_zip_competition_match_and_cup(tmp_path, resources):
    # The engine import used during admission must execute inside the container.
    check = "import os\nassert os.getuid() == 65532 and __file__.startswith('/submission/')\n"
    archives = [
        zip_bot(tmp_path / f"{name}.zip", check + (EXAMPLES / name / "main.py").read_text())
        for name in ("charger", "sentinel", "crash")
    ]
    root = tmp_path / "store"

    async def run():
        store = SubmissionStore(root)
        bots = [await store.ingest(path) for path in archives]
        # Exercise a fresh store reader in a separate phase.
        left, right, crashing = [
            SubmissionStore(root).get(bot.source.identifier).source for bot in bots
        ]
        game = await run_match(
            left,
            right,
            backend="docker",
            competition=CompetitionPolicy(),
            seed=42,
            replay=tmp_path / "match.json.gz",
        )
        doc = ge.load_replay(game.replay)
        assert ge.verify_replay(doc) == game.result
        assert game.result.winner is ge.Side.B
        assert doc["meta"]["submissions"] == {"A": left.identifier, "B": right.identifier}

        cup = tmp_path / "cup"
        standings = await run_tournament(
            [left, right, crashing],
            backend="docker",
            competition=CompetitionPolicy(),
            output=cup,
            seed=42,
        )
        assert [row.wins for row in standings] == [2, 1, 0]
        assert not any(row.failed for row in standings)
        report = json.loads((cup / "results.json").read_text())
        assert any(m["result"]["reason"] == "forfeit" for m in report["matches"])
        assert all(ge.verify_replay(ge.load_replay(p)) for p in cup.glob("*.gz"))
        assert len(list(cup.glob("*.gz"))) == 3
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(run())
    assert len(list((root / "v1").iterdir())) == 3


@pytest.mark.parametrize(
    "source",
    [
        "LOADOUT={'weapon':'axe'}\nact=3",
        "LOADOUT={'weapon':'axe','shield':'parma'}\ndef act(obs): pass",
        "raise RuntimeError('could not import')",
    ],
)
def test_failed_engine_validation_publishes_nothing(tmp_path, source, resources):
    path = zip_bot(tmp_path / "invalid.zip", source)
    store = tmp_path / "store"
    with pytest.raises(SubmissionError) as exc:
        asyncio.run(SubmissionStore(store).ingest(path))
    assert exc.value.code == "invalid_bot"
    assert not store.exists()


def test_cancel_import_with_descendant(tmp_path, resources, monkeypatch):
    path = zip_bot(
        tmp_path / "cancel.zip",
        "import subprocess,sys,time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],"
        "                 start_new_session=True)\n"
        "print('loading submission', flush=True)\n"
        "time.sleep(30)",
    )
    store = tmp_path / "store"
    workers = []

    def tracked(*args, **kwargs):
        worker = BotProcess(*args, **kwargs)
        workers.append(worker)
        return worker

    monkeypatch.setattr(submission_module, "BotProcess", tracked)

    async def run():
        task = asyncio.create_task(SubmissionStore(store).ingest(path))
        try:
            async with asyncio.timeout(10):
                while not any("loading submission" in bot.stderr_text for bot in workers):
                    if task.done():
                        await task
                        pytest.fail("validation ended before the cancellation checkpoint")
                    await asyncio.sleep(0.01)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(run())
    assert not store.exists()


def test_stored_archive_cannot_change_live_or_next_worker(tmp_path, resources):
    original = zip_bot(tmp_path / "original.zip", WAIT)
    changed = zip_bot(tmp_path / "changed.zip", WAIT.replace("'wait'", "'attack'"))

    async def run():
        accepted = await SubmissionStore(tmp_path / "store").ingest(original)
        worker = BotProcess(accepted.source, backend="docker")
        try:
            await worker.start()
            accepted.source.content.chmod(0o644)
            accepted.source.content.write_bytes(changed.read_bytes())
            assert await worker.request_action({}) == {"type": "wait"}
        finally:
            await worker.close()
        replay = tmp_path / "must-not-exist.json.gz"
        with pytest.raises(MatchError, match="validated digest") as exc:
            await run_match(
                accepted.source,
                EXAMPLES / "charger",
                backend="docker",
                competition=CompetitionPolicy(),
                replay=replay,
            )
        assert all(f.phase == "startup" for f in exc.value.failures)
        assert not replay.exists()

    asyncio.run(run())
