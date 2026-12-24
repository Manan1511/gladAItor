"""The single damage formula (R14) and the helmet-then-HP application order."""

from __future__ import annotations

from typing import Final

from ..events import EventKind
from ..state import Gladiator
from .context import TurnContext

_PCT: Final = 100
_SCALE: Final = _PCT * _PCT  # laurel_pct and (100 - block_pct) are both hundredths
_HALF_UP: Final = _SCALE  # the formula doubles numerator and adds this before dividing


def compute_damage(base: int, laurel_pct: int, block_pct: int) -> int:
    """``base * laurel/100 * (100 - block)/100``, rounded half up once, in integers.

    Python's ``round`` is never used: it rounds half to even.
    """
    return (2 * base * laurel_pct * (_PCT - block_pct) + _HALF_UP) // (2 * _SCALE)


def apply_damage(target: Gladiator, amount: int, ctx: TurnContext) -> int:
    """Apply ``amount`` to ``target``: helmet absorbs first, then HP (floored at 0).

    Returns:
        HP actually removed, which is what ``damage_dealt`` counts (R21).
    """
    if amount > 0 and target.helmet_active(ctx.turn):
        absorbed = min(target.helmet_absorb, amount)
        target.helmet_absorb -= absorbed
        amount -= absorbed
        ctx.emit(
            EventKind.HELMET_ABSORBED,
            target.side,
            absorbed=absorbed,
            remaining=target.helmet_absorb,
        )
        if target.helmet_absorb == 0:
            target.helmet_until = 0
            ctx.emit(EventKind.EFFECT_EXPIRED, target.side, effect="helmet", cause="depleted")
    removed = min(amount, target.hp)
    target.hp -= removed
    return removed
