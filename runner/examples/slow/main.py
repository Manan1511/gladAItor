"""Trusted example for testing a development timeout."""

import time

LOADOUT = {"weapon": "axe"}


def act(observation):
    """Miss short deadlines."""
    time.sleep(3)
    return {"type": "wait"}
