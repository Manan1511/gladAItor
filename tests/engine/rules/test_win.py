"""Win rules, forfeits and finished matches (rules R21, R22)."""

from __future__ import annotations

import pytest

from gladaitor_engine import (
    MatchOverError,
    ResultReason,
    Rules,
    Side,
    forfeit,
    legal_moves,
    result,
)
from gladaitor_engine.actions import ATTACK, WAIT

from ..builders import glad, make_state, run

NO_FIRE = Rules(fire_start_turn=10_000)  # turn-limit tests must not be decided by fire


def test_r21_knockout():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7), hp=10))
    outcome = run(s, ATTACK, WAIT).state.outcome
    assert outcome is not None
    assert (outcome.winner, outcome.reason, outcome.hp) == (Side.A, ResultReason.KNOCKOUT, (100, 0))


def test_r21_double_knockout_goes_to_higher_start_hp():
    s = make_state(a=glad(at=(6, 6), hp=10), b=glad(at=(6, 7), hp=5))
    outcome = run(s, ATTACK, ATTACK).state.outcome
    assert (outcome.winner, outcome.reason) == (Side.A, ResultReason.DOUBLE_KNOCKOUT)


def test_r21_double_knockout_with_equal_start_hp_is_a_tie():
    s = make_state(a=glad(at=(6, 6), hp=5), b=glad(at=(6, 7), hp=5))
    outcome = run(s, ATTACK, ATTACK).state.outcome
    assert (outcome.winner, outcome.reason) == (None, ResultReason.TIE)


def test_r21_turn_limit_higher_hp_wins_else_tie():
    s = make_state(a=glad(at=(6, 6), hp=60), b=glad(at=(6, 8), hp=50), turn=199, rules=NO_FIRE)
    outcome = run(s, WAIT, WAIT).state.outcome
    assert (outcome.winner, outcome.reason, outcome.turn) == (Side.A, ResultReason.TIMEOUT_HP, 200)
    s = make_state(a=glad(at=(6, 6), hp=50), b=glad(at=(6, 8), hp=50), turn=199, rules=NO_FIRE)
    assert run(s, WAIT, WAIT).state.outcome.reason is ResultReason.TIE


def test_r21_secondary_tiebreak_on_damage_dealt():
    rules = Rules(secondary_tiebreak="damage_dealt", fire_start_turn=10_000)
    s = make_state(
        a=glad(at=(6, 6), hp=50, damage_dealt=30),
        b=glad(at=(6, 8), hp=50, damage_dealt=20),
        turn=199,
        rules=rules,
    )
    outcome = run(s, WAIT, WAIT).state.outcome
    assert (outcome.winner, outcome.reason) == (Side.A, ResultReason.TIEBREAK_DAMAGE)


def test_r22_forfeit_and_double_forfeit():
    s = make_state(turn=57)
    one = forfeit(s, [Side.B], "3_crashes")
    assert result(one).winner is Side.A
    assert (result(one).reason, result(one).detail) == (ResultReason.FORFEIT, "3_crashes")
    both = forfeit(s, [Side.A, Side.B], "3_crashes")
    assert (result(both).winner, result(both).reason) == (None, ResultReason.DOUBLE_FORFEIT)
    assert result(s) is None  # forfeit is pure
    with pytest.raises(ValueError, match="at least one side"):
        forfeit(s, [], "x")


def test_step_and_forfeit_on_a_finished_match_raise():
    done = forfeit(make_state(), [Side.A], "x")
    with pytest.raises(MatchOverError):
        run(done, WAIT, WAIT)
    with pytest.raises(MatchOverError):
        forfeit(done, [Side.B], "x")
    assert legal_moves(done, Side.A) == ()
