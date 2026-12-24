"""Per-turn scratch data shared by the phases. Never stored in ``MatchState``."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..actions import Action
from ..events import Event, EventData, EventKind
from ..types import Dir, JSONValue, Pos, Side


@dataclass(frozen=True, slots=True)
class PendingDamage:
    """Damage computed in phases 2 and 3, applied all at once (the pending ledger)."""

    source: Side
    target: Side
    amount: int


@dataclass(frozen=True, slots=True)
class SpearHit:
    """A connected spear hit, to be resolved as a push in phase 4 (R8, R27)."""

    attacker: Side
    target: Side
    direction: Dir


@dataclass(slots=True)
class TurnContext:
    """Start-of-turn snapshot plus what the phases hand to each other."""

    turn: int
    actions: tuple[Action, Action]
    start_pos: tuple[Pos, Pos]
    start_hp: tuple[int, int]
    guarding: list[bool] = field(default_factory=lambda: [False, False])
    bracing: list[bool] = field(default_factory=lambda: [False, False])
    lunging: list[bool] = field(default_factory=lambda: [False, False])
    ledger: list[PendingDamage] = field(default_factory=list)
    spear_hits: list[SpearHit] = field(default_factory=list)
    helmet_pickups: set[Side] = field(default_factory=set)
    events: list[Event] = field(default_factory=list)

    def emit(self, kind: EventKind, side: Side | None = None, **data: JSONValue) -> None:
        """Append an event for this turn."""
        # ``data`` is this call's own kwargs dict of fresh values, so no copy is needed.
        self.events.append(Event(kind, self.turn, side, EventData.adopt(data)))
