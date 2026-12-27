"""The hybrid baseline: the careful bot plus a model that predicts the opponent.

Each turn it builds the careful bot's payoff matrix, then forms a belief about the enemy's
move by mixing three sources:

- the careful bot's equilibrium mix for the enemy (what a perfect opponent would play),
- the opponent model's prediction from the current observation, and
- this match's own counts of what the enemy has done (its habits).

It plays the best reply to that belief. Against a predictable bot the belief sharpens and
the reply punishes the habit. Against an unpredictable one the belief stays close to the
equilibrium, so the bot plays like the careful bot. A move whose payoff against the
equilibrium falls far below the equilibrium value is never chosen, which caps how much a
wrong prediction can cost.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

import gladaitor_engine as ge

from .board import Observation, as_observation
from .careful import (
    DEFAULT_WEIGHTS,
    REGRET_ITERATIONS,
    Weights,
    move_json,
    payoff_matrix,
    regret_matching,
)
from .oppmodel import ACTION_KEYS, OpponentModel, action_index, pretrained

MODEL_SHARE: Final = 0.45
"""Belief weight of the opponent model."""
HABIT_SHARE: Final = 0.25
"""Belief weight of this match's counts (the rest goes to the equilibrium mix)."""
SAFETY_MARGIN: Final = 6.0
"""Largest loss against the equilibrium, in score points, a reply may accept."""


class HybridBot:
    """The hybrid baseline as an in-process bot (``loadout`` plus ``act``)."""

    def __init__(
        self,
        loadout: Mapping[str, str] | None = None,
        *,
        model: OpponentModel | None = None,
        weights: Weights = DEFAULT_WEIGHTS,
        iterations: int = REGRET_ITERATIONS,
        rules: ge.Rules = ge.DEFAULT_RULES,
    ) -> None:
        """Create the bot; ``model`` defaults to the kit's pre-trained predictor.

        ``rules`` are the rules of the matches it will play (the competition's by default).
        """
        self.loadout: dict[str, str] = dict(loadout or {"weapon": "gladius", "shield": "parma"})
        ge.parse_loadout(dict(self.loadout))
        self.model = model if model is not None else pretrained()
        self._weights, self._iterations, self._rules = weights, iterations, rules
        self._habits = [1.0] * len(ACTION_KEYS)
        self._seen_turn = 0

    def belief(
        self,
        observation: Mapping[str, object],
        equilibrium: Sequence[float],
        theirs: Sequence[ge.Action],
    ) -> list[float]:
        """The predicted distribution over the enemy's legal moves ``theirs``."""
        obs = as_observation(observation)
        self._observe_habit(obs)
        predicted = self.model.predict(observation)
        total_habit = sum(self._habits)
        belief = []
        for action, eq in zip(theirs, equilibrium, strict=True):
            index = action_index(action.to_json())
            belief.append(
                (1 - MODEL_SHARE - HABIT_SHARE) * eq
                + MODEL_SHARE * predicted[index]
                + HABIT_SHARE * self._habits[index] / total_habit
            )
        total = sum(belief)
        return [b / total for b in belief]

    def _observe_habit(self, obs: Observation) -> None:
        turn = obs["turn"]
        if turn <= self._seen_turn or turn == 1:
            self._habits = [1.0] * len(ACTION_KEYS)  # a new match
        last = obs["enemy"]["last_action"]
        if turn > 1 and last is not None:
            self._habits[action_index(last)] += 1.0
        self._seen_turn = turn

    def act(self, observation: Observation | Mapping[str, object]) -> dict[str, str]:
        """Choose this turn's action."""
        matrix = payoff_matrix(observation, self._weights, self._rules)
        ours_mix, theirs_mix = regret_matching(matrix.scores, self._iterations)
        belief = self.belief(observation, theirs_mix, matrix.theirs)
        value = sum(
            p * sum(s * q for s, q in zip(row, theirs_mix, strict=True))
            for p, row in zip(ours_mix, matrix.scores, strict=True)
        )
        best_index, best_score = 0, float("-inf")
        for i, row in enumerate(matrix.scores):
            against_eq = sum(s * q for s, q in zip(row, theirs_mix, strict=True))
            if against_eq < value - SAFETY_MARGIN:
                continue
            expected = sum(s * b for s, b in zip(row, belief, strict=True))
            if expected > best_score:
                best_index, best_score = i, expected
        return move_json(matrix.ours[best_index])
