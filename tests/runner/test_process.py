"""Exercise the real worker pipes, including peers that break the JSONL contract."""

import asyncio
import os
from functools import wraps
from pathlib import Path
from textwrap import indent

import pytest

from gladaitor_engine import parse_loadout
from gladaitor_runner import BotProcess, ProtocolError
from gladaitor_runner.process import (
    RequestTimeoutError,
    StartupError,
    TransportError,
    WorkerExitedError,
)
from gladaitor_runner.protocol import RequestIdMismatchError, WorkerExecutionError

BOTS = Path(__file__).parent / "fixtures" / "bots"


def run_async(test):
    @wraps(test)
    def run(*args, **kwargs):
        async def scenario():
            async with asyncio.timeout(15):
                await test(*args, **kwargs)
            # Check before asyncio.run cancels any forgotten background tasks.
            assert asyncio.all_tasks() == {asyncio.current_task()}

        asyncio.run(scenario())

    return run


def make_bot(folder, *, startup="", action="return {'type': 'wait'}", **options):
    source = (
        "import os, sys, time\n"
        "LOADOUT = {'weapon': 'axe'}\n"
        f"{startup}\n"
        "def act(observation):\n" + indent(action, "    ") + "\n"
    )
    (folder / "main.py").write_text(source, encoding="utf-8")
    return BotProcess(folder, **options)


async def wait_for_log(bot, marker):
    while marker not in bot.stderr_text:
        assert bot.returncode is None, bot.stderr_text
        await asyncio.sleep(0.01)


async def assert_closed(bot):
    assert bot.returncode is not None
    with pytest.raises(RuntimeError, match="not running"):
        await bot.request_action({})
    await bot.close()


@run_async
async def test_persistent_worker_and_repeated_close():
    bot = BotProcess(BOTS / "stateful")
    try:
        assert await bot.start() == parse_loadout({"weapon": "spear", "shield": "scutum"})
        with pytest.raises(RuntimeError, match="already started"):
            await bot.start()
        assert await bot.request_action({"turn": 1}) == {"type": "attack"}
        assert await bot.request_action({"turn": 2}) == {"type": "guard"}
    finally:
        await asyncio.gather(bot.close(), bot.close())
    assert bot.returncode == 0
    assert bot.stderr_text.count("loading diagnostic") == 1
    await assert_closed(bot)


@run_async
async def test_independent_bots_and_one_outstanding_request(tmp_path):
    # Block one bot until the other has answered, without measuring their speed.
    release = tmp_path / "release"
    slow = make_bot(
        tmp_path,
        action=(
            "print('waiting')\n"
            f"while not os.path.exists({str(release)!r}): time.sleep(0.01)\n"
            "return observation['legal_moves'][0]"
        ),
    )
    other = BotProcess(BOTS / "stateful")
    try:
        await asyncio.gather(slow.start(), other.start())
        request = asyncio.create_task(slow.request_action({"legal_moves": [{"type": "wait"}]}))
        await wait_for_log(slow, "waiting")
        with pytest.raises(RuntimeError, match="busy"):
            await slow.request_action({})
        assert await other.request_action({}) == {"type": "attack"}
        release.touch()
        assert await request == {"type": "wait"}
    finally:
        await asyncio.gather(slow.close(), other.close())


@run_async
async def test_failed_bot_import():
    bot = BotProcess(BOTS / "broken")
    with pytest.raises(StartupError, match="fixture import failure"):
        await bot.start()
    await assert_closed(bot)


@run_async
async def test_parent_validates_loadout(tmp_path):
    bot = make_bot(
        tmp_path,
        startup="""print('{"type":"ready","loadout":{"weapon":"unknown"}}', file=sys.__stdout__)""",
    )
    with pytest.raises(StartupError, match="invalid worker loadout"):
        await bot.start()
    await assert_closed(bot)


@run_async
async def test_startup_timeout(tmp_path):
    bot = make_bot(tmp_path, startup="time.sleep(60)", startup_timeout=0.5, shutdown_timeout=0.1)
    with pytest.raises(StartupError, match="timed out"):
        await bot.start()
    await assert_closed(bot)


@run_async
async def test_action_timeout(tmp_path):
    bot = make_bot(tmp_path, action="time.sleep(60)", action_timeout=0.25, shutdown_timeout=0.1)
    await bot.start()
    with pytest.raises(RequestTimeoutError):
        await bot.request_action({})
    await assert_closed(bot)


@run_async
async def test_timeout_includes_flushing_stdin(tmp_path):
    # Simulate a worker which announces readiness but never consumes the request.
    bot = make_bot(
        tmp_path,
        startup=(
            """print('{"type":"ready","loadout":{"weapon":"axe"}}', file=sys.__stdout__)\n"""
            "time.sleep(60)"
        ),
        action_timeout=0.25,
        shutdown_timeout=0.1,
    )
    await bot.start()
    with pytest.raises(RequestTimeoutError):
        await bot.request_action({"data": "x" * 900_000})
    await assert_closed(bot)


@pytest.mark.parametrize("action", ["os._exit(23)", "os.close(1)\ntime.sleep(60)"])
@run_async
async def test_crash_or_unexpected_eof(tmp_path, action):
    bot = make_bot(tmp_path, action=action, shutdown_timeout=0.1)
    await bot.start()
    with pytest.raises(WorkerExitedError):
        await bot.request_action({})
    await assert_closed(bot)


