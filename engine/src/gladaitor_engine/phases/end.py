"""Phase 7: expire effects and apply the win rules (R21)."""

from __future__ import annotations

from ..events import EventKind
from ..result import decide
from ..state import MatchState
from .context import TurnContext


def run(state: MatchState, ctx: TurnContext) -> None:
    """Expire effects whose last turn was this one, then check for the end of the match."""
    for glad in state.gladiators:
        if glad.side in ctx.helmet_pickups:
            glad.helmet_absorb = state.rules.helmet_absorb
            glad.helmet_until = ctx.turn + state.rules.helmet_turns
        elif glad.helmet_absorb > 0 and glad.helmet_until == ctx.turn:
            glad.helmet_absorb = 0
            glad.helmet_until = 0
            ctx.emit(EventKind.EFFECT_EXPIRED, glad.side, effect="helmet", cause="time")
        if glad.laurel_until == ctx.turn:
            ctx.emit(EventKind.EFFECT_EXPIRED, glad.side, effect="laurel", cause="time")

    outcome = decide(state, ctx.start_hp)
    if outcome is None:
        return
    for glad in state.gladiators:
        if not glad.alive:
            ctx.emit(EventKind.KNOCKED_OUT, glad.side)
    state.outcome = outcome
    winner = None if outcome.winner is None else outcome.winner.name
    ctx.emit(EventKind.MATCH_OVER, winner=winner, reason=outcome.reason.value, hp=list(outcome.hp))
