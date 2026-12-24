"""Replay files: writing, loading and verification (contract: ``schemas/replay.schema.json``).

A replay is one UTF-8 JSON document, optionally gzipped (``.json.gz``). ``moves`` are the
normalised actions fed to ``step``, which is all the engine needs to reproduce a match.
``meta`` and per-turn ``notes`` are informational and ignored by :func:`verify_replay`.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Final

from . import _json
from .actions import Action, parse_action
from .config import Rules, rules_hash
from .errors import InvalidStateError, ReplayMismatchError, RulesMismatchError
from .match import new_match
from .result import MatchResult, forfeit
from .state import MatchState
from .step import StepResult, step
from .types import JSONObject, JSONValue, Side, parse_loadout
from .version import ENGINE_VERSION, SCHEMA_VERSION

_GZIP_SUFFIX: Final = ".gz"


class ReplayWriter:
    """Builds a replay while a match is played.

    Drive it with ``play_match(replay=...)``, or in a runner call :meth:`start`,
    :meth:`record_turn`, :meth:`record_forfeit` and :meth:`finish` yourself.
    """

    def __init__(self, meta: Mapping[str, JSONValue] | None = None) -> None:
        """Start an empty replay. ``meta`` is free-form (bot names, timestamps)."""
        self._meta: JSONObject = dict(meta or {})
        self._doc: JSONObject | None = None
        self._turns: list[JSONValue] = []

    def start(self, state: MatchState) -> None:
        """Record the initial state. Must be called first, exactly once."""
        if self._doc is not None:
            raise RuntimeError("ReplayWriter.start called twice")
        a, b = state.gladiators
        self._doc = {
            "schema_version": SCHEMA_VERSION,
            "engine_version": ENGINE_VERSION,
            "rules_hash": rules_hash(state.rules),
            "rules": state.rules.to_json(),
            "seed": state.seed,
            "loadouts": {"A": a.loadout.to_json(), "B": b.loadout.to_json()},
            "meta": self._meta,
            "initial_state": state.to_json(),
            "turns": self._turns,
        }

    def record_turn(
        self,
        moves: tuple[Action, Action],
        stepped: StepResult,
        notes: Mapping[Side, JSONObject] | None = None,
    ) -> None:
        """Record one turn: the actions fed to ``step`` and what it returned."""
        entry: JSONObject = {
            "turn": stepped.state.turn,
            "moves": {"A": moves[0].to_json(), "B": moves[1].to_json()},
        }
        if notes:
            entry["notes"] = {side.name: dict(note) for side, note in notes.items()}
        entry["events"] = [e.to_json() for e in stepped.events]
        entry["state"] = stepped.state.to_json()
        self._turns.append(entry)

    def record_forfeit(self, state: MatchState, sides: Collection[Side], reason: str) -> None:
        """Record that ``sides`` forfeited after the last recorded turn."""
        self._require_doc()["forfeit"] = {
            "sides": [s.name for s in sorted(set(sides))],
            "after_turn": state.turn,
            "reason": reason,
        }

    def finish(self, state: MatchState) -> None:
        """Record the final result. ``state`` must be over."""
        if state.outcome is None:
            raise ValueError("cannot finish a replay of a match that is still running")
        self._require_doc()["result"] = state.outcome.to_json()

    def to_json(self) -> JSONObject:
        """The replay document. Complete once :meth:`finish` has been called."""
        return self._require_doc()

    def save(self, path: str | Path) -> None:
        """Write the replay to ``path`` (gzipped if it ends in ``.gz``)."""
        save_replay(self.to_json(), path)

    def _require_doc(self) -> JSONObject:
        if self._doc is None:
            raise RuntimeError("ReplayWriter.start has not been called")
        return self._doc


def dumps(doc: JSONValue) -> str:
    """Canonical compact JSON: the same document always gives the same bytes."""
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def save_replay(doc: JSONObject, path: str | Path) -> None:
    """Write ``doc`` to ``path``. Gzip output uses ``mtime=0`` so it is byte-reproducible."""
    data = dumps(doc).encode("utf-8")
    target = Path(path)
    if target.suffix == _GZIP_SUFFIX:
        data = gzip.compress(data, mtime=0)
    target.write_bytes(data)


def load_replay(path: str | Path) -> JSONObject:
    """Read a replay written by :func:`save_replay`.

    Raises:
        InvalidStateError: If the file is not a replay of a supported schema version.
    """
    source = Path(path)
    data = source.read_bytes()
    if source.suffix == _GZIP_SUFFIX:
        data = gzip.decompress(data)
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidStateError(f"{source} is not valid JSON: {exc}") from exc
    obj = _json.as_object(doc, "replay")
    if obj.get("schema_version") != SCHEMA_VERSION:
        raise InvalidStateError(f"unsupported replay schema_version {obj.get('schema_version')}")
    return obj


def _first_diff(  # noqa: PLR0911 - one return per JSON shape reads best
    expected: JSONValue, actual: JSONValue, path: str
) -> tuple[str, JSONValue, JSONValue] | None:
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(expected.keys() | actual.keys()):
            child = f"{path}.{key}"
            if key not in expected:
                return child, "<missing>", actual[key]
            if key not in actual:
                return child, expected[key], "<missing>"
            found = _first_diff(expected[key], actual[key], child)
            if found:
                return found
        return None
    if isinstance(expected, list) and isinstance(actual, list):
        for i, (e, a) in enumerate(zip(expected, actual, strict=False)):
            found = _first_diff(e, a, f"{path}[{i}]")
            if found:
                return found
        if len(expected) != len(actual):
            return f"{path}.length", len(expected), len(actual)
        return None
    if expected != actual or type(expected) is not type(actual):
        return path, expected, actual
    return None


def _check(turn: int, path: str, recorded: JSONValue, simulated: JSONValue) -> None:
    diff = _first_diff(recorded, simulated, path)
    if diff is not None:
        raise ReplayMismatchError(turn, *diff)


def _decode_moves(turn: int, raw: object) -> tuple[Action, Action]:
    moves = _json.as_object(raw, f"turn {turn} moves")
    a, b = parse_action(moves.get("A")), parse_action(moves.get("B"))
    if a is None or b is None:
        raise InvalidStateError(f"turn {turn} has a malformed move: {moves!r}")
    return a, b


def verify_replay(doc: Mapping[str, JSONValue]) -> MatchResult:
    """Re-simulate ``doc`` from its seed, rules, loadouts and moves; compare everything.

    Returns:
        The verified result.

    Raises:
        RulesMismatchError: If ``rules_hash`` does not match the embedded rules.
        ReplayMismatchError: At the first state, event or result that differs.
        InvalidStateError: If the document is malformed.
    """
    obj = _json.as_object(dict(doc), "replay")
    if _json.get_int(obj, "schema_version") != SCHEMA_VERSION:
        raise InvalidStateError(f"unsupported replay schema_version {obj['schema_version']}")
    _json.get_str(obj, "engine_version")
    _json.as_object(obj.get("meta"), "meta")
    rules = Rules.from_json(obj.get("rules"))
    if obj.get("rules_hash") != rules_hash(rules):
        raise RulesMismatchError("replay rules_hash does not match its embedded rules")
    loadouts = _json.as_object(obj.get("loadouts"), "loadouts")
    try:
        loadout_a, loadout_b = parse_loadout(loadouts.get("A")), parse_loadout(loadouts.get("B"))
    except ValueError as exc:
        raise InvalidStateError(str(exc)) from exc
    state = new_match(loadout_a, loadout_b, _json.get_int(obj, "seed"), rules=rules)
    _check(0, "initial_state", obj.get("initial_state"), state.to_json())

    turns = obj.get("turns")
    if not isinstance(turns, list):
        raise InvalidStateError("'turns' must be a list")
    for raw_turn in turns:
        entry = _json.as_object(raw_turn, "turn")
        turn = _json.get_int(entry, "turn")
        stepped = step(state, *_decode_moves(turn, entry.get("moves")))
        state = stepped.state
        _check(turn, "turn", turn, state.turn)
        _check(turn, "events", entry.get("events"), [e.to_json() for e in stepped.events])
        _check(turn, "state", entry.get("state"), state.to_json())

    raw_forfeit = obj.get("forfeit")
    if "forfeit" in obj:
        info = _json.as_object(raw_forfeit, "forfeit")
        _check(state.turn, "forfeit.after_turn", info.get("after_turn"), state.turn)
        sides = info.get("sides")
        if (
            not isinstance(sides, list)
            or not sides
            or any(side not in ("A", "B") for side in sides)
            or len(set(sides)) != len(sides)
        ):
            raise InvalidStateError(f"invalid forfeit sides {sides!r}")
        state = forfeit(state, [Side[str(s)] for s in sides], _json.get_str(info, "reason"))

    if state.outcome is None:
        raise InvalidStateError("replay ends before the match is over")
    _check(state.turn, "result", obj.get("result"), state.outcome.to_json())
    return state.outcome
