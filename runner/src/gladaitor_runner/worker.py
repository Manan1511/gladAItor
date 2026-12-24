"""Child process entry point for one Python bot."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from collections.abc import Sequence
from typing import BinaryIO, cast

from gladaitor_engine import BotLoadError, FolderBot, JSONObject, load_bot

from .isolation import check_isolation
from .protocol import (
    DEFAULT_MAX_MESSAGE_BYTES,
    MIN_WORKER_BYTES,
    ProtocolError,
    decode_message,
    encode_message,
)


def _write(stream: BinaryIO, payload: bytes) -> None:
    view = memoryview(payload)
    while view:
        written = stream.write(view)
        if not written:
            raise BrokenPipeError("worker output made no progress")
        view = view[written:]
    stream.flush()


def _error(
    stream: BinaryIO,
    limit: int,
    message: str,
    request_id: str | None = None,
    *,
    code: str | None = None,
) -> None:
    frame = {"type": "error", "message": message[:500]}
    if code:
        frame["code"] = code
    if request_id is not None:
        frame["id"] = request_id
    try:
        payload = encode_message(frame, limit)
    except ProtocolError:
        frame["message"] = "failed"
        payload = encode_message(frame, limit)
    _write(stream, payload)


def run(
    bot_path: str, max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES, *, isolated: bool = False
) -> int:
    """Reserve a non-inheritable protocol descriptor before loading any bot."""
    sys.stdout.flush()
    with os.fdopen(os.dup(1), "wb", buffering=0) as protocol_out:
        os.dup2(2, 1)
        sys.stdout = sys.stderr
        return _serve(protocol_out, bot_path, max_message_bytes, isolated=isolated)


def _serve(stream: BinaryIO, bot_path: str, limit: int, *, isolated: bool) -> int:
    if isolated:
        try:
            check_isolation()
        except Exception as exc:
            _error(
                stream,
                limit,
                f"isolation check failed: {exc}",
                code="internal",
            )
            return 1
    try:
        bot = load_bot(bot_path)
        ready = encode_message({"type": "ready", "loadout": dict(bot.loadout)}, limit)
    except BotLoadError as exc:
        print(f"bot startup failed: {exc}", file=sys.stderr, flush=True)
        _error(stream, limit, f"BotLoadError: {exc}")
        return 1
    except (Exception, SystemExit):
        traceback.print_exc()
        _error(stream, limit, "worker initialization failed", code="internal")
        return 1
    _write(stream, ready)
    return _actions(stream, bot, limit)


def _actions(stream: BinaryIO, bot: FolderBot, limit: int) -> int:
    while line := sys.stdin.buffer.readline(limit):
        try:
            if len(line) == limit and not line.endswith(b"\n"):
                raise ProtocolError("request exceeds byte limit")
            request = decode_message(line, limit)
            if request["type"] != "act":
                raise ProtocolError("worker accepts only act requests after startup")
        except ProtocolError as exc:
            print(f"worker protocol error: {exc}", file=sys.stderr, flush=True)
            return 2
        request_id = cast(str, request["id"])
        try:
            action = bot.act(cast(JSONObject, request["observation"]))
        except (Exception, SystemExit) as exc:
            traceback.print_exc()
            _error(stream, limit, type(exc).__name__, request_id)
            return 2
        try:
            payload = encode_message({"type": "action", "id": request_id, "action": action}, limit)
        except (Exception, SystemExit):
            traceback.print_exc()
            _error(stream, limit, "invalid output", request_id, code="output")
            return 2
        _write(stream, payload)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run a bot worker from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot", required=True, help="bot folder or main.py path")
    parser.add_argument("--max-message-bytes", type=int, default=DEFAULT_MAX_MESSAGE_BYTES)
    parser.add_argument("--check-isolation", action="store_true")
    args = parser.parse_args(argv)
    if args.max_message_bytes < MIN_WORKER_BYTES:
        parser.error(f"--max-message-bytes must be at least {MIN_WORKER_BYTES}")
    return run(args.bot, args.max_message_bytes, isolated=args.check_isolation)


if __name__ == "__main__":
    raise SystemExit(main())
