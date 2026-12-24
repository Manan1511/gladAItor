"""Bots shipped with the engine for tests, fuzzing and ``gladaitor play``."""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass, field

from .types import JSONObject, JSONValue

_DEFAULT_LOADOUT: Mapping[str, JSONValue] = {"weapon": "gladius", "shield": "parma"}


@dataclass
class RandomBot:
    """Picks uniformly among the legal moves. Symmetric by construction (§8.4).

    Bots may use :mod:`random`; only the engine must not. The bot's own seed keeps it
    reproducible.
    """

    seed: int = 0
    loadout: Mapping[str, JSONValue] = field(default_factory=lambda: dict(_DEFAULT_LOADOUT))
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Seed the bot's private generator."""
        self._rng = random.Random(self.seed)

    def act(self, observation: JSONObject) -> object:
        """Return a uniformly random legal move."""
        moves = observation["legal_moves"]
        assert isinstance(moves, list)
        return self._rng.choice(moves)


@dataclass
class IdleBot:
    """Always waits."""

    loadout: Mapping[str, JSONValue] = field(default_factory=lambda: dict(_DEFAULT_LOADOUT))

    def act(self, observation: JSONObject) -> object:
        """Return ``wait``."""
        return {"type": "wait"}
