"""Hypothesis strategies: reachable states built by random play-outs."""

from __future__ import annotations

from hypothesis import strategies as st

from gladaitor_engine import ALL_ACTIONS, Action, MatchState, new_match, step
from gladaitor_engine.rng import MAX_SEED

from .builders import loadout

LOADOUT_SPECS = ("gladius+parma", "gladius+scutum", "spear+parma", "spear+scutum", "axe")

actions = st.sampled_from(ALL_ACTIONS)
seeds = st.integers(0, MAX_SEED - 1)


@st.composite
def states(draw: st.DrawFn, max_turns: int = 199) -> MatchState:
    """A state reached by random (often not-legal-now) actions from a random start."""
    s = new_match(
        loadout(draw(st.sampled_from(LOADOUT_SPECS))),
        loadout(draw(st.sampled_from(LOADOUT_SPECS))),
        draw(seeds),
    )
    rnd = draw(st.randoms(use_true_random=False))
    for _ in range(draw(st.integers(0, max_turns))):
        if s.outcome is not None:
            break
        s = step(s, rnd.choice(ALL_ACTIONS), rnd.choice(ALL_ACTIONS)).state
    return s


running_states = states().filter(lambda s: s.outcome is None)


def action_pairs() -> st.SearchStrategy[tuple[Action, Action]]:
    return st.tuples(actions, actions)
