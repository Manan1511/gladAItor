"""Tests for the worker JSONL contract."""

import pytest

from gladaitor_runner.protocol import (
    ProtocolError,
    correlate_response,
    decode_message,
    encode_message,
)


def test_round_trip_messages_and_correlate_action_response():
    request = {
        "type": "act",
        "id": "turn-1",
        "observation": {"turn": 1, "note": "héllo"},
    }
    encoded = encode_message(request)
    decoded = decode_message(encoded)
    assert decoded == request

    response = decode_message(encode_message({"type": "action", "id": "turn-1", "action": None}))
    assert correlate_response("turn-1", response) is None


@pytest.mark.parametrize(
    "line",
    [b"{oops}\n", b"\xff\n", b'{"type":"act"}\n', b'{"type":"unknown"}\n'],
)
def test_decode_rejects_malformed_json_and_structures(line):
    with pytest.raises(ProtocolError):
        decode_message(line)


def test_decode_requires_jsonl_terminator_and_enforces_size():
    with pytest.raises(ProtocolError, match="newline"):
        decode_message(b'{"type":"ready","loadout":{}}')
    with pytest.raises(ProtocolError, match="byte limit"):
        encode_message({"type": "ready", "loadout": {}}, max_message_bytes=10)
    with pytest.raises(ProtocolError, match="byte limit"):
        decode_message(b'{"type":"ready","loadout":{}}\n', max_message_bytes=10)


def test_invalid_ids_and_response_correlation_are_explicit():
    with pytest.raises(ProtocolError, match="id"):
        encode_message({"type": "act", "id": "", "observation": {}})
    with pytest.raises(ProtocolError, match="does not match"):
        correlate_response("expected", {"type": "action", "id": "other", "action": {}})


def test_worker_error_is_correlated_and_reported():
    response = {"type": "error", "id": "turn-2", "message": "failed"}
    with pytest.raises(ProtocolError, match="worker error for request turn-2"):
        correlate_response("turn-2", response)


@pytest.mark.parametrize("payload", [b"NaN", b"1e999", b"Infinity", b'"\\ud800"', b'{"x":1,"x":2}'])
def test_strict_wire_values(payload):
    with pytest.raises(ProtocolError):
        decode_message(b'{"type":"action","id":"a","action":' + payload + b"}\n")


def test_bound_complexity_before_loading(monkeypatch):
    import json

    def forbidden(*args, **kwargs):
        pytest.fail("dense message reached json.loads")

    monkeypatch.setattr(json, "loads", forbidden)
    with pytest.raises(ProtocolError, match="complex"):
        decode_message(b'{"type":"action","id":"a","action":[' + b"0," * 450000 + b"1]}\n")


def test_encoding_budget_before_serialization(monkeypatch):
    import json

    def forbidden(*args, **kwargs):
        pytest.fail("unbounded value reached encoder")

    monkeypatch.setattr(json.JSONEncoder, "iterencode", forbidden)
    cycle = []
    cycle.append(cycle)
    for value in [cycle, ["x" * 4096] * 2048, [0] * 5000, 2**5000, float("nan"), "\ud800"]:
        with pytest.raises(ProtocolError):
            encode_message({"type": "action", "id": "a", "action": value}, 128)


def test_exact_utf8_budget_and_repeated_frames():
    message = {"type": "action", "id": "a", "action": "🙃\n" * 200}
    raw = encode_message(message)
    assert encode_message(message, len(raw)) == raw
    with pytest.raises(ProtocolError):
        encode_message(message, len(raw) - 1)
    with pytest.raises(ProtocolError):
        decode_message(raw + b"\n")
