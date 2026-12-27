"""Every number in the game, in one immutable :class:`Rules` object.

Balance tooling passes modified ``Rules`` objects (``dataclasses.replace``). Module globals are
never patched.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Final, Literal

from .errors import InvalidRulesError, InvalidStateError
from .types import JSONObject, Loadout, Shield, Weapon

Tiebreak = Literal["none", "damage_dealt"]

MAX_BOARD_SIZE: Final = 99
"""Largest playable board. Gift draws scan the board, so huge boards would stall a match."""
MAX_TURNS_LIMIT: Final = 10_000
"""Largest ``max_turns``, so a mistyped rules file cannot make a match run forever."""
MAX_RULE_VALUE: Final = 1_000_000
"""Ceiling for every other integer rule, so no value is absurd or slow to compute with."""


@dataclass(frozen=True, slots=True)
class Rules:
    """Game parameters. Defaults are the doc's numbers; fire values are placeholders (R20)."""

    board_size: int = 13
    max_turns: int = 200
    start_a: tuple[int, int] = (6, 2)
    start_b: tuple[int, int] = (6, 10)

    base_hp: int = 100
    axe_hp: int = 130

    gladius_damage: int = 14
    spear_damage: int = 8
    axe_damage: int = 24
    spear_reach: int = 2

    parma_block_pct: int = 50
    scutum_block_pct: int = 80
    riposte_damage: int = 6
    guard_streak_limit: int = 2

    lunge_cooldown: int = 4
    brace_cooldown: int = 5
    brace_damage: int = 6  # 12 in the doc; halved by the Dec 28 balance runs (axe vs spear)
    axe_recovery_turns: int = 1

    gift_first_landing: int = 10
    gift_interval: int = 20
    gift_warning_turns: int = 3
    gift_radius: int = 2
    bread_heal: int = 15
    helmet_absorb: int = 12
    helmet_turns: int = 10
    laurel_pct: int = 125
    laurel_turns: int = 4

    fire_start_turn: int = 80
    fire_ring_interval: int = 10  # a placeholder 15 before the Dec 28 balance runs (pacing)
    fire_damage: int = 5

    secondary_tiebreak: Tiebreak = "none"

    def __post_init__(self) -> None:
        """Validate on construction so a bad ``Rules`` can never reach the engine."""
        self.validate()

    def validate(self) -> None:
        """Reject values the engine cannot play with.

        Raises:
            InvalidRulesError: Describing the first problem found.
        """
        for f in dataclasses.fields(self):
            value = getattr(self, f.name)
            if isinstance(value, bool) or (f.type == "int" and not isinstance(value, int)):
                raise InvalidRulesError(f"{f.name} must be an int, got {value!r}")
            if f.type == "int" and value > MAX_RULE_VALUE:
                raise InvalidRulesError(f"{f.name} must be <= {MAX_RULE_VALUE:,}, got {value!r}")
        checks: list[tuple[bool, str]] = [
            (
                5 <= self.board_size <= MAX_BOARD_SIZE and self.board_size % 2 == 1,
                f"board_size must be odd and in [5, {MAX_BOARD_SIZE}]",
            ),
            (
                1 <= self.max_turns <= MAX_TURNS_LIMIT,
                f"max_turns must be in [1, {MAX_TURNS_LIMIT}]",
            ),
            (self.base_hp >= 1 and self.axe_hp >= 1, "hp values must be >= 1"),
            (min(self.gladius_damage, self.spear_damage, self.axe_damage) >= 0, "damage >= 0"),
            (self.spear_reach >= 1, "spear_reach must be >= 1"),
            (0 <= self.parma_block_pct < 100, "parma_block_pct must be in [0, 100)"),
            (0 <= self.scutum_block_pct < 100, "scutum_block_pct must be in [0, 100)"),
            (min(self.riposte_damage, self.brace_damage, self.fire_damage) >= 0, "damage >= 0"),
            (self.guard_streak_limit >= 1, "guard_streak_limit must be >= 1"),
            (self.lunge_cooldown >= 1 and self.brace_cooldown >= 1, "cooldowns must be >= 1"),
            (self.axe_recovery_turns >= 0, "axe_recovery_turns must be >= 0"),
            (self.gift_warning_turns >= 0, "gift_warning_turns must be >= 0"),
            (
                self.gift_first_landing > self.gift_warning_turns + 1,
                "gift_first_landing must leave room for the announcement turn",
            ),
            (
                self.gift_interval >= self.gift_announce_lead,
                "gift_interval must be at least gift_warning_turns + 1",
            ),
            (0 <= self.gift_radius <= self.board_size // 2, "gift_radius out of range"),
            (min(self.bread_heal, self.helmet_absorb) >= 0, "gift values must be >= 0"),
            (self.helmet_turns >= 1 and self.laurel_turns >= 1, "effect durations must be >= 1"),
            (self.laurel_pct >= 100, "laurel_pct must be >= 100"),
            (self.fire_start_turn >= 1 and self.fire_ring_interval >= 1, "fire turns >= 1"),
            (self.secondary_tiebreak in ("none", "damage_dealt"), "unknown secondary_tiebreak"),
        ]
        for ok, message in checks:
            if not ok:
                raise InvalidRulesError(message)
        for name in ("start_a", "start_b"):
            pos = getattr(self, name)
            if not (
                isinstance(pos, tuple)
                and len(pos) == 2
                and all(
                    isinstance(c, int) and not isinstance(c, bool) and 0 <= c < self.board_size
                    for c in pos
                )
            ):
                raise InvalidRulesError(f"{name} must be an (x, y) tile on the board")
        if self.start_a == self.start_b:
            raise InvalidRulesError("start_a and start_b must differ")

    # ------------------------------------------------------------------ derived values

    @property
    def gift_announce_lead(self) -> int:
        """Turns between drawing a gift and its landing (drawn on L - lead, R17)."""
        return self.gift_warning_turns + 1

    def is_gift_landing_turn(self, turn: int) -> bool:
        """Whether a gift lands while resolving ``turn``."""
        return (
            self.gift_first_landing <= turn <= self.max_turns
            and (turn - self.gift_first_landing) % self.gift_interval == 0
        )

    def max_hp(self, loadout: Loadout) -> int:
        """Starting and maximum HP for a loadout (R24)."""
        return self.axe_hp if loadout.weapon is Weapon.AXE else self.base_hp

    def weapon_damage(self, weapon: Weapon) -> int:
        """Base damage of a normal attack."""
        return {
            Weapon.GLADIUS: self.gladius_damage,
            Weapon.SPEAR: self.spear_damage,
            Weapon.AXE: self.axe_damage,
        }[weapon]

    def block_pct(self, shield: Shield | None) -> int:
        """Percentage of damage a guard blocks with this shield (0 without a shield)."""
        if shield is None:
            return 0
        return self.parma_block_pct if shield is Shield.PARMA else self.scutum_block_pct

    # ------------------------------------------------------------------ JSON

    def to_json(self) -> JSONObject:
        """Encode every field. Tuples become two-element lists."""
        out: JSONObject = {}
        for f in dataclasses.fields(self):
            value = getattr(self, f.name)
            out[f.name] = list(value) if isinstance(value, tuple) else value
        return out

    @classmethod
    def from_json(cls, raw: object) -> Rules:
        """Decode rules produced by :meth:`to_json`. Missing keys take their defaults.

        Raises:
            InvalidStateError: If ``raw`` is not an object or has unknown keys.
            InvalidRulesError: If a value is out of range.
        """
        if not isinstance(raw, dict):
            raise InvalidStateError("rules must be a JSON object")
        names = {f.name for f in dataclasses.fields(cls)}
        unknown = set(raw) - names
        if unknown:
            raise InvalidStateError(f"unknown rules keys: {sorted(unknown)}")
        kwargs: dict[str, Any] = {k: tuple(v) if isinstance(v, list) else v for k, v in raw.items()}
        try:
            return cls(**kwargs)
        except TypeError as exc:  # wrong value types that slip past validate's checks
            raise InvalidRulesError(str(exc)) from exc


DEFAULT_RULES: Final = Rules()

_HASH_HEX_CHARS: Final = 16


def rules_hash(rules: Rules) -> str:
    """Short, stable fingerprint of ``rules``: sha256 of canonical JSON, first 16 hex chars."""
    canonical = json.dumps(rules.to_json(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:_HASH_HEX_CHARS]
