"""Replay files: writing, loading and verification (contract: ``schemas/replay.schema.json``).

A replay is one UTF-8 JSON document, optionally gzipped (``.json.gz``). ``moves`` are the
normalised actions fed to ``step``, which is all the engine needs to reproduce a match.
``meta`` and per-turn ``notes`` are checked for shape but not re-simulated by :func:`verify_replay`.
"""

from __future__ import annotations

import gzip
import json
import os
import secrets
import zlib
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Final

from . import _json
from .actions import Action, parse_action
from .config import Rules, rules_hash
from .errors import (
    InvalidRulesError,
    InvalidStateError,
    ReplayMismatchError,
    RulesMismatchError,
)
from .match import new_match
from .result import MatchResult, forfeit
from .state import MatchState
from .step import StepResult, step
from .types import JSONObject, JSONValue, Side, parse_loadout, require_side
from .version import ENGINE_VERSION, SCHEMA_VERSION

_GZIP_SUFFIX: Final = ".gz"


class ReplayWriter:
    """Builds a replay while a match is played.

    Drive it with ``play_match(replay=...)``, or in a runner call :meth:`start`,
    :meth:`record_turn`, :meth:`record_forfeit` and :meth:`finish` yourself.
    """

    def __init__(self, meta: Mapping[str, JSONValue] | None = None) -> None:
        """Start an empty replay. ``meta`` is free-form (bot names, timestamps).

        Raises:
            TypeError: If ``meta`` holds something JSON cannot store unchanged.
            ValueError: If ``meta`` holds ``nan`` or ``inf``.
        """
        raw_meta = dict(meta or {})
        # Checked now, not at save time after a whole match has been played.
        _json.check_value(raw_meta, "meta")
        self._meta: JSONObject = {k: _json.copy_value(v) for k, v in raw_meta.items()}
        self._doc: JSONObject | None = None
        self._turns: list[JSONValue] = []

    def start(self, state: MatchState) -> None:
        """Record the initial state. Must be called first, exactly once.

        Raises:
            RuntimeError: If called twice.
        """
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
    ) -> JSONObject:
        """Record one turn: the actions fed to ``step`` and what it returned.

        Raises:
            RuntimeError: Before :meth:`start`, or after a forfeit or :meth:`finish`.
            TypeError: If ``notes`` is not keyed by :class:`Side` or holds non-JSON values.
            InvalidStateError: If a note does not have the shape ``verify_replay`` accepts.
        """
        if "forfeit" in self._require_open("record_turn"):
            raise RuntimeError("ReplayWriter.record_turn called after record_forfeit")
        entry: JSONObject = {
            "turn": stepped.state.turn,
            "moves": {"A": moves[0].to_json(), "B": moves[1].to_json()},
        }
        if notes:
            entry["notes"] = self._encode_notes(notes, stepped.state.turn)
        entry["events"] = [e.to_json() for e in stepped.events]
        entry["state"] = stepped.state.to_json()
        self._turns.append(entry)
        return entry

    def record_forfeit(self, state: MatchState, sides: Collection[Side], reason: str) -> None:
        """Record that ``sides`` forfeited after the last recorded turn.

        Raises:
            RuntimeError: Before :meth:`start`, after :meth:`finish`, or when called twice.
        """
        doc = self._require_open("record_forfeit")
        if "forfeit" in doc:
            raise RuntimeError("ReplayWriter.record_forfeit called twice")
        doc["forfeit"] = {
            "sides": [s.name for s in sorted(set(sides))],
            "after_turn": state.turn,
            "reason": reason,
        }

    def finish(self, state: MatchState) -> None:
        """Record the final result. ``state`` must be over.

        Raises:
            ValueError: If the match in ``state`` is still running.
            RuntimeError: Before :meth:`start`, or when called twice.
        """
        if state.outcome is None:
            raise ValueError("cannot finish a replay of a match that is still running")
        self._require_open("finish")["result"] = state.outcome.to_json()

    def to_json(self) -> JSONObject:
        """A copy of the replay document. Complete once :meth:`finish` has been called."""
        doc = _json.copy_value(self._require_doc())
        assert isinstance(doc, dict)  # copy_value keeps the shape; narrows for mypy
        return doc

    def save(self, path: str | Path) -> None:
        """Write the replay to ``path`` (gzipped if it ends in ``.gz``)."""
        save_replay(self._require_doc(), path)

    @staticmethod
    def _encode_notes(notes: Mapping[Side, JSONObject], turn: int) -> JSONObject:
        encoded: JSONObject = {require_side(side).name: dict(note) for side, note in notes.items()}
        _json.check_value(encoded, f"turn {turn} notes")
        # The writer must never produce a replay that verify_replay rejects.
        _validate_notes(encoded, turn)
        return {name: _json.copy_value(note) for name, note in encoded.items()}

    def _require_doc(self) -> JSONObject:
        if self._doc is None:
            raise RuntimeError("ReplayWriter.start has not been called")
        return self._doc

    def _require_open(self, method: str) -> JSONObject:
        doc = self._require_doc()
        if "result" in doc:
            raise RuntimeError(f"ReplayWriter.{method} called after finish")
        return doc


