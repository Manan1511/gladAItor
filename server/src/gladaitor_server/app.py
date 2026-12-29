"""The HTTP API. Every rule about who may do what is enforced here or in :mod:`.arena`."""

# No ``from __future__ import annotations``: FastAPI must see the real parameter types, and
# the dependencies below are defined inside ``create_app``.
import asyncio
import io
import json
import mimetypes
import time
import zipfile
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from http import HTTPStatus
from pathlib import Path
from typing import Annotated, Any, Final, Literal, TypeVar
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, RootModel, ValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .access import PUBLIC, Limiter, Sessions, SessionStore, Viewer, same_secret
from .arena import Arena, ArenaError
from .live import Hub
from .settings import Settings
from .stage import MAX_SPEED, MIN_SPEED, Director

COOKIE: Final = "gladaitor_session"
SMALL_BODY: Final = 16 * 1024
PAGES: Final = ("standings", "match", "admin", "tv")
"""Pages besides the team page at ``/``, each built to one HTML file."""
RESULT_BODY: Final = 64 * 1024**2
REPLAY_BODY: Final = 8 * 1024**2
_SECURITY_HEADERS: Final = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}
_EXAMPLE_BOT: Final = '''"""Example bot: walk to the enemy and swing. Now make it smarter."""

LOADOUT = {"weapon": "axe"}


def act(observation):
    x, y = observation["you"]["pos"]
    u, v = observation["enemy"]["pos"]
    if abs(u - x) + abs(v - y) == 1:
        return {"type": "wait" if observation["you"]["attack_ready_in"] else "attack"}
    if x != u:
        return {"type": "move", "dir": "E" if u > x else "W"}
    return {"type": "move", "dir": "S" if v > y else "N"}
'''


class TeamSignIn(BaseModel):
    """A team's name and join code."""

    team: str = Field(max_length=40)
    code: str = Field(max_length=40)


class AdminSignIn(BaseModel):
    """The organisers' password."""

    password: str = Field(max_length=200)


class NewTeam(BaseModel):
    """A team to create."""

    name: str = Field(max_length=40)


class Disqualify(BaseModel):
    """Whether a team is out."""

    disqualified: bool


class NewJob(BaseModel):
    """An organiser's job."""

    kind: Literal["checkpoint", "lock", "round_one", "bracket", "backup", "clear_lock"]
    live: bool = False


class LiveUpdate(BaseModel):
    """One ordered update from the match machine."""

    fight: str = Field(pattern=r"^[a-f0-9]{32}$")
    index: int = Field(ge=0)
    phase: Literal["intro", "start", "turn", "ruling", "result"]
    data: dict[str, Any]


class Ruling(BaseModel):
    """What becomes of a tournament match that did not finish."""

    verdict: Literal["win", "again", "nobody"]


class PlayMatch(BaseModel):
    """Do something with one match."""

    action: Literal["play", "add", "remove"]
    match: str = Field(max_length=40)


class ControlMatch(BaseModel):
    """Steer the match on stage."""

    action: Literal["pause", "resume", "restart", "skip"]


class SetSpeed(BaseModel):
    """How fast matches play."""

    action: Literal["speed"]
    speed: float = Field(ge=MIN_SPEED, le=MAX_SPEED)


class ShowScene(BaseModel):
    """Show something other than a match."""

    action: Literal["show"]
    scene: Literal["idle", "standings", "bracket", "champion"]


class RevealNext(BaseModel):
    """Reveal one more step."""

    action: Literal["reveal"]
    step: int = Field(ge=1)
    """The step to reveal, so pressing twice reveals one thing."""
    auto: bool = False
    """Play on by itself until the round is over."""


class StopAuto(BaseModel):
    """Let the match on stage end, then wait."""

    action: Literal["stop_auto"]


class StageOrder(
    RootModel[PlayMatch | ControlMatch | SetSpeed | ShowScene | RevealNext | StopAuto]
):
    """One thing an organiser does to the stage."""


class HostHello(BaseModel):
    """What the match machine says when it asks for work."""

    problem: str | None = Field(default=None, max_length=1000)
    last_backup: str | None = Field(default=None, max_length=40)
    supports_live: bool = False


class Progress(BaseModel):
    """How far the running job is."""

    done: int = Field(ge=0)
    total: int | None = Field(default=None, ge=0)


Body = TypeVar("Body", bound=BaseModel)


