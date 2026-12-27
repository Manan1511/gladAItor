"""End-to-end tests with real worker processes and engine replays."""

import asyncio
import json
import subprocess
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

import pytest

import gladaitor_engine as ge
from gladaitor_runner import BotProcess
from gladaitor_runner.match import MatchError, run_match
from gladaitor_runner.tournament import run_tournament, schedule

EXAMPLES = Path(__file__).resolve().parents[2] / "runner" / "examples"


def test_deterministic_match_and_verified_invalid_action(tmp_path):
    async def play(filename):
        game = await run_match(
            EXAMPLES / "invalid", EXAMPLES / "charger", seed=42, replay=tmp_path / filename
        )
        doc = ge.load_replay(game.replay)
        assert ge.verify_replay(doc) == game.result
        assert game.result.winner is ge.Side.B
        assert doc["seed"] == game.seed == 42
        assert len(doc["turns"]) == game.result.turn
        for entry in doc["turns"]:
            assert entry["moves"]["A"] == {"type": "wait"}
            assert entry["notes"] == {"A": {"status": "invalid"}}
        return game.replay.read_bytes()

    assert asyncio.run(play("one.json.gz")) == asyncio.run(play("two.json.gz"))


def test_same_turn_concurrent_collection_and_illegal_action(tmp_path):
    # Both bots must get their first observation before either can respond.
    for side in ge.Side:
        folder = tmp_path / side.name
        folder.mkdir()
        (folder / "main.py").write_text(
            f"""
import time
from pathlib import Path
LOADOUT = {{"weapon":"axe"}}
turn = 0

def act(obs):
    global turn
    turn += 1
    assert obs["turn"] == turn
    assert obs["you"]["side"] == {side.name!r}
    assert obs["enemy"]["side"] == {side.other().name!r}
    if turn == 1:
        assert obs["enemy"]["last_action"] is None
        Path({str(folder / "ready")!r}).touch()
        while not Path({str(tmp_path / side.other().name / "ready")!r}).exists():
            time.sleep(.005)
        if obs["you"]["side"] == "A":
            time.sleep(.05)
    return {{"type":"guard" if obs["you"]["side"] == "A" else "wait"}}
""",
            encoding="utf-8",
        )
    game = asyncio.run(run_match(tmp_path / "A", tmp_path / "B", replay=tmp_path / "test.json"))
    doc = ge.load_replay(game.replay)
    assert ge.verify_replay(doc) == game.result
    first = doc["turns"][0]
    assert first["moves"] == {"A": {"type": "guard"}, "B": {"type": "wait"}}
    assert any(e["kind"] == "illegal_action" and e["side"] == "A" for e in first["events"])


def test_independent_failed_actions_and_existing_file_preserved(tmp_path):
    path = tmp_path / "prior.json"
    path.write_text("original")
    for side, action in [("A", "raise SystemExit(0)"), ("B", "return object()")]:
        folder = tmp_path / side
        folder.mkdir()
        (folder / "main.py").write_text("LOADOUT={'weapon':'axe'}\ndef act(obs): " + action)
    with pytest.raises(MatchError) as info:
        asyncio.run(run_match(tmp_path / "A", tmp_path / "B", replay=path))
    assert [(f.side, f.kind, f.turn) for f in info.value.failures] == [
        ("A", "WorkerExecutionError", 1),
        ("B", "WorkerOutputError", 1),
    ]
    assert path.read_text() == "original"


def test_match_cancellation_reaps_both(tmp_path, monkeypatch):
    workers = []
    original = BotProcess.start

    async def track(self):
        workers.append(self)
        return await original(self)

    monkeypatch.setattr(BotProcess, "start", track)
    (tmp_path / "main.py").write_text(
        "import time\nLOADOUT={'weapon':'axe'}\ndef act(obs):\n"
        "    print('waiting')\n    time.sleep(3)"
    )

    async def cancel():
        async with asyncio.timeout(10):
            task = asyncio.create_task(run_match(tmp_path, tmp_path, replay=tmp_path / "out.json"))
            while len(workers) < 2 or any("waiting" not in b.stderr_text for b in workers):
                await asyncio.sleep(0.01)
            task.cancel()
            await asyncio.sleep(0.02)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert all(b.returncode is not None for b in workers)
            assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(cancel())
    assert not (tmp_path / "out.json").exists()


