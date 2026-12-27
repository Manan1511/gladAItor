"""Shared asynchronous JSONL session for a local or Docker worker."""

from __future__ import annotations

import asyncio
import math
import secrets
from collections.abc import Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from gladaitor_engine import InvalidLoadoutError, JSONObject, JSONValue, Loadout, parse_loadout

from .archive import ArchiveSource
from .execution import Backend, BackendError, BotSource, DockerCleanupError, execution_for
from .protocol import (
    DEFAULT_MAX_MESSAGE_BYTES,
    MIN_WORKER_BYTES,
    ProtocolError,
    correlate_response,
    decode_message,
    encode_message,
)

_T = TypeVar("_T")
_CHUNK = 16 * 1024


class StartupError(RuntimeError):
    """The worker could not start, load its bot or supply a valid loadout."""


class LaunchError(StartupError):
    """The operating system could not start the worker."""


class BotLoadError(StartupError):
    """The bot failed to import or supplied an invalid loadout."""


class StartupTimeoutError(StartupError):
    """The worker missed its startup deadline."""


class ObservationError(ValueError):
    """The runner could not encode its observation."""


class RequestTimeoutError(TimeoutError):
    """The action exchange reached its deadline."""


class WorkerExitedError(RuntimeError):
    """The worker exited or closed stdout before sending a response."""


class TransportError(RuntimeError):
    """An operating system error interrupted pipe communication."""


@dataclass(frozen=True)
class TimedFrame:
    """Unvalidated result measured through receipt of a complete frame."""

    request_id: str
    elapsed_ns: int
    line: bytes | None
    timed_out: bool = False


