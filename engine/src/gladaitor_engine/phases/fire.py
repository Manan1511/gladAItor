"""Phase 6: outer rings burn; standing in fire costs HP; gifts on fire are destroyed (R20)."""

from __future__ import annotations

from ..events import EventKind
from ..geometry import burning_rings, is_burning
from ..state import MatchState
from .context import TurnContext
from .damage import apply_damage


def run(state: MatchState, ctx: TurnContext) -> None:
    """Burn whatever stands on a burning tile at the end of the turn."""
    rules = state.rules
    rings = burning_rings(ctx.turn, rules)
    if rings == 0:
        return
    if rings > burning_rings(ctx.turn - 1, rules):
        ctx.emit(EventKind.FIRE_SPREAD, rings=rings)
    for glad in state.gladiators:
        if glad.alive and is_burning(glad.pos, ctx.turn, rules):
            removed = apply_damage(glad, rules.fire_damage, ctx)
            ctx.emit(EventKind.FIRE_DAMAGE, glad.side, damage=removed)
    gift = state.floor_gift
    if gift is not None and is_burning(gift.pos, ctx.turn, rules):
        state.floor_gift = None
        ctx.emit(EventKind.GIFT_BURNED, gift=gift.kind.value, pos=gift.pos.to_json())
