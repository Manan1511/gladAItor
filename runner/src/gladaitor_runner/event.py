"""The event scheduler: submissions, practice, checkpoints, the final and the bracket.

One event lives in one folder, so it can be backed up by copying the folder
(:mod:`gladaitor_runner.backup`). The design doc's tournament structure maps to these steps:

1. ``submit``: a team hands in a ZIP (checked and stored by
   :class:`~gladaitor_runner.submission.SubmissionStore`, Docker only) or, for trusted
   testing, a bot folder (copied into the event so later edits cannot change it).
2. ``practice``: the new version plays the house bots and every other team's latest
   version straight away, from both sides. The Elo table updates.
3. ``checkpoint``: the latest version of every team plays a round robin. Checkpoints only
   seed; nobody is knocked out.
4. ``lock``: the last submissions close.
5. ``final``: the locked versions play a round robin with many matches per pairing. The top
   4 by points go through.
6. ``bracket``: the top 4 play single elimination, best of 3 (1 v 4, 2 v 3, then the
   final). An exact tie is replayed with a new seed, as the rules say.

Every match seed comes from the event seed and a counter kept in ``state.json``, so an
event replays exactly. Only one command may change an event at a time (``.lock``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from gladaitor_engine import MatchResult, ResultReason, Side, load_bot

from .archive import ArchiveSource
from .competition import CompetitionPolicy
from .execution import Backend, BotSource
from .match import MatchError, run_match
from .ratings import Ratings
from .submission import SubmissionStore
from .tournament import run_tournament

EVENT_VERSION: Final = 1
TEAM_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
HOUSE_PREFIX: Final = "house:"
_SEED_SPACE: Final = 2**63
_IGNORED: Final = shutil.ignore_patterns(".*", "__pycache__")


class EventError(RuntimeError):
    """An event command that cannot run in the event's current state."""


@dataclass(frozen=True, slots=True)
class EventConfig:
    """Fixed settings, chosen when the event is created."""

    name: str
    seed: int = 0
    backend: Backend = "docker"
    competition: bool = True
    """Use the competition clock and penalties (100 ms + 10 s bank, 3 crashes forfeit)."""
    timeout: float = 5.0
    """Seconds per action when ``competition`` is off (development)."""
    practice_games: int = 2
    """Seeds per practice pairing; each seed is played from both sides."""
    checkpoint_repetitions: int = 2
    final_repetitions: int = 10
    best_of: int = 3
    tie_replays: int = 3
    """How many times a tied bracket game is replayed before it counts as a draw."""
    house: tuple[str, ...] = ()
    """House bot folders inside the event (``house/<name>``) that every practice run plays.

    :meth:`Event.create` fills this in from the folders it is given.
    """

    def __post_init__(self) -> None:
        """Reject settings no event can run with."""
        if not 0 <= self.seed < _SEED_SPACE:
            raise ValueError("seed must be in [0, 2**63)")
        if self.backend not in ("local", "docker"):
            raise ValueError("backend must be 'local' or 'docker'")
        counts = (self.practice_games, self.checkpoint_repetitions, self.final_repetitions)
        if min(counts) < 1 or self.best_of < 1 or self.best_of % 2 == 0 or self.tie_replays < 0:
            raise ValueError("game counts must be positive and best_of odd")

    def policy(self) -> CompetitionPolicy | None:
        """The competition policy, or ``None`` in development mode."""
        return CompetitionPolicy() if self.competition else None


@dataclass
class Team:
    """A team and its submissions, oldest first."""

    name: str
    submissions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def latest(self) -> dict[str, Any] | None:
        """The newest submission, if any."""
        return self.submissions[-1] if self.submissions else None


