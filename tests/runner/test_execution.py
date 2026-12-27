"""Backend lifecycle, input staging and cancellation without a daemon."""

import asyncio
import os
import threading
from pathlib import Path

import pytest

from gladaitor_runner import BotProcess, execution
from gladaitor_runner.process import LaunchError

BOT = Path(__file__).parent / "fixtures/bots/stateful"


@pytest.mark.skipif(os.name != "posix", reason="POSIX host")
def test_backend_selection_and_no_local_fallback(monkeypatch):
    with pytest.raises(ValueError, match="backend"):
        BotProcess(BOT, backend="unknown")

    def unavailable(*args):
        raise execution.BackendError("daemon unavailable")

    monkeypatch.setattr(execution, "_docker", unavailable)

    async def check():
        bot = BotProcess(BOT, backend="docker")
        with pytest.raises(LaunchError, match="daemon unavailable"):
            await bot.start()
        assert bot.returncode is None
        assert bot.cleanup_error
        monkeypatch.setattr(execution, "_docker", lambda *args: "")
        await bot.close()
        assert not bot._execution.needs_cleanup

    asyncio.run(check())


@pytest.mark.skipif(os.name != "posix", reason="POSIX host")
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "directory", "size"])
def test_no_links_or_special_files(tmp_path, kind):
    bot = tmp_path / "bot"
    bot.mkdir()
    (bot / "main.py").write_text("pass")
    target = tmp_path / "private"
    target.write_text("test")
    extra = bot / "extra"
    if kind == "symlink":
        extra.symlink_to(target)
    elif kind == "hardlink":
        extra.hardlink_to(target)
    elif kind == "fifo":
        os.mkfifo(extra)
    elif kind == "directory":
        extra.symlink_to(tmp_path, target_is_directory=True)
    else:
        with extra.open("wb") as stream:
            stream.truncate(16 * 1024**2 + 1)
    with pytest.raises(execution.BackendError):
        execution._snapshot(bot, tmp_path / "copy")


@pytest.mark.skipif(os.name != "posix", reason="POSIX host")
def test_cancel_during_create_retries_failed_removal_before_returning(monkeypatch):
    started = threading.Event()
    resume = threading.Event()
    removals = []

    def control(command, *args):
        if command == "create":
            started.set()
            assert resume.wait(5)
            return "a" * 64
        if command == "ps":
            assert args[-1].startswith("label=org.gladaitor.worker=gladaitor-")
            return "a" * 64
        assert command == "rm" and args == ("--force", "a" * 64)
        removals.append(command)
        if len(removals) == 1:
            raise execution.BackendError("temporary removal failure")
        return "a" * 64

    monkeypatch.setattr(execution, "_docker", control)

    async def check():
        bot = BotProcess(BOT, backend="docker")
        task = asyncio.create_task(bot.start())
        assert await asyncio.to_thread(started.wait, 3)
        task.cancel()
        await asyncio.sleep(0.01)
        task.cancel()
        resume.set()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert caught.value.__cause__ is None
        assert len(removals) == 2
        assert not bot._execution.needs_cleanup
        await bot.close()
        await bot.close()
        assert len(removals) == 2
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(check())


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_local_descendant_holding_inherited_pipes(tmp_path):
    (tmp_path / "main.py").write_text("""
import subprocess,sys
LOADOUT={'weapon':'axe'}
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(15)'])
def act(obs): return child.pid
""")

    async def check():
        bot = BotProcess(tmp_path, shutdown_timeout=0.1)
        try:
            await bot.start()
            child = await bot.request_action({})
        finally:
            await bot.close()
        assert bot.returncode == 0
        assert bot._proc.stderr.at_eof()
        assert bot._proc.stdout.at_eof()
        async with asyncio.timeout(2):
            while True:
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    break
                await asyncio.sleep(0.01)

    asyncio.run(check())


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_local_detached_pipe_is_closed(tmp_path):
    from gladaitor_runner.process import TransportError

    # Detached fixture exits on its own, outside the trusted worker group.
    (tmp_path / "main.py").write_text("""
import subprocess,sys
LOADOUT={'weapon':'axe'}
child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(1)'],start_new_session=True)
def act(obs): return None
""")

    async def check():
        bot = BotProcess(tmp_path, shutdown_timeout=0.1)
        await bot.start()
        with pytest.raises(TransportError, match="pipes remained open"):
            await bot.close()
        assert bot.returncode == 0
        assert bot._proc.stderr.at_eof()
        await bot.close()

    asyncio.run(check())


def test_missing_isolation_fails_before_import(monkeypatch):
    import io

    from gladaitor_runner import worker

    def missing():
        raise RuntimeError("no CPU quota")

    monkeypatch.setattr(worker, "check_isolation", missing)
    monkeypatch.setattr(worker, "load_bot", lambda path: pytest.fail("bot imported"))
    stream = io.BytesIO()
    assert worker._serve(stream, str(BOT), 128, isolated=True) == 1
    response = worker.decode_message(stream.getvalue(), 128)
    assert response["code"] == "internal" and "no CPU quota" in response["message"]
