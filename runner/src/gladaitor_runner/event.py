"""The event scheduler: submissions, practice, checkpoints and the three tournament rounds.

One event lives in one folder, so it can be backed up by copying the folder
(:mod:`gladaitor_runner.backup`). The design doc's tournament structure maps to these steps:

1. ``submit``: a team hands in a ZIP (checked and stored by
   :class:`~gladaitor_runner.submission.SubmissionStore`, Docker only) or, for trusted
   testing, a bot folder (copied into the event so later edits cannot change it).
2. ``practice``: the new version plays the house bots and every other team's latest
   version straight away, from both sides. The Elo table updates.
3. ``checkpoint``: the latest version of every team plays a round robin. It only shows
   teams where they stand; it does not count.
4. ``lock``: the last submissions close.
5. ``round_one``: every locked version starts level and plays the same number of random
   opponents (6), once each. The best 8 go through.
6. ``bracket``: rounds two and three. The 8 are drawn at random into best-of-3 knockout
   series until 4 are left, who play the semi-finals and the final.

There are no seeds. Every match of rounds one to three is meant to be watched, so the
schedules are short and a series never runs on for long: tied games are played again, and
after ``tie_replays`` extra games the better round-one result goes through.

If one bot does not start in rounds one to three, its opponent is ``awarded`` the win. That is
only provisional: ``rule`` plays the match again or takes the win away, for whoever checks it.

Every match seed comes from the event seed and a counter kept in ``state.json``, so an
event replays exactly. Only one command may change an event at a time (``.lock``).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Final, Literal

from gladaitor_engine import (
    DEFAULT_RULES,
    MatchResult,
    ResultReason,
    Side,
    load_bot,
    parse_loadout,
)

from .archive import ArchiveSource
from .competition import CompetitionPolicy
from .execution import Backend, BotSource
from .match import CompletedMatch, LiveRulingError, LiveShow, MatchError, run_match, run_on_stage
from .ratings import Ratings
from .submission import SubmissionStore
from .tournament import draw_pairings, run_tournament

EVENT_VERSION: Final = 1
TEAM_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
HOUSE_PREFIX: Final = "house:"
ROUNDS: Final = {16: "last-16", 8: "quarter", 4: "semi", 2: "final"}
"""Name of the bracket round with this many teams left. Its series are ``quarter-1`` and so on;
the last one is just ``final``."""
_SEED_SPACE: Final = 2**63
_Games = Sequence[dict[str, Any] | None]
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
    opponents: int = 6
    """Random opponents each team plays in round one. Even, so all can have the same number."""
    qualifiers: int = 8
    """Teams that go through to the bracket. With fewer teams, the largest round that fits."""
    best_of: int = 3
    tie_replays: int = 3
    """Extra games a bracket series may use to make up for tied or aborted ones."""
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
        counts = (self.practice_games, self.checkpoint_repetitions)
        if min(counts) < 1 or self.best_of < 1 or self.best_of % 2 == 0 or self.tie_replays < 0:
            raise ValueError("game counts must be positive and best_of odd")
        if self.opponents < 2 or self.opponents % 2:
            raise ValueError("opponents must be a positive even number")
        if self.qualifiers not in ROUNDS:
            raise ValueError(f"qualifiers must be one of {sorted(ROUNDS)}")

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
    round_one: dict[str, Any] | None = None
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


def health_left(result: MatchResult) -> tuple[int, int]:
    """Health that counts between teams level on points, for sides A and B.

    A bot that forfeited gets none, or failing early would be worth more than fighting.
    """
    if result.reason is ResultReason.DOUBLE_FORFEIT:
        return 0, 0
    a, b = result.hp
    if result.reason is ResultReason.FORFEIT:
        return (a, 0) if result.winner is Side.A else (0, b)
    return a, b


def awarded_side(failures: list[dict[str, Any]]) -> str | None:
    """The side that wins an unfinished match because only the other bot did not start.

    ``None`` if both sides failed, or if the match broke off for any other reason.
    """
    sides = {f.get("side") for f in failures}
    if len(sides) == 1 and any(f.get("phase") in ("startup", "restart") for f in failures):
        return {"A": "B", "B": "A"}.get(str(sides.pop()))
    return None


def _winner(game: dict[str, Any]) -> str | None:
    """The side a tournament game counts for."""
    side = game["result"]["winner"] if "result" in game else game.get("awarded")
    return None if side is None else str(side)


def _columns(game: dict[str, Any]) -> tuple[str, str]:
    """The column of the standings a round-robin game counts in, for sides A and B."""
    if (winner := _winner(game)) is not None:
        return ("wins", "losses") if winner == "A" else ("losses", "wins")
    if "result" not in game:
        return "failed", "failed"
    double = game["result"]["reason"] == ResultReason.DOUBLE_FORFEIT.value
    return ("double_forfeits", "double_forfeits") if double else ("draws", "draws")


class Event:
    """An event folder. Create one with :meth:`create`, reopen it with :meth:`open`."""

    def __init__(self, root: Path, config: EventConfig, state: State, ratings: Ratings) -> None:
        """Use :meth:`create` or :meth:`open` instead."""
        self.root, self.config, self.state, self.ratings = root, config, state, ratings
        self.live: LiveShow | None = None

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

    def _next_match_seed(self) -> int:
        return (self.config.seed + self.state.matches_played) % _SEED_SPACE

    def _next_seed(self) -> int:
        seed = self._next_match_seed()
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
        self,
        a: BotSource,
        b: BotSource,
        replay: Path,
        seed: int,
        game: dict[str, Any] | None = None,
    ) -> MatchResult | list[dict[str, Any]]:
        """Play one match; return its result or the failures if it was aborted."""
        try:
            play: Callable[..., Awaitable[CompletedMatch]] = run_match
            if self.live is not None and game is not None:
                play = partial(run_on_stage, names=(game["A"], game["B"]), live=self.live)
            done = await play(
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
            if isinstance(exc, LiveRulingError) and game is not None:
                game.update(live_decided=True, awarded=exc.awarded)
            return [asdict(f) for f in exc.failures]
        return done.result

    def _rate(self, a: str, b: str, result: MatchResult) -> None:
        if result.reason is ResultReason.DOUBLE_FORFEIT:
            return
        score = 0.5 if result.winner is None else (1.0 if result.winner is Side.A else 0.0)
        self.ratings.record(a, b, score)

    def _award(self, game: dict[str, Any], teams: tuple[str, str]) -> None:
        """Give an unfinished game to the bot that did start, unhurt."""
        side = (
            game.get("awarded")
            if game.get("live_decided")
            else awarded_side(game.get("failures", []))
        )
        if side is not None:
            assert self.state.locked is not None
            winner = teams["AB".index(side)]
            loadout = parse_loadout(self.state.locked[winner]["loadout"])
            health = DEFAULT_RULES.max_hp(loadout)
            game["awarded"] = side
            game["health_left"] = [health, 0] if side == "A" else [0, health]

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
        self,
        entrants: dict[str, dict[str, Any]],
        folder: Path,
        *,
        repetitions: int = 1,
        opponents: int | None = None,
        award: bool = False,
    ) -> dict[str, Any]:
        """Everyone plays everyone ``repetitions`` times, or ``opponents`` random others once.

        ``award``: a bot that does not start loses.
        """
        if len(entrants) < 2:
            raise EventError("a round robin needs at least two teams with submissions")
        names = list(entrants)
        sources = [self._source(entrants[n]) for n in names]
        seed = self._next_match_seed()
        pairings = None
        if opponents is not None:
            pairings = draw_pairings(len(names), opponents, seed)
        _set_aside(folder)
        await run_tournament(
            sources,
            output=folder,
            seed=seed,
            repetitions=repetitions,
            pairings=pairings,
            backend=self.config.backend,
            timeout=self.config.timeout,
            competition=self.config.policy(),
            live=self.live if award else None,
            teams=names,
        )
        results = _read_json(folder / "results.json")
        # Counted only once the games exist, so a rerun after an interruption uses the same
        # seeds and stopping a round robin cannot re-roll it.
        self.state.matches_played += len(results["matches"])
        label = {_label(s): n for s, n in zip(sources, names, strict=True)}
        for game in results["matches"]:
            a, b = label[game["A"]], label[game["B"]]
            if "result" in game:
                self._rate(a, b, MatchResult.from_json(game["result"]))
            elif award:
                self._award(game, (a, b))
        if award:
            write_json(folder / "results.json", results)
        return self._standings(folder, results, label)

    def _standings(
        self, folder: Path, results: dict[str, Any], label: dict[str, str]
    ) -> dict[str, Any]:
        """Work out and save the table of a round robin. ``label``: the team behind each bot."""
        counts = ("wins", "losses", "draws", "failed", "double_forfeits")
        rows: dict[str, dict[str, Any]] = {
            row["bot"]: {k: 0 if k in counts else v for k, v in row.items()}
            | {"team": label[row["bot"]], "health": 0}
            for row in results["standings"]
        }
        for game in results["matches"]:
            left = game.get("health_left", (0, 0))
            if "result" in game:
                left = health_left(MatchResult.from_json(game["result"]))
            for side, column, health in zip("AB", _columns(game), left, strict=True):
                rows[game[side]][column] += 1
                rows[game[side]]["health"] += health
        table = [{**row, "points": _points(row)} for row in rows.values()]

        def rank_key(row: dict[str, Any]) -> tuple[float, int, bytes, str]:
            name = row["team"]
            # A separate draw keeps the order independent of submission order and bot ratings.
            ticket = hashlib.sha256(f"{self.config.seed}:round-one-tie:{name}".encode()).digest()
            return -row["points"], -row["health"], ticket, name

        table.sort(key=rank_key)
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
                repetitions=self.config.checkpoint_repetitions,
            )
            self.state.checkpoints.append(label)
        return summary

    def lock(self) -> dict[str, dict[str, Any]]:
        """Close submissions and freeze every team's latest version for the tournament.

        Raises:
            EventError: If submissions are already locked.
        """
        with self.changing():
            if self.state.locked is not None:
                raise EventError("submissions are already locked")
            self.state.locked = self._latest()
            locked = self.state.locked
        return locked

    async def round_one(self, exclude: Collection[str] = ()) -> dict[str, Any]:
        """Play round one between the locked versions, leaving out the teams in ``exclude``.

        Raises:
            EventError: If submissions are not locked or round one already ran.
        """
        with self.changing():
            if self.state.locked is None:
                raise EventError("lock submissions before round one")
            if self.state.round_one is not None:
                raise EventError("round one already ran")
            entrants = {n: s for n, s in self.state.locked.items() if n not in exclude}
            self.state.round_one = await self._round_robin(
                entrants, self.root / "round-one", opponents=self.config.opponents, award=True
            )
        return self.state.round_one

    async def bracket(
        self, exclude: Collection[str] = (), *, through_final: bool = True
    ) -> dict[str, Any]:
        """Draw the best teams of round one at random and play them down to a champion.

        Teams in ``exclude`` are disqualified. Before the bracket is played, the next team in
        round one takes the place. Afterwards call this again: their opponent goes through,
        and only the series that changes are played.

        Raises:
            EventError: If round one has not run, fewer than two teams are left, or the
                bracket already ran and none of the excluded teams won a series in it.
        """
        with self.changing():
            if self.state.round_one is None or self.state.locked is None:
                raise EventError("play round one before the bracket")
            order = [row["team"] for row in self.state.round_one["standings"]]
            before = self.state.bracket
            if before is None:
                out = set(exclude)
                able = [team for team in order if team not in out]
                size = max(
                    (n for n in ROUNDS if n <= min(len(able), self.config.qualifiers)), default=0
                )
                if not size:
                    raise EventError("the bracket needs two teams")
                if not through_final and size < 8:
                    raise EventError("fewer than eight qualifiers: start with the playoffs")
                draw = random.Random(self._next_match_seed()).sample(able[:size], size)
            else:
                draw, out = before["draw"], {*before["out"], *exclude}
                complete = before.get("through_final", True)
                if complete and not through_final:
                    raise EventError("the playoffs already ran")
                continuing = through_final and not complete
                if not continuing and not out & {series["winner"] for series in before["series"]}:
                    raise EventError("the bracket already ran")
            return await self._play_bracket(draw, out, before, through_final=through_final)

    async def _play_bracket(
        self,
        draw: list[str],
        out: set[str],
        before: dict[str, Any] | None,
        reopened: dict[str, _Games] | None = None,
        *,
        through_final: bool = True,
    ) -> dict[str, Any]:
        """Play the bracket into a new folder. ``before`` and ``reopened``: see ``_knock_out``."""
        number = 1 if before is None else before["number"] + 1
        folder = self.root / f"bracket-{number}"
        _set_aside(folder)
        played = self.state.matches_played
        try:
            series = await self._knock_out(
                draw, out, before, reopened or {}, folder, through_final=through_final
            )
        except BaseException:
            self.state.matches_played = played  # so stopping it cannot re-roll it
            raise
        bracket = self.state.bracket = {
            "number": number,
            "draw": draw,
            "out": sorted(out),
            "series": series,
            "through_final": through_final,
            "champion": series[-1]["winner"] if through_final else None,
        }
        write_json(folder / "bracket.json", bracket)
        return bracket

    async def _knock_out(
        self,
        draw: list[str],
        out: set[str],
        before: dict[str, Any] | None,
        reopened: dict[str, _Games],
        folder: Path,
        *,
        through_final: bool,
    ) -> list[dict[str, Any]]:
        """Every series, round by round. One that was played before between the same teams stays.

        ``reopened`` has the games of a series that must be counted again, by its ID.
        """
        assert self.state.round_one is not None
        order = [row["team"] for row in self.state.round_one["standings"]]
        known = {s["id"]: s for s in before["series"]} if before else {}
        done: list[dict[str, Any]] = []
        left: list[str | None] = list(draw)
        while len(left) > (1 if through_final else 4):
            name, winners = ROUNDS[len(left)], []
            for number, teams in enumerate(zip(left[::2], left[1::2], strict=True), 1):
                key = name if len(left) == 2 else f"{name}-{number}"
                series: dict[str, Any] = {"id": key, "round": name, "teams": list(teams)}
                able = [team for team in teams if team is not None and team not in out]
                if len(able) < 2:
                    winner = able[0] if able else None
                    series |= {"wins": {}, "winner": winner, "decided_by": "walkover", "games": []}
                elif known.get(key, {}).get("teams") != series["teams"]:
                    series |= await self._series(able[0], able[1], order, folder / key)
                elif key in reopened:
                    games = reopened[key]
                    series |= await self._series(able[0], able[1], order, folder / key, games)
                else:
                    series = known[key]
                done.append(series)
                winners.append(series["winner"])
            left = winners
        return done

    async def _series(
        self, x: str, y: str, order: list[str], folder: Path, earlier: _Games = ()
    ) -> dict[str, Any]:
        """Best of N, changing sides every game. A game nobody won is played again.

        ``earlier`` games count as they are; ``None`` stands for one to play anew.
        """
        assert self.state.locked is not None
        sources = {t: self._source(self.state.locked[t]) for t in (x, y)}
        need = self.config.best_of // 2 + 1
        wins = {x: 0, y: 0}
        games: list[dict[str, Any]] = []
        folder.mkdir(parents=True, exist_ok=True)
        while (
            max(wins.values()) < need and len(games) < self.config.best_of + self.config.tie_replays
        ):
            number = len(games)
            game = earlier[number] if number < len(earlier) else None
            if game is None:
                a, b = (y, x) if number % 2 else (x, y)
                replay = folder / f"game-{number + 1}.json.gz"
                game = {"A": a, "B": b, "seed": self._next_seed()}
                outcome = await self._match(sources[a], sources[b], replay, game["seed"], game)
                if isinstance(outcome, MatchResult):
                    game["result"] = outcome.to_json()
                    game["replay"] = replay.relative_to(self.root).as_posix()
                else:
                    game["failures"] = outcome
                    if not game.get("live_decided") and (side := awarded_side(outcome)) is not None:
                        game["awarded"] = side
            if (winner := _winner(game)) is not None:
                wins[game[winner]] += 1
            games.append(game)
        level = wins[x] == wins[y]
        winner = min((x, y), key=order.index) if level else max(wins, key=lambda t: wins[t])
        return {
            "wins": wins,
            "winner": winner,
            "decided_by": "round_one" if level else "wins",
            "games": games,
        }

    # ------------------------------------------------------------ rulings

    async def rule(
        self, step: Literal["round_one", "bracket"], seed: int, verdict: Literal["again", "nobody"]
    ) -> None:
        """Settle an unfinished tournament match differently from what it counts as now.

        ``again`` plays it once more, with a new seed. ``nobody`` takes an awarded win away; in
        the bracket the series then goes on. If no unfinished match has this ``seed``, it was
        settled before and nothing is played, so a ruling can safely be repeated.

        Raises:
            EventError: If the step has not been played, or the bracket was already drawn from
                the round one that would change.
        """
        with self.changing():
            if step == "round_one":
                await self._rule_round_one(seed, verdict)
            else:
                await self._rule_bracket(seed, verdict)

    async def _rule_round_one(self, seed: int, verdict: str) -> None:
        if self.state.round_one is None or self.state.locked is None:
            raise EventError("round one has not been played")
        if self.state.bracket is not None:
            raise EventError("the bracket was already drawn from round one")
        folder = self.root / "round-one"
        results = _read_json(folder / "results.json")
        label = {row["bot"]: row["team"] for row in self.state.round_one["standings"]}
        number = _unfinished(results["matches"], seed)
        if number is not None:
            old = results["matches"][number]
            game = {k: old[k] for k in ("A", "B", "seed")}
            if verdict == "again":
                a, b = label[old["A"]], label[old["B"]]
                game["seed"] = self._next_seed()
                replay = folder / f"match-{number + 1:04}-again-{game['seed']}.json.gz"
                sources = [self._source(self.state.locked[team]) for team in (a, b)]
                outcome = await self._match(sources[0], sources[1], replay, game["seed"])
                if isinstance(outcome, MatchResult):
                    game |= {"result": outcome.to_json(), "replay": replay.name}
                    self._rate(a, b, outcome)
                else:
                    game["failures"] = outcome
                    self._award(game, (a, b))
            else:
                game["failures"] = old["failures"]
            results["matches"][number] = game
            self._save()  # the seed is used up, even if this is stopped before the end
            write_json(folder / "results.json", results)
        self.state.round_one = self._standings(folder, results, label)

    async def _rule_bracket(self, seed: int, verdict: str) -> None:
        if (before := self.state.bracket) is None:
            raise EventError("the bracket has not been played")
        for series in before["series"]:
            games: list[dict[str, Any] | None] = list(series["games"])
            if (number := _unfinished(series["games"], seed)) is not None:
                kept = {k: v for k, v in series["games"][number].items() if k != "awarded"}
                games[number] = None if verdict == "again" else kept
                reopened: dict[str, _Games] = {series["id"]: games}
                await self._play_bracket(
                    before["draw"],
                    set(before["out"]),
                    before,
                    reopened,
                    through_final=before.get("through_final", True),
                )
                return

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
            "round_one": self.state.round_one is not None,
            "champion": None if self.state.bracket is None else self.state.bracket["champion"],
            "ratings": self.ratings.table(),
        }


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _unfinished(games: Sequence[dict[str, Any]], seed: int) -> int | None:
    """The place of the match with this seed, if it never finished."""
    return next((n for n, g in enumerate(games) if g["seed"] == seed and "result" not in g), None)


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
