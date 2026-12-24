"""Invariants that hold after any step (plan section 8.3)."""

from __future__ import annotations

import json

from hypothesis import given, settings

from gladaitor_engine import EventKind, MatchState, Side, legal_moves, step
from gladaitor_engine.events import Event
from gladaitor_engine.geometry import in_bounds

from .strategies import action_pairs, running_states, states

settings.register_profile("default", max_examples=150, deadline=None)
settings.load_profile("default")


@given(running_states, action_pairs())
def test_step_invariants(state, moves):
    before = json.dumps(state.to_json())
    out = step(state, *moves)
    assert json.dumps(state.to_json()) == before, "step must not modify its input"
    new = out.state
    assert new.turn == state.turn + 1
    a, b = new.gladiators
    assert a.pos != b.pos
    for g in new.gladiators:
        assert in_bounds(g.pos, new.rules.board_size)
        assert 0 <= g.hp <= g.max_hp
    if a.hp == 0 or b.hp == 0 or new.turn >= new.rules.max_turns:
        assert new.outcome is not None
    else:
        assert new.outcome is None
    assert all(e.turn == new.turn for e in out.events)


@given(running_states)
def test_every_legal_move_is_accepted_without_an_illegal_action_event(state):
    for move_a in legal_moves(state, Side.A):
        for move_b in legal_moves(state, Side.B):
            events = step(state, move_a, move_b).events
            assert EventKind.ILLEGAL_ACTION not in [e.kind for e in events]


@given(states())
def test_state_json_round_trip(state):
    raw = json.loads(json.dumps(state.to_json()))
    assert MatchState.from_json(raw, state.rules) == state


@given(running_states, action_pairs())
def test_event_json_round_trip(state, moves):
    for event in step(state, *moves).events:
        assert Event.from_json(json.loads(json.dumps(event.to_json()))) == event


def _walk(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)
    else:
        yield value


@given(states())
def test_no_floats_anywhere_in_state(state):
    assert not any(isinstance(v, float) for v in _walk(state.to_json()))
