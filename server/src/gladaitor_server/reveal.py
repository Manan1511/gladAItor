"""What the public may know about the tournament after each reveal step.

The results exist in full before anyone watches. The stage uncovers them one step at a time:
every round-one match, then the draw for the bracket, then every bracket game. The public
standings count only the matches that have been shown.
"""

from __future__ import annotations

from collections.abc import Set
from dataclasses import dataclass
from typing import Any, Final

JSON = dict[str, Any]
ROUND_ONE: Final = 1
KNOCKOUTS: Final = 2
PLAYOFFS: Final = 3
_PLAYOFF_ROUNDS: Final = ("semi", "final")


@dataclass(frozen=True)
class Step:
    """One thing to uncover."""

    round: int
    match: JSON | None = None
    """The match to play, or ``None`` for the draw."""


@dataclass(frozen=True)
class Revealed:
    """The public part of the results."""

    round_one: JSON | None = None
    bracket: JSON | None = None
    """Its ``games`` are matches as the match machine sent them: the caller trims them."""
    matches: tuple[str, ...] = ()
    """IDs of the matches anyone may watch, in the order they were shown."""


def steps(round_one: JSON | None, bracket: JSON | None) -> list[Step]:
    """Everything there is to uncover so far, in order.

    A match without a replay has a step too. There is nothing to watch, but it counts in the
    standings.
    """
    if round_one is None:
        return []
    found = [Step(ROUND_ONE, match) for match in round_one["matches"]]
    if bracket is None:
        return found
    rounds = {
        series["id"]: PLAYOFFS if series["round"] in _PLAYOFF_ROUNDS else KNOCKOUTS
        for series in bracket["bracket"]["series"]
    }
    games = [Step(rounds[match["series"]], match) for match in bracket["matches"]]
    first = next(iter(rounds.values()), PLAYOFFS)
    return [*found, Step(first), *games]


def reveal(round_one: JSON | None, bracket: JSON | None, step: int, hidden: Set[str]) -> Revealed:
    """What is public after ``step`` steps, leaving out the ``hidden`` teams."""
    if round_one is None:
        return Revealed()
    every = steps(round_one, bracket)
    shown = [s.match for s in every[:step] if s.match is not None]
    total = len(round_one["matches"])
    table = {
        "played": min(step, total),
        "total": total,
        "standings": _standings(round_one, min(step, total), hidden),
    }
    ids = tuple(m["id"] for m in shown if not {m["A"], m["B"]} & hidden)
    if bracket is None or step <= total:
        return Revealed(table, None, ids)
    return Revealed(table, _bracket(bracket, {m["id"] for m in shown}, hidden), ids)


def winning_side(match: JSON) -> str | None:
    """The side a match counts for: its winner, or the only bot that started."""
    result = match.get("result")
    side = result.get("winner") if result else match.get("awarded")
    return None if side is None else str(side)


def _standings(round_one: JSON, played: int, hidden: Set[str]) -> list[JSON]:
    """The table after the first ``played`` matches. Teams that are level share a place."""
    counts = ("points", "health", "wins", "losses", "draws", "failed", "double_forfeits")
    rows: dict[str, JSON] = {
        row["team"]: {"team": row["team"], **dict.fromkeys(counts, 0)}
        for row in round_one["standings"]
    }
    for match in round_one["matches"][:played]:
        result = match.get("result") or {}
        winner = winning_side(match)
        for side, health in zip("AB", match.get("health_left") or (0, 0), strict=True):
            row = rows[match[side]]
            row["health"] += health
            if winner is not None:
                row["wins" if winner == side else "losses"] += 1
                row["points"] += int(winner == side)
            elif not result:
                row["failed"] += 1
            elif result.get("reason") == "double_forfeit":
                row["double_forfeits"] += 1
            else:
                row["draws"] += 1
                row["points"] += 0.5
    # The match machine's own order settles who is ahead of an equal, but only at the end:
    # before that it would give the rest of the round away.
    final = {row["team"]: row["rank"] for row in round_one["standings"]}
    complete = played == len(round_one["matches"])

    def place(row: JSON) -> tuple[float, int, int]:
        return -row["points"], -row["health"], final[row["team"]] if complete else 0

    table = sorted(
        (row for row in rows.values() if row["team"] not in hidden),
        key=lambda row: (*place(row), row["team"].lower()),
    )
    ranked: list[JSON] = []
    for number, row in enumerate(table, 1):
        level = number > 1 and place(row) == place(table[number - 2])
        ranked.append({"rank": ranked[-1]["rank"] if level else number, **row})
    return ranked


def _bracket(run: JSON, seen: Set[str], hidden: Set[str]) -> JSON:
    def shown(name: str | None) -> str | None:
        return None if name in hidden else name

    public: list[JSON] = []
    # Who is known to play in this round: at first everyone, then the last round's winners.
    current, known, winners = run["bracket"]["series"][0]["round"], None, set[str]()
    for series in run["bracket"]["series"]:
        if series["round"] != current:
            current, known, winners = series["round"], winners, set()
        games = [m for m in run["matches"] if m["series"] == series["id"]]
        played = [m for m in games if m["id"] in seen]
        # A place stays empty for good if both teams of the series before were disqualified.
        ready = [team is None or known is None or team in known for team in series["teams"]]
        teams = [team if ok else None for team, ok in zip(series["teams"], ready, strict=True)]
        wins = {team: 0 for team in teams if team is not None and team not in hidden}
        for match in played:
            side = winning_side(match)
            if side is not None and match[side] in wins:
                wins[match[side]] += 1
        over = all(ready) and len(played) == len(games)
        if over and series["winner"] is not None:
            winners.add(series["winner"])
        public.append(
            {
                "id": series["id"],
                "round": series["round"],
                "teams": [shown(team) for team in teams],
                "wins": wins,
                "winner": shown(series["winner"]) if over else None,
                "decided_by": series["decided_by"] if over else None,
                "games": [m for m in played if not {m["A"], m["B"]} & hidden],
            }
        )
    return {
        "series": public,
        "champion": public[-1]["winner"] if public[-1]["round"] == "final" else None,
    }
