"""Async management of a single trusted development worker. No sandboxing."""

from __future__ import annotations

import asyncio
import math
import os
import sys
from collections.abc import Coroutine
from contextlib import suppress
from pathlib import Path
from typing import Any, TypeVar

from gladaitor_engine import InvalidLoadoutError, JSONObject, JSONValue, Loadout, parse_loadout

from .protocol import (
    DEFAULT_MAX_MESSAGE_BYTES,
    ProtocolError,
    correlate_response,
    decode_message,
    encode_message,
)

_T = TypeVar("_T")
_CHUNK = 16 * 1024


class StartupError(RuntimeError):
    """The worker could not start, load its bot or supply a valid loadout."""


class RequestTimeoutError(TimeoutError):
    """The action exchange exceeded its development deadline."""


class WorkerExitedError(RuntimeError):
    """The worker exited or closed stdout before sending a response."""


class TransportError(RuntimeError):
    """An operating system error interrupted pipe communication."""


class BotProcess:
    """One persistent worker. Call start once and always await close in a finally block."""

    def __init__(
        self,
        bot_path: str | Path,
        *,
        startup_timeout: float = 5.0,
        action_timeout: float = 5.0,
        shutdown_timeout: float = 1.0,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
        stderr_limit: int = 64 * 1024,
    ) -> None:
        """Set deadlines in seconds and log and JSONL limits in bytes.

        The shutdown timeout applies to each escalation stage. The JSONL limit
        includes its newline. Zero log retention still drains and counts stderr.
        """
        for seconds in (startup_timeout, action_timeout, shutdown_timeout):
            if not math.isfinite(seconds) or seconds <= 0:
                raise ValueError("timeouts must be finite and positive")
        if type(max_message_bytes) is not int or max_message_bytes < 2:
            raise ValueError("max_message_bytes must be an integer of at least 2")
        if type(stderr_limit) is not int or stderr_limit < 0:
            raise ValueError("stderr_limit must be a non-negative integer")

        self._path = Path(bot_path).resolve()
        self._startup_timeout = startup_timeout
        self._action_timeout = action_timeout
        self._shutdown_timeout = shutdown_timeout
        self._limit = max_message_bytes
        self._stderr_limit = stderr_limit
        self._tail = bytearray()
        self._received = 0
        self._sequence = 0
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: asyncio.Task[object] | None = None
        self._drain: asyncio.Task[None] | None = None
        self._closing: asyncio.Task[None] | None = None

    @property
    def stderr_text(self) -> str:
        """Decode recent diagnostics, replacing invalid or partially retained UTF-8."""
        return self._tail.decode("utf-8", errors="replace")

    @property
    def stderr_total_bytes(self) -> int:
        """Count all diagnostics received, even when retention is disabled."""
        return self._received

    @property
    def stderr_discarded_bytes(self) -> int:
        """Count bytes dropped from the beginning of the diagnostic stream."""
        return self._received - len(self._tail)

    @property
    def returncode(self) -> int | None:
        """Return the worker exit status once it is available."""
        return self._proc.returncode if self._proc else None

    async def start(self) -> Loadout:
        """Launch the worker and return the engine-validated loadout."""
        if self._proc or self._pending or self._closing:
            raise RuntimeError("worker already started or closed")
        return await self._run(self._startup(), startup=True)

    async def request_action(self, observation: JSONObject) -> JSONValue:
        """Return raw action JSON for the caller to pass to the engine."""
        if self._closing or self._proc is None:
            raise RuntimeError("worker not running")
        if self._pending:
            raise RuntimeError("worker already busy")
        self._sequence += 1
        return await self._run(self._exchange(self._proc, str(self._sequence), observation))

    async def _run(self, operation: Coroutine[Any, Any, _T], *, startup: bool = False) -> _T:
        # Register ownership before yielding so close() can stop even an in-flight launch.
        task = asyncio.create_task(operation)
        self._pending = task
        timeout = self._startup_timeout if startup else self._action_timeout
        try:
            async with asyncio.timeout(timeout):
                return await task
        except asyncio.CancelledError as exc:
            await self._finish_close(exc)
            raise
        except BaseException as exc:
            await self.close()
            if isinstance(exc, TimeoutError):
                if startup:
                    raise StartupError("worker startup timed out") from exc
                raise RequestTimeoutError("action request timed out") from exc
            if isinstance(exc, OSError):
                raise TransportError("worker pipe failed") from exc
            raise
        finally:
            self._pending = None

    async def _startup(self) -> Loadout:
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-u",
                "-m",
                "gladaitor_runner.worker",
                "--bot",
                str(self._path),
                "--max-message-bytes",
                str(self._limit),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # readuntil excludes the separator from the StreamReader limit.
                limit=self._limit - 1,
                env={k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
            )
        except OSError as exc:
            raise StartupError("could not launch worker") from exc
        self._proc = proc
        assert proc.stderr is not None
        self._drain = asyncio.create_task(self._read_stderr(proc.stderr))
        response = await self._receive(proc)
        if response["type"] == "error" and "id" not in response:
            raise StartupError(str(response["message"]))
        if response["type"] != "ready":
            raise ProtocolError("expected ready at startup")
        try:
            return parse_loadout(response["loadout"])
        except InvalidLoadoutError as exc:
            raise StartupError("invalid worker loadout") from exc

    async def _exchange(
        self, proc: asyncio.subprocess.Process, request_id: str, observation: JSONObject
    ) -> JSONValue:
        if proc.returncode is not None:
            raise WorkerExitedError(f"worker exited with status {proc.returncode}")
        assert proc.stdin is not None
        message = encode_message(
            {"type": "act", "id": request_id, "observation": observation}, self._limit
        )
        proc.stdin.write(message)
        await proc.stdin.drain()
        return correlate_response(request_id, await self._receive(proc))

    async def _receive(self, proc: asyncio.subprocess.Process) -> JSONObject:
        assert proc.stdout is not None
        try:
            line = await proc.stdout.readuntil(b"\n")
        except asyncio.LimitOverrunError as exc:
            raise ProtocolError(f"response exceeds {self._limit} byte limit") from exc
        except asyncio.IncompleteReadError as exc:
            if exc.partial:
                raise ProtocolError("truncated worker response") from exc
            raise WorkerExitedError("unexpected EOF from worker") from exc
        return decode_message(line, self._limit)

    async def _read_stderr(self, stream: asyncio.StreamReader) -> None:
        while chunk := await stream.read(_CHUNK):
            self._received += len(chunk)
            if self._stderr_limit:
                self._tail.extend(chunk)
                del self._tail[: -self._stderr_limit]

    async def close(self) -> None:
        """Reap the worker once, completing cleanup before propagating cancellation."""
        await self._finish_close(None)

    async def _finish_close(self, cancelled: asyncio.CancelledError | None) -> None:
        if self._closing is None:
            self._closing = asyncio.create_task(self._shutdown())
        # wait() lets the shared shutdown continue if this particular caller is cancelled.
        while not self._closing.done():
            try:
                await asyncio.wait((self._closing,))
            except asyncio.CancelledError as exc:
                cancelled = exc
        if cancelled is not None:
            raise cancelled from self._closing.exception()
        self._closing.result()

    async def _shutdown(self) -> None:
        if self._pending and not self._pending.done():
            self._pending.cancel()
            await asyncio.gather(self._pending, return_exceptions=True)
        proc = self._proc
        if proc is None:
            return
        assert proc.stdin and proc.stdout and self._drain
        proc.stdin.close()
        # An overfull stdout can pause the pipe and prevent Process.wait() from finishing.
        drains = (self._drain, asyncio.create_task(_discard(proc.stdout)))
        try:
            await self._reap(proc)
            await asyncio.wait(drains, timeout=self._shutdown_timeout)
        finally:
            for task in drains:
                task.cancel()
            await asyncio.gather(*drains, return_exceptions=True)
        for task in drains:
            if not task.cancelled() and task.exception() is not None:
                raise TransportError("failed to drain worker output") from task.exception()

    async def _reap(self, proc: asyncio.subprocess.Process) -> None:
        for signal in (None, proc.terminate, proc.kill):
            if signal is not None:
                with suppress(ProcessLookupError):
                    signal()
            try:
                async with asyncio.timeout(self._shutdown_timeout):
                    await proc.wait()
                return
            except TimeoutError:
                # A descendant holding an inherited pipe can delay wait() after exit.
                if proc.returncode is not None:
                    return
        raise TransportError("worker did not exit after kill")


async def _discard(stream: asyncio.StreamReader) -> None:
    while await stream.read(_CHUNK):
        pass
