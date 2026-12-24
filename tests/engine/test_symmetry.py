"""Exact mirror test and the gift-draw symmetry check (plan section 8.4)."""

from __future__ import annotations

from dataclasses import replace

from hypothesis import given

from gladaitor_engine import (
    ALL_ACTIONS,
    Action,
    ActionType,
    Dir,
    Gift,
    IncomingGift,
    MatchState,
    Pos,
    Side,
    new_match,
    step,
)

from .builders import loadout
from .strategies import action_pairs, running_states

_FLIP = {Dir.N: Dir.S, Dir.S: Dir.N, Dir.E: Dir.E, Dir.W: Dir.W}


def mirror_pos(pos: Pos, size: int) -> Pos:
    return Pos(pos.x, size - 1 - pos.y)


def mirror_action(action: Action) -> Action:
    if action.type is ActionType.MOVE:
        assert action.dir is not None
        return Action(ActionType.MOVE, _FLIP[action.dir])
    return action


def mirror_state(s: MatchState) -> MatchState:
    """Flip the board vertically and swap A and B."""
    size = s.rules.board_size
    a, b = s.gladiators
    swapped = (
        replace(b, side=Side.A, pos=mirror_pos(b.pos, size), last_action=_m(b.last_action)),
        replace(a, side=Side.B, pos=mirror_pos(a.pos, size), last_action=_m(a.last_action)),
    )
    floor = incoming = outcome = None
    if s.floor_gift is not None:
        floor = Gift(s.floor_gift.kind, mirror_pos(s.floor_gift.pos, size))
    if s.incoming_gift is not None:
        g = s.incoming_gift
        incoming = IncomingGift(g.kind, mirror_pos(g.pos, size), g.lands_on)
    if s.outcome is not None:
        winner = None if s.outcome.winner is None else s.outcome.winner.other()
        outcome = replace(s.outcome, winner=winner, hp=(s.outcome.hp[1], s.outcome.hp[0]))
    return replace(s, gladiators=swapped, floor_gift=floor, incoming_gift=incoming, outcome=outcome)


def _m(action: Action | None) -> Action | None:
    return None if action is None else mirror_action(action)


def test_start_positions_are_mirror_images():
    s = new_match(loadout("axe"), loadout("axe"), 1)
    assert mirror_state(s).to_json()["gladiators"] == s.to_json()["gladiators"]


@given(running_states, action_pairs())
def test_step_commutes_with_the_mirror(state, moves):
    rules = state.rules
    if rules.is_gift_landing_turn(state.turn + 1 + rules.gift_announce_lead):
        return  # the announcement draw is not mirrored; covered by the test below
    move_a, move_b = moves
    direct = mirror_state(step(state, move_a, move_b).state)
    mirrored = step(mirror_state(state), mirror_action(move_b), mirror_action(move_a)).state
    assert mirrored.to_json() == direct.to_json()


def test_gift_tile_draw_is_symmetric_about_the_centre_line():
    """Over a fixed seed set (deterministic, cannot flake), north and south draws balance."""
    north = south = 0
    for seed in range(4000):
        s = new_match(loadout("axe"), loadout("axe"), seed)
        for _ in range(6):
            s = step(s, ALL_ACTIONS[7], ALL_ACTIONS[7]).state
        assert s.incoming_gift is not None
        y = s.incoming_gift.pos.y
        north += y < 6
        south += y > 6
    assert abs(north - south) <= 4 * (north + south) ** 0.5
