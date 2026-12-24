"""``step``: resolve one simultaneous turn by running the phases in order (rules section 5)."""

from __future__ import annotations

from typing import NamedTuple

from .actions import Action
from .errors import MatchOverError
from .events import Event
from .phases import combat, end, fire, gifts, intent, movement, push
from .phases.context import TurnContext
from .state import MatchState


class StepResult(NamedTuple):
    """The state after the turn, and what happened during it in resolution order."""

    state: MatchState
    events: tuple[Event, ...]


def step(state: MatchState, move_a: Action, move_b: Action) -> StepResult:
    """Resolve turn ``state.turn + 1``. Pure: ``state`` is never modified.

    Not-legal-now actions become ``wait`` with an ``illegal_action`` event (R11).

    Raises:
        TypeError: If a move is not an :class:`Action` (decode bot JSON with
            ``parse_action`` first).
        MatchOverError: If the match has already ended.
    """
    for move in (move_a, move_b):
        if not isinstance(move, Action):
            raise TypeError(f"moves must be Action objects, got {type(move).__name__}")
    if state.outcome is not None:
        raise MatchOverError(f"match already ended on turn {state.outcome.turn}")
    turn = state.turn + 1
    actions, rejected = intent.normalise(state, (move_a, move_b), turn)
    a, b = state.gladiators
    ctx = TurnContext(turn, actions, (a.pos, b.pos), (a.hp, b.hp))
    intent.emit_rejections(ctx, rejected)

    new = state.copy()
    new.turn = turn
    for phase in (intent, movement, combat, push, gifts, fire, end):
        phase.run(new, ctx)
    return StepResult(new, tuple(ctx.events))
