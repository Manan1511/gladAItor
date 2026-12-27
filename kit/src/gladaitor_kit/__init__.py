"""GladAItor starter kit: everything a team gets at kickoff apart from the engine itself.

- :mod:`gladaitor_kit.house`: the house bot league (scripted styles, trick bots included).
- :mod:`gladaitor_kit.careful`: the careful bot (one-turn look-ahead plus regret matching).
- :mod:`gladaitor_kit.oppmodel` and :mod:`gladaitor_kit.baseline`: the opponent-move
  predictor and the hybrid baseline built on it.
- :mod:`gladaitor_kit.dataset`: recording games for training.
- :mod:`gladaitor_kit.balance`: the balance tool for rule changes.
- :mod:`gladaitor_kit.env`: the Gymnasium wrapper (``pip install gladaitor-kit[gym]``).

The ``gladaitor-kit`` command wraps all of these (``gladaitor-kit --help``).
"""

from typing import Final

__version__: Final = "0.1.0"

__all__ = ["__version__"]
