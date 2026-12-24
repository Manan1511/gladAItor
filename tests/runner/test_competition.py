"""Clock boundaries and provisional two-sided match policy."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import gladaitor_engine as ge
from gladaitor_runner import BotProcess, process
from gladaitor_runner.competition import Account, CompetitionPolicy
from gladaitor_runner.match import MatchError, run_match
from gladaitor_runner.tournament import run_tournament

EXAMPLES = Path(__file__).resolve().parents[2] / "runner" / "examples"
MS = 1_000_000


def play(tmp_path, left, right, **options):
    game = asyncio.run(
        run_match(
            EXAMPLES / left,
            EXAMPLES / right,
            seed=42,
            competition=CompetitionPolicy(**options),
            replay=tmp_path / "game.json.gz",
        )
    )
    doc = ge.load_replay(game.replay)
    assert ge.verify_replay(doc) == game.result
    assert doc["meta"]["provisional_competition"]["bank_ms"] == options.get("bank_ms", 10000)
    return game, doc


def bot(folder, source):
    folder.mkdir()
    (folder / "main.py").write_text("import os,time,sys\nLOADOUT={'weapon':'axe'}\n" + source)
    return folder


def test_default_bank_independence_and_fractional_debits():
    policy = CompetitionPolicy()
    a, b = Account(policy), Account(policy)
    assert a.budget_ns == 100 * MS
    assert a.remaining_ns == 10_000 * MS
    for _ in range(100):
        assert a.record("ok", 100 * MS - 1) is None
    assert a.budget_ns == 100
    assert a.record("timeout", 100) == "bank_exhausted"
    assert a.remaining_ns == 0
    assert b.remaining_ns == 10_000 * MS and b.timeouts == 0


def test_overtime_and_failure_thresholds():
    a = Account(CompetitionPolicy(bank_mode="overtime", bank_ms=50, timeout_limit=0, crash_limit=2))
    assert a.budget_ns == 150 * MS
    assert a.record("crash", 20 * MS) is None
    assert a.record("ok", 110 * MS) is None
    assert a.budget_ns == 140 * MS
    assert a.record("timeout", 140 * MS) is None
    assert a.remaining_ns == 0 and a.budget_ns == 100 * MS
    assert a.record("crash", 10 * MS) == "2_crashes"
    assert a.crashes == 2 and a.timeouts == 1


@pytest.mark.parametrize(
    "options",
    [
        {"action_ms": False},
        {"bank_ms": 0},
        {"crash_limit": -1},
        {"invalid_limit": 1.2},
        {"bank_mode": "other"},
        {"timeout_recovery": "stale"},
        {"on_limit": "ignore"},
    ],
)
def test_invalid_policy(options):
    with pytest.raises(ValueError):
        CompetitionPolicy(**options)


@pytest.mark.parametrize(("delta", "expired"), [(-0.000001, False), (0, True), (0.000001, True)])
def test_absolute_deadline_including_drain(monkeypatch, delta, expired):
    async def run():
        worker = BotProcess(EXAMPLES / "idle")
        clock = [10.0]

        async def drain():
            clock[0] += 0.06

        async def receive(proc):
            clock[0] = 10.1 + delta
            return b"done"

        fake = SimpleNamespace(
            returncode=None, stdin=SimpleNamespace(write=lambda data: None, drain=drain)
        )
        with monkeypatch.context() as patch:
            patch.setattr(asyncio.get_running_loop(), "time", lambda: clock[0])
            patch.setattr(worker, "_read_frame", receive)
            frame = await worker._timed_io(fake, "id", b"act", 100 * MS)
        assert frame.timed_out is expired
        assert (frame.elapsed_ns == 100 * MS) is expired

    asyncio.run(run())


def test_three_crash_restart_and_forfeit(tmp_path):
    game, doc = play(tmp_path, "crash", "idle")
    assert game.result.winner is ge.Side.B
    assert doc["forfeit"] == {"after_turn": 2, "sides": ["A"], "reason": "A=3_crashes"}
    assert len(doc["turns"]) == 2
    assert all(t["notes"] == {"A": {"status": "crash"}} for t in doc["turns"])
    assert game.accounting["A"]["restarts"] == 2
    assert game.accounting["A"]["crashes"] == 3
    assert game.accounting["B"]["crashes"] == game.accounting["B"]["restarts"] == 0


@pytest.mark.parametrize("source", ["raise SystemExit(0)", "os._exit(23)"])
def test_participant_exit(tmp_path, source):
    bad = bot(tmp_path / "exits", "def act(obs): " + source)
    game, doc = play(tmp_path, "idle", bad, crash_limit=1)
    assert game.result.winner is ge.Side.A
    assert doc["turns"] == [] and doc["forfeit"]["after_turn"] == 0
    assert game.accounting["B"]["crashes"] == 1


def test_unserializable_action_restarts_without_crash(tmp_path):
    bad = bot(tmp_path / "output", "def act(obs): return float('nan')")
    game, doc = play(tmp_path, bad, "idle", invalid_limit=2)
    assert game.result.detail == "A=2_invalid"
    assert doc["turns"][0]["notes"] == {"A": {"status": "invalid"}}
    assert game.accounting["A"]["restarts"] == 1
    assert game.accounting["A"]["crashes"] == 0


@pytest.mark.parametrize("exits", [False, True])
def test_broken_write_requires_exit_confirmation(tmp_path, monkeypatch, exits):
    async def broken(writer):
        raise BrokenPipeError

    monkeypatch.setattr(asyncio.StreamWriter, "drain", broken)
    if exits:
        bad = bot(tmp_path / "exits", "def act(obs): os._exit(23)")
        game, _ = play(tmp_path, bad, bad, crash_limit=1)
        assert game.result.detail == "A=1_crashes; B=1_crashes"
    else:
        with pytest.raises(MatchError) as caught:
            play(tmp_path, "idle", "idle", crash_limit=1)
        assert [f.kind for f in caught.value.failures] == ["TransportError"] * 2


def test_blocked_drain_obeys_action_deadline(tmp_path, monkeypatch):
    async def blocked(writer):
        await asyncio.sleep(5)

    monkeypatch.setattr(asyncio.StreamWriter, "drain", blocked)
    game, _ = play(tmp_path, "idle", "idle", action_ms=30, timeout_limit=1)
    assert game.result.reason is ge.ResultReason.DOUBLE_FORFEIT
    assert all(a["elapsed_ns"] == 30 * MS and a["timeouts"] == 1 for a in game.accounting.values())


def test_simultaneous_mixed_limits_and_standings(tmp_path):
    game, doc = play(tmp_path, "invalid", "crash", invalid_limit=2, crash_limit=2)
    assert game.result.reason is ge.ResultReason.DOUBLE_FORFEIT
    assert doc["forfeit"]["sides"] == ["A", "B"]
    assert doc["turns"][0]["notes"] == {"A": {"status": "invalid"}, "B": {"status": "crash"}}
    assert game.accounting["A"]["restarts"] == 0
    assert game.accounting["B"]["restarts"] == 1
    out = tmp_path / "cup"
    rows = asyncio.run(
        run_tournament(
            [EXAMPLES / "crash", EXAMPLES / "invalid"],
            output=out,
            competition=CompetitionPolicy(invalid_limit=1, crash_limit=1),
        )
    )
    assert all(row.double_forfeits == 1 and row.draws == row.failed == 0 for row in rows)
    report = json.loads((out / "results.json").read_text())
    assert report["matches"][0]["accounting"]["A"]["crashes"] == 1


def test_bank_exhaustion_both_sides(tmp_path):
    game, doc = play(tmp_path, "slow", "slow", action_ms=40, bank_ms=65)
    assert game.result.reason is ge.ResultReason.DOUBLE_FORFEIT
    assert doc["forfeit"]["after_turn"] == 1
    assert doc["turns"][0]["notes"] == {"A": {"status": "timeout"}, "B": {"status": "timeout"}}
    for account in game.accounting.values():
        assert account["elapsed_ns"] == 65 * MS and account["remaining_ns"] == 0
        assert account["timeouts"] == 2 and account["restarts"] == 1


def test_stale_reply_rejected_and_peer_persists(tmp_path):
    slow = bot(
        tmp_path / "late",
        """
