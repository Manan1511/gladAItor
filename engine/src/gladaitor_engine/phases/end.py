"""Phase 7: expire effects and apply the win rules (R21)."""

from __future__ import annotations

from ..events import EventKind
from ..result import MatchResult, ResultReason, leader
from ..state import MatchState
from ..types import Side
from .context import TurnContext


def decide(state: MatchState, ctx: TurnContext) -> MatchResult | None:
    """The outcome after this turn, or None if the match goes on."""
    a, b = state.gladiators
    hp = (a.hp, b.hp)
    dead = (not a.alive, not b.alive)
    if dead[0] and dead[1]:
        winner, reason = leader(ctx.start_hp), ResultReason.DOUBLE_KNOCKOUT
    elif dead[0] or dead[1]:
        winner, reason = (Side.B if dead[0] else Side.A), ResultReason.KNOCKOUT
    elif ctx.turn >= state.rules.max_turns:
        winner, reason = leader(hp), ResultReason.TIMEOUT_HP
    else:
        return None
    if winner is None:
        reason = ResultReason.TIE
        if state.rules.secondary_tiebreak == "damage_dealt":
            winner = leader((a.damage_dealt, b.damage_dealt))
            if winner is not None:
                reason = ResultReason.TIEBREAK_DAMAGE
    return MatchResult(winner, reason, ctx.turn, hp)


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

    outcome = decide(state, ctx)
    if outcome is None:
        return
    for glad in state.gladiators:
        if not glad.alive:
            ctx.emit(EventKind.KNOCKED_OUT, glad.side)
    state.outcome = outcome
    winner = None if outcome.winner is None else outcome.winner.name
    ctx.emit(EventKind.MATCH_OVER, winner=winner, reason=outcome.reason.value, hp=list(outcome.hp))
