"""Stub engine: the real public API, but ``step`` produces plausible random states.

Use it as ``from gladaitor_engine import stub as engine`` to build against the contracts
without depending on rules behaviour. Observations and replays are schema-valid because they
come from the real encoders. Matches always end on turn ``STUB_MATCH_TURNS`` (by HP).
"""

from __future__ import annotations

from typing import Final

from .actions import Action, ActionType, parse_action
from .config import DEFAULT_RULES, Rules
from .events import Event, EventKind
from .geometry import in_bounds
from .legal import legal_moves
from .match import Bot, ask_bot, new_match
from .observation import observation, state_from_observation
from .replay import ReplayWriter
from .result import MatchResult, ResultReason, forfeit, leader, result
from .state import MatchState
from .step import StepResult, check_step_input
from .types import Side, parse_loadout

STUB_MATCH_TURNS: Final = 120
_MAX_HP_LOSS: Final = 3

__all__ = [
    "STUB_MATCH_TURNS",
    "forfeit",
    "legal_moves",
    "new_match",
    "observation",
    "parse_action",
    "parse_loadout",
    "play_match",
    "result",
    "state_from_observation",
    "step",
]


def step(state: MatchState, move_a: Action, move_b: Action) -> StepResult:
    """Apply moves that stay on the board and do not collide, then random HP loss.

    Checks its arguments exactly like the real ``step``.
    """
    check_step_input(state, move_a, move_b)
    new = state.copy()
    new.turn = turn = state.turn + 1
    events: list[Event] = []
    for side, action in ((Side.A, move_a), (Side.B, move_b)):
        glad = new.glad(side)
        if action.type is ActionType.MOVE and action.dir is not None:
            dest = glad.pos.shifted(action.dir)
            if in_bounds(dest, new.rules.board_size) and dest != new.glad(side.other()).pos:
                events.append(
                    Event(
                        EventKind.MOVED,
                        turn,
                        side,
                        {"origin": glad.pos.to_json(), "dest": dest.to_json()},
                    )
                )
                glad.pos = dest
        glad.hp = max(1, glad.hp - new.rng.below(_MAX_HP_LOSS + 1))
        glad.last_action = action
    if turn >= STUB_MATCH_TURNS:
        hp = (new.gladiators[0].hp, new.gladiators[1].hp)
        winner = leader(hp)
        reason = ResultReason.TIMEOUT_HP if winner is not None else ResultReason.TIE
        new.outcome = MatchResult(winner, reason, turn, hp)
        events.append(
            Event(
                EventKind.MATCH_OVER,
                turn,
                None,
                {
                    "winner": None if winner is None else winner.name,
                    "reason": reason.value,
                    "hp": list(hp),
                },
            )
        )
    return StepResult(new, tuple(events))


def play_match(
    bot_a: Bot,
    bot_b: Bot,
    seed: int,
    *,
    rules: Rules = DEFAULT_RULES,
    replay: ReplayWriter | None = None,
) -> MatchResult:
    """Same contract as the real ``play_match``, driven by the stub ``step``."""
    state = new_match(
        parse_loadout(dict(bot_a.loadout)), parse_loadout(dict(bot_b.loadout)), seed, rules=rules
    )
    if replay is not None:
        replay.start(state)
    while state.outcome is None:
        move_a, _ = ask_bot(bot_a, observation(state, Side.A))
        move_b, _ = ask_bot(bot_b, observation(state, Side.B))
        stepped = step(state, move_a, move_b)
        if replay is not None:
            replay.record_turn((move_a, move_b), stepped)
        state = stepped.state
    if replay is not None:
        replay.finish(state)
    return state.outcome
