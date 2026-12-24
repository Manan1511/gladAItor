"""Which actions are legal right now. One function decides; everything else asks it."""

from __future__ import annotations

from typing import assert_never

from .actions import ALL_ACTIONS, Action, ActionType
from .config import Rules
from .geometry import in_bounds
from .state import Gladiator, MatchState
from .types import Side, Weapon, require_side


def illegal_reason(  # noqa: PLR0911 - one return per rule reads best
    glad: Gladiator, action: Action, turn: int, rules: Rules
) -> str | None:
    """Why ``action`` is not legal for ``glad`` on ``turn``, or None if it is legal.

    The reason strings appear in ``illegal_action`` events and are part of the contract.
    """
    match action.type:
        case ActionType.MOVE:
            assert action.dir is not None
            if not in_bounds(glad.pos.shifted(action.dir), rules.board_size):
                return "off_board"
            return None
        case ActionType.ATTACK:
            return "recovering" if turn < glad.attack_ready_turn else None
        case ActionType.GUARD:
            if glad.loadout.shield is None:
                return "no_shield"
            return "guard_limit" if glad.guard_streak >= rules.guard_streak_limit else None
        case ActionType.SPECIAL:
            if glad.loadout.weapon is Weapon.AXE:
                return "no_special"
            return "cooldown" if turn < glad.special_ready_turn else None
        case ActionType.WAIT:
            return None
        case _:
            assert_never(action.type)


def legal_moves(state: MatchState, side: Side) -> tuple[Action, ...]:
    """Actions ``side`` may take on the next turn, in canonical order (empty once over).

    Raises:
        TypeError: If ``side`` is not a :class:`Side`.
    """
    glad = state.glad(require_side(side))
    if state.outcome is not None:
        return ()
    turn = state.turn + 1
    return tuple(a for a in ALL_ACTIONS if illegal_reason(glad, a, turn, state.rules) is None)
