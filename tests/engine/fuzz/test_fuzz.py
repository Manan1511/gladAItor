"""Full random matches with hostile bots (plan section 8.5).

CI runs a smoke slice on every PR (``-m fuzz``); the full 10,000 runs nightly with
``FUZZ_MATCHES=10000``.
"""

from __future__ import annotations

import os
import random

import pytest

from gladaitor_engine import ALL_ACTIONS, ReplayWriter, play_match, verify_replay
from gladaitor_engine.builtin_bots import RandomBot

from ..strategies import LOADOUT_SPECS

MATCHES = int(os.environ.get("FUZZ_MATCHES", "1000"))


class AnyActionBot:
    """Picks among all eight actions, legal or not, and sometimes returns garbage."""

    def __init__(self, seed: int, loadout: dict[str, str]) -> None:
        self.loadout = loadout
        self._rng = random.Random(seed)

    def act(self, obs):
        roll = self._rng.random()
        if roll < 0.03:
            return {"type": "teleport"}
        if roll < 0.04:
            raise RuntimeError("bot crashed")
        return self._rng.choice(ALL_ACTIONS).to_json()


def _lo(spec: str) -> dict[str, str]:
    weapon, _, shield = spec.partition("+")
    return {"weapon": weapon, "shield": shield} if shield else {"weapon": weapon}


@pytest.mark.fuzz
def test_random_matches_never_crash_and_always_verify():
    for seed in range(MATCHES):
        rng = random.Random(seed)
        lo_a, lo_b = _lo(rng.choice(LOADOUT_SPECS)), _lo(rng.choice(LOADOUT_SPECS))
        bot_a = AnyActionBot(seed, lo_a) if seed % 2 else RandomBot(seed, loadout=lo_a)
        bot_b = AnyActionBot(seed + 1, lo_b)
        writer = ReplayWriter()
        outcome = play_match(bot_a, bot_b, seed, replay=writer)
        assert 1 <= outcome.turn <= 200
        assert verify_replay(writer.to_json()) == outcome
