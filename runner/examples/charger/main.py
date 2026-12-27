"""Trusted demo bot that closes the distance with an axe."""

LOADOUT = {"weapon": "axe"}


def act(observation):
    """Approach along one axis, then attack when ready."""
    x, y = observation["you"]["pos"]
    u, v = observation["enemy"]["pos"]
    if abs(u - x) + abs(v - y) == 1:
        return {"type": "wait" if observation["you"]["attack_ready_in"] else "attack"}
    if x != u:
        return {"type": "move", "dir": "E" if u > x else "W"}
    return {"type": "move", "dir": "S" if v > y else "N"}
