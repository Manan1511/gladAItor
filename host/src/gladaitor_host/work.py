"""Run one of the web server's jobs through the runner's :class:`~gladaitor_runner.event.Event`.

Every job can be delivered twice: the machine may stop after the event changed but before the
server heard. So each one first checks whether the event already holds its result.
"""

from __future__ import annotations

import gzip
import json
import tempfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from gladaitor_engine import MatchResult
from gladaitor_runner.archive import ArchiveLimits, SubmissionError, inspect_zip
from gladaitor_runner.event import Event, EventError, health_left
from gladaitor_runner.match import LiveShow

JSON = dict[str, Any]
BOT_FAULTS: Final = frozenset(
    {"archive_limit", "invalid_archive", "missing_main", "invalid_bot", "validation_timeout"}
)
"""Rejections that are about the ZIP. Any other code means this machine has a problem."""
_COPIED: Final = ("A", "B", "series", "seed", "awarded", "health_left", "failures", "live_decided")


@dataclass
class Outcome:
    """What to tell the server, and the replay files to send first."""

    report: JSON
    replays: dict[str, str] = field(default_factory=dict)
    """Upload name to local path."""


@dataclass
class Work:
    """A job in progress: where its replays appear and how many to expect."""

    folder: Path | None = None
    total: int | None = None

    @property
    def done(self) -> int:
        """Replays written so far."""
        if self.folder is None or not self.folder.is_dir():
            return 0
        return sum(1 for _ in self.folder.rglob("*.json.gz"))


async def perform(  # noqa: PLR0911 - one return per job kind
    root: Path, job: JSON, archive: Path | None, work: Work, live: LiveShow | None = None
) -> Outcome:
    """Run ``job`` against the event in ``root``.

    Raises:
        EventError: If the event does not allow it.
        MatchError: If the runner could not clean up after a match.
    """
    kind = job["kind"]
    if kind == "clear_lock":
        (root / ".lock").unlink(missing_ok=True)
        return Outcome({"ok": True})
    event = Event.open(root)
    event.live = live
    if kind == "submit":
        assert archive is not None
        return Outcome({"ok": True, "result": await _submit(event, job, archive)})
    if kind == "practice":
        return await _practice(event, job["team"], work)
    if kind == "checkpoint":
        return await _checkpoint(event, job["label"], work)
    if kind == "lock":
        if event.state.locked is None:
            event.lock()
        return Outcome({"ok": True})
    if kind == "round_one":
        return await _round_one(event, job["exclude"], work)
    if kind in ("bracket", "round_two", "round_three"):
        return await _bracket(event, job["exclude"], work, through_final=kind != "round_two")
    if kind == "ruling":
        await event.rule(job["step"], job["seed"], job["verdict"])
        if job["step"] == "round_one":
            return _round_one_outcome(event)
        return _bracket_outcome(event)
    raise EventError(f"this match machine cannot do {kind!r}: update it")


# ---------------------------------------------------------------- submissions


async def _submit(event: Event, job: JSON, archive: Path) -> JSON:
    team, identifier = job["team"], f"sha256:{job['sha256']}"
    known = event.state.teams.get(team)
    if known is not None and known.latest and known.latest.get("id") == identifier:
        return _accepted(known.latest)
    for name, other in event.state.teams.items():
        if name != team and any(s.get("id") == identifier for s in other.submissions):
            return _rejected("this ZIP is identical to one from another team")
    try:
        if event.config.backend == "docker":
            return _accepted(await event.submit(team, archive))
        return _accepted(await _submit_unsafely(event, team, archive))
    except SubmissionError as exc:
        if exc.code not in BOT_FAULTS:
            raise
        return _rejected(str(exc))


async def _submit_unsafely(event: Event, team: str, archive: Path) -> JSON:
    """Tests without Docker only: this runs the bot with this machine's full access."""
    with tempfile.TemporaryDirectory() as folder:
        bot = Path(folder) / "bot"
        inspect_zip(archive.read_bytes(), ArchiveLimits(), bot)
        return await event.submit(team, bot)


def _accepted(record: JSON) -> JSON:
    loadout = record["loadout"]
    weapon = " + ".join(str(loadout[k]) for k in ("weapon", "shield") if loadout.get(k))
    return {"status": "accepted", "version": record["number"], "weapon": weapon}


def _rejected(reason: str) -> JSON:
    return {"status": "rejected", "reason": reason}


# ---------------------------------------------------------------- matches


