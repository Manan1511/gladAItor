"""A trained-model hybrid that uses spear reach and spacing."""

from gladaitor_kit.tactical_hybrid import TacticalHybrid

_BOT = TacticalHybrid("spacing")
LOADOUT = _BOT.loadout


def act(observation):
    """Choose a spacing-oriented action."""
    return _BOT.act(observation)
