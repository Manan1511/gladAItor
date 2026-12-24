"""PRNG reference vectors, Rules validation and hashing, loadouts and JSON decoders."""

from __future__ import annotations

import dataclasses

import pytest

from gladaitor_engine import (
    DEFAULT_RULES,
    InvalidLoadoutError,
    InvalidRulesError,
    InvalidStateError,
    Loadout,
    MatchResult,
    MatchState,
    ResultReason,
    Rules,
    Side,
    Weapon,
    new_match,
    parse_loadout,
    rules_hash,
)
from gladaitor_engine.rng import Pcg32

from .builders import loadout, make_state


def test_pcg32_matches_the_reference_implementation():
    # pcg32-demo: pcg32_srandom_r(&rng, 42u, 54u), first six outputs.
    rng = Pcg32.from_seed_and_stream(42, 54)
    expected = [0xA15C02B7, 0x7B47F409, 0xBA1D3330, 0x83D2F293, 0xBFA4784B, 0xCBED606E]
    assert [rng.next_u32() for _ in expected] == expected


def test_pcg32_below_is_in_range_and_json_round_trips():
    rng = Pcg32.from_seed(123)
    assert all(0 <= rng.below(7) < 7 for _ in range(1000))
    assert Pcg32.from_json(rng.to_json()) == rng
    with pytest.raises(ValueError, match="bound"):
        rng.below(0)
    with pytest.raises(ValueError, match="seed"):
        Pcg32.from_seed(-1)


@pytest.mark.parametrize("raw", [None, {}, {"state": "zz", "inc": "1"}, {"state": "0", "inc": "2"}])
def test_pcg32_rejects_bad_json(raw):
    with pytest.raises(InvalidStateError):
        Pcg32.from_json(raw)


def test_nearby_seeds_diverge():
    assert Pcg32.from_seed(1).next_u32() != Pcg32.from_seed(2).next_u32()


@pytest.mark.parametrize(
    "change",
    [
        {"board_size": 12},
        {"board_size": 3},
        {"parma_block_pct": 100},
        {"gladius_damage": -1},
        {"gift_first_landing": 4},
        {"gift_interval": 3},
        {"laurel_pct": 99},
        {"start_b": (6, 2)},
        {"start_a": (13, 0)},
        {"max_turns": True},
        {"secondary_tiebreak": "coin"},
        {"lunge_cooldown": 0},
    ],
)
def test_rules_reject_nonsense(change):
    with pytest.raises(InvalidRulesError):
        dataclasses.replace(DEFAULT_RULES, **change)


def test_rules_json_round_trip_and_hash():
    assert Rules.from_json(DEFAULT_RULES.to_json()) == DEFAULT_RULES
    assert len(rules_hash(DEFAULT_RULES)) == 16
    assert rules_hash(Rules(fire_damage=6)) != rules_hash(DEFAULT_RULES)
    with pytest.raises(InvalidStateError):
        Rules.from_json({"nope": 1})
    with pytest.raises(InvalidStateError):
        Rules.from_json([])


@pytest.mark.parametrize(
    "raw",
    [
        {"weapon": "axe", "shield": "parma"},
        {"weapon": "axe", "shield": None},
        {"weapon": "gladius"},
        {"weapon": "bow", "shield": "parma"},
        {"weapon": 1},
        {"weapon": "spear", "shield": "parma", "x": 1},
        "axe",
    ],
)
def test_r23_invalid_loadouts_are_rejected(raw):
    with pytest.raises(InvalidLoadoutError):
        parse_loadout(raw)


def test_r23_loadout_json_round_trip():
    for spec in ("gladius+parma", "spear+scutum", "axe"):
        lo = loadout(spec)
        assert parse_loadout(lo.to_json()) == lo
    with pytest.raises(InvalidLoadoutError):
        Loadout(Weapon.AXE, loadout("gladius+parma").shield)


def test_new_match_starts_symmetric_and_full_hp():
    s = new_match(loadout("axe"), loadout("spear+parma"), 9)
    a, b = s.gladiators
    assert (a.pos, b.pos) == ((6, 2), (6, 10))
    assert (a.hp, b.hp) == (130, 100)
    assert s.turn == 0 and s.outcome is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(gladiators=[]),
        lambda d: d.update(turn="1"),
        lambda d: d["gladiators"][0].update(pos=[1]),
        lambda d: d["gladiators"][0].update(side="C"),
        lambda d: d["gladiators"][0].update(last_action={"type": "dance"}),
        lambda d: d["gladiators"][0].update(loadout={"weapon": "bow"}),
        lambda d: d.pop("floor_gift"),
        lambda d: d.update(floor_gift={"kind": "cake", "pos": [1, 1]}),
    ],
)
def test_state_from_json_rejects_malformed_input(mutate):
    raw = make_state().to_json()
    mutate(raw)
    with pytest.raises(InvalidStateError):
        MatchState.from_json(raw, DEFAULT_RULES)


def test_state_invariants_are_checked_on_construction():
    raw = make_state().to_json()
    raw["gladiators"][1]["pos"] = raw["gladiators"][0]["pos"]
    with pytest.raises(InvalidStateError, match="share"):
        MatchState.from_json(raw, DEFAULT_RULES)


def test_result_json_round_trip():
    r = MatchResult(Side.B, ResultReason.FORFEIT, 3, (10, 20), "3_crashes")
    assert MatchResult.from_json(r.to_json()) == r
    tie = MatchResult(None, ResultReason.TIE, 200, (5, 5))
    assert MatchResult.from_json(tie.to_json()) == tie
