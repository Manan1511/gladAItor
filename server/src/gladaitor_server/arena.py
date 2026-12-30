"""The event as the web server sees it: teams, uploads, the job queue and results.

The match machine runs one job at a time and holds the real event. This module decides what
it does next, keeps copies of what it reports, and decides who may see them. Every change is
saved before the caller is told about it. All methods run on the server's one event loop, so
they never interleave.
"""

from __future__ import annotations

import hashlib
import io
import re
import secrets
import time
import zipfile
from collections.abc import Collection, Iterator, Set
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from .access import Viewer, new_join_code, normalise_code, same_secret
from .files import EventFiles, FileStore
from .live import Hub
from .reveal import ROUND_ONE, Revealed, Step, reveal, steps

TEAM_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
REPLAY_NAME: Final = re.compile(r"[a-z0-9][a-z0-9.-]{0,60}\.json\.gz")
HOST_SILENT_AFTER: Final = 45.0
MAX_UNCHECKED: Final = 5

JSON = dict[str, Any]
Scene = Literal["idle", "intro", "match", "result", "standings", "bracket", "champion"]
JobKind = Literal[
    "clear_lock",
    "submit",
    "checkpoint",
    "lock",
    "round_one",
    "round_two",
    "round_three",
    "bracket",
    "backup",
    "practice",
    "ruling",
]
Verdict = Literal["win", "again", "nobody"]
STAGES: Final = ("lock", "round_one", "round_two", "round_three", "bracket")
"""Tournament steps, in event order."""
ADMIN_KINDS: Final = (*STAGES, "backup", "clear_lock")
_RANK: Final = {"clear_lock": 0, "submit": 1, "ruling": 2, **dict.fromkeys(STAGES, 2), "backup": 3}
_PUBLIC_RUNS: Final = ("checkpoint",)
_RETIRED_JOBS: Final = ("practice", "checkpoint")
_DECIDED: Final = ("round_one", "bracket")
BRACKET_JOBS: Final = ("round_two", "round_three", "bracket")
"""Runs whose unfinished matches an organiser decides about."""


class ArenaError(Exception):
    """A request the event's state does not allow, with an HTTP status and a plain message."""

    def __init__(self, status: int, message: str) -> None:
        """Keep the status beside the message."""
        super().__init__(message)
        self.status = status


@dataclass
class Team:
    """A team and the join code that lets it sign in."""

    name: str
    code: str
    disqualified: bool = False


@dataclass
class Upload:
    """One ZIP a team handed in."""

    id: str
    team: str
    received: str
    sha256: str
    size: int
    status: Literal["received", "accepted", "rejected"] = "received"
    reason: str = ""
    version: int | None = None
    weapon: str | None = None


@dataclass
class Job:
    """One thing for the match machine to do."""

    id: str
    kind: JobKind
    created: str
    state: Literal["waiting", "running", "done", "failed", "cancelled"] = "waiting"
    team: str | None = None
    upload: str | None = None
    label: str | None = None
    exclude: list[str] = field(default_factory=list)
    """Teams that were disqualified when a tournament round started."""
    match: str | None = None
    verdict: Verdict | None = None
    """What an organiser decided about ``match``, which a bot did not start."""
    started: str | None = None
    finished: str | None = None
    error: str = ""
    live: bool = False
    done: int = 0
    total: int | None = None


@dataclass
class HostStatus:
    """What the match machine last said. Not saved: it speaks again after a restart."""

    seen: float | None = None
    problem: str | None = None
    last_backup: str | None = None

    @property
    def connected(self) -> bool:
        """Whether it spoke recently."""
        return self.seen is not None and time.time() - self.seen < HOST_SILENT_AFTER


@dataclass
class Stage:
    """What the screens in the hall show. :mod:`.stage` runs it."""

    scene: Scene = "idle"
    match: str | None = None
    playlist: list[str] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)
    """Practice and checkpoint matches that ended on stage. Everyone may watch them."""
    auto: int | None = None
    """The tournament round that plays on by itself, match after match."""
    playing: bool = True
    speed: float = 1.0
    at: float = 0.0
    """Seconds into the scene at ``since``. During a match, at normal speed."""
    since: float = 0.0
    """Unix time of the last change, so the clock keeps going while the server restarts."""