async def _practice(event: Event, team: str, work: Work) -> Outcome:
    others = sum(1 for n, t in event.state.teams.items() if n != team and t.latest)
    work.total = (len(event.config.house) + others) * event.config.practice_games * 2
    work.folder = event.root / "practice" / f"{event.state.practice_runs + 1:05}-{team}"
    summary = await event.practice(team)
    return _outcome(work.folder, summary["matches"], ratings=summary["ratings"])


async def _checkpoint(event: Event, label: str, work: Work) -> Outcome:
    folder = work.folder = event.root / "checkpoints" / label
    if label not in event.state.checkpoints:
        entrants = sum(1 for t in event.state.teams.values() if t.latest)
        work.total = event.config.checkpoint_repetitions * _pairs(entrants)
        await event.checkpoint(label)
    return _round_robin(folder)


def _round_one_outcome(event: Event) -> Outcome:
    outcome = _round_robin(event.root / "round-one")
    outcome.report["result"]["qualifiers"] = event.config.qualifiers
    return outcome


async def _round_one(event: Event, exclude: list[str], work: Work) -> Outcome:
    work.folder = event.root / "round-one"
    if event.state.round_one is None:
        teams = len(set(event.state.locked or {}) - set(exclude))
        work.total = teams * min(event.config.opponents, teams - 1) // 2
        await event.round_one(exclude)
    return _round_one_outcome(event)


async def _bracket(event: Event, exclude: list[str], work: Work, *, through_final: bool) -> Outcome:
    bracket = event.state.bracket
    number = 1 if bracket is None else bracket["number"] + 1
    winners = set() if bracket is None else {s["winner"] for s in bracket["series"]}
    complete = bracket is not None and bracket.get("through_final", True)
    if bracket is None or (through_final and not complete) or winners & set(exclude):
        work.folder = event.root / f"bracket-{number}"
        await event.bracket(exclude, through_final=through_final)
    return _bracket_outcome(event)


def _bracket_outcome(event: Event) -> Outcome:
    bracket = event.state.bracket
    assert bracket is not None
    summary = {
        "champion": bracket["champion"],
        "through_final": bracket.get("through_final", True),
        "series": [{k: v for k, v in s.items() if k != "games"} for s in bracket["series"]],
    }
    games = [{**game, "series": s["id"]} for s in bracket["series"] for game in s["games"]]
    return _outcome(event.root, games, bracket=summary)


def _pairs(count: int) -> int:
    return count * (count - 1) // 2


def _round_robin(folder: Path) -> Outcome:
    """Results with team names: ``standings.json`` pairs each source label with its team."""
    results = _read(folder / "results.json")
    summary = _read(folder / "standings.json")
    team = {row["bot"]: row["team"] for row in summary["standings"]}
    games = [{**g, "A": team[g["A"]], "B": team[g["B"]]} for g in results["matches"]]
    standings = [{k: v for k, v in row.items() if k != "bot"} for row in summary["standings"]]
    return _outcome(folder, games, standings=standings, ratings=summary["ratings"])


def _outcome(folder: Path, games: Iterable[JSON], **extra: Any) -> Outcome:
    matches, replays = [], {}
    for game in games:
        match: JSON = {k: game[k] for k in _COPIED if k in game}
        match["result"] = game.get("result")
        if match["result"]:
            match["health_left"] = health_left(MatchResult.from_json(match["result"]))
        if replay := game.get("replay"):
            path = folder / replay
            name = replay.replace("/", ".")
            match |= {"replay": name, **describe(path)}
            replays[name] = str(path)
        matches.append(match)
    return Outcome({"ok": True, "result": {"matches": matches, **extra}}, replays)


def describe(replay: Path) -> JSON:
    """Weapons, and how often each bot timed out, crashed or broke a rule."""
    document = json.loads(gzip.decompress(replay.read_bytes()))
    counts: dict[str, Counter[str]] = {"A": Counter(), "B": Counter()}
    for turn in document["turns"]:
        for side, note in turn.get("notes", {}).items():
            counts[side][note.get("status", "other")] += 1
        for event in turn["events"]:
            if event["kind"] == "illegal_action":
                counts[event["side"]]["illegal"] += 1
    kinds = ("timeout", "crash", "invalid", "illegal")
    return {
        "weapons": document["loadouts"],
        "stats": {side: {k: seen[k] for k in kinds} for side, seen in counts.items()},
    }


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
