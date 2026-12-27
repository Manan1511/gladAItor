"""One-turn lookahead for the careful bot under the default rules."""

from typing import NamedTuple

import gladaitor_engine as ge


class PayoffMatrix(NamedTuple):
    """Rows are our actions, columns are the enemy's actions."""

    ours: tuple[ge.Action, ...]
    theirs: tuple[ge.Action, ...]
    scores: list[list[int]]


def payoff_matrix(observation: ge.JSONObject) -> PayoffMatrix:
    """Score each legal action pair by our remaining HP minus the enemy's."""
    state = ge.state_from_observation(observation)
    you = observation["you"]
    assert isinstance(you, dict) and isinstance(you["side"], str)
    side = ge.Side[you["side"]]
    enemy = side.other()
    ours = ge.legal_moves(state, side)
    theirs = ge.legal_moves(state, enemy)
    scores = []
    for move in ours:
        row = []
        for reply in theirs:
            a, b = (move, reply) if side == ge.Side.A else (reply, move)
            after = ge.step(state, a, b).state
            row.append(after.glad(side).hp - after.glad(enemy).hp)
        scores.append(row)
    return PayoffMatrix(ours, theirs, scores)
