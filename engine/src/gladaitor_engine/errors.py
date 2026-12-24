"""Exception hierarchy.

These signal programmer or contract errors. None of them is ever raised because of a bot's
action: malformed or not-legal-now actions degrade to ``wait`` instead.
"""


class GladaitorError(Exception):
    """Base class for every error the engine raises."""


class InvalidLoadoutError(GladaitorError, ValueError):
    """A loadout is not one of the allowed weapon and shield combinations."""


class InvalidRulesError(GladaitorError, ValueError):
    """A ``Rules`` object holds values the engine cannot play with."""


class MatchOverError(GladaitorError):
    """``step`` or ``forfeit`` was called on a match that has already ended."""


class InvalidStateError(GladaitorError, ValueError):
    """JSON passed to a ``from_json`` decoder does not describe a valid object."""


class ReplayMismatchError(GladaitorError):
    """Re-simulating a replay produced something different from what it recorded."""

    def __init__(self, turn: int, path: str, expected: object, actual: object) -> None:
        """Record where the first difference was found."""
        self.turn = turn
        self.path = path
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"replay mismatch at turn {turn}, {path}: expected {expected!r}, got {actual!r}"
        )


class RulesMismatchError(GladaitorError):
    """An observation or replay was produced under different rules (``rules_hash`` differs)."""


class BotLoadError(GladaitorError):
    """A bot folder or bot name could not be turned into a bot."""
