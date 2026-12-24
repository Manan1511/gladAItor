"""Movement, collisions and lunge steps (rules R2, R7, R28)."""

from __future__ import annotations

import pytest

from gladaitor_engine import ALL_ACTIONS, EventKind, Pos, Side, legal_moves
from gladaitor_engine.actions import MOVE_E, MOVE_N, MOVE_S, MOVE_W, SPECIAL, WAIT

from ..builders import glad, kinds, make_state, of_kind, run


@pytest.mark.parametrize(
    ("move", "expected"), [(MOVE_N, (6, 5)), (MOVE_E, (7, 6)), (MOVE_S, (6, 7)), (MOVE_W, (5, 6))]
)
def test_r7_moves_in_each_direction(move, expected):
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(0, 12)))
    out = run(s, move, WAIT)
    assert out.state.glad(Side.A).pos == Pos(*expected)
    assert kinds(out.events) == [EventKind.MOVED]


def test_r7_edges_are_not_legal_moves():
    s = make_state(a=glad(at=(0, 0)), b=glad(at=(12, 12)))
    assert MOVE_N not in legal_moves(s, Side.A)
    assert MOVE_W not in legal_moves(s, Side.A)
    assert MOVE_S in legal_moves(s, Side.A)
    assert MOVE_E not in legal_moves(s, Side.B)


def test_r7_same_destination_both_stay():
    s = make_state(a=glad(at=(5, 6)), b=glad(at=(7, 6)))
    out = run(s, MOVE_E, MOVE_W)
    assert [g.pos for g in out.state.gladiators] == [Pos(5, 6), Pos(7, 6)]
    assert kinds(out.events) == [EventKind.MOVE_BLOCKED, EventKind.MOVE_BLOCKED]


def test_r7_swap_both_stay():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)))
    out = run(s, MOVE_S, MOVE_N)
    assert [g.pos for g in out.state.gladiators] == [Pos(6, 6), Pos(6, 7)]


def test_r7_cannot_enter_a_tile_that_stays_held():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)))
    out = run(s, MOVE_S, WAIT)
    assert out.state.glad(Side.A).pos == Pos(6, 6)
    assert of_kind(out.events, EventKind.MOVE_BLOCKED)[0].side is Side.A


def test_r7_may_enter_a_tile_the_other_is_leaving():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)))
    out = run(s, MOVE_S, MOVE_S)
    assert [g.pos for g in out.state.gladiators] == [Pos(6, 7), Pos(6, 8)]


def test_r7_lunge_versus_lunge_into_one_tile_both_stay():
    s = make_state(a=glad(at=(6, 5)), b=glad(at=(6, 7)))
    out = run(s, SPECIAL, SPECIAL)
    assert [g.pos for g in out.state.gladiators] == [Pos(6, 5), Pos(6, 7)]
    # Neither strike reaches: the enemy's start tile is 2 away from each lunger.
    assert [e.side for e in of_kind(out.events, EventKind.ATTACK_MISSED)] == [Side.A, Side.B]


def test_r7_lunge_has_no_priority_over_a_normal_move():
    s = make_state(a=glad(at=(6, 5)), b=glad(at=(6, 7)))
    out = run(s, SPECIAL, MOVE_N)
    assert [g.pos for g in out.state.gladiators] == [Pos(6, 5), Pos(6, 7)]


def test_r2_lunge_steps_along_the_larger_gap_vertical_on_ties():
    s = make_state(a=glad(at=(2, 6)), b=glad(at=(8, 7)))
    assert run(s, SPECIAL, WAIT).state.glad(Side.A).pos == Pos(3, 6)
    s = make_state(a=glad(at=(5, 5)), b=glad(at=(7, 7)))
    assert run(s, SPECIAL, WAIT).state.glad(Side.A).pos == Pos(5, 6)


def test_r28_blocked_lunge_still_strikes():
    s = make_state(a=glad(at=(6, 5)), b=glad(at=(6, 6)))
    out = run(s, SPECIAL, WAIT)
    assert out.state.glad(Side.A).pos == Pos(6, 5)
    assert out.state.glad(Side.B).hp == 100 - 14
    assert EventKind.MOVE_BLOCKED in kinds(out.events)


def test_all_actions_are_eight_and_ordered():
    assert len(ALL_ACTIONS) == 8
    assert ALL_ACTIONS[-1] == WAIT
