"""Bounded JSONL protocol used between the runner and a bot worker."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Final, cast

from gladaitor_engine import JSONObject, JSONValue

DEFAULT_MAX_MESSAGE_BYTES: Final = 1_048_576
MIN_WORKER_BYTES: Final = 128
_MAX_DEPTH = 32
_MAX_NODES = 4096


class ProtocolError(ValueError):
    """A message is malformed, oversized, or violates the worker protocol."""


class RequestIdMismatchError(ProtocolError):
    """A response belongs to a different request."""


class WorkerExecutionError(ProtocolError):
    """The worker explicitly reported failure for the matching request."""


class WorkerOutputError(WorkerExecutionError):
    """The bot returned a value the worker could not transmit."""


def _check_limit(max_message_bytes: int) -> None:
    if isinstance(max_message_bytes, bool) or not isinstance(max_message_bytes, int):
        raise TypeError("max_message_bytes must be an integer")
    if max_message_bytes < 1:
        raise ValueError("max_message_bytes must be positive")


def _check_tree(value: object, limit: int) -> None:
    # Charge every occurrence, even for shared references. Reject huge strings
    # before encoding them. Depth also bounds cycles without retaining a graph.
    nodes = 0
    remaining = limit

    def visit(item: object, depth: int) -> None:
        nonlocal nodes, remaining
        nodes += 1
        if nodes > _MAX_NODES or depth > _MAX_DEPTH:
            raise ProtocolError("JSON structure too complex")
        remaining -= len(item) + 2 if type(item) is str else 1
        if remaining < 0:
            raise ProtocolError(f"message exceeds {limit} byte limit")
        if type(item) is str:
            try:
                item.encode("utf-8")
            except UnicodeEncodeError as exc:
                raise ProtocolError("invalid Unicode string") from exc
        elif type(item) is list:
            for child in item:
                visit(child, depth + 1)
        elif type(item) is dict:
            for key, child in item.items():
                if type(key) is not str:
                    raise ProtocolError("JSON keys must be strings")
                visit(key, depth + 1)
                visit(child, depth + 1)
        elif type(item) is int:
            if item.bit_length() > 4096:
                raise ProtocolError("integer too large")
        elif (
            item is not None
            and type(item) is not bool
            and not (type(item) is float and math.isfinite(item))
        ):
            raise ProtocolError("non-JSON value")

    visit(value, 0)


def _unique_object(pairs: list[tuple[str, JSONValue]]) -> JSONObject:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ProtocolError("duplicate JSON key")
    return obj


def _validate_shape(message: dict[str, object]) -> None:
    kind = message.get("type")
    if kind == "ready" and set(message) == {"type", "loadout"}:
        if isinstance(message["loadout"], dict):
            return
        raise ProtocolError("ready message loadout must be an object")
    if (
        kind == "error"
        and "message" in message
        and message.keys() <= {"type", "message", "id", "code"}
    ):
        if "code" in message and message["code"] != ("output" if "id" in message else "internal"):
            raise ProtocolError("invalid error code for this phase")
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
        if _valid_id(message["id"]):
            return
        raise ProtocolError("action message requires a non-empty string id and JSON action")
    raise ProtocolError("invalid protocol message structure")


def validate_message(message: object) -> JSONObject:
    """Validate a protocol message and return it as a JSON object.

    Message shapes are ``ready(loadout)``, ``error(message[, id, code])``,
    ``act(id, observation)``, and ``action(id, action)``. Action payloads remain
    arbitrary JSON values so the engine can normalize invalid bot actions.
    """
    return _validated(message, DEFAULT_MAX_MESSAGE_BYTES)


def _validated(message: object, limit: int) -> JSONObject:
    if type(message) is not dict:
        raise ProtocolError("protocol message must be a JSON object")
    _check_tree(message, limit)
    _validate_shape(message)
    return cast(JSONObject, message)


def _valid_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 32
        and value.isascii()
        and value.isprintable()
        and not any(c in value for c in ('"', "\\"))
    )


def encode_message(
    message: Mapping[str, object], max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES
) -> bytes:
    """Validate, encode, and newline-terminate one UTF-8 JSONL message."""
    _check_limit(max_message_bytes)
    validated = _validated(message, max_message_bytes)
    output = bytearray()
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    try:
        for fragment in encoder.iterencode(validated):
            data = fragment.encode("utf-8")
            if len(output) + len(data) >= max_message_bytes:
                raise ProtocolError(f"message exceeds {max_message_bytes} byte limit")
            output.extend(data)
    except ProtocolError:
        raise
    except (TypeError, ValueError, RecursionError) as exc:
        raise ProtocolError("message cannot be encoded as JSON") from exc
    output.append(10)
    _preflight(output)
    return bytes(output)


def decode_message(line: bytes, max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES) -> JSONObject:
    """Decode and validate one newline-terminated UTF-8 JSONL message."""
    _check_limit(max_message_bytes)
    if len(line) > max_message_bytes:
        raise ProtocolError(f"message exceeds {max_message_bytes} byte limit")
    if not line.endswith(b"\n"):
        raise ProtocolError("JSONL message must end with newline")
    if line.count(b"\n") != 1:
        raise ProtocolError("expected exactly one JSONL frame")
    _preflight(line)
    try:
        decoded = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError(f"malformed JSONL message: {exc}") from exc
    return _validated(decoded, max_message_bytes)


def _preflight(line: bytes | bytearray) -> None:
    # Conservative preflight before json.loads builds Python containers. Charge
    # punctuation inside strings too, to keep the scan linear and in C.
    if sum(line.count(token) for token in (b",", b"[", b"{")) > _MAX_NODES:
        raise ProtocolError("JSON structure too complex")


def correlate_response(request_id: str, response: JSONObject) -> JSONValue:
    """Return an action payload only when a worker response matches its request."""
    if not _valid_id(request_id):
        raise ProtocolError("request id must be a non-empty string")
    if response.get("type") not in ("action", "error") or "id" not in response:
        raise ProtocolError("expected an action or a request-specific error")
    if response["id"] != request_id:
        raise RequestIdMismatchError("worker response id does not match request")
    if response["type"] == "error":
        error = WorkerOutputError if response.get("code") == "output" else WorkerExecutionError
        raise error(f"worker error for request {request_id}: {response['message']}")
    return response["action"]
