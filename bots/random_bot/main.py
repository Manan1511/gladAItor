"""Uniform random baseline with an independent sequence per match."""

import random
from typing import TypedDict

LOADOUT = {"weapon": "gladius", "shield": "parma"}
_SEED = 0
_rng = random.Random(_SEED)


class Observation(TypedDict):
    """Fields used by the random bot."""

    turn: int
    legal_moves: list[dict[str, str]]


def act(observation: Observation) -> dict[str, str]:
    """Restart the sequence on turn one, even if the runner reuses this module."""
    if observation["turn"] == 1:
        _rng.seed(_SEED)
    return _rng.choice(observation["legal_moves"])
