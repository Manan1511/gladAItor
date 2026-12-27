"""The balance tool: rerun the design doc's balance checks against the real engine.

Run it after every change to the rules (``config.py``) and attach the report to the change,
so number changes rest on results. It plays:

1. a careful-bot round robin over all five loadouts (mirrors included, both sides), and
2. each trick bot against the careful bot, which cycles through the five loadouts,

then checks the doc's targets: each weapon and each weapon-shield pair wins 40% to 60%, no
pick beats every other pick, a gift gains fewer than 10 win-rate points, each side wins
close to half, and the trick bots stay below half against the careful bot.

Ties count as half a win throughout. Every game is fixed by its seed, so a report does not
depend on the number of worker processes.
"""

from __future__ import annotations

import json
import os
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Final

import gladaitor_engine as ge

from .careful import CarefulBot
from .dataset import LOADOUTS
from .house import TRICK_BOTS, HouseBot

LOADOUT_NAMES: Final = ("gladius+parma", "gladius+scutum", "spear+parma", "spear+scutum", "axe")
"""Labels for :data:`gladaitor_kit.dataset.LOADOUTS`, in the same order."""
DOC_RESULTS: Final[Mapping[str, float]] = {
    "weapon:gladius": 52,
    "weapon:spear": 48,
    "weapon:axe": 50,
    "worst_matchup": 27,
    "gift:bread": 11,
    "gift:helmet": 8,
    "gift:laurel": 2,
    "side_a": 55,
    "trick:turtle": 14,
    "trick:kiter": 9,
    "trick:runner": 44,
    "trick:gift_hunter": 48,
    "trick:camper": 48,
    "trick:plain": 46,
}
"""The rough simulator's Dec 22 numbers from the design doc, for comparison (percent)."""
_WAIT: Final = ge.ALL_ACTIONS[-1]
PAIR_RANGE: Final = (40.0, 60.0)
GIFT_GAIN_LIMIT: Final = 10.0
SIDE_RANGE: Final = (45.0, 55.0)
TRICK_LIMIT: Final = 50.0


@dataclass(frozen=True, slots=True)
class Game:
    """One scheduled game; ``a`` and ``b`` are loadout indices or ``trick:<style>``."""

    a: str
    b: str
    seed: int


@dataclass(frozen=True, slots=True)
class Outcome:
    """What the report needs from one finished game."""

    game: Game
    winner: str | None
    turn: int
    reason: str
    gifts: tuple[tuple[str, str], ...]
    """``(side, gift kind)`` for every pickup."""


@dataclass
class Report:
    """The balance report: measured numbers, targets and whether each target holds."""

    games: int
    numbers: dict[str, float] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    matchups: dict[str, dict[str, float]] = field(default_factory=dict)
    match_length: dict[str, float] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        """Whether every target holds."""
        return all(self.checks.values())

    def to_json(self) -> dict[str, object]:
        """The report as JSON-ready data."""
        return {
            "games": self.games,
            "passed": self.passed,
            "numbers": self.numbers,
            "checks": self.checks,
            "matchups": self.matchups,
            "match_length": self.match_length,
            "doc_results": dict(DOC_RESULTS),
            "rules_hash": ge.rules_hash(ge.DEFAULT_RULES),
        }

    def to_markdown(self) -> str:
        """A table to paste into a pull request."""
        lines = [
            f"Balance report: {self.games} games, rules `{ge.rules_hash(ge.DEFAULT_RULES)}`, "
            f"{'all targets met' if self.passed else 'TARGETS MISSED'}",
            "",
            "| Check | Measured | Dec 22 doc | Target | OK |",
            "| --- | --- | --- | --- | --- |",
        ]
        for key, value in self.numbers.items():
            doc = DOC_RESULTS.get(key)
            target = _target_text(key)
            ok = self.checks.get(key)
            mark = "" if ok is None else ("yes" if ok else "**no**")
            lines.append(
                f"| {key} | {value:.1f} | {'' if doc is None else f'{doc:g}'} | {target} | {mark} |"
            )
        lines += ["", "| A \\ B | " + " | ".join(LOADOUT_NAMES) + " |"]
        lines.append("| --- " * (len(LOADOUT_NAMES) + 1) + "|")
        for name in LOADOUT_NAMES:
            row = self.matchups.get(name, {})
            lines.append(
                f"| {name} | " + " | ".join(f"{row.get(o, 0.0):.0f}" for o in LOADOUT_NAMES) + " |"
            )
        lines += [
            "",
            "Match length: median turn {median:.0f}, 90th percentile {p90:.0f}, "
            "ties {ties:.1f}%".format(**self.match_length),
        ]
        return "\n".join(lines) + "\n"


def _target_text(key: str) -> str:
    if key.startswith(("weapon:", "pair:")):
        return f"{PAIR_RANGE[0]:g}-{PAIR_RANGE[1]:g}"
    if key.startswith("gift:"):
        return f"< {GIFT_GAIN_LIMIT:g} points"
    if key == "side_a":
        return f"{SIDE_RANGE[0]:g}-{SIDE_RANGE[1]:g}"
    if key.startswith("trick:"):
        return f"< {TRICK_LIMIT:g}"
    if key == "dominant_picks":
        return "0"
    return ""


def schedule(games_per_pair: int, seed: int = 0) -> list[Game]:
    """Every loadout pair from both sides, and every trick bot against the careful bot."""
    jobs: list[Game] = []
    count = len(LOADOUTS)
    for g in range(games_per_pair):
        for i in range(count):
            for j in range(count):
                jobs.append(Game(str(i), str(j), (seed + len(jobs)) % 2**63))
        for trick in TRICK_BOTS:
            for side in range(2):
                careful = str((g * 2 + side) % count)
                a, b = (f"trick:{trick}", careful) if side == 0 else (careful, f"trick:{trick}")
                jobs.append(Game(a, b, (seed + len(jobs)) % 2**63))
    return jobs


