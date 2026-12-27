"""Elo ratings for the practice table.

Pure and deterministic: the same games in the same order always give the same ratings, so
the table can be rebuilt from saved results at any time.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

INITIAL: Final = 1500.0
K_FACTOR: Final = 24.0


@dataclass
class Ratings:
    """Elo ratings and game counts by entrant name."""

    initial: float = INITIAL
    k: float = K_FACTOR
    elo: dict[str, float] = field(default_factory=dict)
    games: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Reject settings that would make ratings meaningless."""
        if not (math.isfinite(self.initial) and math.isfinite(self.k) and self.k > 0):
            raise ValueError("ratings need a finite initial rating and a positive K factor")

    def rating(self, name: str) -> float:
        """The current rating of ``name`` (the initial rating if it has not played)."""
        return self.elo.get(name, self.initial)

    def expected(self, a: str, b: str) -> float:
        """The score ``a`` is expected to take from a game against ``b``."""
        return 1.0 / (1.0 + math.pow(10.0, (self.rating(b) - self.rating(a)) / 400.0))

    def record(self, a: str, b: str, score_a: float) -> None:
        """Apply one game: ``score_a`` is 1 for a win by ``a``, 0.5 a draw, 0 a loss."""
        if a == b:
            raise ValueError("an entrant cannot play itself")
        if score_a not in (0.0, 0.5, 1.0):
            raise ValueError("a game scores 0, 0.5 or 1")
        delta = self.k * (score_a - self.expected(a, b))
        self.elo[a] = self.rating(a) + delta
        self.elo[b] = self.rating(b) - delta
        self.games[a] = self.games.get(a, 0) + 1
        self.games[b] = self.games.get(b, 0) + 1

    def table(self) -> list[dict[str, object]]:
        """Rows sorted by rating, then name, with ratings rounded for display."""
        names = sorted(self.elo, key=lambda n: (-self.elo[n], n))
        return [
            {"rank": i, "name": n, "elo": round(self.elo[n], 1), "games": self.games[n]}
            for i, n in enumerate(names, 1)
        ]

    def to_json(self) -> dict[str, object]:
        """Serialise every field."""
        return {
            "initial": self.initial,
            "k": self.k,
            "elo": dict(sorted(self.elo.items())),
            "games": dict(sorted(self.games.items())),
        }

    @classmethod
    def from_json(cls, raw: Mapping[str, object]) -> Ratings:
        """Read ratings written by :meth:`to_json`.

        Raises:
            ValueError: If the data is malformed.
        """
        elo = {name: _number(v, "elo") for name, v in _table(raw.get("elo")).items()}
        games = {name: int(_number(v, "games")) for name, v in _table(raw.get("games")).items()}
        initial, k = _number(raw.get("initial"), "initial"), _number(raw.get("k"), "k")
        if set(elo) != set(games) or not all(math.isfinite(v) for v in elo.values()):
            raise ValueError("malformed ratings: names and values do not match")
        return cls(initial, k, elo, games)


def _table(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise ValueError("malformed ratings: expected an object keyed by name")
    return value


def _number(value: object, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"malformed ratings: {what} must be a number")
    return float(value)
