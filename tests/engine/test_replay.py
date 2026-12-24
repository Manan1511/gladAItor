"""Replay writing, loading and verification (plan sections 7 and 8.6)."""

from __future__ import annotations

import copy
import gzip

import pytest

from gladaitor_engine import (
    InvalidStateError,
    ReplayMismatchError,
    ReplayWriter,
    RulesMismatchError,
    Side,
    forfeit,
    load_replay,
    new_match,
    play_match,
    save_replay,
    step,
    verify_replay,
)
from gladaitor_engine.actions import WAIT
from gladaitor_engine.builtin_bots import IdleBot, RandomBot

from .builders import loadout


@pytest.fixture
def replay():
    writer = ReplayWriter({"bot_a": "random", "bot_b": "random"})
    play_match(RandomBot(5), RandomBot(6, loadout={"weapon": "axe"}), 5, replay=writer)
    return writer.to_json()


def test_verify_returns_the_result(replay):
    assert verify_replay(replay).to_json() == replay["result"]


def test_verify_ignores_meta_and_notes(replay):
    doc = copy.deepcopy(replay)
    doc["meta"] = {"anything": True}
    doc["turns"][0]["notes"] = {"A": {"status": "timeout"}}
    verify_replay(doc)


def test_verify_reports_the_first_differing_turn_and_path(replay):
    doc = copy.deepcopy(replay)
    doc["turns"][4]["state"]["gladiators"][1]["hp"] -= 1
    with pytest.raises(ReplayMismatchError) as info:
        verify_replay(doc)
    assert info.value.turn == 5
    assert info.value.path == "state.gladiators[1].hp"


def test_verify_detects_changed_moves_and_results(replay):
    doc = copy.deepcopy(replay)
    doc["result"]["turn"] += 1
    with pytest.raises(ReplayMismatchError):
        verify_replay(doc)


def test_verify_detects_a_rules_hash_mismatch(replay):
    doc = copy.deepcopy(replay)
    doc["rules"]["axe_damage"] = 99
    with pytest.raises(RulesMismatchError):
        verify_replay(doc)


def test_verify_replays_a_forfeit():
    state = new_match(loadout("gladius+parma"), loadout("axe"), 11)
    writer = ReplayWriter()
    writer.start(state)
    for _ in range(3):
        stepped = step(state, WAIT, WAIT)
        writer.record_turn((WAIT, WAIT), stepped, {Side.B: {"status": "crash", "error": "x"}})
        state = stepped.state
    state = forfeit(state, [Side.B], "3_crashes")
    writer.record_forfeit(state, [Side.B], "3_crashes")
    writer.finish(state)
    outcome = verify_replay(writer.to_json())
    assert (outcome.winner, outcome.turn, outcome.detail) == (Side.A, 3, "3_crashes")


def test_invalid_bot_output_is_recorded_as_a_note():
    class Junk(IdleBot):
        def act(self, obs):
            return "banana"

    writer = ReplayWriter()
    play_match(Junk(), IdleBot(), 2, replay=writer)
    note = writer.to_json()["turns"][0]["notes"]["A"]
    assert note == {"status": "invalid", "raw": "'banana'"}
    verify_replay(writer.to_json())


@pytest.mark.parametrize("name", ["r.json", "r.json.gz"])
def test_save_and_load_round_trip_with_reproducible_bytes(tmp_path, replay, name):
    first, second = tmp_path / f"1{name}", tmp_path / f"2{name}"
    save_replay(replay, first)
    save_replay(replay, second)
    assert first.read_bytes() == second.read_bytes()
    assert load_replay(first) == replay


