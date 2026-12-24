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
