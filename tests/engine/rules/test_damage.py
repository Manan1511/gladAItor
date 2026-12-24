"""The integer damage formula (R14), against hand-computed values."""

from __future__ import annotations

import pytest

from gladaitor_engine import Side
from gladaitor_engine.actions import ATTACK, GUARD, WAIT
from gladaitor_engine.phases.damage import compute_damage

from ..builders import glad, make_state, run

# (attacker, defender, laurel, guarded, expected) - hand-computed, half rounds up.
TABLE = [
    ("gladius+parma", "gladius+parma", False, False, 14),
    ("gladius+parma", "gladius+parma", True, False, 18),  # 17.5
    ("gladius+parma", "gladius+parma", False, True, 7),
    ("gladius+parma", "gladius+parma", True, True, 9),  # 8.75
    ("gladius+parma", "gladius+scutum", False, True, 3),  # 2.8
    ("gladius+parma", "gladius+scutum", True, True, 4),  # 3.5
    ("spear+parma", "gladius+parma", False, False, 8),
    ("spear+parma", "gladius+parma", True, False, 10),
    ("spear+parma", "gladius+parma", False, True, 4),
    ("spear+parma", "gladius+parma", True, True, 5),
    ("spear+parma", "gladius+scutum", False, True, 2),  # 1.6
    ("spear+parma", "gladius+scutum", True, True, 2),
    ("axe", "gladius+parma", False, False, 24),
    ("axe", "gladius+parma", True, False, 30),
    ("axe", "gladius+parma", False, True, 18),  # block 25
    ("axe", "gladius+parma", True, True, 23),  # 22.5, the plan's worked example
    ("axe", "gladius+scutum", False, True, 14),  # block 40: 14.4
    ("axe", "gladius+scutum", True, True, 18),
]


@pytest.mark.parametrize(("attacker", "defender", "laurel", "guarded", "expected"), TABLE)
def test_r14_damage_table(attacker, defender, laurel, guarded, expected):
    a = glad(attacker, at=(6, 6), laurel_until=99 if laurel else 0)
    s = make_state(a=a, b=glad(defender, at=(6, 7)))
    out = run(s, ATTACK, GUARD if guarded else WAIT)
    assert 100 - out.state.glad(Side.B).hp == expected


@pytest.mark.parametrize(
    ("base", "laurel", "block", "expected"),
    [(1, 100, 50, 1), (1, 100, 51, 0), (3, 100, 50, 2), (0, 125, 0, 0), (14, 100, 0, 14)],
)
def test_r14_rounds_half_up_exactly_once(base, laurel, block, expected):
    assert compute_damage(base, laurel, block) == expected
