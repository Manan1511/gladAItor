"""Events emitted by ``step``: what happened during a turn, in resolution order.

One event type with a ``kind`` keeps the JSON form flat and lets the replay, the text printout
and the future viewer share one decoder. ``data`` holds only JSON values, so events never need
re-simulation to be rendered.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from . import _json
from .errors import InvalidStateError
from .types import JSONObject, JSONValue, Side


def _freeze(value: JSONValue) -> object:
    """Keep Python scalar equality and ignore key order at every mapping level."""
    if isinstance(value, dict):
        return frozenset((key, _freeze(item)) for key, item in value.items())
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


class EventData(Mapping[str, JSONValue]):
    """Read-only, hashable event payload.

    Values are copied in, and every lookup returns a fresh copy, so neither the producer nor a
    reader can change an event after it is made. It compares equal to a plain ``dict`` with
    the same contents.
    """

    __slots__ = ("_items",)

    def __init__(self, items: Mapping[str, JSONValue]) -> None:
        """Copy ``items``, which must hold JSON values only."""
        self._items = {key: _json.copy_value(value) for key, value in items.items()}

    @classmethod
    def adopt(cls, items: dict[str, JSONValue]) -> EventData:
        """Take ownership of ``items`` without copying.

        For the engine's own events, whose values are freshly built and referenced nowhere
        else. The caller must not keep or change ``items``.
        """
        data = cls.__new__(cls)
        data._items = items
        return data

    def __getitem__(self, key: str) -> JSONValue:
        """A copy of the value at ``key``."""
        return _json.copy_value(self._items[key])

    def __iter__(self) -> Iterator[str]:
        """Iterate over the keys in insertion order."""
        return iter(self._items)

    def __len__(self) -> int:
        """Number of keys."""
        return len(self._items)

    def __eq__(self, other: object) -> bool:
        """Equal to any mapping with the same contents."""
        if isinstance(other, EventData):
            return self._items == other._items
        return super().__eq__(other)

    def __hash__(self) -> int:
        """Hash nested values consistently with Python mapping equality."""
        return hash(_freeze(self._items))

    def __repr__(self) -> str:
        """Show the contents."""
        return f"EventData({self._items!r})"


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
        """Freeze ``data`` and keep its keys from shadowing the fixed fields in the JSON."""
        clash = _RESERVED & set(self.data)
        if clash:
            raise ValueError(f"event data may not use reserved keys {sorted(clash)}")
        if not isinstance(self.data, EventData):
            object.__setattr__(self, "data", EventData(self.data))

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
