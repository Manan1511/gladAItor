"""A trained-model hybrid that closes distance with an axe."""

from gladaitor_kit.tactical_hybrid import TacticalHybrid

_BOT = TacticalHybrid("pressure")
LOADOUT = _BOT.loadout


def act(observation):
    """Choose a pressure-oriented action."""
    return _BOT.act(observation)
