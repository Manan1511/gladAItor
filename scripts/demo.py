"""Serve the web app's API with made-up data, for building the pages.

    uv run python scripts/demo.py               # uploads open, one checkpoint played
    uv run python scripts/demo.py --reveal 0    # everything is played, nothing is shown yet
    uv run python scripts/demo.py --no-show     # round one is played, but a bot did not start
    uv run python scripts/demo.py --reveal 24   # round one has been shown: next is the draw

It prints the sign-ins. Everything lives in a temporary folder and is gone when it stops.
The replays use the engine's golden matches, with shorter bouts for the demo draws.
"""

from __future__ import annotations

import argparse
import copy
import gzip
import io
import json
import math
import random
import tempfile
import zipfile
from itertools import combinations
from pathlib import Path
from typing import Any

import uvicorn

from gladaitor_engine import (
    MatchResult,
    ReplayWriter,
    Rules,
    new_match,
    parse_action,
    parse_loadout,
    step,
)
from gladaitor_host.work import describe
from gladaitor_runner.event import ROUNDS, health_left
from gladaitor_runner.ratings import Ratings
from gladaitor_runner.tournament import draw_pairings
from gladaitor_server.app import create_app
from gladaitor_server.arena import Arena
from gladaitor_server.settings import Settings

JSON = dict[str, Any]
GOLDEN = Path(__file__).parents[1] / "tests" / "engine" / "golden"
PASSWORD = "demo-password"
TEAMS = {
    "Maximus": "axe",
    "Spartacus": "gladius",
    "null_pointer": "spear",
    "BreadAndCircuits": "gladius",
    "Retiarii": "spear",
    "a-team-name-that-is-forty-characters-xyz": "axe",
    "Crixus": "axe",
    "Late-Comers": "spear",
}
HOUSE = {"house:charger": "axe", "house:careful": "spear"}


