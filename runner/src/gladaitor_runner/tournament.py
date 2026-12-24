"""Sequential local round robin with deterministic pair and side assignments."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path

from gladaitor_engine import MatchResult, ResultReason, Side

from .competition import CompetitionPolicy
from .execution import Backend
from .match import MatchError, run_match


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


async def run_tournament(
    bots: Sequence[Path],
    *,
    output: Path,
    seed: int = 0,
    repetitions: int = 1,
    backend: Backend = "local",
    timeout: float = 5.0,
    competition: CompetitionPolicy | None = None,
) -> list[Standing]:
    """Save one replay per completed game and a structured results.json."""
    paths = [path.resolve() for path in bots]
    if len(set(paths)) != len(paths) or any(not p.is_dir() for p in paths):
        raise ValueError("provide distinct bot directories")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    if output.exists() and any(output.iterdir()):
        raise ValueError("choose a new or empty tournament output directory")
    rows = [Standing(str(p)) for p in paths]
    matches = []
    for number, (a, b, game_seed) in enumerate(schedule(len(paths), repetitions, seed), 1):
        output.mkdir(parents=True, exist_ok=True)
        name = f"match-{number:04}.json.gz"
        game: dict[str, object] = {"A": rows[a].bot, "B": rows[b].bot, "seed": game_seed}
        try:
            completed = await run_match(
                paths[a],
                paths[b],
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
        else:
            game.update(result=completed.result.to_json(), replay=name)
            if completed.accounting:
                game["accounting"] = completed.accounting
            _score(rows[a], rows[b], completed.result)
        matches.append(game)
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
    (output / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return rows