async def read_body(request: Request, limit: int) -> bytes:
    """Read a body, giving up as soon as it is over ``limit``.

    Raises:
        ArenaError: If it is too large.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise ArenaError(413, f"the upload is larger than {limit // 1024} KiB")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise ArenaError(413, f"the upload is larger than {limit // 1024} KiB")
    return bytes(data)


async def read_model(request: Request, model: type[Body], *, limit: int = SMALL_BODY) -> Body:
    """Read a small JSON body."""
    try:
        return model.model_validate_json(await read_body(request, limit))
    except ValidationError as exc:
        raise ArenaError(422, "the request is not valid") from exc


def _cache_rule(path: str, status: int) -> str:
    if path.startswith("/api/"):
        return "no-store"
    # The build puts a hash of the content in these names. Everything else is checked again.
    if path.startswith("/assets/") and status == HTTPStatus.OK:
        return "public, max-age=31536000, immutable"
    return "no-cache"


class Guard:
    """Refuse cross-site changes and add the security headers to every response.

    Plain ASGI: Starlette's ``BaseHTTPMiddleware`` gets in the way of dropped connections,
    which the live updates and the long poll rely on.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app``."""
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one request."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_safely(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(_SECURITY_HEADERS)
                headers["Cache-Control"] = _cache_rule(scope["path"], message["status"])
            await send(message)

        asked = Headers(scope=scope)
        origin = asked.get("origin")
        cross_site = origin is not None and urlsplit(origin).netloc != asked.get("host")
        if cross_site and scope["method"] not in ("GET", "HEAD"):
            refusal = JSONResponse({"error": "cross-site request refused"}, 403)
            await refusal(scope, receive, send_safely)
            return
        await self._app(scope, receive, send_safely)


def example_zip() -> bytes:
    """A working submission that shows the required layout."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("main.py", _EXAMPLE_BOT)
    return buffer.getvalue()