@pytest.mark.parametrize(
    ("line", "error"),
    [
        (b"{invalid}\n", ProtocolError),
        (b'{"type":"action"}\n', ProtocolError),
        (b'{"type":"action","id":"wrong","action":null}\n', RequestIdMismatchError),
        (b'{"type":"error","id":"wrong","message":"failure"}\n', RequestIdMismatchError),
        (b"x" * 128, ProtocolError),  # no newline, must fail before EOF
    ],
)
@run_async
async def test_bad_response_invalidates_worker(tmp_path, line, error):
    bot = make_bot(
        tmp_path,
        action=f"sys.__stdout__.buffer.write({line!r})\ntime.sleep(60)",
        max_message_bytes=128,
        shutdown_timeout=0.1,
    )
    await bot.start()
    with pytest.raises(error) as caught:
        await bot.request_action({})
    assert type(caught.value) is error
    await assert_closed(bot)


@run_async
async def test_oversized_startup_does_not_block_shutdown(tmp_path):
    bot = make_bot(
        tmp_path,
        startup="sys.__stdout__.buffer.write(b'x' * 2_000_000)",
        max_message_bytes=128,
    )
    with pytest.raises(ProtocolError, match="byte limit"):
        await bot.start()
    await assert_closed(bot)


@run_async
async def test_response_exactly_at_byte_limit(tmp_path):
    # Pad the frame with JSON whitespace, leaving one byte for the newline.
    line = b'{"type":"action","id":"1","action":null}'.ljust(127) + b"\n"
    bot = make_bot(
        tmp_path,
        action=f"sys.__stdout__.buffer.write({line!r})\nos._exit(0)",
        max_message_bytes=128,
    )
    try:
        await bot.start()
        assert await bot.request_action({}) is None
    finally:
        await bot.close()
    await assert_closed(bot)


@run_async
async def test_worker_reports_execution_failure(tmp_path):
    bot = make_bot(tmp_path, action="raise OSError('fixture action failure')")
    await bot.start()
    with pytest.raises(WorkerExecutionError, match="request 1: OSError"):
        await bot.request_action({})
    assert "fixture action failure" in bot.stderr_text
    await assert_closed(bot)


@run_async
async def test_transport_failure(tmp_path, monkeypatch):
    bot = make_bot(tmp_path)
    await bot.start()

    async def broken_pipe(writer):
        raise BrokenPipeError

    monkeypatch.setattr(asyncio.StreamWriter, "drain", broken_pipe)
    with pytest.raises(TransportError):
        await bot.request_action({})
    await assert_closed(bot)


@pytest.mark.parametrize("limit", [0, 7, 65536])
@run_async
async def test_stderr_always_drained_and_byte_bounded(tmp_path, limit):
    emit = "sys.stderr.buffer.write(b'x' * 2_000_000 + b'\\xffEND')"
    bot = make_bot(
        tmp_path,
        startup=emit,
        action=emit + "\nreturn None",
        stderr_limit=limit,
    )
    try:
        await bot.start()
        assert await bot.request_action({}) is None
    finally:
        await bot.close()
    assert bot.stderr_total_bytes == 4_000_008
    assert bot.stderr_discarded_bytes == 4_000_008 - limit
    assert bot.stderr_text == ("x" * (limit - 4) + "\ufffdEND" if limit else "")


@pytest.mark.parametrize("stage", ["startup", "action"])
@run_async
async def test_cancellation_cleans_up_before_propagating(tmp_path, stage):
    block = "print('blocked')\ntime.sleep(60)"
    bot = make_bot(tmp_path, **{stage: block}, shutdown_timeout=0.1)
    if stage == "startup":
        task = asyncio.create_task(bot.start())
    else:
        await bot.start()
        task = asyncio.create_task(bot.request_action({}))
    await wait_for_log(bot, "blocked")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await assert_closed(bot)


@run_async
async def test_close_during_request(tmp_path):
    bot = make_bot(tmp_path, action="print('blocked')\ntime.sleep(60)", shutdown_timeout=0.1)
    await bot.start()
    request = asyncio.create_task(bot.request_action({}))
    await wait_for_log(bot, "blocked")
    await bot.close()
    with pytest.raises(asyncio.CancelledError):
        await request
    await assert_closed(bot)


@run_async
async def test_cleanup_error_cannot_mask_request_cancellation(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, action="print('blocked')\ntime.sleep(60)", shutdown_timeout=0.1)
    await bot.start()
    request = asyncio.create_task(bot.request_action({}))
    await wait_for_log(bot, "blocked")
    reap = bot._reap

    async def fail_after_exit(proc):
        await reap(proc)
        raise TransportError("cleanup failed")

    monkeypatch.setattr(bot, "_reap", fail_after_exit)
    request.cancel()
    with pytest.raises(asyncio.CancelledError) as caught:
        await request
    assert isinstance(caught.value.__cause__, TransportError)
    assert bot.returncode is not None


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX SIGTERM handling")
@run_async
async def test_cancel_close_and_force_kill(tmp_path):
    bot = make_bot(
        tmp_path,
        startup=(
            "import atexit, signal\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "def stuck():\n"
            "    print('exiting', file=sys.stderr)\n"
            "    time.sleep(60)\n"
            "atexit.register(stuck)"
        ),
        shutdown_timeout=0.5,
    )
    await bot.start()
    closing = asyncio.create_task(bot.close())
    await wait_for_log(bot, "exiting")
    closing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closing
    assert bot.returncode == -9
    await assert_closed(bot)
