"""Subprocess-level tests for the persistent bot worker."""

import json
import subprocess
import sys
from pathlib import Path

from gladaitor_engine import parse_loadout
from gladaitor_runner.protocol import encode_message

BOTS = Path(__file__).parent / "fixtures" / "bots"


def _run_worker(
    bot: Path, input_bytes: bytes = b"", *args: str
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "gladaitor_runner.worker", "--bot", str(bot), *args],
        input=input_bytes,
        capture_output=True,
        check=False,
        timeout=10,
    )


def test_startup_repeated_requests_keep_stdout_protocol_clean():
    requests = b"".join(
        encode_message({"type": "act", "id": f"req-{index}", "observation": {"turn": index}})
        for index in (1, 2)
    )
    result = _run_worker(BOTS / "stateful", requests)

    assert result.returncode == 0
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    assert messages[0] == {
        "type": "ready",
        "loadout": {"weapon": "spear", "shield": "scutum"},
    }
    parse_loadout(messages[0]["loadout"])
    assert messages[1:] == [
        {"type": "action", "id": "req-1", "action": {"type": "attack"}},
        {"type": "action", "id": "req-2", "action": {"type": "guard"}},
    ]
    assert b"loading diagnostic" in result.stderr
    assert b"act diagnostic 1" in result.stderr
    assert b"act diagnostic 2" in result.stderr


def test_bot_loading_failure_sends_structured_error_only_on_stdout():
    result = _run_worker(BOTS / "broken")

    assert result.returncode == 1
    assert json.loads(result.stdout) == {
        "type": "error",
        "message": "BotLoadError: "
        + str(BOTS / "broken" / "main.py")
        + " failed to import: RuntimeError: fixture import failure",
    }
    assert b"fixture import failure" in result.stderr


def test_malformed_and_oversized_requests_terminate_cleanly():
    malformed = _run_worker(BOTS / "stateful", b"{broken}\n")
    assert malformed.returncode == 2
    assert json.loads(malformed.stdout) == {
        "type": "ready",
        "loadout": {"weapon": "spear", "shield": "scutum"},
    }
    assert b"malformed JSONL" in malformed.stderr

    oversized = _run_worker(
        BOTS / "stateful",
        b'{"type":"act","id":"large","observation":{"x":"' + b"x" * 150 + b'"}}\n',
        "--max-message-bytes",
        "128",
    )
    assert oversized.returncode == 2
    assert b"byte limit" in oversized.stderr


def test_stdin_eof_after_startup_is_a_clean_exit():
    result = _run_worker(BOTS / "stateful")
    assert result.returncode == 0
    assert json.loads(result.stdout) == {
        "type": "ready",
        "loadout": {"weapon": "spear", "shield": "scutum"},
    }


def test_complete_short_writes_and_zero_progress():
    import pytest

    from gladaitor_runner.worker import _write

    class Short:
        def __init__(self):
            self.data = bytearray()
            self.size = 2

        def write(self, data):
            chunk = data[: self.size]
            self.data.extend(chunk)
            return len(chunk)

        def flush(self):
            pass

    stream = Short()
    _write(stream, b"example\n")
    assert stream.data == b"example\n"
    stream.size = 0
    with pytest.raises(BrokenPipeError):
        _write(stream, b"example\n")


def test_exact_limit_without_newline_fails_before_eof():
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-u",
            "-m",
            "gladaitor_runner.worker",
            "--bot",
            str(BOTS / "stateful"),
            "--max-message-bytes",
            "128",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as p:
        try:
            p.stdin.write(b"x" * 128)
            p.stdin.flush()
            assert p.wait(timeout=5) == 2
            assert b"byte limit" in p.stderr.read()
        finally:
            if p.poll() is None:
                p.kill()
