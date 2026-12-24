"""Phase 5: pickup, landing and announcement, in that order (R17-R19)."""

from __future__ import annotations

from typing import assert_never

from ..events import EventKind
from ..geometry import center, is_burning
from ..state import Gift, Gladiator, IncomingGift, MatchState
from ..types import GiftKind, Pos
from .context import TurnContext

_GIFT_KINDS = tuple(GiftKind)


def collect(glad: Gladiator, kind: GiftKind, state: MatchState, ctx: TurnContext) -> None:
    """Give ``glad`` the gift. Effects are active from the next turn and refresh, never stack."""
    rules = state.rules
    match kind:
        case GiftKind.BREAD:
            glad.hp = min(glad.max_hp, glad.hp + rules.bread_heal)
        case GiftKind.HELMET:
            # Fire still uses the previous helmet, if any, on the pickup turn.
            ctx.helmet_pickups.add(glad.side)
        case GiftKind.LAUREL:
            glad.laurel_until = ctx.turn + rules.laurel_turns
        case _:
            assert_never(kind)
    ctx.emit(EventKind.GIFT_PICKED, glad.side, gift=kind.value)


def _collector(state: MatchState, pos: Pos) -> Gladiator | None:
    for glad in state.gladiators:
        if glad.alive and glad.pos == pos:
            return glad
    return None


def landing_tiles(state: MatchState, lands_on: int) -> list[Pos]:
    """Tiles near the centre that will not burn on ``lands_on``, in row-major order.

    "Near" is Chebyshev radius ``gift_radius``. The PRNG indexes into this list (R17).
    """
    rules = state.rules
    mid = center(rules.board_size)
    r = rules.gift_radius
    return [
        Pos(x, y)
        for y in range(mid.y - r, mid.y + r + 1)
        for x in range(mid.x - r, mid.x + r + 1)
        if not is_burning(Pos(x, y), lands_on, rules)
    ]


def run(state: MatchState, ctx: TurnContext) -> None:
    """Pick up the floor gift, land the incoming one, announce the next one."""
    if state.floor_gift is not None:
        glad = _collector(state, state.floor_gift.pos)
        if glad is not None:
            kind = state.floor_gift.kind
            state.floor_gift = None
            collect(glad, kind, state, ctx)

    incoming = state.incoming_gift
    if incoming is not None and incoming.lands_on == ctx.turn:
        state.incoming_gift = None
        ctx.emit(
            EventKind.GIFT_LANDED,
            gift=incoming.kind.value,
            pos=incoming.pos.to_json(),
            replaced=state.floor_gift is not None,
        )
        state.floor_gift = Gift(incoming.kind, incoming.pos)
        glad = _collector(state, incoming.pos)
        if glad is not None:
            state.floor_gift = None
            collect(glad, incoming.kind, state, ctx)

    lands_on = ctx.turn + state.rules.gift_announce_lead
    if state.rules.is_gift_landing_turn(lands_on):
        # Draw order is part of the contract (ADR 0001): kind first, then tile.
        kind = _GIFT_KINDS[state.rng.below(len(_GIFT_KINDS))]
        tiles = landing_tiles(state, lands_on)
        pos = tiles[state.rng.below(len(tiles))]
        state.incoming_gift = IncomingGift(kind, pos, lands_on)
        ctx.emit(EventKind.GIFT_ANNOUNCED, gift=kind.value, pos=pos.to_json(), lands_on=lands_on)
