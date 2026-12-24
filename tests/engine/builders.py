"""Concise scenario builders: set up exactly the board a test needs in a line or two.

s = make_state(a=glad("gladius+parma", at=(6, 6)), b=glad("axe", at=(6, 7)), turn=12)
"""

from __future__ import annotations

from dataclasses import replace

from gladaitor_engine import (
    DEFAULT_RULES,
    Action,
    Event,
    EventKind,
    Gift,
    GiftKind,
    Gladiator,
    IncomingGift,
    Loadout,
    MatchState,
    Pos,
    Rules,
    Shield,
    Side,
    StepResult,
    Weapon,
    step,
)
from gladaitor_engine.rng import Pcg32


def loadout(spec: str) -> Loadout:
    """``"gladius+parma"``, ``"spear+scutum"``, ``"axe"``."""
    weapon, _, shield = spec.partition("+")
    return Loadout(Weapon(weapon), Shield(shield) if shield else None)


def glad(
    spec: str = "gladius+parma", *, at: tuple[int, int] = (6, 6), **fields: object
) -> Gladiator:
    """A gladiator with full HP for its loadout; ``fields`` override anything else.

    The side is set by :func:`make_state`.
    """
    gear = loadout(spec)
    hp = DEFAULT_RULES.max_hp(gear)
    base = Gladiator(Side.A, gear, Pos(*at), hp=hp, max_hp=hp)
    return replace(base, **fields)


def make_state(
    a: Gladiator | None = None,
    b: Gladiator | None = None,
    *,
    turn: int = 0,
    rules: Rules = DEFAULT_RULES,
    floor_gift: Gift | None = None,
    incoming_gift: IncomingGift | None = None,
    seed: int = 0,
) -> MatchState:
    """A mid-match state. ``turn`` is the number of turns already resolved."""
    a = replace(a or glad(at=rules.start_a), side=Side.A)
    b = replace(b or glad(at=rules.start_b), side=Side.B)
    return MatchState(rules, seed, turn, (a, b), Pcg32.from_seed(seed), floor_gift, incoming_gift)


def gift(kind: str, at: tuple[int, int]) -> Gift:
    return Gift(GiftKind(kind), Pos(*at))


def run(state: MatchState, move_a: Action, move_b: Action) -> StepResult:
    """``step`` with a shorter name for test bodies."""
    return step(state, move_a, move_b)


def kinds(events: tuple[Event, ...]) -> list[EventKind]:
    return [e.kind for e in events]


def of_kind(events: tuple[Event, ...], kind: EventKind) -> list[Event]:
    return [e for e in events if e.kind is kind]
