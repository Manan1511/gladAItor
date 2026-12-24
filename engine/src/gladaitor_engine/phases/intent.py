"""Phase 1: normalise actions, then set guard, brace, lunge and cooldown state (R11-R13)."""

from __future__ import annotations

from ..actions import WAIT, Action, ActionType
from ..events import EventKind
from ..legal import illegal_reason
from ..state import MatchState
from ..types import Side, Weapon
from .context import TurnContext


def normalise(
    state: MatchState, moves: tuple[Action, Action], turn: int
) -> tuple[tuple[Action, Action], list[tuple[Side, Action, str]]]:
    """Replace not-legal-now actions with ``wait``. Returns the actions and the rejections."""
    rejected: list[tuple[Side, Action, str]] = []
    out: list[Action] = []
    for side in Side:
        reason = illegal_reason(state.glad(side), moves[side], turn, state.rules)
        if reason is None:
            out.append(moves[side])
        else:
            rejected.append((side, moves[side], reason))
            out.append(WAIT)
    return (out[0], out[1]), rejected


def run(state: MatchState, ctx: TurnContext) -> None:
    """Record intents and start cooldowns. Actions in ``ctx`` are already legal."""
    rules = state.rules
    for side in Side:
        glad = state.glad(side)
        action = ctx.actions[side]
        is_guard = action.type is ActionType.GUARD
        glad.guard_streak = glad.guard_streak + 1 if is_guard else 0
        ctx.guarding[side] = is_guard
        if action.type is ActionType.SPECIAL:
            if glad.loadout.weapon is Weapon.GLADIUS:
                ctx.lunging[side] = True
                glad.special_ready_turn = ctx.turn + rules.lunge_cooldown
            else:  # spear; the axe has no special and never gets here
                ctx.bracing[side] = True
                glad.special_ready_turn = ctx.turn + rules.brace_cooldown
        elif action.type is ActionType.ATTACK and glad.loadout.weapon is Weapon.AXE:
            glad.attack_ready_turn = ctx.turn + 1 + rules.axe_recovery_turns
        glad.last_action = action


def emit_rejections(ctx: TurnContext, rejected: list[tuple[Side, Action, str]]) -> None:
    """Emit one ``illegal_action`` event per replaced action."""
    for side, action, reason in rejected:
        ctx.emit(EventKind.ILLEGAL_ACTION, side, action=action.to_json(), reason=reason)
