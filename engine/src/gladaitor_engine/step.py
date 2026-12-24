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


def check_step_input(state: MatchState, move_a: Action, move_b: Action) -> None:
    """The checks every ``step`` implementation (real and stub) runs on its arguments.

    Raises:
        TypeError: If ``state`` or a move has the wrong type.
        InvalidStateError: If ``state`` breaks an invariant.
        MatchOverError: If the match has already ended.
    """
    if not isinstance(state, MatchState):
        raise TypeError(f"state must be a MatchState, got {type(state).__name__}")
    for move in (move_a, move_b):
        if not isinstance(move, Action):
            raise TypeError(f"moves must be Action objects, got {type(move).__name__}")
    # States are mutable for speed; a copy made by an earlier step is valid, but one the
    # caller changed in place may not be.
    state.validate()
    if state.outcome is not None:
        raise MatchOverError(f"match already ended on turn {state.outcome.turn}")


def step(state: MatchState, move_a: Action, move_b: Action) -> StepResult:
    """Resolve turn ``state.turn + 1``. Pure: ``state`` is never modified.

    Not-legal-now actions become ``wait`` with an ``illegal_action`` event (R11).

    Raises:
        TypeError: If ``state`` is not a :class:`MatchState` or a move is not an
            :class:`Action` (decode bot JSON with ``parse_action`` first).
        InvalidStateError: If ``state`` was changed in place into an invalid state.
        MatchOverError: If the match has already ended.
    """
    check_step_input(state, move_a, move_b)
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
