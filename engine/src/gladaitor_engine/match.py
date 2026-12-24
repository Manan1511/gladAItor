"""Starting a match and the in-process match loop (trusted local bots and tests only).

Person 3's runner drives ``new_match``, ``step`` and ``observation`` itself, with its own
process, clock and sandbox.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Final, Protocol

from .actions import WAIT, Action, parse_action
from .config import DEFAULT_RULES, Rules
from .observation import observation
from .result import MatchResult
from .rng import Pcg32
from .state import Gladiator, MatchState
from .step import step
from .types import JSONObject, JSONValue, Loadout, Pos, Side, parse_loadout

if TYPE_CHECKING:  # replay.py imports this module
    from .replay import ReplayWriter

_NOTE_CHARS: Final = 200


class Bot(Protocol):
    """What ``play_match`` needs from a bot (R30: a ``LOADOUT`` and an ``act`` function)."""

    @property
    def loadout(self) -> Mapping[str, JSONValue]:
        """The bot's loadout JSON, read once at match start."""
        ...

    def act(self, observation: JSONObject) -> object:
        """Return this turn's action JSON. Anything malformed becomes ``wait``."""
        ...


def new_match(
    loadout_a: Loadout, loadout_b: Loadout, seed: int, *, rules: Rules = DEFAULT_RULES
) -> MatchState:
    """Create the turn-0 state.

    Raises:
        TypeError: If a loadout is not a :class:`Loadout` (use ``parse_loadout`` for JSON),
            ``rules`` is not a :class:`Rules`, or ``seed`` is not an ``int``. ``bool`` is
            refused too, since it would not survive a replay round trip.
        ValueError: If ``seed`` is not in ``[0, 2**63)``.
    """
    for name, gear in (("loadout_a", loadout_a), ("loadout_b", loadout_b)):
        if not isinstance(gear, Loadout):
            raise TypeError(f"{name} must be a Loadout (see parse_loadout), got {gear!r}")
    if not isinstance(rules, Rules):
        raise TypeError(f"rules must be a Rules object, got {type(rules).__name__}")
    hp_a, hp_b = rules.max_hp(loadout_a), rules.max_hp(loadout_b)
    a = Gladiator(Side.A, loadout_a, Pos(*rules.start_a), hp=hp_a, max_hp=hp_a)
    b = Gladiator(Side.B, loadout_b, Pos(*rules.start_b), hp=hp_b, max_hp=hp_b)
    return MatchState(rules, seed, 0, (a, b), Pcg32.from_seed(seed))


def ask_bot(bot: Bot, obs: JSONObject) -> tuple[Action, JSONObject]:
    """Call ``bot``. Malformed output or an exception becomes ``wait`` plus a note (§1.3 #4).

    Returns:
        The action to feed to ``step`` and the note for the replay (``status`` is ``ok``,
        ``invalid`` or ``crash``).
    """
    try:
        raw = bot.act(obs)
    # ``sys.exit()`` in a bot is a crash, not a request to stop the match runner. Only
    # KeyboardInterrupt still propagates, so Ctrl-C keeps working.
    except (Exception, SystemExit) as exc:
        error = f"{type(exc).__name__}: {_describe(exc, str)}"
        return WAIT, {"status": "crash", "error": error[:_NOTE_CHARS]}
    action = parse_action(raw)
    if action is None:
        return WAIT, {"status": "invalid", "raw": _describe(raw, repr)[:_NOTE_CHARS]}
    return action, {"status": "ok"}


def _describe(value: object, render: Callable[[object], str]) -> str:
    """``render(value)``, which runs bot-defined ``__str__``/``__repr__``, without raising."""
    try:
        text = render(value)
    except (Exception, SystemExit):  # bot code: any failure just means the value cannot be shown
        return f"<unprintable {type(value).__name__}>"
    # A ``str`` subclass could override slicing; the note must be a plain string.
    return str.__str__(text) if isinstance(text, str) else f"<unprintable {type(value).__name__}>"


def play_match(
    bot_a: Bot,
    bot_b: Bot,
    seed: int,
    *,
    rules: Rules = DEFAULT_RULES,
    replay: ReplayWriter | None = None,
) -> MatchResult:
    """Play two trusted in-process bots to the end, optionally recording a replay.

    Raises:
        InvalidLoadoutError: If a bot's ``loadout`` is not valid.
    """
    loadout_a = parse_loadout(dict(bot_a.loadout))
    loadout_b = parse_loadout(dict(bot_b.loadout))
    state = new_match(loadout_a, loadout_b, seed, rules=rules)
    if replay is not None:
        replay.start(state)
    while state.outcome is None:
        move_a, note_a = ask_bot(bot_a, observation(state, Side.A))
        move_b, note_b = ask_bot(bot_b, observation(state, Side.B))
        stepped = step(state, move_a, move_b)
        if replay is not None:
            notes = {
                side: note
                for side, note in ((Side.A, note_a), (Side.B, note_b))
                if note["status"] != "ok"
            }
            replay.record_turn((move_a, move_b), stepped, notes)
        state = stepped.state
    if replay is not None:
        replay.finish(state)
    return state.outcome
