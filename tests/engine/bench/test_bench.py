"""Informational benchmarks (plan section 9). They print numbers and never gate CI."""

from __future__ import annotations

import timeit

import pytest

from gladaitor_engine import ALL_ACTIONS, Side, legal_moves, new_match, observation, step

from ..builders import loadout


@pytest.mark.bench
def test_bench_core_calls(capsys):
    s = new_match(loadout("gladius+parma"), loadout("spear+scutum"), 1)
    for _ in range(20):
        s = step(s, ALL_ACTIONS[2], ALL_ACTIONS[0]).state
    n = 20_000
    results = {
        "step_us": timeit.timeit(lambda: step(s, ALL_ACTIONS[1], ALL_ACTIONS[3]), number=n),
        "observation_us": timeit.timeit(lambda: observation(s, Side.A), number=n),
        "legal_moves_us": timeit.timeit(lambda: legal_moves(s, Side.A), number=n),
    }
    with capsys.disabled():
        for name, total in results.items():
            print(f"{name}: {total / n * 1e6:.1f}")
