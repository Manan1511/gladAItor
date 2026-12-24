"""Strict, typed readers for decoding engine JSON. Every failure is an InvalidStateError."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import TypeVar

from .errors import InvalidStateError
from .types import JSONObject, JSONValue, Pos

T = TypeVar("T")


def decode_document(data: bytes, source: str) -> JSONValue:
    """Decode UTF-8 JSON, including errors from the interpreter's integer digit limit."""
    try:
        value: JSONValue = json.loads(data.decode("utf-8"))
        return value
    except ValueError as exc:
        raise InvalidStateError(f"{source} is not valid JSON: {exc}") from exc
    except RecursionError as exc:
        raise InvalidStateError(f"{source} nests JSON too deeply") from exc


def check_value(value: object, what: str) -> None:
    """Raise unless ``value`` survives a JSON round trip unchanged.

    That means ``None``, ``bool``, ``int``, ``str``, finite ``float``, and lists and
    string-keyed dicts of those. ``json.dumps`` alone is not enough: it silently turns
    tuples into lists and int keys into strings.

    Raises:
        TypeError: For a value or key of a type JSON cannot hold.
        ValueError: For ``nan`` or ``inf``.
    """
    if value is None or isinstance(value, bool | int | str):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{what} holds a non-finite float {value!r}")
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            check_value(item, f"{what}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"{what} has a non-string key {key!r}")
            check_value(item, f"{what}.{key}")
        return
    raise TypeError(f"{what} holds {type(value).__name__}, which is not a JSON value")


def copy_value(value: JSONValue) -> JSONValue:
    """Deep-copy a JSON value (much cheaper than :func:`copy.deepcopy` for small values)."""
    if isinstance(value, list):
        return [copy_value(v) for v in value]
    if isinstance(value, dict):
        return {k: copy_value(v) for k, v in value.items()}
    return value


def as_object(raw: object, what: str) -> JSONObject:
    """Return ``raw`` as a JSON object, or raise."""
    if not isinstance(raw, dict):
        raise InvalidStateError(f"{what} must be a JSON object, got {type(raw).__name__}")
    return raw


def check_keys(
    obj: JSONObject, what: str, required: frozenset[str], optional: frozenset[str] = frozenset()
) -> None:
    """Raise unless ``obj`` has every ``required`` key and nothing outside both sets."""
    keys = obj.keys()
    missing = sorted(required - keys)
    if missing:
        raise InvalidStateError(f"{what} is missing {missing}")
    unknown = sorted(keys - required - optional)
    if unknown:
        raise InvalidStateError(f"{what} has unknown keys {unknown}")


def get_int(obj: JSONObject, key: str) -> int:
    """Read a required int (bools are rejected)."""
    value = obj.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidStateError(f"{key!r} must be an int, got {value!r}")
    return value


def get_bool(obj: JSONObject, key: str) -> bool:
    """Read a required bool."""
    value = obj.get(key)
    if not isinstance(value, bool):
        raise InvalidStateError(f"{key!r} must be a bool, got {value!r}")
    return value


def get_str(obj: JSONObject, key: str) -> str:
    """Read a required string."""
    value = obj.get(key)
    if not isinstance(value, str):
        raise InvalidStateError(f"{key!r} must be a string, got {value!r}")
    return value


def get_int_pair(obj: JSONObject, key: str) -> tuple[int, int]:
    """Read a two-element list of ints."""
    value = obj.get(key)
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not all(isinstance(c, int) and not isinstance(c, bool) for c in value)
    ):
        raise InvalidStateError(f"{key!r} must be a pair of ints, got {value!r}")
    x, y = value
    assert isinstance(x, int) and isinstance(y, int)  # checked above; narrows for mypy
    return x, y


def get_pos(obj: JSONObject, key: str) -> Pos:
    """Read an ``[x, y]`` tile."""
    return Pos(*get_int_pair(obj, key))


def get_enum(obj: JSONObject, key: str, parse: Callable[[str], T]) -> T:
    """Read a string and convert it with ``parse`` (an enum constructor or lookup)."""
    text = get_str(obj, key)
    try:
        return parse(text)
    except (KeyError, ValueError) as exc:
        raise InvalidStateError(f"{key!r} has unknown value {text!r}") from exc


def get_optional(obj: JSONObject, key: str, decode: Callable[[object], T]) -> T | None:
    """Read a key that may be ``null``, decoding it with ``decode`` otherwise."""
    if key not in obj:
        raise InvalidStateError(f"missing key {key!r}")
    value = obj[key]
    return None if value is None else decode(value)