def dumps(doc: JSONValue) -> str:
    """Canonical compact JSON: the same document always gives the same bytes."""
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def save_replay(doc: JSONObject, path: str | Path) -> None:
    """Write ``doc`` to ``path``. Gzip output uses ``mtime=0`` so it is byte-reproducible.

    The write is atomic: the bytes go to a temporary file in the same folder, which then
    replaces ``path``. An interrupted save leaves the old file (or none), never a
    truncated replay.

    Raises:
        OSError: If the folder does not exist or cannot be written.
    """
    data = dumps(doc).encode("utf-8")
    target = Path(path)
    if target.suffix == _GZIP_SUFFIX:
        data = gzip.compress(data, mtime=0)
    temp = target.with_name(f".{target.name}.{secrets.token_hex(8)}.tmp")
    # os.open rather than mkstemp: mode 0o666 lets the umask decide permissions as a normal
    # write would (mkstemp forces 0o600). O_EXCL never reuses a file; O_BINARY stops
    # Windows from translating newlines.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(temp, flags, 0o666)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temp.replace(target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def load_replay(path: str | Path) -> JSONObject:
    """Read a replay written by :func:`save_replay`.

    Raises:
        InvalidStateError: If the file is not a replay of a supported schema version.
    """
    source = Path(path)
    data = source.read_bytes()
    if source.suffix == _GZIP_SUFFIX:
        try:
            data = gzip.decompress(data)
        # BadGzipFile for a bad header, EOFError when truncated, zlib.error when corrupt.
        except (gzip.BadGzipFile, EOFError, zlib.error) as exc:
            raise InvalidStateError(f"{source} is not valid gzip: {exc}") from exc
    doc = _json.decode_document(data, str(source))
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


_TOP_REQUIRED: Final = frozenset(
    {
        "schema_version",
        "engine_version",
        "rules_hash",
        "rules",
        "seed",
        "loadouts",
        "meta",
        "initial_state",
        "turns",
        "result",
    }
)
_TURN_REQUIRED: Final = frozenset({"turn", "moves", "events", "state"})
_SIDES: Final = frozenset({"A", "B"})
_FORFEIT_KEYS: Final = frozenset({"sides", "after_turn", "reason"})


def _validate_notes(raw: object, turn: int) -> None:
    """Validate the note envelope without interpreting runner-specific extensions."""
    notes = _json.as_object(raw, f"turn {turn} notes")
    _json.check_keys(notes, f"turn {turn} notes", frozenset(), _SIDES)
    for side, value in notes.items():
        note = _json.as_object(value, f"turn {turn} note for {side}")
        status = _json.get_str(note, "status")
        if status not in ("ok", "timeout", "crash", "invalid"):
            raise InvalidStateError(f"turn {turn} note for {side} has invalid status {status!r}")
        for key in ("raw", "error"):
            if key in note:
                _json.get_str(note, key)


def _decode_moves(turn: int, raw: object) -> tuple[Action, Action]:
    moves = _json.as_object(raw, f"turn {turn} moves")
    _json.check_keys(moves, f"turn {turn} moves", _SIDES)
    a, b = parse_action(moves["A"]), parse_action(moves["B"])
    if a is None or b is None:
        raise InvalidStateError(f"turn {turn} has a malformed move: {moves!r}")
    return a, b


