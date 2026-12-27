"""Exercise the real worker pipes, including peers that break the JSONL contract."""

import asyncio
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from pathlib import Path
from textwrap import indent
from types import SimpleNamespace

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


READY = """print('{"type":"ready","loadout":{"weapon":"axe"}}')\n"""


def fake_peer(monkeypatch, source, *, executable=sys.executable, **options):
    # Use real pipes and a deliberately broken protocol peer. Bots no longer
    # have access to the protocol via stdout.
    launch = asyncio.create_subprocess_exec

    async def peer(*args, **kwargs):
        return await launch(
            executable, "-I", "-u", "-c", "import sys,os,time,json\n" + source, **kwargs
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", peer)
    return BotProcess(BOTS / "stateful", **options)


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
async def test_parent_validates_loadout(monkeypatch):
    bot = fake_peer(monkeypatch, READY.replace("axe", "unknown"))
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
async def test_timeout_includes_flushing_stdin(monkeypatch):
    bot = fake_peer(
        monkeypatch, READY + "time.sleep(60)", action_timeout=0.25, shutdown_timeout=0.1
    )
    await bot.start()
    with pytest.raises(RequestTimeoutError):
        await bot.request_action({"data": "x" * 900_000})
    await assert_closed(bot)


CLOSE_STDOUT = """
print(f'closing stdout in pid={os.getpid()} parent={os.getppid()}', file=sys.stderr, flush=True)
if sys.platform == 'win32':
    import msvcrt, _winapi
    crt_stdout = msvcrt.get_osfhandle(1)
    native_stdout = _winapi.GetStdHandle(_winapi.STD_OUTPUT_HANDLE)
    print(f'shared CRT/Win32 handle={crt_stdout == native_stdout}', file=sys.stderr, flush=True)
    os.close(1)
    if native_stdout != crt_stdout:
        _winapi.CloseHandle(native_stdout)
else:
    os.close(1)
print(f'stdout closed, peer alive pid={os.getpid()}', file=sys.stderr, flush=True)
time.sleep(60)
"""


@pytest.mark.parametrize(
    ("action", "executable"),
    [
        pytest.param("os._exit(23)", sys.executable, id="crash"),
        pytest.param(CLOSE_STDOUT, sys.executable, id="live-eof"),
        pytest.param(CLOSE_STDOUT, sys._base_executable, id="direct-live-eof"),
    ],
)
@run_async
async def test_crash_or_unexpected_eof(monkeypatch, action, executable):
    bot = fake_peer(
        monkeypatch,
        READY + "sys.stdin.readline()\n" + action,
        executable=executable,
        shutdown_timeout=0.1,
    )
    read_frame = bot._read_frame
    read_state = None

    async def checked_read_frame(proc):
        nonlocal read_state
        try:
            return await read_frame(proc)
        except asyncio.CancelledError:
            read_state = (
                f"launched_pid={proc.pid}, returncode={proc.returncode}, "
                f"stdout.at_eof()={proc.stdout.at_eof()}"
            )
            raise
        except WorkerExitedError as exc:
            if action == CLOSE_STDOUT:
                assert str(exc) == "unexpected EOF from worker"
                await wait_for_log(bot, "stdout closed, peer alive")
                assert proc.returncode is None
                if executable == sys._base_executable:
                    marker = f"stdout closed, peer alive pid={proc.pid}"
                    assert marker in bot.stderr_text.splitlines()
            raise

    monkeypatch.setattr(bot, "_read_frame", checked_read_frame)
    await bot.start()
    try:
        with pytest.raises(WorkerExitedError):
            await bot.request_action({})
    except RequestTimeoutError as exc:
        exc.add_note(
            f"Python {sys.version.split()[0]}, executable={executable!r}, "
            f"event loop={type(asyncio.get_running_loop()).__name__}\n"
            f"Read at cancellation: {read_state}\n"
            f"Post-close marker received: {'stdout closed, peer alive' in bot.stderr_text}\n"
            f"Peer stderr: {bot.stderr_text!r}"
        )
        raise
    finally:
        await bot.close()
    await assert_closed(bot)


@run_async
async def test_read_frame_reports_eof_without_os_pipe():
    stdout = asyncio.StreamReader()
    stdout.feed_eof()
    worker = BotProcess(BOTS / "stateful")
    with pytest.raises(WorkerExitedError, match="unexpected EOF from worker"):
        await worker._read_frame(SimpleNamespace(stdout=stdout))


def test_live_eof_with_owned_pipe(tmp_path):
    # A control with no asyncio transport and an explicitly closed parent writer.
    read_fd, write_fd = os.pipe()
    log_path = tmp_path / "stderr.txt"
    with (
        os.fdopen(read_fd, "rb") as reader,
        os.fdopen(write_fd, "wb") as writer,
        log_path.open("wb") as stderr,
    ):
        proc = subprocess.Popen(
            [sys._base_executable, "-I", "-u", "-c", "import os,sys,time\n" + CLOSE_STDOUT],
            stdin=subprocess.DEVNULL,
            stdout=writer,
            stderr=stderr,
        )
        writer.close()
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                result = pool.submit(reader.read, 1).result(timeout=5)
                assert result == b""
                assert proc.poll() is None, "EOF arrived after peer exit"
            except (AssertionError, TimeoutError) as exc:
                exc.add_note(f"launched_pid={proc.pid}, peer stderr={log_path.read_bytes()!r}")
                raise
            finally:
                proc.kill()
                proc.wait(timeout=5)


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
async def test_bad_response_invalidates_worker(monkeypatch, line, error):
    bot = fake_peer(
        monkeypatch,
        READY + f"sys.stdin.readline()\nsys.stdout.buffer.write({line!r})\ntime.sleep(60)",
        max_message_bytes=128,
        shutdown_timeout=0.1,
    )
    await bot.start()
    with pytest.raises(error) as caught:
        await bot.request_action({})
    assert type(caught.value) is error
    await assert_closed(bot)


@run_async
async def test_oversized_startup_does_not_block_shutdown(monkeypatch):
    bot = fake_peer(monkeypatch, "sys.stdout.buffer.write(b'x' * 2_000_000)", max_message_bytes=128)
    with pytest.raises(ProtocolError, match="byte limit"):
        await bot.start()
    await assert_closed(bot)


@run_async
async def test_response_exactly_at_byte_limit(monkeypatch):
    source = (
        READY
        + """
req = json.loads(sys.stdin.readline())
line = json.dumps(dict(type='action',id=req['id'],action=None))
sys.stdout.buffer.write(line.ljust(127).encode()+bytes([10]))
"""
    )
    bot = fake_peer(monkeypatch, source, max_message_bytes=128)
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
    with pytest.raises(WorkerExecutionError, match=r"request [0-9a-f]{32}: OSError"):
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


@run_async
async def test_stdout_descriptor_and_idle_thread(tmp_path):
    bot = make_bot(
        tmp_path,
        startup="""
import threading
os.write(1,b'load diagnostic')
def later():
    time.sleep(.05)
    print('idle print')
threading.Thread(target=later).start()
""",
        action="""print('from act', file=sys.__stdout__)
os.write(1,b'{"type":"action","id":"2","action":null}\\n')
return 42""",
    )
    try:
        await bot.start()
        await wait_for_log(bot, "idle print")
        assert await bot.request_action({}) == 42
    finally:
        await bot.close()
    assert "load diagnostic" in bot.stderr_text
    assert "from act" in bot.stderr_text
    assert '"id":"2"' in bot.stderr_text


@run_async
async def test_dense_bot_does_not_block_peer(tmp_path):
    from gladaitor_runner.protocol import WorkerOutputError

    bad = make_bot(tmp_path, action="return [0]*450000")
    good = BotProcess(BOTS / "stateful", action_timeout=0.5)
    try:
        await asyncio.gather(bad.start(), good.start())
        failure, move = await asyncio.gather(
            bad.request_action({}), good.request_action({}), return_exceptions=True
        )
        assert isinstance(failure, WorkerOutputError)
        assert move == {"type": "attack"}
    finally:
        await asyncio.gather(bad.close(), good.close())


@run_async
async def test_deadline_rechecked_after_sync_decode(monkeypatch):
    import time

    from gladaitor_runner import process

    bot = BotProcess(BOTS / "stateful", action_timeout=0.1)
    await bot.start()
    original = process.decode_message

    def delayed(*args):
        time.sleep(0.15)
        return original(*args)

    monkeypatch.setattr(process, "decode_message", delayed)
    with pytest.raises(RequestTimeoutError):
        await bot.request_action({})
    await assert_closed(bot)


@pytest.mark.parametrize("stale", ["req['id']", "'2'"])
@run_async
async def test_queued_response_never_used_for_next_turn(monkeypatch, stale):
    source = (
        READY
        + f"""
req=json.loads(sys.stdin.readline())
print(json.dumps(dict(type='action',id=req['id'],action=1)))
time.sleep(.02)
print(json.dumps(dict(type='action',id={stale},action=2)))
sys.stdin.readline()
"""
    )
    bot = fake_peer(monkeypatch, source)
    try:
        await bot.start()
        with pytest.raises(ProtocolError):
            assert await bot.request_action({}) == 1
            await asyncio.sleep(0.05)
            await bot.request_action({})
    finally:
        await bot.close()


@pytest.mark.parametrize("action", ["raise SystemExit(0)", "raise type('E'*300,(Exception,),{})()"])
@run_async
async def test_bounded_action_error(tmp_path, action):
    bot = make_bot(tmp_path, action=action, max_message_bytes=128)
    await bot.start()
    with pytest.raises(WorkerExecutionError):
        await bot.request_action({})
    assert bot.returncode == 2


@run_async
async def test_bounded_startup_error(tmp_path):
    from gladaitor_runner.process import BotLoadError

    bot = make_bot(tmp_path, startup="raise RuntimeError('é'*500)", max_message_bytes=128)
    with pytest.raises(BotLoadError):
        await bot.start()
    await assert_closed(bot)


@run_async
async def test_cleanup_cannot_mask_primary_or_finally(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, action="raise SystemExit(0)")
    await bot.start()
    original = bot._reap

    async def fail(proc):
        await original(proc)
        raise TransportError("failed cleanup")

    monkeypatch.setattr(bot, "_reap", fail)
    with pytest.raises(WorkerExecutionError, match="SystemExit"):
        try:
            await bot.request_action({})
        finally:
            await bot.close()
    assert isinstance(bot.cleanup_error, TransportError)
    await assert_closed(bot)


@run_async
async def test_retry_failed_cleanup_of_live_worker(tmp_path, monkeypatch):
    bot = make_bot(tmp_path, action="print('busy')\ntime.sleep(5)", shutdown_timeout=0.05)
    await bot.start()
    request = asyncio.create_task(bot.request_action({}))
    await wait_for_log(bot, "busy")

    async def fail(proc):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(bot, "_reap", fail)
        with pytest.raises(TransportError):
            await bot.close()
        with pytest.raises(asyncio.CancelledError):
            await request
    await bot.close()
    await assert_closed(bot)


@run_async
async def test_observation_failure_distinct_from_peer(tmp_path):
    from gladaitor_runner.process import ObservationError

    bot = make_bot(tmp_path, max_message_bytes=128)
    await bot.start()
    with pytest.raises(ObservationError):
        await bot.request_action({"data": "x" * 200})
    await assert_closed(bot)


@run_async
async def test_unsolicited_message_at_shutdown(monkeypatch):
    bot = fake_peer(monkeypatch, READY + "sys.stdin.read()\nprint('extra')")
    await bot.start()
    with pytest.raises(ProtocolError, match="unsolicited"):
        await bot.close()
    await assert_closed(bot)


@run_async
async def test_failed_spawn_is_infrastructure(monkeypatch):
    from gladaitor_runner.process import LaunchError

    async def fail(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fail)
    bot = BotProcess(BOTS / "stateful")
    with pytest.raises(LaunchError):
        await bot.start()
    assert bot.returncode is None
    await bot.close()