@dataclass
class State:
    """Everything that must change together, saved as one file."""

    teams: dict[str, Team] = field(default_factory=dict)
    uploads: dict[str, Upload] = field(default_factory=dict)
    jobs: list[Job] = field(default_factory=list)
    closed: bool = False
    """No more uploads: an organiser asked for the lock."""
    steps: list[str] = field(default_factory=list)
    """Tournament steps the match machine has finished."""
    revealed: int = 0
    """How many steps of the tournament the public has been shown."""
    settled: list[str] = field(default_factory=list)
    """Tournament matches that did not finish and whose outcome an organiser confirmed."""
    stage: Stage = field(default_factory=Stage)
    elo: list[dict[str, Any]] = field(default_factory=list)
    """Public ratings. Tournament results never reach this, or it would give them away."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Arena:
    """The server's copy of the event."""

    def __init__(self, root: Path, hub: Hub, storage: EventFiles | None = None) -> None:
        """Load the state saved under ``root``."""
        self.root = root
        self.storage = storage if storage is not None else FileStore(root)
        self.hub = hub
        self.host = HostStatus()
        self.state = State()
        if self.storage.exists("state.json"):
            raw = self.storage.read_json("state.json")
            self.state = State(
                teams={n: Team(**t) for n, t in raw.pop("teams").items()},
                uploads={i: Upload(**u) for i, u in raw.pop("uploads").items()},
                jobs=[Job(**j) for j in raw.pop("jobs")],
                stage=Stage(**raw.pop("stage", {})),
                **raw,
            )
        self.runs: dict[str, dict[str, Any]] = {}
        self._index: dict[str, tuple[JSON, JSON]] = {}
        for job in self.state.jobs:
            path = f"runs/{job.id}.json"
            if job.state == "done" and self.storage.exists(path):
                self._add_run(self.storage.read_json(path))

    def _add_run(self, run: JSON) -> None:
        self.runs[run["job"]] = run
        self._index |= {match["id"]: (run, match) for match in run["matches"]}

    def save(self, *audiences: str) -> None:
        """Write the state, then tell organisers and ``audiences`` that something changed."""
        self.storage.write_json("state.json", asdict(self.state))
        self.hub.publish({"admin", *audiences})

    # ------------------------------------------------------------ teams

    def team(self, name: str) -> Team:
        """Find a team.

        Raises:
            ArenaError: If there is none.
        """
        if (team := self.state.teams.get(name)) is None:
            raise ArenaError(404, "no such team")
        return team

    def create_team(self, name: str) -> Team:
        """Add a team with a fresh join code."""
        if not TEAM_NAME.fullmatch(name):
            raise ArenaError(422, "team names use letters, digits, '_' and '-' (at most 40)")
        if name.lower() in (known.lower() for known in self.state.teams):
            raise ArenaError(409, "that team name is taken")
        team = self.state.teams[name] = Team(name, new_join_code())
        self.save()
        return team

    def reset_code(self, name: str) -> Team:
        """Replace a team's join code."""
        team = self.team(name)
        team.code = new_join_code()
        self.save()
        return team

    def set_disqualified(self, name: str, disqualified: bool) -> Team:
        """Hide a team from public pages, or bring it back. Results are not rewritten."""
        team = self.team(name)
        team.disqualified = disqualified
        self.save("public", f"team:{name}")
        return team

    def sign_in(self, name: str, code: str) -> Team | None:
        """The team, if the join code is right."""
        known = next((t for n, t in self.state.teams.items() if n.lower() == name.lower()), None)
        expected = known.code if known else new_join_code()
        matches = same_secret(normalise_code(code), normalise_code(expected))
        return known if matches else None

    # ------------------------------------------------------------ uploads

    def check_may_upload(self, name: str) -> None:
        """Refuse an upload before its body is read.

        Raises:
            ArenaError: If the team may not upload now.
        """
        if self.team(name).disqualified:
            raise ArenaError(403, "this team can no longer submit")
        if self.state.closed:
            raise ArenaError(409, "submissions are closed")
        unchecked = sum(j.kind == "submit" and j.team == name for j in self._waiting())
        if unchecked >= MAX_UNCHECKED:
            raise ArenaError(429, f"{unchecked} of your uploads are still waiting to be checked")

    def receive_upload(self, name: str, data: bytes) -> Upload:
        """Store a ZIP and queue it for checking. It is never unpacked here."""
        self.check_may_upload(name)
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise ArenaError(422, "that file is not a ZIP")
        digest = hashlib.sha256(data).hexdigest()
        upload = Upload(secrets.token_hex(8), name, _now(), digest, len(data))
        self.storage.write(f"uploads/{upload.id}.zip", data)
        self.state.uploads[upload.id] = upload
        self._queue("submit", team=name, upload=upload.id)
        self.save(f"team:{name}")
        return upload

    def upload_path(self, upload_id: str) -> Path:
        """Where a known upload is stored.

        Raises:
            ArenaError: If the ID is unknown, so a path never comes from a client.
        """
        if upload_id not in self.state.uploads:
            raise ArenaError(404, "no such upload")
        return self._stored(upload_id)

    def _stored(self, upload_id: str) -> Path:
        return self.root / "uploads" / f"{upload_id}.zip"

    def file_bytes(self, path: Path) -> bytes:
        """Read a validated event file from its configured storage."""
        return self.storage.read(path.relative_to(self.root).as_posix())

    # ------------------------------------------------------------ queue

    def _queue(self, kind: JobKind, **details: Any) -> Job:
        job = Job(secrets.token_hex(8), kind, _now(), **details)
        self.state.jobs.append(job)
        return job

    def _waiting(self) -> list[Job]:
        """Waiting jobs in the order they will run; the sort keeps arrival order within a rank."""
        waiting = [j for j in self.state.jobs if j.state == "waiting"]
        return sorted(waiting, key=lambda j: _RANK.get(j.kind, 4))

    @property
    def running(self) -> Job | None:
        """The job the match machine has now."""
        return next((j for j in self.state.jobs if j.state == "running"), None)

    def job(self, job_id: str) -> Job:
        """Find a job.

        Raises:
            ArenaError: If there is none.
        """
        for job in self.state.jobs:
            if job.id == job_id:
                return job
        raise ArenaError(404, "no such job")

    def position(self, job: Job) -> int:
        """How many jobs run before ``job``."""
        return self._waiting().index(job) + (self.running is not None)

    def refusal(self, kind: str) -> str | None:  # noqa: PLR0911 - a list of rules
        """Why an organiser cannot queue ``kind`` now, or ``None`` if they can."""
        steps = self.state.steps
        pending = [j for j in self.state.jobs if j.state in ("waiting", "running")]
        if any(j.kind == kind for j in pending):
            return "already queued"
        if kind == "clear_lock":
            return None if self.host.problem else "the match machine reports no leftover lock"
        if kind not in STAGES:
            return None
        if any(j.kind in (*STAGES, "ruling") for j in pending):
            return "another tournament step is queued"
        if kind in steps and not (kind in BRACKET_JOBS and self.stale()):
            return "already done"
        accepted = {u.team for u in self.state.uploads.values() if u.status == "accepted"}
        ready = {team for team in accepted if not self.hidden(team)}
        reasons = {
            "round_one": None if "lock" in steps else "lock submissions first",
        }
        if (reason := reasons.get(kind)) is not None:
            return reason
        if kind in BRACKET_JOBS and (reason := self.bracket_refusal(kind)) is not None:
            return reason
        # A lock may come before the last uploads are checked, so only the runs need teams.
        if kind != "lock" and len(ready) < 2:
            return "needs two teams with an accepted bot"
        return None

    def bracket_refusal(self, kind: str) -> str | None:
        """Require each bracket phase to finish before starting the next one."""
        first = self.latest("round_one")
        if first is None:
            return "play round one first"
        reason = self._open_refusal("round_one")
        if reason or kind == "bracket":
            return reason
        bracket = self.latest("bracket")
        needs_quarters = (
            min(
                first.get("qualifiers") or 8,
                sum(not self.hidden(row["team"]) for row in first["standings"]),
            )
            >= 8
        )
        complete = bracket is not None and bracket["bracket"].get("through_final", True)
        if kind == "round_two":
            if complete:
                reason = "the playoffs already ran"
            elif bracket is None and not needs_quarters:
                reason = "fewer than eight qualifiers: start round three"
        elif bracket is None and needs_quarters:
            reason = "finish round two first"
        elif bracket is not None and not complete:
            reason = (
                "play round two again after the disqualification"
                if self.stale()
                else self._open_refusal("bracket")
            )
        elif complete and not self.stale():
            reason = "already done"
        return reason

    def request(self, kind: str, *, live: bool = False) -> Job:
        """Queue an organiser's job. Asking for the lock closes submissions at once."""
        if kind not in ADMIN_KINDS:
            raise ArenaError(422, "unknown job")
        if (reason := self.refusal(kind)) is not None:
            raise ArenaError(409, reason)
        if live and kind not in ("round_one", *BRACKET_JOBS):
            raise ArenaError(422, "only tournament rounds use the live stage")
        if live and kind in BRACKET_JOBS and self.coming() and not self.stale():
            raise ArenaError(409, "finish showing the current tournament rounds first")
        job = self._queue(kind, live=live)  # type: ignore[arg-type]
        if kind == "lock":
            self.state.closed = True
        self.save("public", *self._team_audiences())
        return job

    def cancel(self, job_id: str) -> Job:
        """Drop a job that is not running. Dropping the lock opens submissions again."""
        job = self.job(job_id)
        if job.state not in ("waiting", "failed"):
            raise ArenaError(409, f"this job is {job.state}")
        job.state = "cancelled"
        if job.kind == "submit" and job.upload:
            upload = self.state.uploads[job.upload]
            upload.status, upload.reason = "rejected", "an organiser cancelled this upload"
        if job.kind == "lock" and "lock" not in self.state.steps:
            self.state.closed = any(
                j.kind == "lock" and j.state in ("waiting", "running", "failed")
                for j in self.state.jobs
            )
        self.save("public", *self._team_audiences())
        return job

    def retry(self, job_id: str) -> Job:
        """Queue a failed job again."""
        job = self.job(job_id)
        if job.kind in _RETIRED_JOBS:
            raise ArenaError(409, "hosted practice and checkpoints have ended")
        if job.state != "failed":
            raise ArenaError(409, f"this job is {job.state}")
        reason = self.refusal(job.kind) if job.kind in STAGES else None
        if job.match is not None:
            reason = self.ruling_refusal(job.match)
        if reason is not None:
            raise ArenaError(409, reason)
        job.state, job.error, job.done, job.finished = "waiting", "", 0, None
        self.save(f"team:{job.team}")
        return job

    # ------------------------------------------------------------ rulings

    def _is_open(self, match: JSON) -> bool:
        """Whether an organiser must still decide about a tournament match."""
        return (
            not match.get("replay")
            and not match.get("live_decided")
            and match["id"] not in self.state.settled
        )

    def _undecided(self, kind: str) -> list[JSON]:
        run = self.latest(kind)
        return [m for m in run["matches"] if self._is_open(m)] if run else []

    def _open_refusal(self, kind: str) -> str | None:
        """Nothing may build on, or show, a win that an organiser has not confirmed."""
        if not (count := len(self._undecided(kind))):
            return None
        return f"first decide about {count} {'match' if count == 1 else 'matches'} not finished"

    def ruling_refusal(self, match_id: str) -> str | None:
        """Why an organiser cannot decide about a match now, or ``None`` if they can."""
        if all(match["id"] != match_id for k in _DECIDED for match in self._undecided(k)):
            return "there is nothing to decide about this match"
        pending = [j for j in self.state.jobs if j.state in ("waiting", "running")]
        if any(j.match == match_id for j in pending):
            return "being settled now"
        if any(j.kind in STAGES for j in pending):
            return "another tournament step is queued"
        return None

    def rule(self, match_id: str, verdict: Verdict) -> None:
        """Settle a tournament match that did not finish.

        ``win`` confirms the win of the only bot that started. ``again`` plays the match once
        more. ``nobody`` gives no points; in the bracket the series then goes on.
        """
        _, match = self.find(match_id)
        if (reason := self.ruling_refusal(match_id)) is not None:
            raise ArenaError(409, reason)
        awarded = match.get("awarded") is not None
        if verdict == "win" and not awarded:
            raise ArenaError(409, "neither bot can be given this win")
        if verdict == "win" or (verdict == "nobody" and not awarded):
            self.state.settled.append(match_id)  # it already counts as this
        else:
            self._queue("ruling", match=match_id, verdict=verdict)
        self.save()

    def ruling_details(self, job: Job) -> JSON:
        """How the match machine finds the match of a ruling."""
        if job.match is None:
            return {}
        run, match = self.find(job.match)
        return {"step": run["kind"], "seed": match["seed"]}

    # ------------------------------------------------------------ match machine

    def next_job(
        self,
        problem: str | None,
        last_backup: str | None,
        *,
        supports_live: bool = False,
        supports_split_bracket: bool = False,
    ) -> Job | None:
        """The job to run now. A machine that restarted gets its unfinished job again."""
        was = (self.host.connected, self.host.problem, self.host.last_backup)
        self.host = HostStatus(time.time(), problem, last_backup)
        if was != (True, problem, last_backup):
            self.hub.publish({"admin", *self._team_audiences()})
        retired = [j for j in self._waiting() if j.kind in _RETIRED_JOBS]
        if retired:
            for old_job in retired:
                old_job.state = "cancelled"
            self.save("public", *self._team_audiences())
        waiting = self._waiting()
        if problem:
            job = next((j for j in waiting if j.kind == "clear_lock"), None)
        else:
            job = self.running or next((j for j in waiting if self._may_start(j)), None)
            if job is not None and job.live and not supports_live:
                return None
            if (
                job is not None
                and job.kind in ("round_two", "round_three")
                and not supports_split_bracket
            ):
                return None
        if job is not None and job.state != "running":
            interrupted = self.running
            if interrupted is not None:  # only when a leftover lock must be cleared first
                interrupted.state = "waiting"
            job.state, job.started = "running", _now()
            if job.kind in ("round_one", *BRACKET_JOBS):
                job.exclude = sorted(name for name in self.state.teams if self.hidden(name))
            self.save("public", f"team:{job.team}")
        return job

    def _may_start(self, job: Job) -> bool:
        """Hold the lock back while an upload that beat it could not be checked."""
        return job.kind != "lock" or not any(
            j.kind == "submit" and j.state == "failed" for j in self.state.jobs
        )

    def progress(self, job_id: str, done: int, total: int | None) -> None:
        """Note how far the running job is. Kept in memory only."""
        job = self.job(job_id)
        self.host.seen = time.time()
        if job.state == "running" and (job.done, job.total) != (done, total):
            job.done, job.total = done, total
            # The bracket's match count would give its length away, so only admins hear it.
            self.hub.publish({"admin"} | ({f"team:{job.team}"} if job.team else set()))

    def save_replay(self, job_id: str, name: str, data: bytes) -> None:
        """Store one replay of the running job. Sending it twice changes nothing."""
        job = self.job(job_id)
        self.host.seen = time.time()
        if not REPLAY_NAME.fullmatch(name) or not data.startswith(b"\x1f\x8b"):
            raise ArenaError(422, "not a replay")
        if job.state == "running":
            self.storage.write(f"replays/{job.id}/{name}", data)

    def finish(self, job_id: str, outcome: dict[str, Any]) -> None:
        """Record a job's outcome. A repeated report is accepted and ignored."""
        job = self.job(job_id)
        self.host.seen = time.time()
        if job.state in ("done", "failed", "cancelled"):
            return
        if job.state != "running":
            raise ArenaError(409, "this job was not started")
        job.finished = _now()
        if not outcome.get("ok"):
            job.state, job.error = "failed", str(outcome.get("error", "unknown error"))[:1000]
            self.save(f"team:{job.team}")
            return
        result = outcome.get("result") or {}
        if job.kind == "submit":
            self._finish_submit(job, result)
        elif job.kind in ("practice", "checkpoint", "round_one", *BRACKET_JOBS):
            self._finish_run(job, "bracket" if job.kind in BRACKET_JOBS else job.kind, result)
            if job.live:
                self.state.revealed = len(self._steps())
        elif job.match is not None:
            self._finish_run(job, self.find(job.match)[0]["kind"], result)
            if job.verdict == "nobody":
                self.state.settled.append(job.match)
        if job.kind in STAGES and job.kind not in self.state.steps:
            self.state.steps.append(job.kind)
        job.state = "done"
        job.done = job.total or job.done  # the last progress report came before the end
        self.save("public", *self._team_audiences())

    def _finish_submit(self, job: Job, result: dict[str, Any]) -> None:
        assert job.upload is not None and job.team is not None
        upload = self.state.uploads[job.upload]
        if result["status"] == "rejected":
            upload.status, upload.reason = "rejected", _plain(result["reason"])
            return
        upload.status, upload.version = "accepted", int(result["version"])
        upload.weapon = str(result["weapon"])

    def _finish_run(self, job: Job, kind: str, result: dict[str, Any]) -> None:
        # Random IDs: counting them must not reveal how many games a series took. A round that
        # changes after a ruling or a disqualification keeps the games that still stand.
        before = self.latest(kind) if kind in _DECIDED else None
        known = {_origin(m): m["id"] for m in before["matches"]} if before else {}
        matches = [
            {**m, "id": known.get(_origin(m)) or secrets.token_urlsafe(9)}
            for m in result["matches"]
        ]
        seen = {s.match["id"] for s in self._steps()[: self.state.revealed] if s.match}
        run = {
            "job": job.id,
            "kind": kind,
            "label": job.label,
            "team": job.team,
            "upload": job.upload,
            "finished": job.finished,
            "standings": result.get("standings"),
            "qualifiers": result.get("qualifiers"),
            "bracket": result.get("bracket"),
            "matches": matches,
        }
        self.storage.write_json(f"runs/{job.id}.json", run)
        self._add_run(run)
        if kind in ("practice", "checkpoint"):
            self.state.elo = result["ratings"]
        if before is not None and kind == "bracket":
            self._rewind(seen)

    def _rewind(self, seen: Set[str]) -> None:
        """After the bracket changed, go back to the first game that has not been shown."""
        every = self._steps()
        draw = next(n for n, step in enumerate(every) if step.match is None)
        if self.state.revealed > draw:
            self.state.revealed = draw + 1
            for step in every[draw + 1 :]:
                if step.match is None or (
                    step.match["id"] not in seen
                    and (self.playable(step.match) or self._is_open(step.match))
                ):
                    break
                self.state.revealed += 1

    # ------------------------------------------------------------ who sees what

    def _team_audiences(self) -> set[str]:
        return {f"team:{name}" for name in self.state.teams}

    def hidden(self, name: str) -> bool:
        """Whether a team is kept off public pages and the stage."""
        team = self.state.teams.get(name)
        return team is not None and team.disqualified

    def latest(self, kind: str) -> dict[str, Any] | None:
        """The newest run of a kind."""
        return next((r for r in reversed(self.runs.values()) if r["kind"] == kind), None)

    def _revealed(self, *, tournament_only: bool = False) -> Revealed:
        hidden = {name for name in self.state.teams if self.hidden(name)}
        shown = reveal(
            self.latest("round_one"), self.latest("bracket"), self.state.revealed, hidden
        )
        if tournament_only:
            return shown
        on_stage = [i for i in self.state.stage.shown if not self.has_hidden_team(i)]
        return replace(shown, matches=(*on_stage, *shown.matches))

    def has_hidden_team(self, match_id: str) -> bool:
        """Whether a disqualified team played in a match."""
        _, match = self.find(match_id)
        return any(self.hidden(match[side]) for side in "AB")

    def _steps(self) -> list[Step]:
        return steps(self.latest("round_one"), self.latest("bracket"))

    def coming(self) -> list[Step]:
        """What has not been shown yet, in order, starting with something that can be."""
        coming = self._steps()[self.state.revealed :]
        while coming and coming[0].match is not None and not self.playable(coming[0].match):
            stale = coming[0].round != ROUND_ONE and self.stale()
            if stale or self._is_open(coming[0].match):
                break
            coming = coming[1:]
        return coming

    def settle(self) -> None:
        """Count matches nobody can watch as shown, up to the next one. The caller saves.

        Only call this as the show moves on. Doing it when a team is disqualified would give
        away its matches even if that was a mistake.
        """
        self.state.revealed = len(self._steps()) - len(self.coming())

    def stale(self) -> bool:
        """Whether a disqualified team still won something in the bracket.

        The bracket must then be played again, so that its opponent goes through.
        """
        bracket = self.latest("bracket")
        return bracket is not None and any(
            series["winner"] is not None and self.hidden(series["winner"])
            for series in bracket["bracket"]["series"]
        )

    def playable(self, match: JSON) -> bool:
        """Whether a match can be shown to the hall."""
        return bool(match.get("replay")) and not any(self.hidden(match[s]) for s in "AB")

    def reveal_page(self) -> JSON:
        """How far the reveal is, for organisers."""
        coming = self.coming()
        step = coming[0] if coming else None
        return {
            "done": self.state.revealed,
            "total": len(self._steps()),
            "round": step.round if step else None,
            "next": self._describe(step) if step else None,
            "refusal": self.reveal_refusal(),
        }

    def _describe(self, step: Step) -> str:
        """It never says who won or how many games a series has left."""
        if step.match is None:
            return "the draw"
        pair = f"{step.match['A']} against {step.match['B']}"
        if step.round == ROUND_ONE:
            number = len(self._steps()) - len(self.coming()) + 1
            return f"match {number}, {pair}"
        return pair

    def reveal_refusal(self) -> str | None:
        """Why nothing more can be revealed now, or ``None`` if it can."""
        coming = self.coming()
        if not coming:
            for kind, name in (("round_one", "round one"), ("bracket", "the bracket")):
                if kind not in self.state.steps:
                    return f"play {name} first"
            return "everything is revealed"
        if coming[0].round != ROUND_ONE and self.stale():
            return "a disqualified team is in the bracket: play the bracket again first"
        return self._open_refusal("round_one" if coming[0].round == ROUND_ONE else "bracket")

    def released(self, *, tournament_only: bool = False) -> tuple[str, ...]:
        """Tournament and stage matches that anyone may watch, in the order they were shown."""
        return self._revealed(tournament_only=tournament_only).matches

    def bracket_page(self) -> JSON | None:
        """The revealed part of the bracket."""
        return self._revealed().bracket

    def _may_watch(
        self, viewer: Viewer, run: dict[str, Any], match: dict[str, Any], released: Collection[str]
    ) -> bool:
        """Whether ``viewer`` may see this match. ``released``: tournament ones."""
        if viewer.role == "admin":
            return True
        if match["id"] in released:
            return True
        if viewer.role == "screen" and match["id"] in self._due_on_stage():
            return True
        if run["kind"] not in ("practice", *_PUBLIC_RUNS):
            return False
        if viewer.team is not None and viewer.team in (match["A"], match["B"]):
            return True
        return run["kind"] in _PUBLIC_RUNS and not any(self.hidden(match[s]) for s in "AB")

    def _due_on_stage(self) -> set[str | None]:
        """The match on stage and the ones a screen may load ahead of time."""
        stage = self.state.stage
        due = {step.match["id"] for step in self.coming()[:1] if step.match}
        return {stage.match, *stage.playlist[:1], *due}

    def find(self, match_id: str) -> tuple[JSON, JSON]:
        """Any match, with its run. The caller must check who is asking.

        Raises:
            ArenaError: If there is none.
        """
        if (found := self._index.get(match_id)) is None:
            raise ArenaError(404, "no such match")
        return found

    def matches(self, viewer: Viewer) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
        """Every match ``viewer`` may see, with its run, oldest run first."""
        released = set(self.released())
        newest = {kind: self.latest(kind) for kind in _DECIDED}
        for run in self.runs.values():
            if run["kind"] in newest and run is not newest[run["kind"]]:
                continue  # changed since
            for match in run["matches"]:
                if self._may_watch(viewer, run, match, released):
                    yield run, match

    def match_page(self, viewer: Viewer, match_id: str) -> dict[str, Any]:
        """One match ``viewer`` may see.

        Raises:
            ArenaError: 404 for a hidden match too, so an answer never confirms it exists.
        """
        run, match = self._find_for(viewer, match_id)
        own = viewer.team if viewer.team in (match["A"], match["B"]) else None
        return {**match_view(match, own), "kind": run["kind"], "label": run["label"]}

    def _find_for(self, viewer: Viewer, match_id: str) -> tuple[JSON, JSON]:
        run, match = self.find(match_id)
        if not self._may_watch(viewer, run, match, self.released()):
            raise ArenaError(404, "no such match")
        return run, match

    def run_page(self, kind: str) -> list[dict[str, Any]]:
        """The released matches of the latest checkpoint or of round one."""
        latest = self.latest(kind)
        return [match_view(m, None) for run, m in self.matches(Viewer()) if run is latest]

    def replay_path(self, viewer: Viewer, match_id: str) -> Path:
        """The replay of a match ``viewer`` may see.

        Raises:
            ArenaError: 404 for a hidden match too, so an answer never confirms it exists.
        """
        run, match = self._find_for(viewer, match_id)
        if not match.get("replay"):
            raise ArenaError(404, "this match has no replay")
        return self.root / "replays" / str(run["job"]) / str(match["replay"])

    # ------------------------------------------------------------ pages

    def standings_page(self) -> dict[str, Any]:
        """What everyone may see."""
        latest = self.latest("checkpoint")
        checkpoint = None
        if latest is not None:
            rows = [r for r in latest["standings"] if not self.hidden(r["team"])]
            checkpoint = {
                "label": latest["label"],
                "finished": latest["finished"],
                "standings": [{**r, "rank": n} for n, r in enumerate(rows, 1)],
            }
        revealed = self._revealed()
        if (bracket := revealed.bracket) is not None:
            for series in bracket["series"]:
                series["games"] = [match_view(m, None) for m in series["games"]]
        return {
            "elo": [row for row in self.state.elo if not self.hidden(row["name"])],
            "checkpoint": checkpoint,
            "round_one": revealed.round_one,
            "bracket": bracket,
            "submissions_closed": self.state.closed,
        }

    def team_page(self, name: str) -> dict[str, Any]:
        """A team's own versions, queue and matches."""
        team = self.team(name)
        jobs = {(j.upload, j.kind): j for j in self.state.jobs if j.team == name}
        uploads = []
        for upload in reversed(self.state.uploads.values()):
            if upload.team != name:
                continue
            steps = {}
            for kind in ("submit", "practice"):
                if (job := jobs.get((upload.id, kind))) is not None:
                    steps[kind] = {
                        "state": job.state,
                        "ahead": self.position(job) if job.state == "waiting" else None,
                        "done": job.done,
                        "total": job.total,
                    }
            shown = {k: v for k, v in asdict(upload).items() if k != "team"}
            uploads.append({**shown, "steps": steps})
        own = Viewer("team", name)
        return {
            "team": name,
            "disqualified": team.disqualified,
            "submissions_closed": self.state.closed,
            "match_machine_connected": self.host.connected,
            "uploads": uploads,
            "matches": [
                {**match_view(m, name), "kind": run["kind"], "finished": run["finished"]}
                for run, m in self.matches(own)
                if name in (m["A"], m["B"])
            ][::-1],
        }

    def admin_matches(self) -> list[dict[str, Any]]:
        """Every match, unrevealed ones included, with both bots' health."""
        return [self._admin_match(run, match) for run, match in self.matches(Viewer("admin"))]

    @staticmethod
    def _admin_match(run: JSON, match: JSON) -> JSON:
        return (
            match_view(match, None)
            | {"kind": run["kind"], "label": run["label"], "job": run["job"]}
            | {"series": match.get("series"), "stats": match.get("stats")}
            | {"failures": match.get("failures", [])}
        )

    def _seconds_left(self) -> int | None:
        """A guess for the running job from its matches so far."""
        job = self.running
        if job is None or job.started is None or not job.done or not job.total:
            return None
        spent = (datetime.now(UTC) - datetime.fromisoformat(job.started)).total_seconds()
        return round(spent / job.done * max(job.total - job.done, 0))

    def admin_page(self) -> dict[str, Any]:
        """Everything an organiser needs to run the event."""
        waiting = [j.id for j in self._waiting()]
        return {
            "teams": [asdict(t) for t in self.state.teams.values()],
            "uploads": [asdict(u) for u in reversed(self.state.uploads.values())],
            "jobs": [asdict(j) for j in reversed(self.state.jobs)],
            "queue": waiting,
            "seconds_left": self._seconds_left(),
            "controls": {kind: self.refusal(kind) for kind in ADMIN_KINDS},
            "steps": self.state.steps,
            "reveal": self.reveal_page(),
            "undecided": [
                self._admin_match(run, match) | {"refusal": self.ruling_refusal(match["id"])}
                for run in map(self.latest, _DECIDED)
                if run is not None
                for match in run["matches"]
                if self._is_open(match)
            ],
            "submissions_closed": self.state.closed,
            "host": {
                "connected": self.host.connected,
                "problem": self.host.problem,
                "last_backup": self.host.last_backup,
            },
            "runs": [
                {k: v for k, v in run.items() if k != "matches"} | {"games": len(run["matches"])}
                for run in reversed(self.runs.values())
            ],
        }


def _plain(text: object) -> str:
    """Text that came from a bot: one short line with no control characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())[:500]


def _origin(match: JSON) -> Any:
    """What stays the same when the match machine reports a match again."""
    return match.get("replay") or match.get("seed")


def match_view(match: dict[str, Any], team: str | None) -> dict[str, Any]:
    """A match for display, with bot health only for ``team``'s own bot."""
    view: dict[str, Any] = {
        "id": match["id"],
        "A": match["A"],
        "B": match["B"],
        "weapons": match.get("weapons"),
        "result": match.get("result"),
        "awarded": match.get("awarded"),
        "has_replay": bool(match.get("replay")),
    }
    if team is not None:
        side = "A" if match["A"] == team else "B"
        view["my_bot"] = (match.get("stats") or {}).get(side)
        view["my_failures"] = [
            {"kind": f["kind"], "turn": f.get("turn")}
            for f in match.get("failures", ())
            if f.get("side") == side
        ]
    return view
