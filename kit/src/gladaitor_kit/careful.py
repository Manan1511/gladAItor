"""The careful bot: one-turn look-ahead plus regret matching.

Each turn the bot rebuilds the match from its observation, plays every pair of legal moves
one turn ahead with the engine's own ``step`` (at most 8 x 8 = 64 pairs), scores each result
and treats the turn as a simultaneous-move game. Regret matching finds an approximately
optimal mixed strategy, and the bot samples its move from it so it cannot be read.

Sampling uses a private generator seeded from the observation itself, so a match replays
exactly from its seed while two different positions still get independent draws.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, NamedTuple

import gladaitor_engine as ge

from .board import Observation, as_observation

WIN_SCORE: Final = 1000.0
"""Score of a knockout or decided match: far above any HP swing within one turn."""
REGRET_ITERATIONS: Final = 120


class PayoffMatrix(NamedTuple):
    """Rows are our actions, columns are the enemy's actions, scores are ours."""

    ours: tuple[ge.Action, ...]
    theirs: tuple[ge.Action, ...]
    scores: list[list[float]]


@dataclass(frozen=True, slots=True)
class Weights:
    """How the careful bot values a position beyond the HP difference.

    The defaults are small next to one hit (8 to 24 HP), so they only break near-ties: keep
    out of the fire, keep the centre, value gift effects and stay ready to strike.
    """

    fire: float = 6.0
    """Per step outside the safe zone."""
    centre: float = 0.3
    """Per step from the centre once the fire has started."""
    helmet: float = 0.6
    """Per point of helmet absorption left."""
    laurel: float = 2.0
    """Per laurel turn left."""
    gift: float = 0.5
    """Per step closer to the gift than the enemy."""
    ready: float = 1.0
    """For having the special ready."""
    threat: float = 0.4
    """Per HP of damage this side could deal next turn from where it stands."""


DEFAULT_WEIGHTS: Final = Weights()


def evaluate(state: ge.MatchState, side: ge.Side, weights: Weights = DEFAULT_WEIGHTS) -> float:
    """Score ``state`` for ``side``: HP difference plus small positional terms."""
    outcome = state.outcome
    if outcome is not None:
        winner = outcome.winner
        if winner is None:
            return 0.0
        return WIN_SCORE if winner is side else -WIN_SCORE
    return _side_value(state, side, weights) - _side_value(state, side.other(), weights)


