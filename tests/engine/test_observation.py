"""Observations and look-ahead state rebuilding (plan section 6.6, rule R25)."""

from __future__ import annotations

import pytest
from hypothesis import given

from gladaitor_engine import (
    ALL_ACTIONS,
    Rules,
    RulesMismatchError,
    Side,
    observation,
    state_from_observation,
    step,
)
from gladaitor_engine.actions import WAIT

from .builders import glad, make_state
from .strategies import action_pairs, running_states


def test_turn_is_the_turn_being_decided_and_counters_are_relative():
    s = make_state(
        a=glad(at=(6, 6), special_ready_turn=12, laurel_until=13, helmet_absorb=7, helmet_until=11),
        turn=9,
    )
    you = observation(s, Side.A)["you"]
    assert observation(s, Side.A)["turn"] == 10
    assert you["special_ready_in"] == 2
    assert you["effects"] == {"helmet": {"absorb": 7, "turns_left": 2}, "laurel": {"turns_left": 4}}


def test_observation_is_fresh_every_call():
    s = make_state()
    obs = observation(s, Side.A)
    obs["you"]["pos"].append(99)
    obs["legal_moves"].clear()
    assert observation(s, Side.A)["you"]["pos"] == [6, 2]
    assert observation(s, Side.A)["legal_moves"]


def test_both_sides_see_the_same_shape_unflipped():
    s = make_state()
    a, b = observation(s, Side.A), observation(s, Side.B)
    assert a["you"] == b["enemy"] and a["enemy"] == b["you"]
    assert a["you"]["pos"] == [6, 2]


@given(running_states)
def test_r25_rebuilt_state_reproduces_the_observation(state):
    for side in Side:
        obs = observation(state, side)
        assert observation(state_from_observation(obs, rules=state.rules), side) == obs


@given(running_states, action_pairs())
def test_r25_stepping_a_rebuilt_state_is_exact_except_a_new_announcement(state, moves):
    rebuilt = state_from_observation(observation(state, Side.A), rules=state.rules)
    real, guess = step(state, *moves).state, step(rebuilt, *moves).state
    announced = state.rules.is_gift_landing_turn(state.turn + 1 + state.rules.gift_announce_lead)
    assert real.outcome == guess.outcome
    for side in Side:
        seen_real, seen_guess = observation(real, side), observation(guess, side)
        if announced:  # the one documented inexactness: the newly drawn gift
            seen_real["gift"].pop("incoming"), seen_guess["gift"].pop("incoming")
        assert seen_real == seen_guess


def test_rebuild_rejects_other_rules():
    obs = observation(make_state(), Side.A)
    with pytest.raises(RulesMismatchError):
        state_from_observation(obs, rules=Rules(axe_damage=30))


def test_legal_moves_listed_in_canonical_order():
    obs = observation(make_state(a=glad(at=(6, 6)), b=glad(at=(6, 12))), Side.A)
    assert obs["legal_moves"] == [a.to_json() for a in ALL_ACTIONS]
    assert observation(make_state(), Side.A)["legal_moves"][-1] == WAIT.to_json()