@dataclass
class State:
    """Everything an event remembers between commands."""

    teams: dict[str, Team] = field(default_factory=dict)
    matches_played: int = 0
    practice_runs: int = 0
    checkpoints: list[str] = field(default_factory=list)
    locked: dict[str, dict[str, Any]] | None = None
    final: dict[str, Any] | None = None
    bracket: dict[str, Any] | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def write_json(path: Path, data: object) -> None:
    """Write JSON atomically: a temporary file in the same folder, fsync, then rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        Path(name).replace(path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _points(row: dict[str, Any]) -> float:
    return float(row["wins"]) + 0.5 * float(row["draws"])


class Event:
    """An event folder. Create one with :meth:`create`, reopen it with :meth:`open`."""

    def __init__(self, root: Path, config: EventConfig, state: State, ratings: Ratings) -> None:
        """Use :meth:`create` or :meth:`open` instead."""
        self.root, self.config, self.state, self.ratings = root, config, state, ratings

    # ------------------------------------------------------------ lifecycle

    @classmethod
    def create(
        cls, root: str | Path, config: EventConfig, house: Sequence[str | Path] = ()
    ) -> Event:
        """Create a new event in an empty or missing folder.

        ``house`` lists trusted bot folders (for example from ``gladaitor-kit house``). They
        are copied into the event, so the event folder is complete on its own.

        Raises:
            EventError: If the folder already holds something or a house bot is invalid.
        """
        path = Path(root)
        if path.exists() and any(path.iterdir()):
            raise EventError(f"{path} is not empty: choose a new folder for the event")
        folders = [Path(h) for h in house]
        names = [f.name for f in folders]
        if len(set(names)) != len(names) or not all(TEAM_NAME.fullmatch(n) for n in names):
            raise EventError("house bot folders need distinct, simple names")
        for folder in folders:
            load_bot(folder)
        path.mkdir(parents=True, exist_ok=True)
        for folder in folders:
            shutil.copytree(folder, path / "house" / folder.name, ignore=_IGNORED)
        config = replace(config, house=tuple(f"house/{n}" for n in names))
        event = cls(path, config, State(), Ratings())
        write_json(path / "event.json", {"version": EVENT_VERSION, **asdict(config)})
        event._save()
        return event

    @classmethod
    def open(cls, root: str | Path) -> Event:
        """Open an existing event.

        Raises:
            EventError: If the folder is not an event of this version.
        """
        path = Path(root)
        try:
            raw = json.loads((path / "event.json").read_text(encoding="utf-8"))
            state, ratings = cls._read_progress(path)
        except (OSError, ValueError) as exc:
            raise EventError(f"{path} is not a readable event: {exc}") from exc
        if raw.pop("version", None) != EVENT_VERSION:
            raise EventError(f"{path} was made by an incompatible runner version")
        raw["house"] = tuple(raw.get("house", ()))
        return cls(path, EventConfig(**raw), state, ratings)

    @staticmethod
    def _read_progress(path: Path) -> tuple[State, Ratings]:
        """What commands change: ``state.json`` and ``ratings.json``."""
        raw = json.loads((path / "state.json").read_text(encoding="utf-8"))
        ratings = Ratings.from_json(json.loads((path / "ratings.json").read_text(encoding="utf-8")))
        teams = {
            name: Team(name, list(entry["submissions"])) for name, entry in raw.pop("teams").items()
        }
        return State(teams=teams, **raw), ratings

    def _save(self) -> None:
        state = asdict(self.state)
        state["teams"] = {n: {"submissions": t.submissions} for n, t in self.state.teams.items()}
        write_json(self.root / "state.json", state)
        write_json(self.root / "ratings.json", self.ratings.to_json())

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Hold the event lock while a command changes the event, then save.

        The state is read again once the lock is held, so a command never overwrites what
        another one saved after this event was opened. Check preconditions inside the block.

        Raises:
            EventError: If another command holds the lock.
        """
        lock = self.root / ".lock"
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise EventError(
                f"another command is changing this event ({lock} exists). If no runner is "
                "running, the last one was interrupted: check the event, then delete the lock."
            ) from None
        try:
            os.write(fd, f"{os.getpid()} {_now()}\n".encode())
            os.close(fd)
            self.state, self.ratings = self._read_progress(self.root)
            try:
                yield
            finally:
                self._save()
        finally:
            lock.unlink(missing_ok=True)

    # ------------------------------------------------------------ sources

    def _source(self, submission: dict[str, Any]) -> BotSource:
        if submission["kind"] == "zip":
            return SubmissionStore(self.root / "store").get(submission["id"]).source
        return self.root / str(submission["path"])

    def _house_sources(self) -> list[tuple[str, BotSource]]:
        return [(f"{HOUSE_PREFIX}{Path(h).name}", self.root / h) for h in self.config.house]

    def _next_seed(self) -> int:
        seed = (self.config.seed + self.state.matches_played) % _SEED_SPACE
        self.state.matches_played += 1
        return seed

    # ------------------------------------------------------------ submissions

    async def submit(self, team: str, path: str | Path) -> dict[str, Any]:
        """Hand in a new version for ``team`` (created on first submission).

        A ``.zip`` goes through the submission store (Docker); a folder is copied in and may
        only be used for trusted bots.

        Raises:
            EventError: If submissions are locked, the team name is invalid, or the same
                ZIP was already submitted by another team.
        """
        if not TEAM_NAME.fullmatch(team):
            raise EventError("team names use letters, digits, '_' and '-' (at most 40)")
        source = Path(path)
        with self.changing():
            if self.state.locked is not None:
                raise EventError("submissions are locked")
            entry = self.state.teams.get(team) or Team(team)
            number = len(entry.submissions) + 1
            record: dict[str, Any] = {"number": number, "submitted": _now()}
            if source.suffix.lower() == ".zip":
                if self.config.backend != "docker":
                    raise EventError("ZIP submissions need the Docker backend")
                receipt = await SubmissionStore(self.root / "store").ingest(source)
                owner = self._owner_of(receipt.source.identifier)
                if owner is not None and owner != team:
                    raise EventError(f"this ZIP is identical to a submission by {owner}")
                record.update(kind="zip", id=receipt.source.identifier)
                record["loadout"] = receipt.loadout.to_json()
            else:
                bot = load_bot(source)  # trusted folders only: fail fast on a broken bot
                relative = Path("bots") / team / f"{number:04}"
                shutil.copytree(source, self.root / relative, ignore=_IGNORED)
                record.update(kind="folder", path=relative.as_posix(), loadout=dict(bot.loadout))
            entry.submissions.append(record)
            self.state.teams[team] = entry
        return record

    def _owner_of(self, identifier: str) -> str | None:
        for name, team in self.state.teams.items():
            if any(s.get("id") == identifier for s in team.submissions):
                return name
        return None

    def _latest(self) -> dict[str, dict[str, Any]]:
        return {n: t.latest for n, t in sorted(self.state.teams.items()) if t.latest}

    # ------------------------------------------------------------ playing

    async def _match(
        self, a: BotSource, b: BotSource, replay: Path, seed: int
    ) -> MatchResult | list[dict[str, Any]]:
        """Play one match; return its result or the failures if it was aborted."""
        try:
            done = await run_match(
                a,
                b,
                seed=seed,
                backend=self.config.backend,
                timeout=self.config.timeout,
                competition=self.config.policy(),
                replay=replay,
            )
        except MatchError as exc:
            if exc.cleanup_uncertain:
                raise
            return [asdict(f) for f in exc.failures]
        return done.result

    def _rate(self, a: str, b: str, result: MatchResult) -> None:
        if result.reason is ResultReason.DOUBLE_FORFEIT:
            return
        score = 0.5 if result.winner is None else (1.0 if result.winner is Side.A else 0.0)
        self.ratings.record(a, b, score)

    async def practice(self, team: str) -> dict[str, Any]:
        """Play ``team``'s latest version against the house bots and every other team.

        Raises:
            EventError: If the team has no submission.
        """
        with self.changing():
            entry = self.state.teams.get(team)
            if entry is None or entry.latest is None:
                raise EventError(f"{team} has no submission to practise with")
            latest = entry.latest
            self.state.practice_runs += 1
            folder = self.root / "practice" / f"{self.state.practice_runs:05}-{team}"
            _set_aside(folder)  # a hard kill leaves this folder but not the new count
            folder.mkdir(parents=True, exist_ok=True)
            mine = self._source(latest)
            opponents = self._house_sources() + [
                (name, self._source(sub)) for name, sub in self._latest().items() if name != team
            ]
            matches: list[dict[str, Any]] = []
            for name, theirs in opponents:
                for _ in range(self.config.practice_games):
                    seed = self._next_seed()
                    for mine_first in (True, False):
                        a, b = (team, name) if mine_first else (name, team)
                        sa, sb = (mine, theirs) if mine_first else (theirs, mine)
                        replay = folder / f"match-{len(matches) + 1:04}.json.gz"
                        outcome = await self._match(sa, sb, replay, seed)
                        game: dict[str, Any] = {"A": a, "B": b, "seed": seed}
                        if isinstance(outcome, MatchResult):
                            game.update(result=outcome.to_json(), replay=replay.name)
                            self._rate(a, b, outcome)
                        else:
                            game["failures"] = outcome
                        matches.append(game)
            summary = {
                "team": team,
                "submission": latest["number"],
                "finished": _now(),
                "matches": matches,
                "ratings": self.ratings.table(),
            }
            write_json(folder / "results.json", summary)
        return summary

    async def _round_robin(
        self, entrants: dict[str, dict[str, Any]], folder: Path, repetitions: int
    ) -> dict[str, Any]:
        if len(entrants) < 2:
            raise EventError("a round robin needs at least two teams with submissions")
        names = list(entrants)
        sources = [self._source(entrants[n]) for n in names]
        seed = (self.config.seed + self.state.matches_played) % _SEED_SPACE
        games = repetitions * len(names) * (len(names) - 1) // 2
        _set_aside(folder)
        await run_tournament(
            sources,
            output=folder,
            seed=seed,
            repetitions=repetitions,
            backend=self.config.backend,
            timeout=self.config.timeout,
            competition=self.config.policy(),
        )
        # Counted only once the games exist, so a rerun after an interruption uses the same
        # seeds and stopping a round robin cannot re-roll it.
        self.state.matches_played += games
        results = json.loads((folder / "results.json").read_text(encoding="utf-8"))
        label = {_label(s): n for s, n in zip(sources, names, strict=True)}
        for game in results["matches"]:
            if "result" in game:
                result = MatchResult.from_json(game["result"])
                self._rate(label[game["A"]], label[game["B"]], result)
        table = []
        for row in results["standings"]:
            team = label[row["bot"]]
            table.append({**row, "team": team, "points": _points(row)})
        table.sort(
            key=lambda r: (-r["points"], -r["wins"], -self.ratings.rating(r["team"]), r["team"])
        )
        for rank, row in enumerate(table, 1):
            row["rank"] = rank
        summary = {"finished": _now(), "standings": table, "ratings": self.ratings.table()}
        write_json(folder / "standings.json", summary)
        return summary

    async def checkpoint(self, name: str | None = None) -> dict[str, Any]:
        """Play a checkpoint round robin between every team's latest version."""
        with self.changing():
            label = name or f"checkpoint-{len(self.state.checkpoints) + 1:02}"
            if not TEAM_NAME.fullmatch(label) or label in self.state.checkpoints:
                raise EventError(f"choose a new checkpoint name (not {label!r})")
            summary = await self._round_robin(
                self._latest(),
                self.root / "checkpoints" / label,
                self.config.checkpoint_repetitions,
            )
            self.state.checkpoints.append(label)
        return summary

    def lock(self) -> dict[str, dict[str, Any]]:
        """Close submissions and freeze every team's latest version for the final.

        Raises:
            EventError: If submissions are already locked.
        """
        with self.changing():
            if self.state.locked is not None:
                raise EventError("submissions are already locked")
            self.state.locked = self._latest()
            locked = self.state.locked
        return locked

    async def final(self) -> dict[str, Any]:
        """Play the final round robin between the locked versions.

        Raises:
            EventError: If submissions are not locked or the final already ran.
        """
        with self.changing():
            if self.state.locked is None:
                raise EventError("lock submissions before the final")
            if self.state.final is not None:
                raise EventError("the final round robin already ran")
            summary = await self._round_robin(
                self.state.locked, self.root / "final", self.config.final_repetitions
            )
            summary["top4"] = [row["team"] for row in summary["standings"][:4]]
            self.state.final = summary
            write_json(self.root / "final" / "standings.json", summary)
        return summary

    async def bracket(self) -> dict[str, Any]:
        """Play the top 4 single-elimination bracket, best of ``best_of``.

        Raises:
            EventError: If the final has not run or fewer than four teams qualified.
        """
        with self.changing():
            if self.state.final is None or self.state.locked is None:
                raise EventError("run the final round robin before the bracket")
            if self.state.bracket is not None:
                raise EventError("the bracket already ran")
            seeds: list[str] = list(self.state.final["top4"])
            if len(seeds) < 4:
                raise EventError("the bracket needs four teams in the final")
            folder = self.root / "bracket"
            semi1 = await self._series(seeds[0], seeds[3], folder / "semi-1")
            semi2 = await self._series(seeds[1], seeds[2], folder / "semi-2")
            final = await self._series(semi1["winner"], semi2["winner"], folder / "final")
            self.state.bracket = {
                "seeds": seeds,
                "semi_finals": [semi1, semi2],
                "final": final,
                "champion": final["winner"],
            }
            write_json(folder / "bracket.json", self.state.bracket)
        return self.state.bracket

    async def _series(self, high: str, low: str, folder: Path) -> dict[str, Any]:
        """Best of N. The higher seed is side A in odd games; ties replay with a new seed."""
        assert self.state.locked is not None
        sources = {t: self._source(self.state.locked[t]) for t in (high, low)}
        need = self.config.best_of // 2 + 1
        wins = {high: 0, low: 0}
        games: list[dict[str, Any]] = []
        folder.mkdir(parents=True, exist_ok=True)
        number = 0
        while max(wins.values()) < need:
            number += 1
            a, b = (high, low) if number % 2 else (low, high)
            game = await self._decisive_game(a, b, sources, folder, number)
            games.append(game)
            winner = game.get("winner")
            if winner is None:
                # Aborted or tied past every replay: the game is void and played again, but a
                # pairing that never produces a result must not loop forever.
                if len(games) >= 4 * self.config.best_of:
                    raise EventError(f"{high} v {low} produced no decisive games")
                continue
            wins[winner] += 1
        champion = max(wins, key=lambda t: (wins[t], t == high))
        return {"high": high, "low": low, "wins": wins, "winner": champion, "games": games}

    async def _decisive_game(
        self, a: str, b: str, sources: dict[str, BotSource], folder: Path, number: int
    ) -> dict[str, Any]:
        attempts: list[dict[str, Any]] = []
        for attempt in range(self.config.tie_replays + 1):
            seed = self._next_seed()
            replay = folder / f"game-{number}-{attempt + 1}.json.gz"
            outcome = await self._match(sources[a], sources[b], replay, seed)
            if not isinstance(outcome, MatchResult):
                attempts.append({"seed": seed, "failures": outcome})
                break
            attempts.append({"seed": seed, "result": outcome.to_json(), "replay": replay.name})
            if outcome.winner is not None:
                return {
                    "A": a,
                    "B": b,
                    "attempts": attempts,
                    "winner": a if outcome.winner is Side.A else b,
                }
        return {"A": a, "B": b, "attempts": attempts, "winner": None}

    # ------------------------------------------------------------ reading

    def status(self) -> dict[str, Any]:
        """A summary for operators and, later, the leaderboard screens."""
        return {
            "name": self.config.name,
            "teams": {
                name: {"submissions": len(t.submissions), "latest": t.latest}
                for name, t in sorted(self.state.teams.items())
            },
            "matches_played": self.state.matches_played,
            "checkpoints": self.state.checkpoints,
            "locked": self.state.locked is not None,
            "final_top4": None if self.state.final is None else self.state.final["top4"],
            "champion": None if self.state.bracket is None else self.state.bracket["champion"],
            "ratings": self.ratings.table(),
        }


def _set_aside(folder: Path) -> None:
    """Move an interrupted run's output out of the way, keeping its replays.

    Only call this for a step the state does not record as done: the tournament needs an empty
    folder, so the leftovers would otherwise block that step for good.
    """
    if not folder.exists() or not any(folder.iterdir()):
        return
    number = 1
    while (spare := folder.with_name(f"{folder.name}.interrupted-{number}")).exists():
        number += 1
    folder.rename(spare)


def _label(source: BotSource) -> str:
    """The name ``run_tournament`` gives a source in its results."""
    if isinstance(source, ArchiveSource):
        return source.identifier
    return str(Path(source).resolve())