import signal
signal.signal(signal.SIGTERM,signal.SIG_IGN)
first=True
def act(obs):
    global first
    if obs['turn']==1:
        first=False
        time.sleep(.35)
        return {'type':'attack'}
    assert first
    assert obs['clock']['remaining_ns']==9800000000
    return {'type':'move'}
""",
    )
    peer = bot(
        tmp_path / "peer",
        """
calls=0
def act(obs):
    global calls
    calls+=1
    assert calls==obs['turn']
    return {'type':'wait'}
""",
    )
    game, doc = play(tmp_path, slow, peer, action_ms=200, invalid_limit=1)
    assert doc["turns"][0]["moves"]["A"] == {"type": "wait"}
    assert game.result.detail == "A=1_invalid"
    assert game.accounting["A"]["timeouts"] == 1
    assert game.accounting["A"]["restarts"] == 1
    assert game.accounting["B"]["restarts"] == game.accounting["B"]["crashes"] == 0


def test_startup_decode_and_cleanup_are_outside_clocks(tmp_path, monkeypatch):
    original = process.decode_message

    def delayed(line, limit):
        time.sleep(0.12)
        return original(line, limit)

    monkeypatch.setattr(process, "decode_message", delayed)
    game, _ = play(tmp_path, "invalid", "invalid", invalid_limit=1)
    assert game.elapsed > 0.45
    assert all(a["elapsed_ns"] < 100 * MS and a["invalid"] == 1 for a in game.accounting.values())


@pytest.mark.parametrize(
    "options", [{"timeout_recovery": "abort"}, {"on_limit": "abort", "timeout_limit": 1}]
)
def test_policy_abort_does_not_save_replay(tmp_path, options):
    with pytest.raises(MatchError) as caught:
        play(tmp_path, "slow", "idle", action_ms=50, **options)
    assert caught.value.failures[0].phase == "policy"
    assert not (tmp_path / "game.json.gz").exists()


def test_infrastructure_overrides_participant_failure(tmp_path, monkeypatch):
    original = BotProcess.finish_frame

    async def broken(self, frame):
        if self._path.name == "idle":
            raise process.TransportError("client detached")
        return await original(self, frame)

    monkeypatch.setattr(BotProcess, "finish_frame", broken)
    with pytest.raises(MatchError) as caught:
        play(tmp_path, "crash", "idle", crash_limit=1)
    assert [(f.kind, f.side) for f in caught.value.failures] == [("TransportError", "B")]
    assert not (tmp_path / "game.json.gz").exists()


def test_changed_loadout_on_restart_aborts(tmp_path):
    bad = bot(
        tmp_path / "bad",
        f"""