def _bot(entrant: str, salt: int) -> ge.Bot:
    if entrant.startswith("trick:"):
        return HouseBot(entrant.removeprefix("trick:"))
    return CarefulBot(LOADOUTS[int(entrant)], salt=salt)


def play(game: Game) -> Outcome:
    """Play one scheduled game in this process."""
    bot_a, bot_b = _bot(game.a, 1), _bot(game.b, 2)
    state = ge.new_match(
        ge.parse_loadout(dict(bot_a.loadout)), ge.parse_loadout(dict(bot_b.loadout)), game.seed
    )
    gifts: list[tuple[str, str]] = []
    while state.outcome is None:
        move_a = ge.parse_action(bot_a.act(ge.observation(state, ge.Side.A))) or _WAIT
        move_b = ge.parse_action(bot_b.act(ge.observation(state, ge.Side.B))) or _WAIT
        stepped = ge.step(state, move_a, move_b)
        for event in stepped.events:
            if event.kind is ge.EventKind.GIFT_PICKED and event.side is not None:
                gifts.append((event.side.name, str(event.data["gift"])))
        state = stepped.state
    result = state.outcome
    winner = None if result.winner is None else result.winner.name
    return Outcome(game, winner, result.turn, result.reason.value, tuple(gifts))


def run(games_per_pair: int = 4, *, seed: int = 0, workers: int | None = None) -> Report:
    """Play the full schedule and build the report."""
    jobs = schedule(games_per_pair, seed)
    if (workers or os.cpu_count() or 1) == 1:
        outcomes = [play(job) for job in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(play, jobs, chunksize=4))
    return summarise(outcomes)


def _score(outcome: Outcome, side: str) -> float:
    if outcome.winner is None:
        return 0.5
    return 1.0 if outcome.winner == side else 0.0


def summarise(outcomes: Sequence[Outcome]) -> Report:
    """Turn finished games into the report (pure, so it is easy to test)."""
    report = Report(games=len(outcomes))
    pair: dict[tuple[int, int], list[float]] = defaultdict(list)
    by_loadout: dict[int, list[float]] = defaultdict(list)
    tricks: dict[str, list[float]] = defaultdict(list)
    gift_wins: dict[str, list[float]] = defaultdict(list)
    side_a: list[float] = []
    turns: list[int] = []
    ties = 0
    for outcome in outcomes:
        game = outcome.game
        turns.append(outcome.turn)
        ties += outcome.winner is None
        side_a.append(_score(outcome, "A"))
        for side, kind in set(outcome.gifts):
            gift_wins[kind].append(_score(outcome, side))
        trick = next((e for e in (game.a, game.b) if e.startswith("trick:")), None)
        if trick is not None:
            side = "A" if game.a == trick else "B"
            tricks[trick].append(_score(outcome, side))
            continue
        i, j = int(game.a), int(game.b)
        pair[(i, j)].append(_score(outcome, "A"))
        pair[(j, i)].append(_score(outcome, "B"))
        by_loadout[i].append(_score(outcome, "A"))
        by_loadout[j].append(_score(outcome, "B"))

    weapons: dict[str, list[float]] = defaultdict(list)
    for index, scores in sorted(by_loadout.items()):
        weapons[LOADOUTS[index]["weapon"]].extend(scores)
    for weapon in ("gladius", "spear", "axe"):
        _put(report, f"weapon:{weapon}", weapons[weapon], PAIR_RANGE)
    for index, name in enumerate(LOADOUT_NAMES):
        _put(report, f"pair:{name}", by_loadout[index], PAIR_RANGE)
        report.matchups[name] = {
            LOADOUT_NAMES[o]: 100 * statistics.fmean(pair[(index, o)])
            for o in range(len(LOADOUTS))
            if pair[(index, o)]
        }
    offdiagonal = [
        100 * statistics.fmean(scores) for (i, j), scores in pair.items() if i != j and scores
    ]
    if offdiagonal:
        report.numbers["worst_matchup"] = min(offdiagonal)
    dominant = [
        name
        for index, name in enumerate(LOADOUT_NAMES)
        if all(
            statistics.fmean(pair[(index, o)]) > 0.5
            for o in range(len(LOADOUTS))
            if o != index and pair[(index, o)]
        )
    ]
    report.numbers["dominant_picks"] = float(len(dominant))
    report.checks["dominant_picks"] = not dominant
    for kind in ("bread", "helmet", "laurel"):
        if gift_wins[kind]:
            gain = 100 * statistics.fmean(gift_wins[kind]) - 50
            report.numbers[f"gift:{kind}"] = gain
            report.checks[f"gift:{kind}"] = gain < GIFT_GAIN_LIMIT
    _put(report, "side_a", side_a, SIDE_RANGE)
    for trick, scores in sorted(tricks.items()):
        value = 100 * statistics.fmean(scores)
        report.numbers[trick] = value
        report.checks[trick] = value < TRICK_LIMIT
    if turns:
        ordered = sorted(turns)
        report.match_length = {
            "median": float(statistics.median(ordered)),
            "p90": float(ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))]),
            "ties": 100 * ties / len(turns),
        }
    return report


def _put(report: Report, key: str, scores: Sequence[float], bounds: tuple[float, float]) -> None:
    if not scores:
        return
    value = 100 * statistics.fmean(scores)
    report.numbers[key] = value
    report.checks[key] = bounds[0] <= value <= bounds[1]


def dumps(report: Report) -> str:
    """The report as indented JSON text."""
    return json.dumps(report.to_json(), indent=2, sort_keys=True) + "\n"
