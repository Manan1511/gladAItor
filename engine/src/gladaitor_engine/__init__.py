"""GladAItor game engine: deterministic, dependency-free, pure-functional.

Everything listed in ``__all__`` is the public API (see ``docs/api.md``). Anything else is
internal and may change without notice.
"""

from .actions import ALL_ACTIONS, Action, ActionType, parse_action
from .config import (
    DEFAULT_RULES,
    MAX_BOARD_SIZE,
    MAX_RULE_VALUE,
    MAX_TURNS_LIMIT,
    Rules,
    rules_hash,
)
from .errors import (
    BotLoadError,
    GladaitorError,
    InvalidLoadoutError,
    InvalidRulesError,
    InvalidStateError,
    MatchOverError,
    ReplayMismatchError,
    RulesMismatchError,
)
from .events import Event, EventData, EventKind
from .legal import legal_moves
from .loader import FolderBot, load_bot
from .match import Bot, new_match, play_match
from .observation import observation, state_from_observation
from .replay import ReplayWriter, load_replay, save_replay, verify_replay
from .result import MatchResult, ResultReason, forfeit, result
from .state import Gift, Gladiator, IncomingGift, MatchState
from .step import StepResult, step
from .types import (
    Dir,
    GiftKind,
    JSONObject,
    JSONValue,
    Loadout,
    Pos,
    Shield,
    Side,
    Weapon,
    parse_loadout,
)
from .version import ENGINE_VERSION, SCHEMA_VERSION

__all__ = [
    "ALL_ACTIONS",
    "DEFAULT_RULES",
    "ENGINE_VERSION",
    "MAX_BOARD_SIZE",
    "MAX_RULE_VALUE",
    "MAX_TURNS_LIMIT",
    "SCHEMA_VERSION",
    "Action",
    "ActionType",
    "Bot",
    "BotLoadError",
    "Dir",
    "Event",
    "EventData",
    "EventKind",
    "FolderBot",
    "Gift",
    "GiftKind",
    "GladaitorError",
    "Gladiator",
    "IncomingGift",
    "InvalidLoadoutError",
    "InvalidRulesError",
    "InvalidStateError",
    "JSONObject",
    "JSONValue",
    "Loadout",
    "MatchOverError",
    "MatchResult",
    "MatchState",
    "Pos",
    "ReplayMismatchError",
    "ReplayWriter",
    "ResultReason",
    "Rules",
    "RulesMismatchError",
    "Shield",
    "Side",
    "StepResult",
    "Weapon",
    "forfeit",
    "legal_moves",
    "load_bot",
    "load_replay",
    "new_match",
    "observation",
    "parse_action",
    "parse_loadout",
    "play_match",
    "result",
    "rules_hash",
    "save_replay",
    "state_from_observation",
    "step",
    "verify_replay",
]
