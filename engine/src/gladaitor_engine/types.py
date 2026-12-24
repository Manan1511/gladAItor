"""Small value types shared by every module."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from typing import NamedTuple, TypeAlias

from .errors import InvalidLoadoutError

JSONValue: TypeAlias = "bool | int | float | str | list[JSONValue] | dict[str, JSONValue] | None"
"""Any value that :func:`json.dumps` accepts without a custom encoder."""

JSONObject: TypeAlias = dict[str, JSONValue]


class Side(IntEnum):
    """The two gladiators. ``A`` is red and starts at the top, ``B`` is blue at the bottom."""

    A = 0
    B = 1

    def other(self) -> Side:
        """Return the opposing side."""
        return Side.B if self is Side.A else Side.A


def require_side(side: object) -> Side:
    """Return ``side`` if it is a :class:`Side`.

    Plain ints are refused even though ``Side`` is an ``IntEnum``: ``0`` would work as an
    index but fails wherever the code needs ``side.name`` or ``side.other()``.

    Raises:
        TypeError: If ``side`` is not a :class:`Side`.
    """
    if not isinstance(side, Side):
        raise TypeError(f"side must be Side.A or Side.B, got {side!r}")
    return side


class Dir(Enum):
    """The four orthogonal directions. ``y`` grows downward, so ``N`` is ``dy = -1``."""

    N = (0, -1)
    E = (1, 0)
    S = (0, 1)
    W = (-1, 0)

    @property
    def dx(self) -> int:
        """Horizontal component."""
        return self.value[0]

    @property
    def dy(self) -> int:
        """Vertical component."""
        return self.value[1]


class Pos(NamedTuple):
    """A board tile. ``(0, 0)`` is the top-left corner."""

    x: int
    y: int

    def shifted(self, direction: Dir) -> Pos:
        """Return the neighbouring tile in ``direction`` (may be off the board)."""
        return Pos(self.x + direction.dx, self.y + direction.dy)

    def to_json(self) -> list[JSONValue]:
        """Encode as ``[x, y]``."""
        return [self.x, self.y]


class Weapon(StrEnum):
    """Weapons a gladiator can pick."""

    GLADIUS = "gladius"
    SPEAR = "spear"
    AXE = "axe"


class Shield(StrEnum):
    """Shields for one-handed weapons. The two-handed axe carries none."""

    PARMA = "parma"
    SCUTUM = "scutum"


class GiftKind(StrEnum):
    """Gifts the crowd throws into the arena. Declaration order is the PRNG draw order."""

    BREAD = "bread"
    HELMET = "helmet"
    LAUREL = "laurel"


@dataclass(frozen=True, slots=True)
class Loadout:
    """A weapon and, for one-handed weapons, a shield (rules R23)."""

    weapon: Weapon
    shield: Shield | None = None

    def __post_init__(self) -> None:
        """Reject combinations the rules do not allow."""
        if not isinstance(self.weapon, Weapon):
            raise InvalidLoadoutError(f"unknown weapon {self.weapon!r}")
        if self.weapon is Weapon.AXE:
            if self.shield is not None:
                raise InvalidLoadoutError("the axe is two-handed and cannot carry a shield")
        elif not isinstance(self.shield, Shield):
            raise InvalidLoadoutError(f"{self.weapon} needs a shield (parma or scutum)")

    def to_json(self) -> JSONObject:
        """Encode as ``{"weapon": ..., "shield": ...}`` (``shield`` omitted for the axe)."""
        out: JSONObject = {"weapon": self.weapon.value}
        if self.shield is not None:
            out["shield"] = self.shield.value
        return out


def parse_loadout(raw: object) -> Loadout:
    """Decode a loadout from its JSON form.

    Raises:
        InvalidLoadoutError: If ``raw`` is not a valid loadout object.
    """
    if not isinstance(raw, dict) or not set(raw) <= {"weapon", "shield"}:
        raise InvalidLoadoutError(f"loadout must be an object with weapon and shield: {raw!r}")
    weapon_raw = raw.get("weapon")
    shield_raw = raw.get("shield")
    if not isinstance(weapon_raw, str) or ("shield" in raw and not isinstance(shield_raw, str)):
        raise InvalidLoadoutError(f"invalid loadout {raw!r}")
    try:
        weapon = Weapon(weapon_raw)
        shield = None if shield_raw is None else Shield(shield_raw)
    except ValueError as exc:
        raise InvalidLoadoutError(f"invalid loadout {raw!r}") from exc
    return Loadout(weapon, shield)