@pytest.mark.parametrize("count", range(2, 9))
def test_balanced_schedule(count):
    base = list(schedule(count, 1, 2**63 - 1))
    assert [seed for _, _, seed in base][:2] == [2**63 - 1, 0][: len(base)]
    assert [tuple(sorted((a, b))) for a, b, _ in base] == list(combinations(range(count), 2))
    sides = Counter(a for a, _, _ in base)
    assert all(abs(sides[i] * 2 - (count - 1)) <= 1 for i in range(count))
    both = list(schedule(count, 2, 42))
    assert [(a, b) for a, b, _ in both[len(base) :]] == [(b, a) for a, b, _ in base]


def test_tournament_failure_is_not_a_loss(tmp_path):
    broken = tmp_path / "bad"
    broken.mkdir()
    (broken / "main.py").write_text("raise SystemExit(0)")
    out = tmp_path / "cup"
    bots = [broken, EXAMPLES / "charger", EXAMPLES / "idle"]
    rows = asyncio.run(run_tournament(bots, output=out, repetitions=2, seed=7))
    report = json.loads((out / "results.json").read_text())
    games = report["matches"]
    assert [g["seed"] for g in games] == list(range(7, 13))
    assert len(list(out.glob("*.gz"))) == 2
    assert sum(row.wins for row in rows) == sum(row.losses for row in rows) == 2
    assert sum(row.draws for row in rows) == 0
    assert sum(row.failed for row in rows) == 8
    for game in games:
        if "failures" in game:
            assert "replay" not in game and "result" not in game
            assert game["failures"][0]["kind"] == "BotLoadError"
        else:
            replay = ge.load_replay(out / game["replay"])
            assert replay["seed"] == game["seed"]
            assert ge.verify_replay(replay).to_json() == game["result"]
    with pytest.raises(ValueError, match="empty"):
        asyncio.run(run_tournament(bots, output=out))


def test_tournament_claim_is_exclusive_for_a_precreated_empty_directory(tmp_path, monkeypatch):
    out = tmp_path / "cup"
    out.mkdir()
    barrier = threading.Barrier(2)
    touch = Path.touch

    def concurrent_claim(path, *args, **kwargs):
        if path == out / ".gladaitor-tournament":
            barrier.wait(timeout=5)  # both callers observed the directory empty
        return touch(path, *args, **kwargs)

    monkeypatch.setattr(Path, "touch", concurrent_claim)
    bots = [EXAMPLES / "charger", EXAMPLES / "idle"]

    def play(seed):
        try:
            return asyncio.run(run_tournament(bots, output=out, seed=seed))
        except ValueError as exc:
            return exc

    with ThreadPoolExecutor(2) as pool:
        left, right = list(pool.map(play, (11, 22)))
    assert isinstance(left, ValueError) ^ isinstance(right, ValueError)
    winner_seed = 22 if isinstance(left, ValueError) else 11
    assert "new or empty" in str(left if isinstance(left, ValueError) else right)
    report = json.loads((out / "results.json").read_text())
    (game,) = report["matches"]
    assert report["seed"] == game["seed"] == winner_seed
    assert game["replay"] == "match-0001.json.gz"
    replay = ge.load_replay(out / game["replay"])
    assert replay["seed"] == winner_seed
    assert ge.verify_replay(replay).to_json() == game["result"]


def test_tournament_interrupted_manifest_replacement(tmp_path, monkeypatch):
    out = tmp_path / "cup"
    replace = Path.replace

    def interrupt_manifest(path, target):
        if target == out / "results.json":
            assert path.parent == out and not target.exists()
            assert json.loads(path.read_text())["matches"][0]["replay"] == "match-0001.json.gz"
            raise KeyboardInterrupt
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", interrupt_manifest)
    bots = [EXAMPLES / "charger", EXAMPLES / "idle"]
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(run_tournament(bots, output=out))
    assert not (out / "results.json").exists()
    assert not list(out.glob(".results-*.tmp"))
    assert ge.verify_replay(ge.load_replay(out / "match-0001.json.gz")).turn > 0
    with pytest.raises(ValueError, match="new or empty"):
        asyncio.run(run_tournament(bots, output=out))


def test_cli_timeout_and_replay_failure(tmp_path):
    replay = tmp_path / "timeout.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "gladaitor_runner",
            "match",
            str(EXAMPLES / "slow"),
            str(EXAMPLES / "idle"),
            "--timeout",
            "0.1",
            "--replay",
            str(replay),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 1
    assert "action A RequestTimeoutError" in proc.stderr
    assert not replay.exists()
    with pytest.raises(MatchError) as caught:
        asyncio.run(run_match(EXAMPLES / "charger", EXAMPLES / "idle", replay=tmp_path))
    assert caught.value.failures[0].phase == "replay"
