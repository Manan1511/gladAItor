"""All 64 action pairs from representative positions (plan section 8.2)."""

from __future__ import annotations

import itertools

import pytest

from gladaitor_engine import ALL_ACTIONS, step

from .builders import gift, glad, make_state
from .strategies import LOADOUT_SPECS
from .test_symmetry import mirror_action, mirror_state


def scenarios():
    for spec_a, spec_b in itertools.product(LOADOUT_SPECS, repeat=2):
        for dist in (1, 2, 3):
            yield (
                f"{spec_a}-v-{spec_b}-d{dist}",
                make_state(a=glad(spec_a, at=(6, 5)), b=glad(spec_b, at=(6, 5 + dist)), turn=20),
            )
    yield "corner", make_state(a=glad(at=(0, 0)), b=glad("spear+scutum", at=(0, 1)))
    yield (
        "gift-between",
        make_state(a=glad(at=(6, 5)), b=glad("axe", at=(6, 7)), floor_gift=gift("bread", (6, 6))),
    )
    yield (
        "burning-edge",
        make_state(a=glad("spear+parma", at=(0, 6)), b=glad(at=(1, 6), hp=4), turn=90),
    )
    yield (
        "effects",
        make_state(
            a=glad(at=(6, 6), laurel_until=30, helmet_absorb=5, helmet_until=30, guard_streak=1),
            b=glad("gladius+parma", at=(7, 6), special_ready_turn=30),
            turn=24,  # not an announcement turn: the PRNG draw is not mirrored
        ),
    )


SCENARIOS = dict(scenarios())


@pytest.mark.parametrize("name", SCENARIOS)
def test_all_pairs_keep_invariants_and_mirror(name):
    state = SCENARIOS[name]
    mirrored = mirror_state(state)
    for move_a, move_b in itertools.product(ALL_ACTIONS, repeat=2):
        new = step(state, move_a, move_b).state
        a, b = new.gladiators
        assert a.pos != b.pos
        assert all(0 <= g.hp <= g.max_hp for g in new.gladiators)
        flipped = step(mirrored, mirror_action(move_b), mirror_action(move_a)).state
        assert flipped.to_json() == mirror_state(new).to_json(), (move_a, move_b)
