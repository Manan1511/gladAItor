"""Game state: plain dataclasses, cheap to copy, exact JSON round-trip, no floats.

Every cooldown and effect is an absolute turn number (R12), so nothing is ever decremented.
The burning rings are derived from ``turn`` and are not stored.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import _json
from .actions import Action, parse_action
from .config import Rules
from .errors import InvalidStateError
from .geometry import in_bounds
from .result import MatchResult, ResultReason, decide
from .rng import Pcg32
from .types import GiftKind, JSONObject, Loadout, Pos, Side, parse_loadout


@dataclass(slots=True)
class Gladiator:
    """One fighter.

    Absolute-turn fields follow R12: ready iff ``T >= *_ready_turn``, active iff
    ``T <= *_until``.
    """

    side: Side
    loadout: Loadout
    pos: Pos
    hp: int
    max_hp: int
    guard_streak: int = 0
    special_ready_turn: int = 1
    attack_ready_turn: int = 1
    helmet_absorb: int = 0
    helmet_until: int = 0
    laurel_until: int = 0
    damage_dealt: int = 0
    last_action: Action | None = None

    def copy(self) -> Gladiator:
        """Shallow copy. Every field is immutable, so this is a full copy."""
        return Gladiator(
            self.side,
            self.loadout,
            self.pos,
            self.hp,
            self.max_hp,
            self.guard_streak,
            self.special_ready_turn,
            self.attack_ready_turn,
            self.helmet_absorb,
            self.helmet_until,
            self.laurel_until,
            self.damage_dealt,
            self.last_action,
        )

    @property
    def alive(self) -> bool:
        """HP above zero."""
        return self.hp > 0

    def helmet_active(self, turn: int) -> bool:
        """Whether the helmet still absorbs damage on ``turn``."""
        return self.helmet_absorb > 0 and turn <= self.helmet_until

    def laurel_active(self, turn: int) -> bool:
        """Whether the laurel's damage bonus applies on ``turn``."""
        return turn <= self.laurel_until

    def to_json(self) -> JSONObject:
        """Encode every field."""
        return {
            "side": self.side.name,
            "loadout": self.loadout.to_json(),
            "pos": self.pos.to_json(),
            "hp": self.hp,
            "max_hp": self.max_hp,
            "guard_streak": self.guard_streak,
            "special_ready_turn": self.special_ready_turn,
            "attack_ready_turn": self.attack_ready_turn,
            "helmet_absorb": self.helmet_absorb,
            "helmet_until": self.helmet_until,
            "laurel_until": self.laurel_until,
            "damage_dealt": self.damage_dealt,
            "last_action": None if self.last_action is None else self.last_action.to_json(),
        }

    @classmethod
    def from_json(cls, raw: object) -> Gladiator:
        """Decode the output of :meth:`to_json`."""
        obj = _json.as_object(raw, "gladiator")
        return cls(
            side=_json.get_enum(obj, "side", Side.__getitem__),
            loadout=_decode_loadout(obj.get("loadout")),
            pos=_json.get_pos(obj, "pos"),
            hp=_json.get_int(obj, "hp"),
            max_hp=_json.get_int(obj, "max_hp"),
            guard_streak=_json.get_int(obj, "guard_streak"),
            special_ready_turn=_json.get_int(obj, "special_ready_turn"),
            attack_ready_turn=_json.get_int(obj, "attack_ready_turn"),
            helmet_absorb=_json.get_int(obj, "helmet_absorb"),
            helmet_until=_json.get_int(obj, "helmet_until"),
            laurel_until=_json.get_int(obj, "laurel_until"),
            damage_dealt=_json.get_int(obj, "damage_dealt"),
            last_action=_json.get_optional(obj, "last_action", _decode_action),
        )


@dataclass(frozen=True, slots=True)
class Gift:
    """A gift lying on the floor."""

    kind: GiftKind
    pos: Pos

    def to_json(self) -> JSONObject:
        """Encode as ``{"kind", "pos"}``."""
        return {"kind": self.kind.value, "pos": self.pos.to_json()}

    @classmethod
    def from_json(cls, raw: object) -> Gift:
        """Decode the output of :meth:`to_json`."""
        obj = _json.as_object(raw, "gift")
        return cls(_json.get_enum(obj, "kind", GiftKind), _json.get_pos(obj, "pos"))


