"""A gladius bot that escapes fire and closes in for melee."""

from typing import TypedDict

LOADOUT = {"weapon": "gladius", "shield": "parma"}
DELTAS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
Position = tuple[int, int]
Action = dict[str, str]


class Fighter(TypedDict):
    """Only the position matters for this bot."""

    pos: list[int]


class Observation(TypedDict):
    """Fields used by this strategy."""

    you: Fighter
    enemy: Fighter
    board: dict[str, int]
    legal_moves: list[Action]


def distance(a: Position, b: Position) -> int:
    """Count orthogonal steps between two tiles."""
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def lunge_landing(start: Position, enemy: Position) -> Position:
    """At distance two, step vertically for a diagonal or vertical target."""
    x, y = start
    ex, ey = enemy
    if y != ey:
        return x, y + (1 if ey > y else -1)
    return x + (1 if ex > x else -1), y


def act(observation: Observation) -> Action:
    """Escape fire, attack, lunge, approach or wait, in that order."""
    x, y = observation["you"]["pos"]
    ex, ey = observation["enemy"]["pos"]
    enemy = (ex, ey)
    board = observation["board"]
    low, high = board["safe_min"], board["safe_max"]

    def fire_distance(pos: Position) -> int:
        # Count steps to safety on both axes, including at burning corners.
        return sum(max(low - coord, 0, coord - high) for coord in pos)

    legal = observation["legal_moves"]
    actions = {move["type"]: move for move in legal}
    steps: dict[Position, Action] = {}
    for move in legal:
        if move["type"] == "move":
            dx, dy = DELTAS[move["dir"]]
            target = (x + dx, y + dy)
            if target != enemy:
                steps[target] = move

    # Keep the engine's legal move order for ties.
    danger = fire_distance((x, y))
    if danger:
        for target, move in steps.items():
            if fire_distance(target) < danger:
                return move

    gap = distance((x, y), enemy)
    if gap == 1 and "attack" in actions:
        return actions["attack"]

    if gap == 2 and "special" in actions:
        landing = lunge_landing((x, y), enemy)
        if fire_distance(landing) == 0:
            return actions["special"]

    for target, move in steps.items():
        if fire_distance(target) == 0 and distance(target, enemy) < gap:
            return move
    return actions["wait"]
