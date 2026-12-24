"""Bad input: malformed JSON and not-legal-now actions (rules R11, plan section 1.3 #4)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from gladaitor_engine import ALL_ACTIONS, Action, ActionType, Dir, EventKind, Side, parse_action
from gladaitor_engine.actions import SPECIAL, WAIT

from ..builders import glad, kinds, make_state, of_kind, run

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(),
    lambda children: st.lists(children) | st.dictionaries(st.text(), children),
    max_leaves=30,
)


@pytest.mark.parametrize("action", ALL_ACTIONS)
def test_parse_action_round_trips_every_action(action):
    assert parse_action(action.to_json()) == action


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "wait",
        [],
        {},
        {"type": "move"},
        {"type": "move", "dir": "NE"},
        {"type": "move", "dir": 1},
        {"type": "wait", "dir": "N"},
        {"type": "attack", "extra": 1},
        {"type": "dance"},
        {"type": 3},
        {"type": ["wait"]},
        {"type": "WAIT"},
    ],
)
def test_r11_malformed_input_is_none(raw):
    assert parse_action(raw) is None


@given(json_values)
def test_parse_action_is_total(raw):
    result = parse_action(raw)
    assert result is None or result in ALL_ACTIONS


def test_action_requires_dir_exactly_for_move():
    with pytest.raises(ValueError, match="direction"):
        Action(ActionType.MOVE)
    with pytest.raises(ValueError, match="direction"):
        Action(ActionType.WAIT, Dir.N)


def test_r11_not_legal_now_becomes_wait_with_an_event():
    s = make_state(a=glad(at=(6, 6), special_ready_turn=5), b=glad(at=(6, 12)))
    out = run(s, SPECIAL, WAIT)
    event = of_kind(out.events, EventKind.ILLEGAL_ACTION)[0]
    assert (event.side, event.data["reason"], event.data["action"]) == (
        Side.A,
        "cooldown",
        {"type": "special"},
    )
    assert out.state.glad(Side.A).last_action == WAIT
    assert kinds(out.events) == [EventKind.ILLEGAL_ACTION]
