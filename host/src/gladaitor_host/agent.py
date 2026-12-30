"""The loop that keeps the match machine and the web server in step."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import tempfile
import time
import uuid
from contextlib import suppress
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx

from gladaitor_runner.backup import backup
from gladaitor_runner.event import write_json
from gladaitor_runner.match import LiveShow, LiveShowError, MatchError

from .work import JSON, Outcome, Work, perform

log = logging.getLogger("gladaitor_host")
PROGRESS_EVERY: Final = 10.0
BACKUP_EVERY: Final = 3600.0
LIVE_DELAYS: Final = {"intro": 3.0, "start": 0.6, "turn": 0.6, "result": 5.0}
LIVE_FINAL_TURN: Final = 1.5
LIVE_REQUEST_TIMEOUT: Final = httpx.Timeout(8.0, connect=5.0)
LIVE_RETRY_DELAY: Final = 1.0


class AgentStoppedError(Exception):
    """The agent cannot go on without an organiser."""


class Agent:
    """Runs one job at a time and keeps every result until the server confirms it."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        event: Path,
        *,
        backups: Path | None = None,
        retry_delay: float = 5.0,
    ) -> None:
        """Work for the event in ``event``. The outbox sits beside it, so backups skip it."""
        self._client = client
        self._event = event
        self._backups = backups
        self._retry_delay = retry_delay
        self._outbox = event.with_name(f"{event.name}.outbox")
        self._last_backup: str | None = None
        self._next_backup = 0.0
        self._stopping = asyncio.Event()

    def stop(self) -> None:
        """Finish the running job, then stop. An interrupted one starts over."""
        self._stopping.set()

    async def run(self) -> None:
        """Work until :meth:`stop`.

        Raises:
            AgentStoppedError: If the token is wrong or a match left something behind.
        """
        while not self._stopping.is_set():
            for path in sorted(self._outbox.glob("*.json")):
                await self._deliver(path)
            await self._hourly_backup()
            job = await self._next_job()
            if job is not None:
                await self._do(job)

    # ------------------------------------------------------------ jobs

    async def _next_job(self) -> JSON | None:
        hello = {
            "problem": self._problem(),
            "last_backup": self._last_backup,
            "supports_live": True,
            "supports_split_bracket": True,
        }
        ask = asyncio.create_task(self._send("POST", "/api/host/jobs/next", json=hello))
        stop = asyncio.create_task(self._stopping.wait())
        await asyncio.wait({ask, stop}, return_when=asyncio.FIRST_COMPLETED)
        stop.cancel()
        if not ask.done():
            ask.cancel()  # a job handed over in this instant is handed over again next time
            return None
        job: JSON | None = ask.result().json()["job"]
        if job is None:
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), self._retry_delay)
        return job

    def _problem(self) -> str | None:
        """No job is running here, so a lock in the event folder was left by a crash."""
        lock = self._event / ".lock"
        if not lock.exists():
            return None
        return (
            "A match run was interrupted and left the event locked "
            f"({lock.read_text(encoding='utf-8').strip()}). Make sure no other runner is using "
            "this event, then clear the lock. The interrupted job runs again."
        )

    async def _do(self, job: JSON) -> None:
        log.info("job %s: %s %s", job["id"], job["kind"], job["team"] or job["label"] or "")
        work = Work()
        reporter = asyncio.create_task(self._report_progress(job["id"], work))
        fatal = None
        try:
            outcome = await self._perform(job, work)
        except Exception as exc:
            log.exception("job %s failed", job["id"])
            outcome = Outcome({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            if isinstance(exc, MatchError) and exc.cleanup_uncertain:
                fatal = AgentStoppedError(
                    f"a bot container may still be running, check Docker: {exc}"
                )
        finally:
            reporter.cancel()
        path = self._outbox / f"{job['id']}.json"
        self._outbox.mkdir(parents=True, exist_ok=True)
        write_json(path, asdict(outcome))
        await self._deliver(path)
        if fatal is not None:
            raise fatal

    async def _perform(self, job: JSON, work: Work) -> Outcome:
        if job["kind"] == "backup":
            if self._backups is None:
                raise ValueError("this match machine was started without --backup")
            await self._back_up(self._backups)
            return Outcome({"ok": True})
        if job["upload"] is None or job["kind"] != "submit":
            if job.get("live"):
                return await perform(self._event, job, None, work, self._live_show(job["id"]))
            return await perform(self._event, job, None, work)
        response = await self._send("GET", f"/api/host/uploads/{job['upload']}")
        if hashlib.sha256(response.content).hexdigest() != job["sha256"]:
            raise ValueError("the downloaded ZIP does not match its checksum")
        with tempfile.TemporaryDirectory(prefix="gladaitor-upload-") as folder:
            archive = Path(folder) / "upload.zip"
            archive.write_bytes(response.content)
            return await perform(self._event, job, archive, work)

    def _live_show(self, job_id: str) -> LiveShow:
        fight = ""
        index = 0

        async def publish(phase: str, data: JSON) -> str | None:
            nonlocal fight, index
            if phase == "intro":
                fight, index = uuid.uuid4().hex, 0
            payload = {"fight": fight, "index": index, "phase": phase, "data": data}
            while True:
                try:
                    response = await self._send(
                        "POST",
                        f"/api/host/jobs/{job_id}/live",
                        json=payload,
                        timeout=LIVE_REQUEST_TIMEOUT,
                        retry_delay=LIVE_RETRY_DELAY,
                    )
                except (httpx.HTTPError, AgentStoppedError) as exc:
                    raise LiveShowError("the stage stopped accepting the match") from exc
                verdict = response.json().get("verdict")
                if phase != "ruling" or verdict:
                    break
                await asyncio.sleep(1)
            index += 1
            delay = LIVE_DELAYS.get(phase, 0)
            if phase == "turn" and data["state"].get("outcome") is not None:
                delay = LIVE_FINAL_TURN
            await asyncio.sleep(delay)
            return str(verdict) if verdict else None

        return publish

    async def _report_progress(self, job_id: str, work: Work) -> None:
        """Also tells the server this machine is alive during a long run."""
        while True:
            progress = {"done": work.done, "total": work.total}
            try:
                await self._client.post(f"/api/host/jobs/{job_id}/progress", json=progress)
            except httpx.HTTPError:
                log.warning("the web server is unreachable; the job goes on")
            await asyncio.sleep(PROGRESS_EVERY)

    async def _deliver(self, path: Path) -> None:
        """Send a finished job. Replays go first, so a match is never listed without one."""
        saved: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        job = f"/api/host/jobs/{path.stem}"
        try:
            for name, replay in saved["replays"].items():
                data = Path(replay).read_bytes()
                if len(data) > 3 * 1024**2:
                    await self._transfer(job, "replay", name, data)
                else:
                    await self._send("PUT", f"{job}/replays/{name}", content=data)
            report = json.dumps(saved["report"], separators=(",", ":")).encode()
            if len(report) > 3 * 1024**2:
                await self._transfer(job, "result", "", report)
            else:
                await self._send("POST", f"{job}/result", content=report)
        except httpx.HTTPStatusError as exc:
            # The server will never take it. Keep it for an organiser and go on.
            log.error("the server refused job %s: %s", path.stem, exc.response.text[:500])
            path.replace(path.with_suffix(".refused"))
        else:
            path.unlink()

    async def _transfer(self, job: str, kind: str, name: str, data: bytes) -> None:
        """Send a large replay or result in bounded, retryable requests."""
        info = {
            "kind": kind,
            "name": name,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        started = (await self._send("POST", f"{job}/transfers", json=info)).json()
        if started.get("done"):
            return
        prefix, chunk_size = f"{job}/transfers/{started['id']}", started["chunk_size"]
        for index, offset in enumerate(range(0, len(data), chunk_size)):
            await self._send("PUT", f"{prefix}/{index}", content=data[offset : offset + chunk_size])
        await self._send("POST", f"{prefix}/finish")

    # ------------------------------------------------------------ backups

    async def _hourly_backup(self) -> None:
        """Between jobs only: copying files would disturb the bots' clocks."""
        if self._backups is None or time.monotonic() < self._next_backup:
            return
        try:
            await self._back_up(self._backups)
        except (OSError, ValueError):
            log.exception("the hourly backup failed; trying again in an hour")
            self._next_backup = time.monotonic() + BACKUP_EVERY

    async def _back_up(self, destination: Path) -> None:
        await asyncio.to_thread(backup, self._event, destination)
        self._next_backup = time.monotonic() + BACKUP_EVERY
        self._last_backup = datetime.now(UTC).isoformat(timespec="seconds")

    # ------------------------------------------------------------ requests

    async def _send(
        self, method: str, path: str, *, retry_delay: float | None = None, **content: Any
    ) -> httpx.Response:
        """Repeat a request until the server answers.

        Raises:
            httpx.HTTPStatusError: If the server refuses the request itself.
            AgentStoppedError: If the token is wrong.
        """
        while True:
            try:
                response = await self._client.request(method, path, **content)
            except httpx.TransportError as exc:
                log.warning("%s %s failed (%s), trying again", method, path, type(exc).__name__)
            else:
                if response.status_code == httpx.codes.UNAUTHORIZED:
                    raise AgentStoppedError("the web server does not accept GLADAITOR_HOST_TOKEN")
                if response.status_code < httpx.codes.INTERNAL_SERVER_ERROR:
                    return response.raise_for_status()
                log.warning("%s %s returned %s, trying again", method, path, response.status_code)
            await self._pause(retry_delay)

    async def _pause(self, delay: float | None = None) -> None:
        """Wait before asking again, but notice a stop at once."""
        try:
            await asyncio.wait_for(
                self._stopping.wait(), self._retry_delay if delay is None else delay
            )
        except TimeoutError:
            return
        if self._stopping.is_set():
            raise AgentStoppedError("stopped while waiting for the web server; results are kept")
