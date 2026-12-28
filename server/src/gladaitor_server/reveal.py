"""What the public may know about the final and the bracket after each reveal step.

The results exist in full before anyone watches. Organisers uncover them one step at a time:
fifth place and below together, then fourth to first, then each bracket game in order.
"""

from __future__ import annotations

from collections.abc import Set
from dataclasses import dataclass
from typing import Any, Final

JSON = dict[str, Any]
SERIES: Final = ("semi-1", "semi-2", "final")
_TITLES: Final = {"semi-1": "semi-final 1", "semi-2": "semi-final 2", "final": "the final"}
_ONE_BY_ONE: Final = 4
"""Places revealed on their own."""


@dataclass(frozen=True)
class Revealed:
    """The public part of the results."""

    final: JSON | None = None
    bracket: JSON | None = None
    """Its ``games`` are matches as the match machine sent them: the caller trims them."""
    matches: Set[str] = frozenset()
    """IDs of the matches anyone may watch."""


def _places(final: JSON) -> list[list[JSON]]:
    """The standings rows each step uncovers."""
    rows = sorted(final["standings"], key=lambda row: -int(row["rank"]))
    rest = [row for row in rows if row["rank"] > _ONE_BY_ONE]
    return ([rest] if rest else []) + [[row] for row in rows if row["rank"] <= _ONE_BY_ONE]


def _games(bracket: JSON) -> list[JSON]:
    """The bracket games in the order they are shown. One that never finished has no replay."""
    return [
        m for name in SERIES for m in bracket["matches"] if m["series"] == name and "replay" in m
    ]


def step_count(final: JSON | None, bracket: JSON | None) -> int:
    """How many reveal steps there are so far."""
    if final is None:
        return 0
    return len(_places(final)) + (len(_games(bracket)) if bracket is not None else 0)


@dataclass(frozen=True)
class Upcoming:
    """What the next reveal step does."""

    title: str
    """For organisers. It never says who won or how many games are left."""
    match: str | None = None
    """The bracket game to play, or ``None`` if the step uncovers places."""


def upcoming(final: JSON | None, bracket: JSON | None, step: int) -> Upcoming | None:
    """The step after ``step``, or ``None`` if there is nothing more to show yet."""
    if final is None or step >= step_count(final, bracket):
        return None
    places = _places(final)
    if step < len(places):
        best = min(int(row["rank"]) for row in places[step])
        return Upcoming(f"Show place {best}" + (" and below" if best > _ONE_BY_ONE else ""))
    assert bracket is not None
    game = _games(bracket)[step - len(places)]
    return Upcoming(f"Play the next game of {_TITLES[game['series']]}", game["id"])


def reveal(final: JSON | None, bracket: JSON | None, step: int, hidden: Set[str]) -> Revealed:
    """What is public after ``step`` steps, leaving out the ``hidden`` teams."""
    if final is None or step < 1:
        return Revealed()
    places = _places(final)
    rows = [row for group in places[:step] for row in group if row["team"] not in hidden]
    complete = step >= len(places)
    shown = {"complete": complete, "standings": sorted(rows, key=lambda row: int(row["rank"]))}
    if not complete:
        return Revealed(shown)
    matches = {m["id"] for m in final["matches"] if not {m["A"], m["B"]} & hidden}
    if bracket is None:
        return Revealed(shown, None, matches)
    games = _games(bracket)
    seen = games[: step - len(places)]
    matches |= {m["id"] for m in seen if not {m["A"], m["B"]} & hidden}
    return Revealed(shown, _bracket(bracket["bracket"], games, seen, hidden), matches)


def _bracket(summary: JSON, games: list[JSON], seen: list[JSON], hidden: Set[str]) -> JSON:
    def shown(name: str) -> str | None:
        return None if name in hidden else name

    series: JSON = {}
    finalists: set[str] = set()
    for key in SERIES:
        whole, played = summary["series"][key], [m for m in seen if m["series"] == key]
        decided = len(played) == sum(m["series"] == key for m in games)
        known = finalists if key == "final" else {whole["high"], whole["low"]}
        pair = [team if team in known else None for team in (whole["high"], whole["low"])]
        wins = {team: 0 for team in pair if team is not None and team not in hidden}
        for match in played:
            side = (match.get("result") or {}).get("winner")
            if side is not None and match[side] in wins:
                wins[match[side]] += 1
        if decided:
            finalists.add(whole["winner"])
        series[key] = {
            "high": shown(pair[0]) if pair[0] else None,
            "low": shown(pair[1]) if pair[1] else None,
            "wins": wins,
            "winner": shown(whole["winner"]) if decided else None,
            "games": [m for m in played if not {m["A"], m["B"]} & hidden],
        }
    return {"series": series, "champion": series["final"]["winner"]}