@dataclass(frozen=True, slots=True)
class IncomingGift:
    """An announced gift that lands while resolving turn ``lands_on``."""

    kind: GiftKind
    pos: Pos
    lands_on: int

    def to_json(self) -> JSONObject:
        """Encode as ``{"kind", "pos", "lands_on"}``."""
        return {"kind": self.kind.value, "pos": self.pos.to_json(), "lands_on": self.lands_on}

    @classmethod
    def from_json(cls, raw: object) -> IncomingGift:
        """Decode the output of :meth:`to_json`."""
        obj = _json.as_object(raw, "incoming gift")
        return cls(
            _json.get_enum(obj, "kind", GiftKind),
            _json.get_pos(obj, "pos"),
            _json.get_int(obj, "lands_on"),
        )


@dataclass(slots=True)
class MatchState:
    """Everything needed to continue a match. ``turn`` counts turns already resolved."""

    rules: Rules
    seed: int
    turn: int
    gladiators: tuple[Gladiator, Gladiator]
    rng: Pcg32
    floor_gift: Gift | None = None
    incoming_gift: IncomingGift | None = None
    outcome: MatchResult | None = None

    def __post_init__(self) -> None:
        """Reject an invalid state at construction."""
        self.validate()

    def validate(self) -> None:
        """Check the invariants every state must satisfy.

        Runs on construction and at the start of every ``step``, so a state changed in place
        (it is a mutable dataclass for speed) cannot be played if the change broke it.
        Prefer ``dataclasses.replace``, which checks immediately.

        Raises:
            InvalidStateError: Describing the first broken invariant.
        """
        a, b = self.gladiators
        if a.side is not Side.A or b.side is not Side.B:
            raise InvalidStateError("gladiators must be ordered (A, B)")
        if a.pos == b.pos:
            raise InvalidStateError("gladiators cannot share a tile")
        if not 0 <= self.turn <= self.rules.max_turns:
            raise InvalidStateError(f"turn must be in [0, {self.rules.max_turns}]")
        for glad in self.gladiators:
            self._check_gladiator(glad)
        self._check_outcome()
        for gift in (self.floor_gift, self.incoming_gift):
            if gift is not None and not in_bounds(gift.pos, self.rules.board_size):
                raise InvalidStateError(f"gift at {gift.pos} is off the board")

    def _check_outcome(self) -> None:
        """A running state must have a legal next turn. Forfeits may end it early."""
        a, b = self.gladiators
        hp = (a.hp, b.hp)
        terminal = not a.alive or not b.alive or self.turn == self.rules.max_turns
        outcome = self.outcome
        if outcome is None:
            if terminal:
                raise InvalidStateError("a knockout or turn limit requires an outcome")
            return
        if outcome.turn != self.turn or outcome.hp != hp:
            raise InvalidStateError("outcome turn or HP disagrees with the state")
        if outcome.reason in (ResultReason.FORFEIT, ResultReason.DOUBLE_FORFEIT):
            single = outcome.reason is ResultReason.FORFEIT
            if terminal or single != (outcome.winner is not None):
                raise InvalidStateError("invalid forfeit outcome")
            return
        if self.turn == 0 or not terminal:
            raise InvalidStateError("match ended before a knockout or the turn limit")
        # Start-of-turn HP is absent from a snapshot. Only replay verification can
        # establish which side led before a double knockout. A tie or damage
        # tiebreak requires equal starting HP, so the equal final pair works below.
        if hp == (0, 0) and outcome.reason is ResultReason.DOUBLE_KNOCKOUT:
            if outcome.winner is None or outcome.detail is not None:
                raise InvalidStateError("invalid double knockout outcome")
        elif outcome != decide(self, hp):
            raise InvalidStateError("outcome disagrees with the win rules")

    def _check_gladiator(self, glad: Gladiator) -> None:
        # Decoded states (replays, observations) reach the phases, which assume these hold.
        rules, side = self.rules, glad.side.name
        if not in_bounds(glad.pos, rules.board_size):
            raise InvalidStateError(f"gladiator {side} at {glad.pos} is off the board")
        if glad.max_hp != rules.max_hp(glad.loadout):
            raise InvalidStateError(
                f"gladiator {side} max_hp {glad.max_hp} != {rules.max_hp(glad.loadout)} "
                "for its loadout"
            )
        if not 0 <= glad.hp <= glad.max_hp:
            raise InvalidStateError(f"gladiator {side} hp {glad.hp} not in [0, {glad.max_hp}]")
        if not 0 <= glad.helmet_absorb <= rules.helmet_absorb:
            raise InvalidStateError(
                f"gladiator {side} helmet_absorb {glad.helmet_absorb} not in "
                f"[0, {rules.helmet_absorb}]"
            )
        if min(glad.guard_streak, glad.damage_dealt) < 0:
            raise InvalidStateError(f"gladiator {side} counters must be >= 0")
        # Absorb left means the helmet is still running: it is cleared at the end of
        # turn ``helmet_until``, so that turn cannot have passed yet.
        if glad.helmet_absorb > 0 and glad.helmet_until <= self.turn:
            raise InvalidStateError(
                f"gladiator {side} helmet has {glad.helmet_absorb} absorb left but expired "
                f"on turn {glad.helmet_until}"
            )

    def glad(self, side: Side) -> Gladiator:
        """The gladiator playing ``side``."""
        return self.gladiators[side]

    def copy(self) -> MatchState:
        """Independent copy. ``rules``, gifts and the outcome are immutable and shared.

        Skips ``__post_init__``: a copy of a valid state is valid, and ``step`` copies on
        every turn.
        """
        a, b = self.gladiators
        new = object.__new__(MatchState)
        new.rules = self.rules
        new.seed = self.seed
        new.turn = self.turn
        new.gladiators = (a.copy(), b.copy())
        new.rng = self.rng.copy()
        new.floor_gift = self.floor_gift
        new.incoming_gift = self.incoming_gift
        new.outcome = self.outcome
        return new

    def to_json(self) -> JSONObject:
        """Encode the full state. ``rules`` are stored once per replay, not per state."""
        return {
            "seed": self.seed,
            "turn": self.turn,
            "gladiators": [g.to_json() for g in self.gladiators],
            "rng": self.rng.to_json(),
            "floor_gift": None if self.floor_gift is None else self.floor_gift.to_json(),
            "incoming_gift": (None if self.incoming_gift is None else self.incoming_gift.to_json()),
            "outcome": None if self.outcome is None else self.outcome.to_json(),
        }

    @classmethod
    def from_json(cls, raw: object, rules: Rules) -> MatchState:
        """Decode the output of :meth:`to_json` under ``rules``.

        Raises:
            InvalidStateError: If ``raw`` does not describe a valid state.
        """
        obj = _json.as_object(raw, "state")
        glads = obj.get("gladiators")
        if not isinstance(glads, list) or len(glads) != 2:
            raise InvalidStateError("'gladiators' must be a list of two gladiators")
        return cls(
            rules=rules,
            seed=_json.get_int(obj, "seed"),
            turn=_json.get_int(obj, "turn"),
            gladiators=(Gladiator.from_json(glads[0]), Gladiator.from_json(glads[1])),
            rng=Pcg32.from_json(obj.get("rng")),
            floor_gift=_json.get_optional(obj, "floor_gift", Gift.from_json),
            incoming_gift=_json.get_optional(obj, "incoming_gift", IncomingGift.from_json),
            outcome=_json.get_optional(obj, "outcome", MatchResult.from_json),
        )


def _decode_loadout(raw: object) -> Loadout:
    try:
        return parse_loadout(raw)
    except ValueError as exc:
        raise InvalidStateError(str(exc)) from exc


def _decode_action(raw: object) -> Action:
    action = parse_action(raw)
    if action is None:
        raise InvalidStateError(f"invalid action {raw!r}")
    return action
