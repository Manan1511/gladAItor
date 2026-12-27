"""Training data for the opponent model: engine replays in, (features, label) pairs out.

Replays are the only data format. :func:`record` plays league matches and saves their
replays, and a team's own games (from ``gladaitor play --out`` or the practice arena) work
the same way, which is how the baseline is retrained from a team's own games.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import gladaitor_engine as ge

from .careful import CarefulBot
from .house import STYLE_NAMES, HouseBot
from .oppmodel import action_index, features

Sample = tuple[list[float], int]
LOADOUTS: Final = (
    {"weapon": "gladius", "shield": "parma"},
    {"weapon": "gladius", "shield": "scutum"},
    {"weapon": "spear", "shield": "parma"},
    {"weapon": "spear", "shield": "scutum"},
    {"weapon": "axe"},
)
"""The five legal loadouts."""


def samples_from_replay(replay: Mapping[str, object]) -> Iterator[Sample]:
    """Yield one sample per side per turn: our view, and the move the enemy then made.

    Raises:
        InvalidStateError: If the replay is malformed.
    """
    rules = ge.Rules.from_json(replay["rules"])
    state = ge.MatchState.from_json(replay["initial_state"], rules)
    turns = replay["turns"]
    if not isinstance(turns, list):
        raise ge.InvalidStateError("replay turns must be a list")
    for turn in turns:
        moves = turn["moves"]
        for side in (ge.Side.A, ge.Side.B):
            label = action_index(moves[side.other().name])
            yield features(ge.observation(state, side)), label
        state = ge.MatchState.from_json(turn["state"], rules)


def load_samples(paths: Iterable[str | Path]) -> list[Sample]:
    """Samples from replay files and from folders of ``*.json.gz`` / ``*.json`` replays."""
    out: list[Sample] = []
    for path in replay_files(paths):
        out.extend(samples_from_replay(ge.load_replay(path)))
    return out


def replay_files(paths: Iterable[str | Path]) -> list[Path]:
    """Expand folders into their replay files, sorted so loading order is stable."""
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            files.extend(
                sorted(p for p in path.rglob("*") if p.name.endswith((".json.gz", ".json")))
            )
        else:
            files.append(path)
    return [f for f in files if f.name != "results.json"]


@dataclass(frozen=True, slots=True)
class Pairing:
    """One recorded game: two league entrants and the seed."""

    a: str
    b: str
    seed: int


def league_entrant(name: str, seed: int) -> ge.Bot:
    """Build a league bot by name: a house style or ``careful-<loadout index>``."""
    if name.startswith("careful-"):
        return CarefulBot(LOADOUTS[int(name.removeprefix("careful-"))], salt=seed)
    return HouseBot(name)


LEAGUE: Final = (*STYLE_NAMES, *(f"careful-{i}" for i in range(len(LOADOUTS))))
"""Every entrant :func:`record` draws from."""


def schedule(games: int, seed: int, entrants: Sequence[str] = LEAGUE) -> list[Pairing]:
    """A deterministic list of ``games`` pairings that cycles through every ordered pair."""
    pairs = [(a, b) for a in entrants for b in entrants if a != b]
    return [Pairing(*pairs[(seed + i) % len(pairs)], seed=(seed + i) % 2**63) for i in range(games)]


def _play(job: tuple[Pairing, str]) -> Path:
    pairing, folder = job
    writer = ge.ReplayWriter(meta={"a": pairing.a, "b": pairing.b})
    ge.play_match(
        league_entrant(pairing.a, pairing.seed),
        league_entrant(pairing.b, pairing.seed + 1),
        pairing.seed,
        replay=writer,
    )
    target = Path(folder) / f"{pairing.seed:020}-{pairing.a}-vs-{pairing.b}.json.gz"
    ge.save_replay(writer.to_json(), target)
    return target


def record(out: str | Path, *, games: int, seed: int = 0, workers: int | None = None) -> list[Path]:
    """Play ``games`` league matches and save each replay into ``out``.

    Results do not depend on ``workers``: every game is fixed by its pairing and seed.
    """
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [(pairing, str(folder)) for pairing in schedule(games, seed)]
    if (workers or os.cpu_count() or 1) == 1 or len(jobs) < 2:
        return [_play(job) for job in jobs]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_play, jobs))
