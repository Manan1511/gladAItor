"""Controlled participant failure for provisional policy demonstrations."""

LOADOUT = {"weapon": "axe"}


def act(observation):
    """Crash even after a fresh process starts."""
    raise RuntimeError("demonstration crash")