from pathlib import Path
marker=Path({str(tmp_path / "first")!r})
if marker.exists(): LOADOUT={{'weapon':'spear','shield':'parma'}}
marker.touch()
def act(obs): raise RuntimeError
""",
    )
    with pytest.raises(MatchError) as caught:
        play(tmp_path, bad, "idle")
    assert caught.value.failures[0].phase == "restart"
    assert "loadout" in str(caught.value)
    assert not (tmp_path / "game.json.gz").exists()


@pytest.mark.parametrize("restart", [True, False])
def test_cancellation_during_action_or_restart(tmp_path, monkeypatch, restart):
    workers = []
    original = BotProcess.start

    async def track(self):
        workers.append(self)
        return await original(self)

    monkeypatch.setattr(BotProcess, "start", track)
    bad = bot(
        tmp_path / "cancel",
        f"""
from pathlib import Path
marker=Path({str(tmp_path / "first")!r})
if marker.exists():
    print('blocked')
    time.sleep(5)
marker.touch()
def act(obs):
    if {restart}: raise RuntimeError
    print('blocked')
    time.sleep(5)
""",
    )

    async def run():
        async with asyncio.timeout(10):
            task = asyncio.create_task(
                run_match(
                    bad,
                    EXAMPLES / "idle",
                    competition=CompetitionPolicy(action_ms=3000),
                    replay=tmp_path / "out",
                )
            )
            while not any("blocked" in b.stderr_text for b in workers):
                await asyncio.sleep(0.01)
            task.cancel()
            await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert len(workers) == (3 if restart else 2)
            assert all(b.returncode is not None for b in workers)
            assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(run())
    assert not (tmp_path / "out").exists()


def test_transport_timeout_is_not_a_penalty(tmp_path, monkeypatch):
    async def timeout(writer):
        raise TimeoutError("transport")

    monkeypatch.setattr(asyncio.StreamWriter, "drain", timeout)
    with pytest.raises(MatchError) as caught:
        play(tmp_path, "idle", "idle", timeout_limit=1)
    assert [(f.side, f.kind) for f in caught.value.failures] == [
        ("A", "TransportError"),
        ("B", "TransportError"),
    ]
    assert not (tmp_path / "game.json.gz").exists()


def test_duplicate_frame_cannot_reenter_session():
    async def run():
        worker = BotProcess(EXAMPLES / "idle")
        try:
            await worker.start()
            frame = await worker.collect_frame({}, 1000 * MS)
            with pytest.raises(RuntimeError):
                await worker.collect_frame({}, 1000 * MS)
            assert await worker.finish_frame(frame) == {"type": "wait"}
            second = await worker.collect_frame({}, 1000 * MS)
            with pytest.raises(RuntimeError):
                await worker.finish_frame(frame)
            assert await worker.finish_frame(second) == {"type": "wait"}
        finally:
            await worker.close()

    asyncio.run(run())
