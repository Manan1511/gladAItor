"""Request-scoped event instances coordinated by PostgreSQL transactions."""

from __future__ import annotations

import asyncio
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .access import PUBLIC, Limiter
from .arena import Arena, HostStatus
from .live import Hub
from .postgres import PostgresEventFiles, PostgresStore
from .stage import Director


@dataclass
class RequestEvent:
    """The event objects used by one request."""

    arena: Arena
    director: Director
    failures: Limiter
    address_failures: Limiter
    uploads: Limiter


_current: ContextVar[RequestEvent] = ContextVar("gladaitor_request_event")


class RequestProxy:
    """Resolve an application dependency from the current request."""

    def __init__(self, name: str) -> None:
        """Choose the field in the request context."""
        self.name = name

    def __getattr__(self, name: str) -> Any:
        """Forward an attribute to the current request's object."""
        return getattr(getattr(_current.get(), self.name), name)


class SharedEventMiddleware:
    """Run API operations against isolated event snapshots in PostgreSQL."""

    def __init__(
        self,
        app: ASGIApp,
        store: PostgresStore,
        event_id: str,
        root: Path,
        upload_interval: float,
    ) -> None:
        """Configure the database and event identity."""
        self.app, self.store, self.event_id = app, store, event_id
        self.root, self.upload_interval = root, upload_interval
        self._live_snapshot: dict[str, Any] | None = None
        self._live_pending: asyncio.Task[dict[str, Any] | None] | None = None
        self._live_until = 0.0

    async def _refresh_live(self) -> dict[str, Any] | None:
        snapshot = await asyncio.to_thread(self.store.public_live, self.event_id)
        self._live_snapshot = snapshot
        self._live_until = time.monotonic() + 0.25
        return snapshot

    async def _public_live(self) -> dict[str, Any] | None:
        """Share one snapshot across status and turn polls without occupying worker threads."""
        if time.monotonic() < self._live_until:
            return self._live_snapshot
        pending = self._live_pending
        if (
            pending is None
            or pending.done()
            or pending.get_loop() is not asyncio.get_running_loop()
        ):
            pending = self._live_pending = asyncio.create_task(self._refresh_live())
        # A disconnected spectator cannot cancel the refresh for everyone else.
        return await asyncio.shield(pending)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Commit each operation before sending its response."""
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return
        if path == "/api/events":
            # A serverless invocation cannot share an in-memory hub with other instances.
            # EventSource reconnects and fetches current data after each short response.
            await Response("retry: 2000\ndata: changed\n\n", media_type="text/event-stream")(
                scope, receive, send
            )
            return
        if scope["method"] == "GET":
            response = await self._spectator_response(scope, path)
            if response is not None:
                await response(scope, receive, send)
                return
        readonly = scope["method"] in ("GET", "HEAD") and path != "/api/stage"
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > 4 * 1024**2:
                await Response(
                    '{"error":"request is too large"}',
                    status_code=413,
                    media_type="application/json",
                )(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        payload = bytes(body)
        messages = None
        if path == "/api/stage" and scope["method"] == "GET":
            # A host-driven fight never advances via a GET. Use a consistent read so
            # spectator polls cannot queue for the same row lock as the host's writes.
            messages = await asyncio.to_thread(self._process, scope, payload, True, live_only=True)
        if messages is None:
            messages = await asyncio.to_thread(self._process, scope, payload, readonly)
        assert messages is not None
        for message in messages:
            await send(message)

    async def _spectator_response(self, scope: Scope, path: str) -> Response | None:
        """Use the shared snapshot unless organiser ruling details may be needed."""
        if path == "/api/stage/turns":
            return await self._live_turns(scope)
        if path == "/api/stage":
            live = await self._public_live()
            if live is not None and (
                live["phase"] != "ruling"
                or not any(name == b"cookie" for name, _ in scope.get("headers", ()))
            ):
                return JSONResponse(Director.live_page(live, PUBLIC))
        return None

    async def _live_turns(self, scope: Scope) -> Response | None:
        """Serve live turns without fetching all past tournament results."""
        query = parse_qs(scope.get("query_string", b"").decode("utf-8", errors="replace"))
        try:
            match = query["match"][-1]
            after = int(query.get("after", ["0"])[-1])
        except (KeyError, ValueError):
            return None  # The ordinary route produces its validation error.
        if len(match) > 40 or after < 0:
            return None
        live = await self._public_live()
        if live is None:
            return None
        start = live["start"]
        if live["match"]["id"] != match or start is None:
            return JSONResponse({"error": "this fight is not on stage"}, 404)
        answer: dict[str, Any] = {"turns": live["turns"][after:]}
        if after == 0:
            answer["start"] = start
        return JSONResponse(answer)

    def _process(
        self, scope: Scope, body: bytes, readonly: bool, *, live_only: bool = False
    ) -> list[Message] | None:
        """Run blocking database work away from the server's event loop."""
        manager = (
            self.store.read_transaction(self.event_id)
            if readonly
            else self.store.transaction(self.event_id)
        )
        messages: list[Message] = []
        delivered = False

        async def buffered_receive() -> Message:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.Event().wait()
            return {"type": "http.disconnect"}

        async def buffer(message: Message) -> None:
            messages.append(message)

        async def invoke() -> None:
            await self.app(scope, buffered_receive, buffer)

        with manager as tx:
            files = PostgresEventFiles(tx)
            arena = Arena(self.root, Hub(), storage=files)
            if files.exists("host.json"):
                arena.host = HostStatus(**files.read_json("host.json"))
            director = Director(arena)
            if live_only and director.live is None:
                # Archived stage playback may advance on GET and must keep its write lock.
                return None
            limiters = (
                Limiter(8, 300, clock=time.time),
                Limiter(100, 300, clock=time.time),
                Limiter(1, self.upload_interval, clock=time.time),
            )
            if files.exists("limits.json"):
                for limiter, records in zip(limiters, files.read_json("limits.json"), strict=True):
                    limiter.restore(records)
            token = _current.set(RequestEvent(arena, director, *limiters))
            try:
                asyncio.run(invoke())
                if not readonly:
                    files.write_json("state.json", asdict(arena.state))
                    files.write_json("host.json", asdict(arena.host))
                    files.write_json("limits.json", [limiter.snapshot() for limiter in limiters])
                    files.flush()
            finally:
                _current.reset(token)
        return messages