def create_app(  # noqa: PLR0915 - one flat list of routes
    settings: Settings, *, session_store: SessionStore | None = None
) -> FastAPI:
    """Build the application around one data folder."""
    hub = Hub()
    arena = Arena(settings.data, hub)
    director = Director(arena)

    @asynccontextmanager
    async def show(_app: FastAPI) -> AsyncIterator[None]:
        running = asyncio.create_task(director.run())
        yield
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    # No interactive docs: they load scripts from a CDN and list every endpoint.
    app = FastAPI(title="GladAItor", docs_url=None, redoc_url=None, openapi_url=None, lifespan=show)
    sessions = (
        session_store if session_store is not None else Sessions(settings.data / "sessions.json")
    )
    app.state.arena, app.state.director = arena, director
    # Venue Wi-Fi puts many teams behind one address, so the limit per address is generous
    # and the tight one is per address and team. Only failures count.
    failures, address_failures = Limiter(8, 300), Limiter(100, 300)
    uploads = Limiter(1, settings.upload_interval)

    # ------------------------------------------------------------ who is asking

    def viewer(request: Request) -> Viewer:
        found = sessions.viewer(request.cookies.get(COOKIE))
        if found.team is not None and found.team not in arena.state.teams:
            return PUBLIC
        return found

    def team_name(who: Annotated[Viewer, Depends(viewer)]) -> str:
        if who.team is None:
            raise ArenaError(401, "sign in as a team first")
        return who.team

    def admin(who: Annotated[Viewer, Depends(viewer)]) -> None:
        if who.role != "admin":
            raise ArenaError(401 if who.role == "public" else 403, "organisers only")

    def host(request: Request) -> None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not same_secret(token, settings.host_token):
            raise ArenaError(401, "wrong match machine token")

    Asking = Annotated[Viewer, Depends(viewer)]  # noqa: N806 - a type
    TeamName = Annotated[str, Depends(team_name)]  # noqa: N806 - a type
    admins, hosts = [Depends(admin)], [Depends(host)]

    # ------------------------------------------------------------ every request

    app.add_middleware(Guard)

    @app.exception_handler(ArenaError)
    async def refused(_request: Request, exc: ArenaError) -> JSONResponse:
        return JSONResponse({"error": str(exc)}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"error": "the request is not valid"}, 422)

    # ------------------------------------------------------------ sign in and out

    def start_session(who: Viewer) -> JSONResponse:
        response = JSONResponse({"role": who.role, "team": who.team})
        response.set_cookie(
            COOKIE,
            sessions.create(who),
            httponly=True,
            samesite="strict",
            secure=settings.secure_cookies,
        )
        return response

    def check_attempts(request: Request, account: str) -> Callable[[], None]:
        address = request.client.host if request.client else "unknown"
        key = f"{address} {account.lower()}"
        if failures.blocked(key) or address_failures.blocked(address):
            raise ArenaError(429, "too many wrong attempts, try again in a few minutes")

        def failed() -> None:
            failures.record(key)
            address_failures.record(address)

        return failed

    @app.get("/api/session")
    async def session(who: Asking) -> dict[str, Any]:
        return {"role": who.role, "team": who.team}

    @app.post("/api/session/team")
    async def team_sign_in(request: Request) -> Response:
        body = await read_model(request, TeamSignIn)
        failed = check_attempts(request, f"team {body.team}")
        team = arena.sign_in(body.team, body.code)
        if team is None:
            failed()
            raise ArenaError(401, "wrong team name or join code")
        return start_session(Viewer("team", team.name))

    async def check_password(request: Request) -> None:
        body = await read_model(request, AdminSignIn)
        failed = check_attempts(request, "admin")
        if not same_secret(body.password, settings.admin_password):
            failed()
            raise ArenaError(401, "wrong password")

    @app.post("/api/session/admin")
    async def admin_sign_in(request: Request) -> Response:
        await check_password(request)
        return start_session(Viewer("admin"))

    @app.post("/api/session/screen")
    async def screen_sign_in(request: Request) -> Response:
        # It may load a match before it is played, so that a lost connection does not stop
        # the show. The TV stands in the open, so it can do nothing else.
        await check_password(request)
        return start_session(Viewer("screen"))

    @app.delete("/api/session")
    async def sign_out(request: Request) -> Response:
        sessions.end(request.cookies.get(COOKIE))
        response = JSONResponse({"role": "public", "team": None})
        response.delete_cookie(COOKIE)
        return response

    # ------------------------------------------------------------ public

    @app.get("/api/standings")
    async def standings() -> dict[str, Any]:
        return arena.standings_page()

    @app.get("/api/runs/{kind}/matches")
    async def run_matches(kind: Literal["checkpoint", "round_one"]) -> list[dict[str, Any]]:
        return arena.run_page(kind)

    @app.get("/api/matches/{match_id}")
    async def match(match_id: str, who: Asking) -> dict[str, Any]:
        return arena.match_page(who, match_id)

    @app.get("/api/matches/{match_id}/replay")
    async def replay(match_id: str, who: Asking) -> Response:
        return Response(
            arena.file_bytes(arena.replay_path(who, match_id)), media_type="application/gzip"
        )

    @app.get("/api/events")
    async def events(who: Asking) -> Response:
        if hub.full:
            raise ArenaError(503, "too many live viewers, refresh to update")
        return StreamingResponse(hub.stream(who.audiences), media_type="text/event-stream")

    @app.get("/api/example.zip")
    async def example() -> Response:
        return Response(
            example_zip(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="example-bot.zip"'},
        )

    # ------------------------------------------------------------ stage

    @app.get("/api/stage")
    async def stage(who: Asking) -> dict[str, Any]:
        director.tick()
        return director.page(who)

    @app.get("/api/stage/turns")
    async def stage_turns(
        match: Annotated[str, Query(max_length=40)], after: Annotated[int, Query(ge=0)] = 0
    ) -> dict[str, Any]:
        return director.turns(match, after)

    @app.post("/api/admin/stage", dependencies=admins)
    async def order_stage(request: Request, who: Asking) -> dict[str, Any]:
        if director.live is not None:
            raise ArenaError(409, "a fight is live on stage")
        order = (await read_model(request, StageOrder)).root
        director.tick()
        match order:
            case PlayMatch(action="play"):
                director.play(order.match)
            case PlayMatch(action="add"):
                director.add(order.match)
            case PlayMatch():
                director.remove(order.match)
            case ControlMatch(action="restart"):
                director.restart()
            case ControlMatch(action="skip"):
                director.skip()
            case ControlMatch():
                director.set_playing(order.action == "resume")
            case SetSpeed():
                director.set_speed(order.speed)
            case ShowScene():
                director.show(order.scene)
            case RevealNext():
                director.reveal_next(order.step, auto=order.auto)
            case StopAuto():
                director.stop_auto()
        return director.page(who)

    # ------------------------------------------------------------ teams

    @app.get("/api/team")
    async def team_page(name: TeamName) -> dict[str, Any]:
        return arena.team_page(name)

    @app.post("/api/team/uploads", status_code=201)
    async def upload(request: Request, name: TeamName) -> dict[str, Any]:
        arena.check_may_upload(name)
        if uploads.blocked(name):
            raise ArenaError(429, f"wait {settings.upload_interval:.0f} seconds between uploads")
        uploads.record(name)
        received = arena.receive_upload(name, await read_body(request, settings.max_upload))
        return {"id": received.id, "received": received.received}

    # ------------------------------------------------------------ organisers

    @app.get("/api/admin", dependencies=admins)
    async def admin_page() -> dict[str, Any]:
        return arena.admin_page()

    @app.post("/api/admin/teams", dependencies=admins, status_code=201)
    async def create_team(request: Request) -> dict[str, Any]:
        return asdict(arena.create_team((await read_model(request, NewTeam)).name))

    @app.post("/api/admin/teams/{name}/code", dependencies=admins)
    async def reset_code(name: str) -> dict[str, Any]:
        team = arena.reset_code(name)
        sessions.end_team(name)
        return asdict(team)

    @app.post("/api/admin/teams/{name}/disqualify", dependencies=admins)
    async def disqualify(name: str, request: Request) -> dict[str, Any]:
        body = await read_model(request, Disqualify)
        return asdict(arena.set_disqualified(name, body.disqualified))

    @app.post("/api/admin/jobs", dependencies=admins, status_code=201)
    async def request_job(request: Request) -> dict[str, Any]:
        body = await read_model(request, NewJob)
        return asdict(arena.request(body.kind, live=body.live))

    @app.post("/api/admin/live/{fight}/ruling", dependencies=admins)
    async def live_rule(fight: str, request: Request) -> dict[str, bool]:
        director.live_rule(fight, (await read_model(request, Ruling)).verdict)
        return {"ok": True}

    @app.delete("/api/admin/jobs/{job_id}", dependencies=admins)
    async def cancel_job(job_id: str) -> dict[str, Any]:
        return asdict(arena.cancel(job_id))

    @app.post("/api/admin/jobs/{job_id}/retry", dependencies=admins)
    async def retry_job(job_id: str) -> dict[str, Any]:
        return asdict(arena.retry(job_id))

    @app.get("/api/admin/matches", dependencies=admins)
    async def all_matches() -> list[dict[str, Any]]:
        return arena.admin_matches()

    @app.post("/api/admin/matches/{match_id}/ruling", dependencies=admins)
    async def rule(match_id: str, request: Request) -> dict[str, bool]:
        arena.rule(match_id, (await read_model(request, Ruling)).verdict)
        return {"ok": True}

    @app.get("/api/admin/uploads/{upload_id}", dependencies=admins)
    async def submitted_code(upload_id: str) -> Response:
        path = arena.upload_path(upload_id)
        return Response(
            arena.file_bytes(path),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{path.name}"'},
        )

    # ------------------------------------------------------------ match machine

    @app.post("/api/host/jobs/next", dependencies=hosts)
    async def next_job(request: Request) -> dict[str, Any]:
        hello = await read_model(request, HostHello)
        deadline = time.monotonic() + settings.long_poll
        while True:
            job = arena.next_job(
                hello.problem, hello.last_backup, supports_live=hello.supports_live
            )
            if job is not None or time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.25)
            if await request.is_disconnected():
                break
        if job is None:
            return {"job": None}
        digest = arena.state.uploads[job.upload].sha256 if job.upload else None
        return {"job": {**asdict(job), "sha256": digest, **arena.ruling_details(job)}}

    @app.get("/api/host/uploads/{upload_id}", dependencies=hosts)
    async def host_upload(upload_id: str) -> Response:
        return Response(
            arena.file_bytes(arena.upload_path(upload_id)), media_type="application/zip"
        )

    @app.post("/api/host/jobs/{job_id}/progress", dependencies=hosts)
    async def progress(job_id: str, request: Request) -> dict[str, bool]:
        body = await read_model(request, Progress)
        arena.progress(job_id, body.done, body.total)
        return {"ok": True}

    @app.post("/api/host/jobs/{job_id}/live", dependencies=hosts)
    async def live_update(job_id: str, request: Request) -> dict[str, Any]:
        body = await read_model(request, LiveUpdate, limit=REPLAY_BODY)
        return director.live_update(job_id, body.fight, body.index, body.phase, body.data)

    @app.put("/api/host/jobs/{job_id}/replays/{name}", dependencies=hosts)
    async def put_replay(job_id: str, name: str, request: Request) -> dict[str, bool]:
        arena.save_replay(job_id, name, await read_body(request, REPLAY_BODY))
        return {"ok": True}

    @app.post("/api/host/jobs/{job_id}/result", dependencies=hosts)
    async def result(job_id: str, request: Request) -> dict[str, bool]:
        try:
            outcome = json.loads(await read_body(request, RESULT_BODY))
        except ValueError as exc:
            raise ArenaError(422, "the result is not JSON") from exc
        if not isinstance(outcome, dict):
            raise ArenaError(422, "the result is not an object")
        running = arena.job(job_id).state == "running"
        arena.finish(job_id, outcome)
        if running:
            director.live_finished(job_id)
        return {"ok": True}

    if settings.web is not None:
        _serve_pages(app, settings.web)
    return app


def _serve_pages(app: FastAPI, web: Path) -> None:
    """Serve the built site. Added last, so it never hides an API route."""
    # Windows takes this type from the registry, where other programs often break it.
    mimetypes.add_type("text/javascript", ".js")

    def add(page: str) -> None:
        @app.get(f"/{page}")
        async def show() -> Response:
            return FileResponse(web / f"{page}.html")

    for page in PAGES:
        add(page)
    app.mount("/", StaticFiles(directory=web, html=True))
