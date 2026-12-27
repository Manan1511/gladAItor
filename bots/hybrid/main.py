"""The hybrid baseline: careful look-ahead plus the kit's pre-trained opponent model."""

from gladaitor_kit.baseline import HybridBot

LOADOUT = {"weapon": "gladius", "shield": "parma"}
_BOT = HybridBot(LOADOUT)


def act(observation):
    """Reply to what the model and this match's habits say the enemy will do."""
    return _BOT.act(observation)