class Demo:
    """Plays the match machine's part against a real :class:`Arena`."""

    def __init__(self, arena: Arena) -> None:
        self.arena = arena
        self.random = random.Random(5)
        self.ratings = Ratings()
        self.golden = [self._golden(path) for path in sorted(GOLDEN.glob("*.json.gz"))]

    @staticmethod
    def _golden(path: Path) -> JSON:
        data = path.read_bytes()
        return {"data": data, "result": json.loads(gzip.decompress(data))["result"]} | describe(
            path
        )

    def game(self, a: str, b: str) -> JSON:
        """A golden match with the two teams' weapons."""
        weapons = TEAMS | HOUSE
        fits = [
            g
            for g in self.golden
            if [g["weapons"][s]["weapon"] for s in "AB"] == [weapons[a], weapons[b]]
        ]
        game = {"A": a, "B": b} | copy.deepcopy(self.random.choice(fits))
        winner = game["result"]["winner"]
        self.ratings.record(a, b, 0.5 if winner is None else float(winner == "A"))
        return game

    def tied(self, a: str, b: str) -> JSON:
        """End the opening on time while both fighters still have 40 HP."""
        game = self.game(a, b)
        source = json.loads(gzip.decompress(game["data"]))
        rules = Rules(max_turns=20, base_hp=40, axe_hp=40)
        red, blue = (parse_loadout(game["weapons"][side]) for side in "AB")
        state = new_match(red, blue, source["seed"], rules=rules)
        writer = ReplayWriter()
        writer.start(state)
        for turn in source["turns"][: rules.max_turns]:
            left, right = (parse_action(turn["moves"][side]) for side in "AB")
            assert left and right
            played = step(state, left, right)
            writer.record_turn((left, right), played)
            state = played.state
        writer.finish(state)
        replay = writer.to_json()
        return game | {
            "result": replay["result"],
            "data": gzip.compress(json.dumps(replay).encode()),
        }

    def upload(self, team: str, version: int) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("main.py", f"LOADOUT = {{'weapon': '{TEAMS[team]}'}}  # v{version}\n")
        self.arena.receive_upload(team, buffer.getvalue())

    def run(self, games: list[JSON] | None = None, **result: Any) -> None:
        """Finish the next job, as the match machine would."""
        job = self.arena.next_job(None, None)
        assert job is not None
        matches = []
        for number, game in enumerate(games or [], 1):
            if game["result"]:
                game["health_left"] = health_left(MatchResult.from_json(game["result"]))
            if (data := game.pop("data", None)) is not None:
                game["replay"] = f"match-{number:04}.json.gz"
                self.arena.save_replay(job.id, game["replay"], data)
            matches.append(game)
        if games is not None:
            result |= {"matches": matches, "ratings": self.ratings.table()}
        self.arena.finish(job.id, {"ok": True, "result": result})

    def submit(self, team: str, version: int) -> None:
        self.upload(team, version)
        self.run(status="accepted", version=version, weapon=TEAMS[team])

    def practice(self, team: str) -> None:
        ready = {u.team for u in self.arena.state.uploads.values() if u.status == "accepted"}
        others = [*HOUSE, *(t for t in TEAMS if t != team and t in ready)]
        games = [self.game(*pair) for o in others for pair in ((team, o), (o, team))]
        failure = {"side": "A", "kind": "startup_timeout", "turn": None}  # so no replay
        games.append({"A": team, "B": others[0], "result": None, "failures": [failure]})
        self.run(games)

    def no_show(self, game: JSON) -> JSON:
        """The same match, had the second bot not started."""
        failure = {"side": "B", "phase": "startup", "kind": "WorkerExitedError", "turn": None}
        return {k: game[k] for k in "AB"} | {
            "result": None,
            "seed": self.random.getrandbits(32),
            "awarded": "A",
            "health_left": (100, 0),
            "failures": [failure | {"message": "the bot stopped before it was ready"}],
        }

    def round_robin(self, kind: str, *, no_shows: int = 0) -> list[str]:
        teams = sorted({u.team for u in self.arena.state.uploads.values() if u.version})
        self.arena.request(kind)
        pairs = list(combinations(range(len(teams)), 2)) * 2
        if kind == "round_one":
            pairs = draw_pairings(len(teams), 6, seed=5)
        games = [self.game(teams[a], teams[b]) for a, b in pairs]
        games[1] = self.tied(games[1]["A"], games[1]["B"])
        games[2 : 2 + no_shows] = map(self.no_show, games[2 : 2 + no_shows])
        counts = ("health", "wins", "losses", "draws", "failed", "double_forfeits")
        rows = {t: {"team": t, "points": 0.0} | dict.fromkeys(counts, 0) for t in teams}
        for game in games:
            result = game["result"]
            left = health_left(MatchResult.from_json(result)) if result else game["health_left"]
            winner = result["winner"] if result else game["awarded"]
            for side, health in zip("AB", left, strict=True):
                row = rows[game[side]]
                row["draws" if winner is None else "wins" if winner == side else "losses"] += 1
                row["points"] += 0.5 if winner is None else float(winner == side)
                row["health"] += health
        table = sorted(rows.values(), key=lambda r: (-r["points"], -r["health"], r["team"]))
        for rank, row in enumerate(table, 1):
            row["rank"] = rank
        self.run(games, standings=table)
        return [row["team"] for row in table]

    def bracket(self, teams: list[str]) -> None:
        self.arena.request("bracket")
        left = self.random.sample(teams, len(teams))
        games: list[JSON] = []
        series: list[JSON] = []
        while len(left) > 1:
            name, winners = ROUNDS[len(left)], []
            for number, pair in enumerate(zip(left[::2], left[1::2], strict=True), 1):
                key = name if len(left) == 2 else f"{name}-{number}"
                wins = dict.fromkeys(pair, 0)
                if key == "semi-2":  # a tie, played again
                    games.append(self.tied(*pair) | {"series": key})
                while max(wins.values()) < 2:
                    game = self.game(*(pair if sum(wins.values()) % 2 == 0 else pair[::-1]))
                    wins[game[game["result"]["winner"]]] += 1
                    games.append(game | {"series": key})
                winners.append(max(wins, key=lambda t: wins[t]))
                series.append(
                    {"id": key, "round": name, "teams": list(pair), "wins": wins}
                    | {"winner": winners[-1], "decided_by": "wins"}
                )
            left = winners
        self.run(games, bracket={"champion": left[0], "series": series})

    def fill(self, reveal: int | None, *, no_shows: int = 0) -> None:
        """Play the whole event, or stop in the middle of the hackathon."""
        for team in TEAMS:
            self.arena.create_team(team)
        early = list(TEAMS)[:-1]
        for team in early:
            self.submit(team, 1)
        for team in early:
            self.practice(team)
        self.round_robin("checkpoint")
        self.upload("Crixus", 2)
        self.run(
            status="rejected",
            reason="main.py must define LOADOUT and act(observation): "
            "NameError: name 'numpyy' is not defined",
        )
        if reveal is not None or no_shows:
            self.submit("Late-Comers", 1)
            self.arena.request("lock")
            self.run()
            ranking = self.round_robin("round_one", no_shows=no_shows)
            if no_shows:
                return  # the bracket waits for the organisers
            self.bracket(ranking)
            self.arena.state.revealed = reveal or 0
            return
        for team, version in (("Maximus", 2), ("Spartacus", 2)):
            self.submit(team, version)
        practising = self.arena.next_job(None, None)  # Maximus runs, Spartacus waits
        assert practising is not None
        self.arena.progress(practising.id, 11, 32)
        self.upload("Late-Comers", 1)  # received, not checked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reveal", type=int, metavar="STEP", help="finish the event first")
    parser.add_argument("--no-show", action="store_true", help="a bot missed two matches")
    parser.add_argument("--web", type=Path, help="also serve the built site, usually web/dist")
    parser.add_argument("--host-offline", action="store_true", help="the match machine is away")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="gladaitor-demo-") as folder:
        settings = Settings(
            Path(folder),
            PASSWORD,
            "demo" * 8,
            web=args.web,
            secure_cookies=False,
            upload_interval=0,
        )
        app = create_app(settings)
        arena: Arena = app.state.arena
        demo = Demo(arena)
        demo.fill(args.reveal, no_shows=2 if args.no_show else 0)
        arena.host.seen = None if args.host_offline else math.inf
        print(f"\nOrganisers: {PASSWORD}\n\n{'Team':42}Join code")
        for team in arena.state.teams.values():
            print(f"{team.name:42}{team.code}")
        if args.reveal is not None:
            print(f"\nReveal step {args.reveal} of {arena.reveal_page()['total']}")
        print()
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
