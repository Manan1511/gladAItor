"""Phase 4: spear pushes along the attack direction, blocked ones included (R8, R27)."""

from __future__ import annotations

from ..events import EventKind
from ..geometry import in_bounds
from ..state import MatchState
from ..types import Pos
from .context import TurnContext


def run(state: MatchState, ctx: TurnContext) -> None:
    """Push each spear-hit target one tile, computed from a shared snapshot of positions."""
    snapshot = {glad.side: glad.pos for glad in state.gladiators}
    moves: dict[int, Pos] = {}
    for hit in ctx.spear_hits:
        dest = snapshot[hit.target].shifted(hit.direction)
        occupied = {snapshot[hit.attacker], *moves.values()}
        if not in_bounds(dest, state.rules.board_size) or dest in occupied:
            ctx.emit(EventKind.PUSH_BLOCKED, hit.target, direction=hit.direction.name)
            continue
        moves[hit.target] = dest
        ctx.emit(
            EventKind.PUSHED,
            hit.target,
            direction=hit.direction.name,
            origin=snapshot[hit.target].to_json(),
            dest=dest.to_json(),
        )
    for side, dest in moves.items():
        state.gladiators[side].pos = dest