def burning_rings(turn: int, rules: ge.Rules) -> int:
    """Outer rings burning on ``turn`` (rule R20). The centre tile never burns."""
    if turn < rules.fire_start_turn:
        return 0
    lit = (turn - rules.fire_start_turn) // rules.fire_ring_interval + 1
    return min(lit, rules.board_size // 2)


def _side_value(state: ge.MatchState, side: ge.Side, weights: Weights) -> float:
    me = state.glad(side)
    board = state.rules.board_size
    # ``state.turn`` has resolved; the fire that matters next is the next turn's.
    rings = burning_rings(state.turn + 1, state.rules)
    low, high = rings, board - 1 - rings
    off = sum(max(low - c, 0, c - high) for c in (me.pos.x, me.pos.y))
    value = float(me.hp) - weights.fire * off
    if rings or state.turn >= state.rules.fire_start_turn - 5:
        middle = board // 2
        value -= weights.centre * (abs(me.pos.x - middle) + abs(me.pos.y - middle))
    if me.helmet_absorb and me.helmet_until > state.turn:
        value += weights.helmet * me.helmet_absorb
    value += weights.laurel * max(0, me.laurel_until - state.turn)
    if me.special_ready_turn <= state.turn + 1 and me.loadout.weapon is not ge.Weapon.AXE:
        value += weights.ready
    enemy = state.glad(side.other())
    value += weights.threat * _threat(state, me, enemy)
    gift = state.floor_gift
    if gift is not None:
        mine = abs(me.pos.x - gift.pos.x) + abs(me.pos.y - gift.pos.y)
        theirs = abs(enemy.pos.x - gift.pos.x) + abs(enemy.pos.y - gift.pos.y)
        value += weights.gift * (theirs - mine) / 2
    return value


def _threat(state: ge.MatchState, me: ge.Gladiator, enemy: ge.Gladiator) -> float:
    """Damage ``me`` could deal on the next turn if ``enemy`` stood still and did not guard."""
    rules, turn = state.rules, state.turn + 1
    gap = abs(me.pos.x - enemy.pos.x) + abs(me.pos.y - enemy.pos.y)
    straight = me.pos.x == enemy.pos.x or me.pos.y == enemy.pos.y
    weapon = me.loadout.weapon
    if weapon is ge.Weapon.SPEAR:
        hit = rules.spear_damage if straight and 1 <= gap <= rules.spear_reach else 0
    elif weapon is ge.Weapon.AXE:
        hit = rules.axe_damage if gap == 1 else 0
    else:
        lunge = gap == 2 and me.special_ready_turn <= turn
        hit = rules.gladius_damage if gap == 1 or lunge else 0
    if hit and weapon is not ge.Weapon.GLADIUS and me.attack_ready_turn > turn:
        return 0.0
    return float(hit)


def payoff_matrix(
    observation: Mapping[str, object],
    weights: Weights = DEFAULT_WEIGHTS,
    rules: ge.Rules = ge.DEFAULT_RULES,
) -> PayoffMatrix:
    """Score each legal action pair one turn ahead from the observing side's view.

    ``rules`` must be the match's rules: the engine rejects an observation whose rules hash
    differs.
    """
    state = ge.state_from_observation(observation, rules=rules)  # type: ignore[arg-type]
    side = ge.Side[as_observation(observation)["you"]["side"]]
    enemy = side.other()
    ours = ge.legal_moves(state, side)
    theirs = ge.legal_moves(state, enemy)
    scores: list[list[float]] = []
    for move in ours:
        row = []
        for reply in theirs:
            a, b = (move, reply) if side is ge.Side.A else (reply, move)
            row.append(evaluate(ge.step(state, a, b).state, side, weights))
        scores.append(row)
    return PayoffMatrix(ours, theirs, scores)


def regret_matching(
    scores: Sequence[Sequence[float]], iterations: int = REGRET_ITERATIONS
) -> tuple[list[float], list[float]]:
    """Approximate equilibrium mixes of a zero-sum matrix game by regret matching.

    Both players update together from uniform play; the average strategies converge to an
    equilibrium. Returns ``(row_mix, column_mix)``.
    """
    rows, cols = len(scores), len(scores[0])
    regret_r, regret_c = [0.0] * rows, [0.0] * cols
    total_r, total_c = [0.0] * rows, [0.0] * cols
    for _ in range(iterations):
        mix_r, mix_c = _positive_mix(regret_r), _positive_mix(regret_c)
        for i in range(rows):
            total_r[i] += mix_r[i]
        for j in range(cols):
            total_c[j] += mix_c[j]
        row_values = [sum(s * q for s, q in zip(row, mix_c, strict=True)) for row in scores]
        col_values = [-sum(scores[i][j] * mix_r[i] for i in range(rows)) for j in range(cols)]
        expected_r = sum(v * p for v, p in zip(row_values, mix_r, strict=True))
        expected_c = sum(v * q for v, q in zip(col_values, mix_c, strict=True))
        for i in range(rows):
            regret_r[i] += row_values[i] - expected_r
        for j in range(cols):
            regret_c[j] += col_values[j] - expected_c
    return _normalised(total_r), _normalised(total_c)


def _positive_mix(regrets: Sequence[float]) -> list[float]:
    positive = [max(r, 0.0) for r in regrets]
    total = sum(positive)
    if total <= 0:
        return [1.0 / len(regrets)] * len(regrets)
    return [p / total for p in positive]


def _normalised(weights: Sequence[float]) -> list[float]:
    total = sum(weights)
    return [w / total for w in weights]


def observation_seed(observation: Mapping[str, object], salt: int = 0) -> int:
    """A stable 64-bit seed from the observation, independent of hash randomisation."""
    canonical = json.dumps(observation, sort_keys=True, separators=(",", ":"))
    digest = hashlib.blake2b(f"{salt}:{canonical}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def move_json(action: ge.Action) -> dict[str, str]:
    """An engine action as the plain ``{"type": ..., "dir": ...}`` dict bots return."""
    return {key: value for key, value in action.to_json().items() if isinstance(value, str)}


def sample(actions: Sequence[ge.Action], mix: Sequence[float], rng: random.Random) -> ge.Action:
    """Draw one action from a mixed strategy, ignoring negligible weights."""
    kept = [(a, p) for a, p in zip(actions, mix, strict=True) if p >= 0.01]
    return rng.choices([a for a, _ in kept], weights=[p for _, p in kept])[0]


class CarefulBot:
    """The careful bot as an in-process bot object (``loadout`` plus ``act``)."""

    def __init__(
        self,
        loadout: Mapping[str, str] | None = None,
        *,
        salt: int = 0,
        weights: Weights = DEFAULT_WEIGHTS,
        iterations: int = REGRET_ITERATIONS,
        rules: ge.Rules = ge.DEFAULT_RULES,
    ) -> None:
        """Create a careful bot; ``salt`` gives otherwise identical bots different draws.

        ``rules`` are the rules of the matches it will play (the competition's by default).
        """
        self.loadout: dict[str, str] = dict(loadout or {"weapon": "gladius", "shield": "parma"})
        ge.parse_loadout(dict(self.loadout))
        self._salt, self._weights, self._iterations = salt, weights, iterations
        self._rules = rules

    def mixed_strategy(self, observation: Mapping[str, object]) -> tuple[PayoffMatrix, list[float]]:
        """The payoff matrix and this bot's mix over its legal moves."""
        matrix = payoff_matrix(observation, self._weights, self._rules)
        mix, _ = regret_matching(matrix.scores, self._iterations)
        return matrix, mix

    def act(self, observation: Observation | Mapping[str, object]) -> dict[str, str]:
        """Choose this turn's action."""
        matrix, mix = self.mixed_strategy(observation)
        rng = random.Random(observation_seed(observation, self._salt))
        return move_json(sample(matrix.ours, mix, rng))