def test_load_rejects_garbage_and_unknown_versions(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(InvalidStateError):
        load_replay(bad)
    bad.write_text('{"schema_version": 99}', encoding="utf-8")
    with pytest.raises(InvalidStateError):
        load_replay(bad)


def test_writer_guards_its_call_order():
    writer = ReplayWriter()
    with pytest.raises(RuntimeError):
        writer.to_json()
    state = new_match(loadout("axe"), loadout("axe"), 0)
    writer.start(state)
    with pytest.raises(RuntimeError):
        writer.start(state)
    with pytest.raises(ValueError, match="still running"):
        writer.finish(state)


@pytest.mark.parametrize("field", ["schema_version", "engine_version", "meta"])
def test_verify_requires_replay_header(replay, field):
    del replay[field]
    with pytest.raises(InvalidStateError, match=field):
        verify_replay(replay)


def test_verify_distinguishes_missing_and_null(replay):
    del replay["initial_state"]["floor_gift"]
    with pytest.raises(ReplayMismatchError, match="floor_gift"):
        verify_replay(replay)


def test_verify_rejects_unexpected_null(replay):
    replay["turns"][0]["state"]["extra"] = None
    with pytest.raises(ReplayMismatchError, match="extra"):
        verify_replay(replay)


def test_verify_rejects_turns_after_the_match_ended(replay):
    doc = copy.deepcopy(replay)
    doc["turns"].append(copy.deepcopy(doc["turns"][-1]))
    with pytest.raises(InvalidStateError, match="after the match ended"):
        verify_replay(doc)


def test_verify_rejects_a_forfeit_after_a_knockout(replay):
    doc = copy.deepcopy(replay)
    doc["forfeit"] = {"sides": ["A"], "after_turn": doc["result"]["turn"], "reason": "x"}
    with pytest.raises(InvalidStateError, match="forfeit recorded after the match ended"):
        verify_replay(doc)


def test_verify_reports_invalid_rules_as_a_malformed_replay(replay):
    doc = copy.deepcopy(replay)
    doc["rules"]["board_size"] = 12
    with pytest.raises(InvalidStateError, match="rules are invalid"):
        verify_replay(doc)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda d: d.update(surprise=1),
        lambda d: d["turns"][0].update(surprise=1),
        lambda d: d["turns"][0]["moves"].update(C={"type": "wait"}),
        lambda d: d["loadouts"].update(C={"weapon": "axe"}),
        lambda d: d.pop("result"),
        lambda d: d["turns"][0].pop("events"),
    ],
)
def test_verify_accepts_only_the_schema_keys(replay, tamper):
    doc = copy.deepcopy(replay)
    tamper(doc)
    with pytest.raises(InvalidStateError, match=r"unknown keys|missing"):
        verify_replay(doc)


def test_verify_rejects_unknown_forfeit_keys():
    state = new_match(loadout("gladius+parma"), loadout("axe"), 1)
    writer = ReplayWriter()
    writer.start(state)
    writer.record_forfeit(state, [Side.A], "x")
    writer.finish(forfeit(state, [Side.A], "x"))
    doc = writer.to_json()
    assert verify_replay(doc).winner is Side.B
    doc["forfeit"]["extra"] = 1
    with pytest.raises(InvalidStateError, match="unknown keys"):
        verify_replay(doc)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("bad.json.gz", b"not gzip"),
        ("truncated.json.gz", gzip.compress(b'{"schema_version": 1}')[:-6]),
        ("deep.json", b"[" * 100_000 + b"]" * 100_000),
    ],
)
def test_load_replay_reports_unreadable_files_as_invalid(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(InvalidStateError):
        load_replay(path)


@pytest.mark.parametrize(
    "notes",
    [
        42,
        {"C": {"status": "ok"}},
        {"A": []},
        {"A": {}},
        {"A": {"status": []}},
        {"B": {"status": "unknown"}},
        {"A": {"status": "invalid", "raw": 42}},
        {"B": {"status": "crash", "error": None}},
    ],
)
def test_verify_rejects_malformed_notes(replay, notes):
    replay["turns"][0]["notes"] = notes
    with pytest.raises(InvalidStateError):
        verify_replay(replay)


def test_verify_allows_schema_permitted_note_extensions(replay):
    replay["turns"][0]["notes"] = {"A": {"status": "ok", "elapsed_ms": 7}}
    verify_replay(replay)
