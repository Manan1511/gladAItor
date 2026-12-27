"""Trusted example of a malformed game action."""

LOADOUT = {"weapon": "axe"}


def act(observation):
    """Omit the required direction."""
    return {"type": "move"}
