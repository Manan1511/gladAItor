"""A GladAItor hybrid bot: careful look-ahead plus a trained opponent model."""

from pathlib import Path

from gladaitor_kit.baseline import HybridBot
from gladaitor_kit.oppmodel import OpponentModel

LOADOUT = {"weapon": "gladius", "shield": "parma"}
_BOT = HybridBot(LOADOUT, model=OpponentModel.load(Path(__file__).with_name("model.json")))


def act(observation):
    """Reply to what the model and this match's habits say the rival may do."""
    return _BOT.act(observation)
