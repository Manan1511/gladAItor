"""Statistical side-bias gate at 4 standard errors (plan section 8.4). Nightly: ``-m slow``.

Identical loadouts, a bot that is symmetric by construction, a fixed seed set (so the result
is deterministic and cannot flake), ties excluded.
"""

from __future__ import annotations

import os

import pytest

from gladaitor_engine import Side, play_match
from gladaitor_engine.builtin_bots import RandomBot

MATCHES = int(os.environ.get("SIDE_BIAS_MATCHES", "10000"))


@pytest.mark.slow
def test_neither_side_wins_more_than_chance():
    wins = {Side.A: 0, Side.B: 0}
    for seed in range(MATCHES):
        winner = play_match(RandomBot(2 * seed), RandomBot(2 * seed + 1), seed).winner
        if winner is not None:
            wins[winner] += 1
    decided = wins[Side.A] + wins[Side.B]
    share = wins[Side.A] / decided
    std_err = 0.5 / decided**0.5
    print(f"A won {share:.3%} of {decided} decided matches (4 SE = {4 * std_err:.3%})")
    assert abs(share - 0.5) <= 4 * std_err
