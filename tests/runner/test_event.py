"""Event scheduling, Elo ratings and backups (local backend, trusted example bots)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path

import pytest

import gladaitor_engine as ge
from gladaitor_runner import tournament
from gladaitor_runner.backup import backup, backup_forever
from gladaitor_runner.event import (
    Event,
    EventConfig,
    EventError,
    awarded_side,
    health_left,
    write_json,
)
from gladaitor_runner.match import Failure, MatchError
from gladaitor_runner.ratings import Ratings
from gladaitor_runner.tournament import draw_pairings

EXAMPLES = Path(__file__).resolve().parents[2] / "runner" / "examples"
BOTS = Path(__file__).resolve().parents[2] / "bots"


def _config(**changes: object) -> EventConfig:
    settings: dict[str, object] = {
        "name": "test",
        "seed": 7,
        "backend": "local",
        "competition": False,
        "timeout": 5.0,
        "practice_games": 1,
        "checkpoint_repetitions": 1,
    }
    settings.update(changes)
    return EventConfig(**settings)  # type: ignore[arg-type]


# ---------------------------------------------------------------- ratings


def test_round_one_exact_tie_uses_the_seed_instead_of_practice_rating(tmp_path):
    event = Event.create(tmp_path / "event", _config())
    event.ratings.record("blue", "red", 1.0)
    assert event.ratings.rating("blue") > event.ratings.rating("red")
    teams = {"red": "red", "blue": "blue"}
    counts = ("wins", "losses", "draws", "failed", "double_forfeits")
    standings = [{"bot": name} | dict.fromkeys(counts, 0) for name in ("blue", "red")]
    matches = [
        {"A": "red", "B": "blue", "awarded": "A", "health_left": (100, 0)},
        {"A": "blue", "B": "red", "awarded": "A", "health_left": (100, 0)},
    ]
    results = {"standings": standings, "matches": matches}
    forward = event._standings(event.root, results, teams)["standings"]
    results["standings"] = standings[::-1]
    reversed_input = event._standings(event.root, results, teams)["standings"]
    assert [row["team"] for row in forward] == ["red", "blue"]
    assert forward == reversed_input


def test_elo_is_zero_sum_and_favours_the_winner():
    ratings = Ratings()
    ratings.record("a", "b", 1.0)
    assert ratings.rating("a") > 1500 > ratings.rating("b")
    assert ratings.rating("a") + ratings.rating("b") == pytest.approx(3000)
    ratings.record("a", "b", 0.5)
    assert ratings.expected("a", "b") > 0.5
    assert [row["name"] for row in ratings.table()] == ["a", "b"]
    again = Ratings.from_json(json.loads(json.dumps(ratings.to_json())))
    assert again == ratings


@pytest.mark.parametrize(
    ("a", "b", "score"), [("a", "a", 1.0), ("a", "b", 0.7)], ids=["self", "score"]
)
def test_elo_rejects_bad_games(a, b, score):
    with pytest.raises(ValueError):
        Ratings().record(a, b, score)


@pytest.mark.parametrize(
    "raw",
    [
        {"initial": 1500, "k": 24, "elo": {"a": 1.0}, "games": {}},
        {"initial": 1500, "k": 24, "elo": [], "games": {}},
        {"initial": True, "k": 24, "elo": {}, "games": {}},
        {"initial": 1500, "k": 0, "elo": {}, "games": {}},
    ],
)
def test_ratings_loader_rejects_malformed_data(raw):
    with pytest.raises(ValueError):
        Ratings.from_json(raw)


# ---------------------------------------------------------------- backup


def test_backup_copies_new_and_changed_files_only(tmp_path):
    source, dest = tmp_path / "event", tmp_path / "backup"
    (source / "practice").mkdir(parents=True)
    (source / "state.json").write_text("{}", encoding="utf-8")
    (source / "practice" / "results.json").write_text("[1]", encoding="utf-8")
    (source / ".lock").write_text("1", encoding="utf-8")
    (source / "half.tmp").write_text("x", encoding="utf-8")
    first = backup(source, dest)
    assert (first.copied, first.unchanged) == (2, 0)
    assert not (dest / ".lock").exists() and not (dest / "half.tmp").exists()
    assert backup(source, dest).copied == 0
    (source / "state.json").write_text('{"changed": true}', encoding="utf-8")
    os.utime(source / "state.json", ns=(1, 1))
    assert backup(source, dest).copied == 1
    assert (dest / "state.json").read_text(encoding="utf-8") == '{"changed": true}'
    (source / "state.json").unlink()
    backup(source, dest)
    assert (dest / "state.json").exists()  # the backup never deletes


def test_backup_rejects_bad_targets_and_loops(tmp_path):
    with pytest.raises(ValueError, match="not a directory"):
        backup(tmp_path / "missing", tmp_path / "out")
    with pytest.raises(ValueError, match="outside"):
        backup(tmp_path, tmp_path / "inside")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "f").write_text("x", encoding="utf-8")
    seen, sleeps = [], []
    backup_forever(
        tmp_path / "src",
        tmp_path / "dst",
        every=60,
        passes=2,
        report=seen.append,
        sleep=sleeps.append,
    )
    assert [r.copied for r in seen] == [1, 0] and sleeps == [60]
    with pytest.raises(ValueError, match="positive"):
        backup_forever(tmp_path / "src", tmp_path / "dst", every=0)


def test_backup_loop_survives_a_failed_pass(tmp_path, capsys, monkeypatch):
    import gladaitor_runner.backup as module

    def broken(source, dest):
        raise OSError("share offline")

    monkeypatch.setattr(module, "backup", broken)
    module.backup_forever(tmp_path, tmp_path / "x", every=1, passes=2, sleep=lambda s: None)
    assert capsys.readouterr().out.count("share offline") == 2


# ---------------------------------------------------------------- events


def test_config_rejects_impossible_settings():
    for bad in ({"seed": -1}, {"backend": "cloud"}, {"best_of": 2}, {"practice_games": 0}):
        with pytest.raises(ValueError):
            _config(**bad)
    assert _config().policy() is None
    assert _config(competition=True).policy() is not None


def test_create_and_open_validate_the_folder(tmp_path):
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("", encoding="utf-8")
    with pytest.raises(EventError, match="not empty"):
        Event.create(tmp_path / "busy", _config())
    with pytest.raises(EventError, match="not a readable event"):
        Event.open(tmp_path / "nowhere")
    with pytest.raises(EventError, match="distinct"):
        Event.create(tmp_path / "e", _config(), house=[EXAMPLES / "idle", EXAMPLES / "idle"])
    event = Event.create(tmp_path / "ok", _config(), house=[EXAMPLES / "idle"])
    assert event.config.house == ("house/idle",)
    assert (tmp_path / "ok" / "house" / "idle" / "main.py").exists()
    raw = json.loads((tmp_path / "ok" / "event.json").read_text(encoding="utf-8"))
    raw["version"] = 99
    write_json(tmp_path / "ok" / "event.json", raw)
    with pytest.raises(EventError, match="incompatible"):
        Event.open(tmp_path / "ok")


def test_full_event_from_submission_to_bracket(tmp_path):
    root = tmp_path / "event"
    Event.create(root, _config(), house=[EXAMPLES / "idle"])
    teams = {
        "charger": EXAMPLES / "charger",
        "sentinel": EXAMPLES / "sentinel",
        "simple": BOTS / "simple",
        "random": BOTS / "random_bot",
    }

    async def scenario() -> None:
        for name, folder in teams.items():
            record = await Event.open(root).submit(name, folder)
            assert record["kind"] == "folder" and record["number"] == 1
            practice = await Event.open(root).practice(name)
            assert all("result" in m for m in practice["matches"])
        second = await Event.open(root).submit("simple", BOTS / "simple")
        assert second["number"] == 2
        checkpoint = await Event.open(root).checkpoint()
        assert [row["rank"] for row in checkpoint["standings"]] == [1, 2, 3, 4]
        with pytest.raises(EventError, match="new checkpoint name"):
            await Event.open(root).checkpoint("checkpoint-01")
        with pytest.raises(EventError, match="lock submissions"):
            await Event.open(root).round_one()
        Event.open(root).lock()
        with pytest.raises(EventError, match="already locked"):
            Event.open(root).lock()
        with pytest.raises(EventError, match="locked"):
            await Event.open(root).submit("late", EXAMPLES / "idle")
        with pytest.raises(EventError, match="round one before"):
            await Event.open(root).bracket()
        first = await Event.open(root).round_one()
        assert sorted(row["team"] for row in first["standings"]) == sorted(teams)
        with pytest.raises(EventError, match="already ran"):
            await Event.open(root).round_one()
        bracket = await Event.open(root).bracket()
        assert sorted(bracket["draw"]) == sorted(teams)
        assert [s["id"] for s in bracket["series"]] == ["semi-1", "semi-2", "final"]
        assert bracket["champion"] == bracket["series"][-1]["winner"]
        with pytest.raises(EventError, match="already ran"):
            await Event.open(root).bracket()

    asyncio.run(scenario())
    status = Event.open(root).status()
    assert status["locked"] and status["champion"] == bracket_champion(root)
    assert {row["name"] for row in status["ratings"]} >= {*teams, "house:idle"}
    replays = sorted(root.rglob("*.json.gz"))
    assert replays
    for path in replays:
        ge.verify_replay(ge.load_replay(path))
    assert not (root / ".lock").exists()


def bracket_champion(root: Path) -> str:
    return json.loads((root / "bracket-1" / "bracket.json").read_text(encoding="utf-8"))["champion"]


def test_submission_rules(tmp_path):
    root = tmp_path / "event"
    Event.create(root, _config())

    async def scenario() -> None:
        with pytest.raises(EventError, match="team names"):
            await Event.open(root).submit("bad name!", EXAMPLES / "idle")
        with pytest.raises(EventError, match="Docker"):
            await Event.open(root).submit("zipper", tmp_path / "bot.zip")
        with pytest.raises(ge.BotLoadError):
            await Event.open(root).submit("broken", tmp_path / "missing")
        with pytest.raises(EventError, match="no submission"):
            await Event.open(root).practice("ghost")
        with pytest.raises(EventError, match="at least two teams"):
            await Event.open(root).checkpoint()

    asyncio.run(scenario())
    # Failed first submissions leave no empty team behind.
    assert Event.open(root).state.teams == {}


def test_only_one_command_changes_an_event(tmp_path):
    root = tmp_path / "event"
    event = Event.create(root, _config())
    with event.changing(), pytest.raises(EventError, match="another command"):
        Event.open(root).lock()
    assert not (root / ".lock").exists()


TIE = ge.MatchResult(None, ge.ResultReason.TIE, 200, (50, 50))
WIN_A = ge.MatchResult(ge.Side.A, ge.ResultReason.KNOCKOUT, 40, (10, 0))
WIN_B = ge.MatchResult(ge.Side.B, ge.ResultReason.KNOCKOUT, 40, (0, 10))


@pytest.mark.parametrize("count", [2, 3, 4, 5, 6, 7, 8, 13, 30])
def test_round_one_gives_everyone_the_same_number_of_different_opponents(count):
    pairs = draw_pairings(count, 6, seed=3)
    met = {i: [a + b - i for a, b in pairs if i in (a, b)] for i in range(count)}
    for i, others in met.items():
        assert len(others) == len(set(others)) == min(6, count - 1)
        assert i not in others
        first = sum(a == i for a, _ in pairs)
        assert abs(2 * first - len(others)) <= 1  # as often on side A as on side B
    assert pairs == draw_pairings(count, 6, seed=3)
    if count >= 8:
        assert pairs != draw_pairings(count, 6, seed=4)


def test_round_one_is_ordered_for_the_stage():
    pairs = draw_pairings(30, 6, seed=1)
    assert len(pairs) == 90
    back_to_back = sum(bool({*p} & {*q}) for p, q in pairwise(pairs))
    assert back_to_back == 0
    played: Counter[int] = Counter()
    for a, b in pairs[:45]:
        played.update((a, b))
    assert min(played[i] for i in range(30)) >= 2 and max(played.values()) <= 4


@pytest.mark.parametrize(("count", "opponents"), [(1, 6), (8, 0), (8, 3)])
def test_a_round_that_cannot_be_even_is_refused(count, opponents):
    with pytest.raises(ValueError):
        draw_pairings(count, opponents, seed=0)


@pytest.mark.parametrize("wrong", [{"opponents": 5}, {"opponents": 0}, {"qualifiers": 6}])
def test_an_event_needs_a_format_that_works(wrong):
    with pytest.raises(ValueError):
        _config(**wrong)


def test_a_forfeit_keeps_no_health():
    def ended(winner, reason):
        return health_left(ge.MatchResult(winner, reason, 3, (100, 90)))

    assert ended(ge.Side.A, ge.ResultReason.FORFEIT) == (100, 0)
    assert ended(ge.Side.B, ge.ResultReason.FORFEIT) == (0, 90)
    assert ended(None, ge.ResultReason.DOUBLE_FORFEIT) == (0, 0)
    assert ended(ge.Side.A, ge.ResultReason.TIMEOUT_HP) == (100, 90)


class Cup:
    """An event after round one, whose bracket matches the test decides."""

    def __init__(self, tmp_path, monkeypatch, teams, **config):
        self.event = Event.create(tmp_path / "event", _config(**config))
        self.event.state.locked = {t: {"kind": "folder", "path": t} for t in teams}
        self.event.state.round_one = {"standings": [{"team": t} for t in teams]}
        self.event._save()
        self.played: list[tuple[str, str]] = []
        self.decide = lambda a, b: WIN_A if teams.index(a) < teams.index(b) else WIN_B

        async def fake(_event, a, b, replay, _seed, _game=None):
            self.played.append((a.name, b.name))
            outcome = self.decide(a.name, b.name)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        monkeypatch.setattr(Event, "_match", fake)

    def bracket(self, *exclude):
        return asyncio.run(self.event.bracket(exclude))


@pytest.fixture
def cup(tmp_path, monkeypatch):
    return lambda count=10, **config: Cup(
        tmp_path, monkeypatch, [f"t{n}" for n in range(1, count + 1)], **config
    )


@pytest.mark.parametrize(
    ("count", "qualifiers", "rounds"),
    [
        (20, 16, ["last-16"] * 8 + ["quarter"] * 4 + ["semi"] * 2 + ["final"]),
        (10, 8, ["quarter"] * 4 + ["semi"] * 2 + ["final"]),
        (7, 8, ["semi"] * 2 + ["final"]),
        (3, 8, ["final"]),
    ],
)
def test_the_best_of_round_one_are_drawn_into_the_bracket(cup, count, qualifiers, rounds):
    bracket = cup(count, qualifiers=qualifiers).bracket()
    size = len(rounds) + 1
    assert sorted(bracket["draw"]) == sorted(f"t{n}" for n in range(1, size + 1))
    assert [s["round"] for s in bracket["series"]] == rounds
    assert bracket["champion"] == "t1"
    assert all(s["decided_by"] == "wins" for s in bracket["series"])


@pytest.mark.parametrize("qualifiers", [8, 16])
def test_round_two_stops_after_quarters_and_round_three_reuses_its_results(cup, qualifiers):
    tournament = cup(qualifiers, qualifiers=qualifiers)
    event = tournament.event
    quarters = asyncio.run(event.bracket(through_final=False))
    assert quarters["champion"] is None
    assert [s["round"] for s in quarters["series"]][-4:] == ["quarter"] * 4
    assert all(s["round"] in ("last-16", "quarter") for s in quarters["series"])
    already_played = len(tournament.played)
    playoffs = asyncio.run(Event.open(event.root).bracket())
    assert playoffs["draw"] == quarters["draw"]
    assert playoffs["series"][:-3] == quarters["series"]
    assert [s["round"] for s in playoffs["series"][-3:]] == ["semi", "semi", "final"]
    assert len(tournament.played) == already_played + 6
    assert playoffs["champion"] == "t1"


def test_a_series_changes_sides_and_plays_ties_and_aborted_games_again(cup):
    small = cup(2)
    script = iter([TIE, WIN_B, [{"kind": "startup_timeout"}], WIN_B, WIN_A])
    small.decide = lambda *_: next(script)
    [final] = small.bracket()["series"]
    x, y = final["teams"]
    assert small.played == [(x, y), (y, x), (x, y), (y, x), (x, y)][: len(small.played)]
    assert [("result" in g) for g in final["games"]] == [True, True, False, True]
    assert (final["winner"], final["wins"]) == (x, {x: 2, y: 0})


def test_a_series_that_only_ties_goes_to_the_better_round_one_result(cup):
    small = cup(2)
    small.decide = lambda *_: TIE
    [final] = small.bracket()["series"]
    assert len(final["games"]) == 6
    assert (final["winner"], final["decided_by"]) == ("t1", "round_one")


def test_a_team_disqualified_before_the_bracket_is_replaced_by_the_next(cup):
    draw = cup().bracket("t2", "t4")["draw"]
    assert sorted(draw) == sorted(["t1", "t3", "t5", "t6", "t7", "t8", "t9", "t10"])


def test_a_bracket_needs_two_teams(cup):
    with pytest.raises(EventError, match="two teams"):
        cup(2).bracket("t1")


def test_after_a_disqualification_only_what_changes_is_played_again(cup):
    big = cup()
    first = big.bracket()
    loser = next(s for s in first["series"] if "t1" in s["teams"])
    beaten = next(t for t in loser["teams"] if t != "t1")
    with pytest.raises(EventError, match="already ran"):
        big.bracket(beaten)  # it lost anyway
    big.played.clear()
    second = big.bracket("t1")
    assert second["draw"] == first["draw"]
    before = {s["id"]: s for s in first["series"]}
    for series in second["series"]:
        if "t1" in series["teams"]:
            assert (series["winner"], series["decided_by"]) == (beaten, "walkover")
            assert series["games"] == []
        elif series["teams"] == before[series["id"]]["teams"]:
            assert series == before[series["id"]]
    assert second["champion"] == "t2"
    assert big.played and all("t1" not in game for game in big.played)


def no_show(side="A", phase="startup"):
    """What the runner reports when only one bot does not start."""
    return [{"phase": phase, "kind": "WorkerExitedError", "message": "", "side": side}]


@pytest.mark.parametrize(
    ("failures", "side"),
    [
        (no_show("A"), "B"),
        (no_show("B", "restart"), "A"),
        (no_show("A") + no_show("A", "cleanup"), "B"),
        (no_show("A") + no_show("B"), None),
        (no_show("A", "action"), None),
        ([{"phase": "engine", "kind": "ValueError", "side": None}], None),
        ([], None),
    ],
)
def test_only_a_bot_that_did_not_start_gives_the_win_away(failures, side):
    assert awarded_side(failures) == side


def test_a_bot_that_does_not_start_loses_the_game(cup):
    small = cup(2)
    small.decide = lambda a, _b: no_show("A" if a == "t1" else "B")
    [final] = small.bracket()["series"]
    assert (final["winner"], final["decided_by"], final["wins"]) == (
        "t2",
        "wins",
        {"t1": 0, "t2": 2},
    )
    assert all(g["failures"] and g[g["awarded"]] == "t2" for g in final["games"])


@pytest.mark.parametrize("verdict", ["again", "nobody"])
def test_a_ruling_counts_the_series_again_and_plays_only_what_it_needs(cup, verdict):
    big = cup(4)
    first = True

    def decide(a, b):
        nonlocal first
        if "t1" in (a, b) and first:
            first = False
            return no_show("A" if a == "t1" else "B")
        return WIN_A if a < b else WIN_B

    big.decide = decide
    before = big.bracket()
    old = next(s for s in before["series"] if "t1" in s["teams"])
    assert (old["winner"], len(old["games"])) == ("t1", 3)
    big.played.clear()
    seed = old["games"][0]["seed"]
    asyncio.run(big.event.rule("bracket", seed, verdict))
    after = Event.open(big.event.root).state.bracket
    new = next(s for s in after["series"] if s["id"] == old["id"])
    assert after["draw"] == before["draw"] and after["champion"] == "t1"
    assert [s for s in after["series"] if s != new] == [s for s in before["series"] if s != old]
    if verdict == "again":  # it wins both games it needs, so the third no longer counts
        assert len(big.played) == 1 and new["games"][1] == old["games"][1]
        assert (len(new["games"]), "awarded" in new["games"][0]) == (2, False)
    else:
        assert big.played == [] and new["games"][1:] == old["games"][1:]
        assert "awarded" not in new["games"][0] and new["games"][0]["failures"]
    assert set(new["wins"].values()) == {0, 2}
    big.played.clear()
    if verdict == "again":  # reported twice: nothing is left to do
        asyncio.run(big.event.rule("bracket", seed, verdict))
        assert big.played == [] and Event.open(big.event.root).state.bracket == after


def test_a_ruling_that_changes_the_winner_plays_the_rounds_after_it(cup):
    big = cup(4)
    broken = True
    big.decide = lambda a, b: (
        no_show("A" if a == "t1" else "B")
        if broken and "t1" in (a, b)
        else WIN_A
        if a < b
        else WIN_B
    )
    assert big.bracket()["champion"] == "t2" or big.event.state.bracket["champion"] == "t3"
    broken = False
    for _ in range(2):
        games = [g for s in big.event.state.bracket["series"] for g in s["games"]]
        seed = next(g["seed"] for g in games if "awarded" in g)
        asyncio.run(big.event.rule("bracket", seed, "again"))
    assert big.event.state.bracket["champion"] == "t1"


def test_round_one_gives_a_bot_that_did_not_start_no_points_until_it_is_ruled(
    tmp_path, monkeypatch
):
    event = Event.create(tmp_path / "event", _config())
    asyncio.run(event.submit("alpha", BOTS / "random_bot"))
    asyncio.run(event.submit("beta", EXAMPLES / "idle"))
    event.lock()
    real = tournament.run_match

    async def broken(a, b, **options):
        side = "A" if Path(a).parent.name == "beta" else "B"
        raise MatchError([Failure("startup", "WorkerExitedError", "", side)])

    monkeypatch.setattr(tournament, "run_match", broken)
    monkeypatch.setattr("gladaitor_runner.event.run_match", broken)

    def rows():
        table = Event.open(event.root).state.round_one["standings"]
        return {r["team"]: (r["points"], r["health"], r["failed"]) for r in table}

    def game():
        return json.loads((event.root / "round-one" / "results.json").read_text())["matches"][0]

    asyncio.run(event.round_one())
    assert rows() == {"alpha": (1, 100, 0), "beta": (0, 0, 0)}
    first = game()
    asyncio.run(event.rule("round_one", first["seed"], "again"))  # it fails again
    assert rows() == {"alpha": (1, 100, 0), "beta": (0, 0, 0)} and game()["seed"] != first["seed"]
    asyncio.run(event.rule("round_one", game()["seed"], "nobody"))
    assert rows() == {"alpha": (0, 0, 1), "beta": (0, 0, 1)} and "awarded" not in game()
    monkeypatch.setattr("gladaitor_runner.event.run_match", real)
    asyncio.run(event.rule("round_one", game()["seed"], "again"))
    done = game()
    assert ge.load_replay(event.root / "round-one" / done["replay"])
    assert sum(points for points, _, _ in rows().values()) == 1
    asyncio.run(event.rule("round_one", first["seed"], "nobody"))  # repeated: too late
    assert game() == done
    asyncio.run(event.bracket())
    with pytest.raises(EventError, match="already drawn"):
        asyncio.run(event.rule("round_one", first["seed"], "again"))


def test_stopping_the_bracket_does_not_change_its_draw_or_seeds(cup):
    big = cup()
    played = big.event.state.matches_played
    count = iter(range(100))
    normal = big.decide
    big.decide = lambda a, b: KeyboardInterrupt() if next(count) == 5 else normal(a, b)
    with pytest.raises(KeyboardInterrupt):
        big.bracket()
    assert Event.open(big.event.root).state.matches_played == played
    interrupted = list(big.played)
    big.played.clear()
    big.bracket()
    assert big.played[:6] == interrupted


def test_cli_runs_an_event(tmp_path):
    import subprocess

    root = tmp_path / "event"

    def run(*args: str) -> str:
        done = subprocess.run(
            [sys.executable, "-m", "gladaitor_runner", *args],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    run(
        "event",
        str(root),
        "init",
        "--name",
        "cli",
        "--backend",
        "local",
        "--development",
        "--practice-games",
        "1",
        "--house",
        str(EXAMPLES / "idle"),
    )
    run("event", str(root), "submit", "a", str(EXAMPLES / "charger"))
    run("event", str(root), "submit", "b", str(EXAMPLES / "sentinel"), "--no-practice")
    assert json.loads(run("event", str(root), "status"))["teams"]["b"]["submissions"] == 1
    done = subprocess.run(
        [sys.executable, "-m", "gladaitor_runner", "event", str(root), "round-one"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 1 and "lock submissions" in done.stderr
    done = subprocess.run(
        [sys.executable, "-m", "gladaitor_runner", "backup", str(root), str(tmp_path / "bk")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0 and (tmp_path / "bk" / "state.json").exists()


# ---------------------------------------------------------------- recovery


def test_a_command_opened_earlier_does_not_overwrite_later_changes(tmp_path):
    Event.create(tmp_path / "event", _config())
    first, second = Event.open(tmp_path / "event"), Event.open(tmp_path / "event")
    asyncio.run(first.submit("alpha", BOTS / "random_bot"))
    asyncio.run(second.submit("beta", EXAMPLES / "idle"))
    assert sorted(Event.open(tmp_path / "event").state.teams) == ["alpha", "beta"]

    first.lock()
    with pytest.raises(EventError, match="locked"):
        asyncio.run(second.submit("gamma", BOTS / "random_bot"))
    with pytest.raises(EventError, match="already locked"):
        second.lock()


@pytest.mark.parametrize("step", ["checkpoint", "round_one"])
def test_an_interrupted_round_robin_can_run_again(tmp_path, monkeypatch, step):
    event = Event.create(tmp_path / "event", _config())
    asyncio.run(event.submit("alpha", BOTS / "random_bot"))
    asyncio.run(event.submit("beta", EXAMPLES / "idle"))
    event.lock()
    played = event.state.matches_played

    async def interrupted(*_args: object, output: Path, **_kwargs: object) -> None:
        output.mkdir(parents=True)
        (output / "match-000001.json.gz").write_bytes(b"partial")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("gladaitor_runner.event.run_tournament", interrupted)
        for _ in range(2):
            with pytest.raises(KeyboardInterrupt):
                asyncio.run(getattr(event, step)())
    assert Event.open(tmp_path / "event").state.matches_played == played

    asyncio.run(getattr(Event.open(tmp_path / "event"), step)())
    folders = sorted(p.name for p in (tmp_path / "event").rglob("*.interrupted-*"))
    assert len(folders) == 2  # both partial runs are kept
    assert Event.open(tmp_path / "event").state.matches_played == played + 1


@pytest.mark.parametrize("partial", [True, False], ids=["partial-replays", "empty-folder"])
def test_practice_runs_again_after_a_hard_kill(tmp_path, partial):
    """A killed process never saves the state, so the next run picks the same folder."""
    root = tmp_path / "event"
    event = Event.create(root, _config())
    asyncio.run(event.submit("alpha", BOTS / "random_bot"))
    asyncio.run(event.submit("beta", EXAMPLES / "idle"))
    left_behind = root / "practice" / "00001-alpha"
    left_behind.mkdir(parents=True)
    if partial:
        (left_behind / "match-0001.json.gz").write_bytes(b"partial")

    summary = asyncio.run(Event.open(root).practice("alpha"))

    assert [game["replay"] for game in summary["matches"]] == [
        "match-0001.json.gz",
        "match-0002.json.gz",
    ]
    assert ge.load_replay(left_behind / "match-0001.json.gz")
    kept = root / "practice" / "00001-alpha.interrupted-1" / "match-0001.json.gz"
    assert kept.exists() is partial
    assert Event.open(root).state.practice_runs == 1
