"""A small GladAItor bot: attack when close and close distance when safe."""

LOADOUT = {"weapon": "gladius", "shield": "parma"}
DELTAS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}


def act(observation):
    """Choose an attack when adjacent; otherwise take a legal step toward the rival."""
    me, enemy = observation["you"], observation["enemy"]
    (x, y), (ex, ey) = me["pos"], enemy["pos"]
    legal = observation["legal_moves"]
    gap = abs(x - ex) + abs(y - ey)
    if gap == 1 and {"type": "attack"} in legal:
        return {"type": "attack"}

    for move in legal:
        if move["type"] == "move":
            dx, dy = DELTAS[move["dir"]]
            if abs(x + dx - ex) + abs(y + dy - ey) < gap:
                return move
    return {"type": "wait"}