class BotProcess:
    """One persistent worker. Call start once and always await close in a finally block."""

    def __init__(
        self,
        bot_path: BotSource,
        *,
        backend: Backend = "local",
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
        if type(max_message_bytes) is not int or max_message_bytes < MIN_WORKER_BYTES:
            raise ValueError(f"max_message_bytes must be an integer of at least {MIN_WORKER_BYTES}")
        if type(stderr_limit) is not int or stderr_limit < 0:
            raise ValueError("stderr_limit must be a non-negative integer")

        if isinstance(bot_path, ArchiveSource) and backend != "docker":
            raise ValueError("ZIP submissions require Docker")
        self._backend = backend
        self._execution = execution_for(backend)
        self._path = bot_path if isinstance(bot_path, ArchiveSource) else Path(bot_path).resolve()
        self._startup_timeout = startup_timeout
        self._action_timeout = action_timeout
        self._shutdown_timeout = shutdown_timeout
        self._limit = max_message_bytes
        self._stderr_limit = stderr_limit
        self._tail = bytearray()
        self._received = 0
        self.cleanup_error: Exception | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._unresolved: TimedFrame | None = None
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
        return await self._run(
            self._startup(), asyncio.get_running_loop().time() + self._startup_timeout, startup=True
        )

    async def request_action(self, observation: JSONObject) -> JSONValue:
        """Return raw action JSON for the caller to pass to the engine."""
        if self._closing or self._proc is None or self._unresolved is not None:
            raise RuntimeError("worker not running")
        if self._pending:
            raise RuntimeError("worker already busy")
        deadline = asyncio.get_running_loop().time() + self._action_timeout
        return await self._run(self._exchange(self._proc, observation, deadline), deadline)

    async def _run(
        self, operation: Coroutine[Any, Any, _T], deadline: float | None, *, startup: bool = False
    ) -> _T:
        # Register ownership before yielding so close() can stop even an in-flight launch.
        task = asyncio.create_task(operation)
        self._pending = task
        try:
            async with asyncio.timeout_at(deadline):
                result = await task
                # A synchronous decoder may have finished before the event loop
                # got a chance to deliver the timeout callback.
                if deadline is not None:
                    _check_deadline(deadline)
                return result
        except asyncio.CancelledError as exc:
            await self._finish_close(exc)
            raise
        except BaseException as exc:
            try:
                await self._finish_close(None)
            except Exception as cleanup:
                exc.add_note(f"cleanup also failed: {cleanup}")
            if isinstance(exc, TimeoutError):
                if startup:
                    raise StartupTimeoutError("worker startup timed out") from exc
                raise RequestTimeoutError("action request timed out") from exc
            if isinstance(exc, OSError):
                raise TransportError("worker pipe failed") from exc
            raise
        finally:
            self._pending = None

    async def _startup(self) -> Loadout:
        try:
            proc = await self._execution.launch(self._path, self._limit, min(self._limit, _CHUNK))
        except BackendError as exc:
            raise LaunchError(str(exc)) from exc
        except OSError as exc:
            raise LaunchError("could not launch worker") from exc
        self._proc = proc
        assert proc.stderr is not None
        self._drain = asyncio.create_task(self._read_stderr(proc.stderr))
        response = decode_message(await self._read_frame(proc), self._limit)
        if response["type"] == "error" and "id" not in response:
            if response.get("code") == "internal":
                raise StartupError(str(response["message"]))
            raise BotLoadError(str(response["message"]))
        if response["type"] != "ready":
            raise ProtocolError("expected ready at startup")
        try:
            loadout = parse_loadout(response["loadout"])
        except InvalidLoadoutError as exc:
            raise BotLoadError("invalid worker loadout") from exc
        if isinstance(self._path, ArchiveSource) and self._path.loadout not in (None, loadout):
            raise BotLoadError("submission loadout differs from its validated loadout")
        return loadout

    def _encode_request(self, observation: JSONObject) -> tuple[str, bytes]:
        request_id = secrets.token_hex(16)
        try:
            message = encode_message(
                {"type": "act", "id": request_id, "observation": observation}, self._limit
            )
        except ProtocolError as exc:
            raise ObservationError(str(exc)) from exc
        return request_id, message

    @property
    def retired(self) -> bool:
        """A failed timed exchange cannot be reused, even before cleanup."""
        return self._unresolved is not None

    def replacement(self) -> BotProcess:
        """Create an independent session after a retired worker has been reaped."""
        if not self.retired or self.returncode is None or self._execution.needs_cleanup:
            raise RuntimeError("worker has not been retired and reaped")
        return BotProcess(
            self._path,
            backend=self._backend,
            startup_timeout=self._startup_timeout,
            action_timeout=self._action_timeout,
            shutdown_timeout=self._shutdown_timeout,
            max_message_bytes=self._limit,
            stderr_limit=self._stderr_limit,
        )

    async def collect_frame(self, observation: JSONObject, budget_ns: int) -> TimedFrame:
        """Stage the observation before dispatch. Call finish_frame after both clocks stop."""
        if self._closing or self._proc is None or self._unresolved is not None or self._pending:
            raise RuntimeError("worker not available")
        if budget_ns <= 0:
            raise ValueError("action budget must be positive")
        request_id, message = self._encode_request(observation)
        # The two collection tasks encode before their scheduled I/O tasks run.
        frame = await self._run(self._timed_io(self._proc, request_id, message, budget_ns), None)
        self._unresolved = frame
        return frame

    async def _timed_io(
        self, proc: asyncio.subprocess.Process, request_id: str, message: bytes, budget_ns: int
    ) -> TimedFrame:
        if proc.returncode is not None:
            return TimedFrame(request_id, 0, None)
        assert proc.stdin is not None
        loop = asyncio.get_running_loop()
        start = loop.time()
        deadline = start + budget_ns / 1_000_000_000
        timer = asyncio.timeout_at(deadline)
        try:
            async with timer:
                proc.stdin.write(message)
                await proc.stdin.drain()
                if loop.time() >= deadline:
                    return TimedFrame(request_id, budget_ns, None, True)
                line = await self._read_frame(proc)
        except (WorkerExitedError, BrokenPipeError, ConnectionResetError):
            # A worker can exit between the returncode check and drain().
            # Require the same backend confirmation as for EOF in finish_frame.
            line = None
        except TimeoutError as exc:
            if not timer.expired():
                raise TransportError("pipe timed out before the action deadline") from exc
            return TimedFrame(request_id, budget_ns, None, True)
        end = loop.time()
        if end >= deadline:
            return TimedFrame(request_id, budget_ns, None, True)
        return TimedFrame(request_id, int((end - start) * 1_000_000_000), line)

    async def finish_frame(self, frame: TimedFrame) -> JSONValue:
        """Correlate and validate once. Only a successful response permits another request."""
        if frame is not self._unresolved or self._proc is None or self._closing:
            raise RuntimeError("not the outstanding response")
        if frame.timed_out:
            raise RequestTimeoutError("action request timed out")
        if frame.line is None:
            if not await self._execution.exited(self._proc):
                raise TransportError("lost connection without confirmed worker exit")
            raise WorkerExitedError("worker exited during action")
        value = correlate_response(frame.request_id, decode_message(frame.line, self._limit))
        self._unresolved = None
        return value

    async def _exchange(
        self, proc: asyncio.subprocess.Process, observation: JSONObject, deadline: float
    ) -> JSONValue:
        if proc.returncode is not None:
            raise WorkerExitedError(f"worker exited with status {proc.returncode}")
        assert proc.stdin is not None
        request_id, message = self._encode_request(observation)
        _check_deadline(deadline)
        proc.stdin.write(message)
        await proc.stdin.drain()
        _check_deadline(deadline)
        response = decode_message(await self._read_frame(proc), self._limit)
        _check_deadline(deadline)
        return correlate_response(request_id, response)

    async def _read_frame(self, proc: asyncio.subprocess.Process) -> bytes:
        assert proc.stdout is not None
        line = bytearray()
        while len(line) < self._limit:
            chunk = await proc.stdout.read(min(_CHUNK, self._limit - len(line)))
            if not chunk:
                if line:
                    raise ProtocolError("truncated worker response")
                raise WorkerExitedError("unexpected EOF from worker")
            line.extend(chunk)
            if b"\n" in chunk:
                if not chunk.endswith(b"\n") or chunk.count(b"\n") != 1:
                    raise ProtocolError("unexpected extra worker output")
                return bytes(line)
        raise ProtocolError(f"response exceeds {self._limit} byte limit")

    async def _read_stderr(self, stream: asyncio.StreamReader) -> None:
        while chunk := await stream.read(_CHUNK):
            self._received += len(chunk)
            if self._stderr_limit:
                self._tail.extend(chunk)
                del self._tail[: -self._stderr_limit]

    async def close(self, *, retry_uncertain: bool = True) -> None:
        """Reap the worker before propagating cancellation.

        An explicit close after daemon recovery can retry unresolved Docker cleanup.
        Automated finalizers use the result of the worker's original bounded attempt.
        """
        await self._finish_close(None, retry_uncertain=retry_uncertain)

    async def _finish_close(
        self, cancelled: asyncio.CancelledError | None, *, retry_uncertain: bool = False
    ) -> None:
        if (
            self._closing is not None
            and self._closing.done()
            and self.cleanup_error
            and (retry_uncertain or not isinstance(self.cleanup_error, DockerCleanupError))
        ):
            if not self._execution.needs_cleanup and (
                self._proc is None or self.returncode is not None
            ):
                # The error was already reported to the original caller.
                if cancelled is not None:
                    raise cancelled from self.cleanup_error
                return
            self._closing = None  # retry a failed shutdown of a still-live worker
        if self._closing is None:
            self._closing = asyncio.create_task(self._shutdown())
        # wait() lets the shared shutdown continue if this particular caller is cancelled.
        while not self._closing.done():
            try:
                await asyncio.wait((self._closing,))
            except asyncio.CancelledError as exc:
                cancelled = exc
        error = self._closing.exception()
        if isinstance(error, Exception):
            self.cleanup_error = error
        if cancelled is not None:
            raise cancelled from error
        self._closing.result()

    async def _shutdown(self) -> None:
        idle = self._pending is None and not self.retired
        if self._pending and not self._pending.done():
            self._pending.cancel()
            await asyncio.gather(self._pending, return_exceptions=True)
        proc = self._proc
        if proc is None:
            await self._execution.release()
            return
        assert proc.stdin and proc.stdout and self._drain
        close_error = None
        try:
            proc.stdin.close()
        except OSError as exc:
            close_error = exc
        # An overfull stdout can pause the pipe and prevent Process.wait() from finishing.
        extra_output = asyncio.create_task(_discard(proc.stdout))
        drains = (self._drain, extra_output)
        try:
            try:
                await self._reap(proc)
            finally:
                await self._execution.release()
            _, pending = await asyncio.wait(drains, timeout=self._shutdown_timeout)
            if pending:
                _close_orphaned_pipes(proc)
                raise TransportError("worker pipes remained open after shutdown")
            if close_error:
                raise TransportError("failed to close worker stdin") from close_error
        except OSError as exc:
            raise TransportError("failed to reap worker") from exc
        finally:
            for task in drains:
                task.cancel()
            await asyncio.gather(*drains, return_exceptions=True)
        for task in drains:
            if not task.cancelled() and task.exception() is not None:
                raise TransportError("failed to drain worker output") from task.exception()

        if idle and not extra_output.cancelled() and extra_output.result():
            raise ProtocolError("unsolicited output during shutdown")

    async def _reap(self, proc: asyncio.subprocess.Process) -> None:
        for signal in (None, proc.terminate, proc.kill):
            if signal is None and self._unresolved and self._unresolved.timed_out:
                continue  # no grace period for a late response
            if signal is not None:
                try:
                    signal()
                except ProcessLookupError:
                    pass
                except OSError:
                    if signal == proc.kill:
                        raise
                    continue  # terminate failed, still try kill
            try:
                async with asyncio.timeout(self._shutdown_timeout):
                    await proc.wait()
                return
            except TimeoutError:
                # A descendant holding an inherited pipe can delay wait() after exit.
                if proc.returncode is not None:
                    return
        raise TransportError("worker did not exit after kill")


def _close_orphaned_pipes(proc: asyncio.subprocess.Process) -> None:
    # A trusted local child may have created a separate session and
    # retained a pipe. Cancelling read() alone leaves the FD open.
    # CPython Process has no public close for its read transports.
    transport = getattr(proc, "_transport", None)
    if transport is not None and proc.returncode is not None:
        transport.close()


def _check_deadline(deadline: float) -> None:
    if asyncio.get_running_loop().time() >= deadline:
        raise TimeoutError


async def _discard(stream: asyncio.StreamReader) -> bool:
    received = False
    while await stream.read(_CHUNK):
        received = True
    return received
