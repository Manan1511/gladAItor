"""The careful bot: one-turn look-ahead plus regret matching (see gladaitor_kit.careful)."""

from gladaitor_kit.careful import CarefulBot

LOADOUT = {"weapon": "gladius", "shield": "parma"}
_BOT = CarefulBot(LOADOUT)


def act(observation):
    """Play the careful bot's mixed strategy for this turn."""
    return _BOT.act(observation)
