"""Event scheduling, Elo ratings and backups (local backend, trusted example bots)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

import gladaitor_engine as ge
from gladaitor_runner.backup import backup, backup_forever
from gladaitor_runner.event import Event, EventConfig, EventError, write_json
from gladaitor_runner.ratings import Ratings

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
        "final_repetitions": 1,
    }
    settings.update(changes)
    return EventConfig(**settings)  # type: ignore[arg-type]


# ---------------------------------------------------------------- ratings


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
            await Event.open(root).final()
        Event.open(root).lock()
        with pytest.raises(EventError, match="already locked"):
            Event.open(root).lock()
        with pytest.raises(EventError, match="locked"):
            await Event.open(root).submit("late", EXAMPLES / "idle")
        with pytest.raises(EventError, match="final round robin before"):
            await Event.open(root).bracket()
        final = await Event.open(root).final()
        assert sorted(final["top4"]) == sorted(teams)
        with pytest.raises(EventError, match="already ran"):
            await Event.open(root).final()
        bracket = await Event.open(root).bracket()
        assert bracket["champion"] in teams
        for series in (*bracket["semi_finals"], bracket["final"]):
            assert max(series["wins"].values()) == 2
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
    return json.loads((root / "bracket" / "bracket.json").read_text(encoding="utf-8"))["champion"]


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


def test_bracket_series_replays_ties_and_voids_failures(tmp_path, monkeypatch):
    root = tmp_path / "event"
    event = Event.create(root, _config(tie_replays=1))
    tie = ge.MatchResult(None, ge.ResultReason.TIE, 200, (50, 50))
    win_a = ge.MatchResult(ge.Side.A, ge.ResultReason.KNOCKOUT, 40, (10, 0))
    script = iter([tie, win_a, [{"phase": "turn"}], win_a, win_a])

    async def fake(self, a, b, replay, seed):
        return next(script)

    monkeypatch.setattr(Event, "_match", fake)
    event.state.locked = {
        "x": {"kind": "folder", "path": "x"},
        "y": {"kind": "folder", "path": "y"},
    }

    async def scenario():
        return await event._series("x", "y", root / "bracket" / "s")

    series = asyncio.run(scenario())
    first = series["games"][0]
    assert len(first["attempts"]) == 2 and first["winner"] == "x"
    assert series["games"][1]["winner"] is None  # aborted: void, replayed
    assert series["winner"] in ("x", "y") and max(series["wins"].values()) == 2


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
        [sys.executable, "-m", "gladaitor_runner", "event", str(root), "final"],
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


@pytest.mark.parametrize("step", ["checkpoint", "final"])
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
