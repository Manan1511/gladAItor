"""Phase 2: moves and lunge steps in one closed-form pass (R7), then brace (R9)."""

from __future__ import annotations

from ..actions import ActionType
from ..events import EventKind
from ..geometry import adjacent, lunge_direction
from ..state import MatchState
from ..types import Pos, Side
from .context import PendingDamage, TurnContext


def _destination(side: Side, ctx: TurnContext) -> Pos:
    start = ctx.start_pos[side]
    action = ctx.actions[side]
    if action.type is ActionType.MOVE:
        assert action.dir is not None
        return start.shifted(action.dir)
    if ctx.lunging[side]:
        return start.shifted(lunge_direction(start, ctx.start_pos[side.other()]))
    return start


def resolve_collisions(starts: tuple[Pos, Pos], dests: tuple[Pos, Pos]) -> tuple[Pos, Pos]:
    """R7, symmetric and without iteration. Returns the end tiles.

    Same destination: both stay. Swap: both stay. Entering the other's tile while it stays:
    blocked. Entering a tile the other is leaving is allowed.
    """
    (sa, sb), (da, db) = starts, dests
    if da == db or (da == sb and db == sa):
        return sa, sb
    moving_a, moving_b = da != sa, db != sb
    end_a = sa if (da == sb and not moving_b) else da
    end_b = sb if (db == sa and not moving_a) else db
    return end_a, end_b


def run(state: MatchState, ctx: TurnContext) -> None:
    """Move both gladiators, then apply brace to anyone who moved next to a bracing spear."""
    dests = (_destination(Side.A, ctx), _destination(Side.B, ctx))
    ends = resolve_collisions(ctx.start_pos, dests)
    for side in Side:
        start, dest, end = ctx.start_pos[side], dests[side], ends[side]
        if dest == start:
            continue
        if end != dest:
            ctx.emit(EventKind.MOVE_BLOCKED, side, origin=start.to_json(), dest=dest.to_json())
        else:
            kind = EventKind.LUNGED if ctx.lunging[side] else EventKind.MOVED
            ctx.emit(kind, side, origin=start.to_json(), dest=end.to_json())
        state.glad(side).pos = end

    for bracer in Side:
        mover = bracer.other()
        if not ctx.bracing[bracer] or dests[mover] == ctx.start_pos[mover]:
            continue
        if adjacent(ends[mover], state.glad(bracer).pos):
            amount = state.rules.brace_damage
            ctx.ledger.append(PendingDamage(bracer, mover, amount))
            ctx.emit(EventKind.BRACED_HIT, bracer, target=mover.name, damage=amount)
            state.glad(mover).pos = ctx.start_pos[mover]
            ctx.lunging[mover] = False
