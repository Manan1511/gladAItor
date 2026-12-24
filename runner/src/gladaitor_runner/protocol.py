"""Bounded JSONL protocol used between the runner and a bot worker."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Final

from gladaitor_engine import JSONObject, JSONValue

DEFAULT_MAX_MESSAGE_BYTES: Final = 1_048_576


class ProtocolError(ValueError):
    """A message is malformed, oversized, or violates the worker protocol."""


class RequestIdMismatchError(ProtocolError):
    """A response belongs to a different request."""


class WorkerExecutionError(ProtocolError):
    """The worker explicitly reported failure for the matching request."""


def _check_limit(max_message_bytes: int) -> None:
    if isinstance(max_message_bytes, bool) or not isinstance(max_message_bytes, int):
        raise TypeError("max_message_bytes must be an integer")
    if max_message_bytes < 1:
        raise ValueError("max_message_bytes must be positive")


def _is_json_value(value: object) -> bool:
    if value is None or isinstance(value, str | bool | int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item) for key, item in value.items())
    return False


def _validate_shape(message: dict[str, object]) -> None:
    kind = message.get("type")
    if kind == "ready" and set(message) == {"type", "loadout"}:
        if isinstance(message["loadout"], dict):
            return
        raise ProtocolError("ready message loadout must be an object")
    if kind == "error" and set(message) in ({"type", "message"}, {"type", "message", "id"}):
        if not isinstance(message["message"], str):
            raise ProtocolError("error message's message field must be a string")
        if "id" not in message or _valid_id(message["id"]):
            return
        raise ProtocolError("error message id must be a non-empty string")
    if kind == "act" and set(message) == {"type", "id", "observation"}:
        if _valid_id(message["id"]) and isinstance(message["observation"], dict):
            return
        raise ProtocolError("act message requires a non-empty string id and object observation")
    if kind == "action" and set(message) == {"type", "id", "action"}:
        if _valid_id(message["id"]) and _is_json_value(message["action"]):
            return
        raise ProtocolError("action message requires a non-empty string id and JSON action")
    raise ProtocolError(f"invalid protocol message structure for type {kind!r}")


def validate_message(message: object) -> JSONObject:
    """Validate a protocol message and return it as a JSON object.

    Message shapes are ``ready(loadout)``, ``error(message[, id])``,
    ``act(id, observation)``, and ``action(id, action)``. Action payloads remain
    arbitrary JSON values so the engine can normalize invalid bot actions.
    """
    if not isinstance(message, dict) or not all(isinstance(key, str) for key in message):
        raise ProtocolError("protocol message must be a JSON object with string keys")
    _validate_shape(message)
    if not _is_json_value(message):
        raise ProtocolError("protocol message contains a non-JSON value")
    return message


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def encode_message(
    message: Mapping[str, object], max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES
) -> bytes:
    """Validate, encode, and newline-terminate one UTF-8 JSONL message."""
    _check_limit(max_message_bytes)
    validated = validate_message(dict(message))
    try:
        encoded = (
            json.dumps(
                validated, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            + b"\n"
        )
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ProtocolError(f"message cannot be encoded as JSON: {exc}") from exc
    if len(encoded) > max_message_bytes:
        raise ProtocolError(f"message exceeds {max_message_bytes} byte limit")
    return encoded


def decode_message(line: bytes, max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES) -> JSONObject:
    """Decode and validate one newline-terminated UTF-8 JSONL message."""
    _check_limit(max_message_bytes)
    if len(line) > max_message_bytes:
        raise ProtocolError(f"message exceeds {max_message_bytes} byte limit")
    if not line.endswith(b"\n"):
        raise ProtocolError("JSONL message must end with newline")
    try:
        decoded = json.loads(line[:-1].decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ProtocolError(f"malformed JSONL message: {exc}") from exc
    try:
        return validate_message(decoded)
    except RecursionError as exc:
        raise ProtocolError("JSONL message is nested too deeply") from exc


def correlate_response(request_id: str, response: JSONObject) -> JSONValue:
    """Return an action payload only when a worker response matches its request."""
    if not _valid_id(request_id):
        raise ProtocolError("request id must be a non-empty string")
    if response.get("type") not in ("action", "error") or "id" not in response:
        raise ProtocolError("expected an action or a request-specific error")
    if response["id"] != request_id:
        raise RequestIdMismatchError("worker response id does not match request")
    if response["type"] == "error":
        raise WorkerExecutionError(f"worker error for request {request_id}: {response['message']}")
    return response["action"]
