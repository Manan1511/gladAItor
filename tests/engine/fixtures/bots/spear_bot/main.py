"""Fixture bot: always plays the first legal move. Imports a helper beside it."""

from helpers import first_legal

LOADOUT = {"weapon": "spear", "shield": "scutum"}


def act(observation):
    return first_legal(observation)
