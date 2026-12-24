"""The stub engine keeps the public API and the contracts (plan section 10)."""

from __future__ import annotations

import inspect

import pytest

import gladaitor_engine as real
from gladaitor_engine import MatchOverError, Side, stub
from gladaitor_engine.actions import MOVE_S, WAIT
from gladaitor_engine.builtin_bots import RandomBot

from .builders import loadout


@pytest.mark.parametrize("name", stub.__all__[1:])
def test_stub_signatures_match_the_real_engine(name):
    assert inspect.signature(getattr(stub, name)) == inspect.signature(getattr(real, name))


def test_stub_match_ends_on_its_fixed_turn():
    outcome = stub.play_match(RandomBot(1), RandomBot(2), 1)
    assert outcome.turn == stub.STUB_MATCH_TURNS


def test_stub_step_moves_and_refuses_finished_matches():
    s = stub.new_match(loadout("axe"), loadout("axe"), 0)
    s = stub.step(s, MOVE_S, WAIT).state
    assert s.glad(Side.A).pos == (6, 3)
    done = stub.forfeit(s, [Side.A], "x")
    with pytest.raises(MatchOverError):
        stub.step(done, WAIT, WAIT)


def test_stub_step_checks_arguments_like_the_real_engine():
    state = stub.new_match(loadout("gladius+parma"), loadout("axe"), 1)
    for engine in (real, stub):
        with pytest.raises(TypeError, match="Action objects"):
            engine.step(state, {"type": "wait"}, WAIT)
    state.turn = 10_000
    with pytest.raises(real.InvalidStateError):
        stub.step(state, WAIT, WAIT)
