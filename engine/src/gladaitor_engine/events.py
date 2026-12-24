"""Events emitted by ``step``: what happened during a turn, in resolution order.

One event type with a ``kind`` keeps the JSON form flat and lets the replay, the text printout
and the future viewer share one decoder. ``data`` holds only JSON values, so events never need
re-simulation to be rendered.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from . import _json
from .errors import InvalidStateError
from .types import JSONObject, JSONValue, Side


class EventKind(StrEnum):
    """Every event the engine can emit."""

    ILLEGAL_ACTION = "illegal_action"
    MOVED = "moved"
    MOVE_BLOCKED = "move_blocked"
    LUNGED = "lunged"
    ATTACK_HIT = "attack_hit"
    ATTACK_MISSED = "attack_missed"
    BLOCKED = "blocked"
    RIPOSTE = "riposte"
    HELMET_ABSORBED = "helmet_absorbed"
    BRACED_HIT = "braced_hit"
    PUSHED = "pushed"
    PUSH_BLOCKED = "push_blocked"
    GIFT_ANNOUNCED = "gift_announced"
    GIFT_LANDED = "gift_landed"
    GIFT_PICKED = "gift_picked"
    GIFT_BURNED = "gift_burned"
    EFFECT_EXPIRED = "effect_expired"
    FIRE_SPREAD = "fire_spread"
    FIRE_DAMAGE = "fire_damage"
    KNOCKED_OUT = "knocked_out"
    MATCH_OVER = "match_over"


_RESERVED = frozenset({"kind", "turn", "side"})


@dataclass(frozen=True, slots=True)
class Event:
    """One thing that happened. ``side`` is the gladiator it is about, if any."""

    kind: EventKind
    turn: int
    side: Side | None = None
    data: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Keep ``data`` keys from shadowing the fixed fields in the flat JSON form."""
        clash = _RESERVED & set(self.data)
        if clash:
            raise ValueError(f"event data may not use reserved keys {sorted(clash)}")

    def to_json(self) -> JSONObject:
        """Encode flat: ``{"kind", "turn", "side"?, **data}``."""
        out: JSONObject = {"kind": self.kind.value, "turn": self.turn}
        if self.side is not None:
            out["side"] = self.side.name
        out.update(self.data)
        return out

    @classmethod
    def from_json(cls, raw: object) -> Event:
        """Decode the output of :meth:`to_json`."""
        obj = _json.as_object(raw, "event")
        side_raw = obj.get("side")
        if side_raw is not None and side_raw not in ("A", "B"):
            raise InvalidStateError(f"event side must be 'A' or 'B', got {side_raw!r}")
        return cls(
            kind=_json.get_enum(obj, "kind", EventKind),
            turn=_json.get_int(obj, "turn"),
            side=None if side_raw is None else Side[str(side_raw)],
            data={k: v for k, v in obj.items() if k not in _RESERVED},
        )
