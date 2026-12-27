"""Fire (rule R20)."""

from __future__ import annotations

from gladaitor_engine import DEFAULT_RULES, EventKind, Pos, Side
from gladaitor_engine.actions import WAIT
from gladaitor_engine.geometry import burning_rings, is_burning

from ..builders import glad, kinds, make_state, run


def test_r20_fire_starts_on_turn_80_and_spreads_every_10_turns():
    assert burning_rings(79, DEFAULT_RULES) == 0
    assert burning_rings(80, DEFAULT_RULES) == 1
    assert burning_rings(89, DEFAULT_RULES) == 1
    assert burning_rings(90, DEFAULT_RULES) == 2
    assert burning_rings(129, DEFAULT_RULES) == 5
    assert burning_rings(130, DEFAULT_RULES) == 6


def test_r20_centre_never_burns():
    assert burning_rings(10_000, DEFAULT_RULES) == 6
    assert not is_burning(Pos(6, 6), 10_000, DEFAULT_RULES)
    assert is_burning(Pos(6, 5), 10_000, DEFAULT_RULES)


def test_r20_standing_in_fire_costs_damage_through_the_helmet():
    s = make_state(a=glad(at=(0, 6), helmet_absorb=3, helmet_until=200), b=glad(at=(6, 6)), turn=79)
    out = run(s, WAIT, WAIT)
    assert out.state.glad(Side.A).hp == 100 - 2
    assert out.state.glad(Side.A).helmet_absorb == 0
    assert out.state.glad(Side.B).hp == 100
    assert EventKind.FIRE_SPREAD in kinds(out.events)
    assert out.state.glad(Side.B).damage_dealt == 0  # fire never counts


def test_r20_fire_spread_is_announced_only_when_a_ring_ignites():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)), turn=80)
    assert EventKind.FIRE_SPREAD not in kinds(run(s, WAIT, WAIT).events)
