"""Actions and their JSON form.

Action JSON (agreed contract): ``{"type": "move", "dir": "N"}``, ``{"type": "attack"}``,
``{"type": "guard"}``, ``{"type": "special"}``, ``{"type": "wait"}``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from .types import Dir, JSONObject


class ActionType(StrEnum):
    """The five action kinds. With four move directions that makes eight actions."""

    MOVE = "move"
    ATTACK = "attack"
    GUARD = "guard"
    SPECIAL = "special"
    WAIT = "wait"


@dataclass(frozen=True, slots=True)
class Action:
    """One gladiator's choice for a turn. Only ``move`` carries a direction."""

    type: ActionType
    dir: Dir | None = None

    def __post_init__(self) -> None:
        """Enforce that exactly the ``move`` action has a direction."""
        if not isinstance(self.type, ActionType):
            raise TypeError("action type must be an ActionType")
        if self.dir is not None and not isinstance(self.dir, Dir):
            raise TypeError("action direction must be a Dir")
        if (self.type is ActionType.MOVE) != (self.dir is not None):
            raise ValueError(f"only move actions carry a direction: {self.type}, {self.dir}")

    def to_json(self) -> JSONObject:
        """Encode in the agreed action JSON shape."""
        if self.dir is None:
            return {"type": self.type.value}
        return {"type": self.type.value, "dir": self.dir.name}


MOVE_N: Final = Action(ActionType.MOVE, Dir.N)
MOVE_E: Final = Action(ActionType.MOVE, Dir.E)
MOVE_S: Final = Action(ActionType.MOVE, Dir.S)
MOVE_W: Final = Action(ActionType.MOVE, Dir.W)
ATTACK: Final = Action(ActionType.ATTACK)
GUARD: Final = Action(ActionType.GUARD)
SPECIAL: Final = Action(ActionType.SPECIAL)
WAIT: Final = Action(ActionType.WAIT)

ALL_ACTIONS: Final = (MOVE_N, MOVE_E, MOVE_S, MOVE_W, ATTACK, GUARD, SPECIAL, WAIT)
"""All eight actions in canonical order. ``legal_moves`` keeps this order."""

_TYPES: Final = {t.value: t for t in ActionType}
_DIRS: Final = {d.name: d for d in Dir}


def parse_action(raw: object) -> Action | None:
    """Decode an action from bot output. Total: never raises.

    Returns:
        The action, or ``None`` if ``raw`` is not exactly one of the eight action objects
        (unknown keys, wrong types and a missing or stray ``dir`` are all malformed). The
        caller decides what ``None`` means; ``play_match`` turns it into ``wait``.
    """
    try:
        # Even isinstance can execute a bot-defined __class__ property.
        return _parse_dict(raw) if isinstance(raw, dict) else None
    except (Exception, SystemExit):  # bot-defined equality and hashing can also fail
        return None


def _parse_dict(raw: dict[object, object]) -> Action | None:
    # ``dict.get``/``dict.__len__`` rather than the methods: a bot's dict subclass may
    # override them.
    kind = dict.get(raw, "type")
    if not isinstance(kind, str) or kind not in _TYPES:
        return None
    action_type = _TYPES[kind]
    size = dict.__len__(raw)
    if action_type is ActionType.MOVE:
        direction = dict.get(raw, "dir")
        if size != 2 or not isinstance(direction, str) or direction not in _DIRS:
            return None
        return Action(action_type, _DIRS[direction])
    if size != 1:
        return None
    return Action(action_type)
