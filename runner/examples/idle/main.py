"""Trusted passive opponent."""

LOADOUT = {"weapon": "gladius", "shield": "parma"}


def act(observation):
    """Always wait."""
    return {"type": "wait"}
