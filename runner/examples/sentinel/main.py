"""Trusted demo bot that attacks from its starting tile."""

LOADOUT = {"weapon": "spear", "shield": "scutum"}


def act(observation):
    """Attack or guard when available."""
    for move in observation["legal_moves"]:
        if move["type"] in ("attack", "guard"):
            return move
    return {"type": "wait"}
