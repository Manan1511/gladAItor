"""Sequential local round robin with deterministic pair and side assignments."""

from __future__ import annotations

import json
import math
import os
import random
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from functools import partial
from itertools import combinations
from pathlib import Path

from gladaitor_engine import MatchResult, ResultReason, Side

from .archive import ArchiveSource
from .competition import CompetitionPolicy
from .execution import Backend, BotSource
from .match import Failure, LiveRulingError, LiveShow, MatchError, run_match, run_on_stage


@dataclass
class Standing:
    """A failed pairing counts for both entrants and awards no win or draw."""

    bot: str
    wins: int = 0
    losses: int = 0
    draws: int = 0
    failed: int = 0
    double_forfeits: int = 0


def schedule(count: int, repetitions: int, seed: int) -> Iterator[tuple[int, int, int]]:
    """Orient a circle of entrants for side balance, reversing each repeat."""
    if count < 2 or repetitions < 1 or not 0 <= seed < 2**63:
        raise ValueError("need two or more bots, positive repetitions and a 63-bit seed")
    for repeat in range(repetitions):
        for i, j in combinations(range(count), 2):
            reverse = (j - i > count // 2) ^ bool(repeat % 2)
            yield (j, i, seed) if reverse else (i, j, seed)
            seed = (seed + 1) % 2**63


def draw_pairings(count: int, opponents: int, seed: int) -> list[tuple[int, int]]:
    """Give every entrant ``opponents`` different random opponents, each played once.

    Entrants sit in a random circle and play whoever sits a few random distances away, so
    everyone gets the same number of matches, as evenly on side A as on side B as it can be.
    With too few entrants for that, everyone plays everyone. The matches come in an order to
    watch: nobody plays twice in a row if it can be helped, and all progress together.

    Raises:
        ValueError: If there are not two entrants, or ``opponents`` is not a positive even
            number: an odd one cannot be the same for everyone in an odd field.
    """
    if count < 2 or opponents < 2 or opponents % 2:
        raise ValueError("need two or more bots and a positive, even number of opponents")
    rng = random.Random(seed)
    seats = rng.sample(range(count), count)
    opponents = min(opponents, count - 1)
    distances = rng.sample(range(1, (count - 1) // 2 + 1), opponents // 2)
    pairs = [(seats[i], seats[(i + d) % count]) for d in distances for i in range(count)]
    if opponents % 2:  # everyone plays everyone in an even field: add those sitting opposite
        half = count // 2
        pairs += [(seats[i], seats[i + half]) for i in range(half)]
    rng.shuffle(pairs)
    ordered: list[tuple[int, int]] = []
    played = [0] * count
    just_played: tuple[int, ...] = ()
    while pairs:
        a, b = min(
            pairs,
            key=lambda p: (
                p[0] in just_played or p[1] in just_played,
                max(played[p[0]], played[p[1]]),
                played[p[0]] + played[p[1]],
            ),
        )
        pairs.remove((a, b))
        ordered.append((a, b))
        played[a] += 1
        played[b] += 1
        just_played = (a, b)
    return ordered


def _score(a: Standing, b: Standing, result: MatchResult) -> None:
    winner = result.winner
    if result.reason is ResultReason.DOUBLE_FORFEIT:
        a.double_forfeits += 1
        b.double_forfeits += 1
    elif winner is None:
        a.draws += 1
        b.draws += 1
    else:
        win, loss = (a, b) if winner is Side.A else (b, a)
        win.wins += 1
        loss.losses += 1


def _claim_output(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("choose a new or empty tournament output directory")
    # Retain the exclusive claim even after an interruption. Each directory
    # belongs to a single run, including when it has not published any replay.
    try:
        (output / ".gladaitor-tournament").touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("choose a new or empty tournament output directory") from exc


def _publish_results(output: Path, results: dict[str, object], stopped: MatchError | None) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output, prefix=".results-", suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(results, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(output / "results.json")
    except BaseException as exc:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup:
                exc.add_note(f"could not clear temporary tournament results: {cleanup}")
        if stopped is not None and isinstance(exc, OSError):
            failure = Failure("manifest", type(exc).__name__, str(exc))
            raise MatchError([*stopped.failures, failure]) from exc
        raise
    if stopped is not None:
        raise stopped


async def run_tournament(  # noqa: PLR0912 - the live path records organiser rulings
    bots: Sequence[BotSource],
    *,
    output: Path,
    seed: int = 0,
    repetitions: int = 1,
    pairings: Sequence[tuple[int, int]] | None = None,
    backend: Backend = "local",
    timeout: float = 5.0,
    competition: CompetitionPolicy | None = None,
    live: LiveShow | None = None,
    teams: Sequence[str] = (),
) -> list[Standing]:
    """Save one replay per completed game and a structured results.json.

    ``pairings`` lists the games to play, side A first, as positions in ``bots``. Without it
    everyone plays everyone, ``repetitions`` times.
    """
    sources = [bot if isinstance(bot, ArchiveSource) else Path(bot).resolve() for bot in bots]
    names = [bot.identifier if isinstance(bot, ArchiveSource) else str(bot) for bot in sources]
    if backend != "docker" and any(isinstance(bot, ArchiveSource) for bot in sources):
        raise ValueError("ZIP submissions require Docker")
    if len(set(names)) != len(names) or any(
        isinstance(p, Path) and not p.is_dir() for p in sources
    ):
        raise ValueError("provide distinct submissions or bot directories")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    rows = [Standing(name) for name in names]
    matches = []
    stopped = None
    games = (
        schedule(len(sources), repetitions, seed)
        if pairings is None
        else ((a, b, (seed + n) % 2**63) for n, (a, b) in enumerate(pairings))
    )
    for number, (a, b, game_seed) in enumerate(games, 1):
        if number == 1:
            _claim_output(output)
        name = f"match-{number:04}.json.gz"
        game: dict[str, object] = {"A": rows[a].bot, "B": rows[b].bot, "seed": game_seed}
        matches.append(game)
        try:
            play = (
                run_match
                if live is None
                else partial(run_on_stage, names=(teams[a], teams[b]), live=live)
            )
            completed = await play(
                sources[a],
                sources[b],
                seed=game_seed,
                backend=backend,
                timeout=timeout,
                competition=competition,
                replay=output / name,
            )
        except MatchError as exc:
            rows[a].failed += 1
            rows[b].failed += 1
            game["failures"] = [asdict(f) for f in exc.failures]
            if isinstance(exc, LiveRulingError):
                game.update(live_decided=True, awarded=exc.awarded)
            if exc.cleanup_uncertain:
                stopped = exc
                break
        else:
            game.update(result=completed.result.to_json(), replay=name)
            if completed.accounting:
                game["accounting"] = completed.accounting
            _score(rows[a], rows[b], completed.result)
    rows.sort(key=lambda row: (-row.wins, -row.draws))
    standings = [asdict(row) for row in rows]
    if not competition:
        for entry in standings:
            del entry["double_forfeits"]
    results: dict[str, object] = {
        "seed": seed,
        "repetitions": repetitions,
        "backend": backend,
        "timeout": timeout,
        "standings": standings,
        "matches": matches,
    }
    if competition:
        results.pop("timeout")
        results["provisional_competition"] = asdict(competition)
    _publish_results(output, results, stopped)
    return rows