def _replay_rules(obj: JSONObject) -> Rules:
    try:
        rules = Rules.from_json(obj.get("rules"))
    except InvalidRulesError as exc:  # rules no match could be played with
        raise InvalidStateError(f"replay rules are invalid: {exc}") from exc
    if obj.get("rules_hash") != rules_hash(rules):
        raise RulesMismatchError("replay rules_hash does not match its embedded rules")
    return rules


def _replay_forfeit(state: MatchState, raw: object) -> MatchState:
    info = _json.as_object(raw, "forfeit")
    _json.check_keys(info, "forfeit", _FORFEIT_KEYS)
    if state.outcome is not None:
        raise InvalidStateError(f"forfeit recorded after the match ended on turn {state.turn}")
    _check(state.turn, "forfeit.after_turn", info["after_turn"], state.turn)
    sides = info["sides"]
    if (
        not isinstance(sides, list)
        or not sides
        or any(not isinstance(side, str) or side not in _SIDES for side in sides)
        or len(set(sides)) != len(sides)
    ):
        raise InvalidStateError(f"invalid forfeit sides {sides!r}")
    return forfeit(state, [Side[str(s)] for s in sides], _json.get_str(info, "reason"))


def verify_replay(doc: Mapping[str, JSONValue]) -> MatchResult:
    """Re-simulate ``doc`` from its seed, rules, loadouts and moves; compare everything.

    Only the keys the replay schema allows are accepted. ``meta`` and ``notes`` are not
    compared.

    Returns:
        The verified result.

    Raises:
        RulesMismatchError: If ``rules_hash`` does not match the embedded rules.
        ReplayMismatchError: At the first state, event or result that differs.
        InvalidStateError: If the document is malformed, including invalid rules and turns
            or a forfeit recorded after the match ended.
    """
    obj = _json.as_object(dict(doc), "replay")
    _json.check_keys(obj, "replay", _TOP_REQUIRED, frozenset({"forfeit"}))
    if _json.get_int(obj, "schema_version") != SCHEMA_VERSION:
        raise InvalidStateError(f"unsupported replay schema_version {obj['schema_version']}")
    _json.get_str(obj, "engine_version")
    _json.as_object(obj["meta"], "meta")
    rules = _replay_rules(obj)
    loadouts = _json.as_object(obj["loadouts"], "loadouts")
    _json.check_keys(loadouts, "loadouts", _SIDES)
    try:
        loadout_a, loadout_b = parse_loadout(loadouts["A"]), parse_loadout(loadouts["B"])
    except ValueError as exc:
        raise InvalidStateError(str(exc)) from exc
    seed = _json.get_int(obj, "seed")
    try:
        state = new_match(loadout_a, loadout_b, seed, rules=rules)
    except ValueError as exc:  # seed out of range
        raise InvalidStateError(str(exc)) from exc
    _check(0, "initial_state", obj["initial_state"], state.to_json())

    turns = obj["turns"]
    if not isinstance(turns, list):
        raise InvalidStateError("'turns' must be a list")
    for raw_turn in turns:
        entry = _json.as_object(raw_turn, "turn")
        _json.check_keys(entry, "turn entry", _TURN_REQUIRED, frozenset({"notes"}))
        turn = _json.get_int(entry, "turn")
        if "notes" in entry:
            _validate_notes(entry["notes"], turn)
        if state.outcome is not None:
            raise InvalidStateError(
                f"turn {turn} is recorded after the match ended on turn {state.turn}"
            )
        stepped = step(state, *_decode_moves(turn, entry["moves"]))
        state = stepped.state
        _check(turn, "turn", turn, state.turn)
        _check(turn, "events", entry["events"], [e.to_json() for e in stepped.events])
        _check(turn, "state", entry["state"], state.to_json())

    if "forfeit" in obj:
        state = _replay_forfeit(state, obj["forfeit"])
    if state.outcome is None:
        raise InvalidStateError("replay ends before the match is over")
    _check(state.turn, "result", obj["result"], state.outcome.to_json())
    return state.outcome
