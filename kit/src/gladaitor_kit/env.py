"""A Gymnasium environment around the engine, for training with common RL libraries.

Install the extra first: ``pip install gladaitor-kit[gym]``.

The agent plays side A or B against an in-process opponent (any bot object: a house style,
the careful bot or your own). Observations are the kit's feature vector (see
:func:`gladaitor_kit.oppmodel.features`); actions are indices into
:data:`gladaitor_engine.ALL_ACTIONS`. An illegal action becomes ``wait``, as in a real
match, and ``info["action_mask"]`` marks the legal ones for masked policies.

Reward is the change in HP difference each turn, divided by 100, plus ``+1`` for a win and
``-1`` for a loss at the end. Ties end with ``0``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

import gladaitor_engine as ge

from .house import HouseBot
from .oppmodel import FEATURE_COUNT, features

try:
    import gymnasium as gym
    import numpy as np
    from gymnasium import spaces
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "the Gymnasium wrapper needs the gym extra: pip install 'gladaitor-kit[gym]'"
    ) from exc

DEFAULT_LOADOUT: Final = {"weapon": "gladius", "shield": "parma"}
OpponentFactory = Callable[[], ge.Bot]


class GladaitorEnv(gym.Env[Any, Any]):
    """One gladiator against an opponent bot, one engine turn per ``step``."""

    metadata: Final = {"render_modes": ["ansi"]}  # type: ignore[misc]

    def __init__(
        self,
        opponent: OpponentFactory | None = None,
        *,
        loadout: dict[str, str] | None = None,
        side: str = "A",
        rules: ge.Rules = ge.DEFAULT_RULES,
        render_mode: str | None = None,
    ) -> None:
        """Create the environment.

        Args:
            opponent: Builds a fresh opponent bot for each episode. Defaults to the house
                ``plain`` style.
            loadout: The agent's loadout JSON.
            side: ``"A"`` or ``"B"``, the side the agent plays.
            rules: Engine rules.
            render_mode: ``None`` or ``"ansi"``.
        """
        super().__init__()
        self._opponent_factory = opponent or (lambda: HouseBot("plain"))
        self._loadout = ge.parse_loadout(dict(loadout or DEFAULT_LOADOUT))
        self._side = ge.Side[side]
        self._rules = rules
        if render_mode not in (None, "ansi"):
            raise ValueError("render_mode must be None or 'ansi'")
        self.render_mode = render_mode
        self.observation_space = spaces.Box(-2.0, 2.0, shape=(FEATURE_COUNT,), dtype=np.float32)
        self.action_space = spaces.Discrete(len(ge.ALL_ACTIONS))
        self._state: ge.MatchState | None = None
        self._opponent: ge.Bot | None = None

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[Any, dict[str, Any]]:
        """Start a new match. ``seed`` fixes the arena (gift draws); else one is drawn."""
        super().reset(seed=seed)
        match_seed = int(self.np_random.integers(0, 2**63 - 1)) if seed is None else seed
        self._opponent = self._opponent_factory()
        theirs = ge.parse_loadout(dict(self._opponent.loadout))
        a, b = (self._loadout, theirs) if self._side is ge.Side.A else (theirs, self._loadout)
        self._state = ge.new_match(a, b, match_seed, rules=self._rules)
        return self._observe()

    def step(self, action: int) -> tuple[Any, float, bool, bool, dict[str, Any]]:
        """Play one turn with ``action`` (an index into ``ALL_ACTIONS``)."""
        state, opponent = self._require()
        if not 0 <= int(action) < len(ge.ALL_ACTIONS):
            raise ValueError(f"action must be in [0, {len(ge.ALL_ACTIONS)})")
        mine = ge.ALL_ACTIONS[int(action)]
        reply = ge.parse_action(opponent.act(ge.observation(state, self._side.other())))
        theirs = reply if reply is not None else ge.ALL_ACTIONS[-1]
        moves = (mine, theirs) if self._side is ge.Side.A else (theirs, mine)
        before = self._margin(state)
        after = ge.step(state, *moves).state
        self._state = after
        reward = (self._margin(after) - before) / 100
        outcome = after.outcome
        terminated = outcome is not None
        if outcome is not None and outcome.winner is not None:
            reward += 1.0 if outcome.winner is self._side else -1.0
        observation, info = self._observe()
        return observation, reward, terminated, False, info

    def render(self) -> str | None:
        """A one-line text summary of the match (``render_mode="ansi"``)."""
        if self.render_mode != "ansi" or self._state is None:
            return None
        a, b = self._state.gladiators
        return (
            f"turn {self._state.turn}: A {a.pos.x},{a.pos.y} {a.hp}hp | "
            f"B {b.pos.x},{b.pos.y} {b.hp}hp"
        )

    @property
    def state(self) -> ge.MatchState | None:
        """The current engine state, for debugging and custom rewards."""
        return self._state

    def _require(self) -> tuple[ge.MatchState, ge.Bot]:
        if self._state is None or self._opponent is None:
            raise RuntimeError("call reset() before step()")
        if self._state.outcome is not None:
            raise RuntimeError("the match is over: call reset()")
        return self._state, self._opponent

    def _margin(self, state: ge.MatchState) -> int:
        return state.glad(self._side).hp - state.glad(self._side.other()).hp

    def _observe(self) -> tuple[Any, dict[str, Any]]:
        state = self._state
        assert state is not None
        obs = ge.observation(state, self._side)
        legal = set(ge.legal_moves(state, self._side)) if state.outcome is None else set()
        mask = np.array([a in legal for a in ge.ALL_ACTIONS], dtype=np.int8)
        info = {"action_mask": mask, "turn": state.turn}
        return np.asarray(features(obs), dtype=np.float32), info
