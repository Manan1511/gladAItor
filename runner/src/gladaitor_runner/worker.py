"""Child process entry point for one trusted Python bot."""

from __future__ import annotations

import argparse
import contextlib
import sys
import traceback
from collections.abc import Sequence
from typing import TextIO, cast

from gladaitor_engine import JSONObject, load_bot

from .protocol import (
    DEFAULT_MAX_MESSAGE_BYTES,
    ProtocolError,
    decode_message,
    encode_message,
)


def _write(stream: TextIO, message: object, max_message_bytes: int) -> None:
    """Write a protocol message without using the diagnostic stream."""
    if not isinstance(message, dict):
        raise ProtocolError("internal protocol output must be an object")
    stream.buffer.write(encode_message(message, max_message_bytes))
    stream.buffer.flush()


def run(bot_path: str, max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES) -> int:
    """Load one bot and serve JSONL requests until stdin closes."""
    protocol_out = sys.stdout
    diagnostic = sys.stderr
    try:
        with contextlib.redirect_stdout(diagnostic):
            bot = load_bot(bot_path)
        _write(protocol_out, {"type": "ready", "loadout": dict(bot.loadout)}, max_message_bytes)
    except Exception as exc:
        print(f"bot startup failed: {type(exc).__name__}: {exc}", file=diagnostic, flush=True)
        try:
            _write(
                protocol_out,
                {"type": "error", "message": f"{type(exc).__name__}: {exc}"[:500]},
                max_message_bytes,
            )
        except ProtocolError as write_exc:
            print(f"could not send startup error: {write_exc}", file=diagnostic, flush=True)
        return 1

    input_stream = sys.stdin.buffer
    while True:
        line = input_stream.readline(max_message_bytes + 1)
        if not line:
            return 0
        try:
            request = decode_message(line, max_message_bytes)
            if request["type"] != "act":
                raise ProtocolError("worker accepts only act requests after startup")
            request_id = request["id"]
            observation = cast(JSONObject, request["observation"])
            try:
                with contextlib.redirect_stdout(diagnostic):
                    action = bot.act(observation)
                response = {"type": "action", "id": request_id, "action": action}
                payload = encode_message(response, max_message_bytes)
            except Exception as exc:
                traceback.print_exc(file=diagnostic)
                _write(
                    protocol_out,
                    {"type": "error", "id": request_id, "message": type(exc).__name__},
                    max_message_bytes,
                )
                return 2
            protocol_out.buffer.write(payload)
            protocol_out.buffer.flush()
        except Exception as exc:
            print(f"worker protocol/action error: {type(exc).__name__}: {exc}", file=diagnostic)
            traceback.print_exc(file=diagnostic)
            diagnostic.flush()
            return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Run a bot worker from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot", required=True, help="trusted bot folder or main.py path")
    parser.add_argument(
        "--max-message-bytes",
        type=int,
        default=DEFAULT_MAX_MESSAGE_BYTES,
        help="maximum encoded JSONL message size, including its newline",
    )
    args = parser.parse_args(argv)
    if args.max_message_bytes < 1:
        parser.error("--max-message-bytes must be positive")
    return run(args.bot, args.max_message_bytes)


if __name__ == "__main__":
    raise SystemExit(main())
