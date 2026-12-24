"""Match outcome: the result type, ``result()`` and ``forfeit()``."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from . import _json
from .errors import InvalidStateError, MatchOverError
from .types import JSONObject, Side

if TYPE_CHECKING:  # state.py imports MatchResult from here
    from .state import MatchState


class ResultReason(StrEnum):
    """Why a match ended (R21, R22)."""

    KNOCKOUT = "knockout"
    DOUBLE_KNOCKOUT = "double_knockout"
    TIMEOUT_HP = "timeout_hp"
    TIEBREAK_DAMAGE = "tiebreak_damage"
    TIE = "tie"
    FORFEIT = "forfeit"
    DOUBLE_FORFEIT = "double_forfeit"


@dataclass(frozen=True, slots=True)
class MatchResult:
    """Final outcome. ``winner`` is None for a tie or a double forfeit.

    ``detail`` carries the caller's reason for a forfeit (for example ``"3_crashes"``).
    """

    winner: Side | None
    reason: ResultReason
    turn: int
    hp: tuple[int, int]
    detail: str | None = None

    def to_json(self) -> JSONObject:
        """Encode for replays and the CLI."""
        out: JSONObject = {
            "winner": None if self.winner is None else self.winner.name,
            "reason": self.reason.value,
            "turn": self.turn,
            "hp": list(self.hp),
        }
        if self.detail is not None:
            out["detail"] = self.detail
        return out

    @classmethod
    def from_json(cls, raw: object) -> MatchResult:
        """Decode the output of :meth:`to_json`."""
        obj = _json.as_object(raw, "result")
        if "winner" not in obj:
            raise InvalidStateError("missing result winner")
        winner = None if obj["winner"] is None else _json.get_enum(obj, "winner", Side.__getitem__)
        detail = _json.get_str(obj, "detail") if "detail" in obj else None
        return cls(
            winner=winner,
            reason=_json.get_enum(obj, "reason", ResultReason),
            turn=_json.get_int(obj, "turn"),
            hp=_json.get_int_pair(obj, "hp"),
            detail=detail,
        )


def leader(values: tuple[int, int]) -> Side | None:
    """The side with the larger value, or None on a tie."""
    if values[0] == values[1]:
        return None
    return Side.A if values[0] > values[1] else Side.B


def decide(state: MatchState, start_hp: tuple[int, int]) -> MatchResult | None:
    """The outcome after this turn, or None if the match goes on."""
    a, b = state.gladiators
    hp = (a.hp, b.hp)
    dead = (not a.alive, not b.alive)
    if dead[0] and dead[1]:
        winner, reason = leader(start_hp), ResultReason.DOUBLE_KNOCKOUT
    elif dead[0] or dead[1]:
        winner, reason = (Side.B if dead[0] else Side.A), ResultReason.KNOCKOUT
    elif state.turn >= state.rules.max_turns:
        winner, reason = leader(hp), ResultReason.TIMEOUT_HP
    else:
        return None
    if winner is None:
        reason = ResultReason.TIE
        if state.rules.secondary_tiebreak == "damage_dealt":
            winner = leader((a.damage_dealt, b.damage_dealt))
            if winner is not None:
                reason = ResultReason.TIEBREAK_DAMAGE
    return MatchResult(winner, reason, state.turn, hp)


def result(state: MatchState) -> MatchResult | None:
    """The outcome, or None while the match is running."""
    return state.outcome


def forfeit(state: MatchState, sides: Collection[Side], reason: str) -> MatchState:
    """End the match because ``sides`` forfeited (R22). The runner decides when.

    ``reason`` (for example ``"3_crashes"``) is kept as the result's ``detail``.

    Raises:
        TypeError: If a side is not a :class:`Side` or ``reason`` is not a string.
        MatchOverError: If the match has already ended.
        ValueError: If ``sides`` is empty.
    """
    chosen = tuple(sides)
    bad = [s for s in chosen if not isinstance(s, Side)]
    if bad:
        raise TypeError(f"forfeit sides must be Side members, got {bad!r}")
    if not isinstance(reason, str):
        raise TypeError(f"forfeit reason must be a string, got {type(reason).__name__}")
    if state.outcome is not None:
        raise MatchOverError("cannot forfeit a match that has already ended")
    losers = set(chosen)
    if not losers:
        raise ValueError("forfeit needs at least one side")
    a, b = state.gladiators
    hp = (a.hp, b.hp)
    if len(losers) == 2:
        outcome = MatchResult(None, ResultReason.DOUBLE_FORFEIT, state.turn, hp, reason)
    else:
        (loser,) = losers
        outcome = MatchResult(loser.other(), ResultReason.FORFEIT, state.turn, hp, reason)
    new = state.copy()
    new.outcome = outcome
    return new
