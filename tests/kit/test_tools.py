"""Kit tools: the opponent model, recorded data, the balance tool, Gymnasium and the CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import gladaitor_engine as ge
from gladaitor_kit import balance, dataset
from gladaitor_kit.cli import EXIT_CHECK_FAILED, EXIT_OK, EXIT_USAGE, TEMPLATES, main
from gladaitor_kit.oppmodel import (
    ACTION_KEYS,
    FEATURE_COUNT,
    OpponentModel,
    action_index,
    features,
    pretrained,
    train,
)

GLADIUS = ge.parse_loadout({"weapon": "gladius", "shield": "parma"})


# ---------------------------------------------------------------- opponent model


def test_features_have_a_fixed_bounded_length():
    state = ge.new_match(GLADIUS, ge.parse_loadout({"weapon": "axe"}), 1)
    for side in ge.Side:
        vector = features(ge.observation(state, side))
        assert len(vector) == FEATURE_COUNT
        assert all(-2 <= v <= 2 for v in vector)


def test_action_index_round_trips_every_action():
    assert [action_index(a.to_json()) for a in ge.ALL_ACTIONS] == list(range(len(ACTION_KEYS)))
    assert action_index(None) == action_index({"type": "nonsense"}) == ACTION_KEYS.index("wait")


def test_pretrained_model_predicts_a_distribution_and_is_small():
    model = pretrained()
    obs = ge.observation(ge.new_match(GLADIUS, GLADIUS, 2), ge.Side.A)
    probs = model.predict(obs)
    assert len(probs) == len(ACTION_KEYS)
    assert sum(probs) == pytest.approx(1)
    data = Path(__file__).parents[2] / "kit/src/gladaitor_kit/data/oppmodel.json"
    assert data.stat().st_size < 1_000_000


def test_training_learns_a_constant_habit_and_saves(tmp_path):
    x = [0.0] * FEATURE_COUNT
    samples = [(x, 4)] * 200
    model, report = train(samples, hidden=4, epochs=3, rate=0.1, seed=1)
    assert report["validation_accuracy"] == 1.0
    assert model.predict(ge.observation(ge.new_match(GLADIUS, GLADIUS, 1), ge.Side.A))
    path = tmp_path / "m.json"
    model.save(path)
    again = OpponentModel.load(path)
    assert again.accuracy(samples) == 1.0
    tuned, _ = train(samples, epochs=1, start=again, validation=0.0)
    assert tuned is again
    with pytest.raises(ValueError, match="no training samples"):
        train([])


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(format="other"),
        lambda d: d.update(b1="x"),
        lambda d: d.update(w1=[[float("nan")]]),
        lambda d: d.update(w2=[]),
        lambda d: d.update(w1=d["w1"][:-1]),
    ],
)
def test_model_loader_rejects_bad_files(mutate):
    raw = OpponentModel.fresh(hidden=3).to_json()
    mutate(raw)
    with pytest.raises(ValueError):
        OpponentModel.from_json(raw)


# ---------------------------------------------------------------- dataset


def test_record_then_load_samples(tmp_path):
    paths = dataset.record(tmp_path / "games", games=3, seed=5, workers=1)
    assert len(paths) == 3 and all(p.exists() for p in paths)
    samples = dataset.load_samples([tmp_path / "games"])
    replays = [ge.load_replay(p) for p in paths]
    turns = sum(len(r["turns"]) for r in replays)  # type: ignore[arg-type]
    assert len(samples) == 2 * turns
    assert all(len(x) == FEATURE_COUNT and 0 <= y < len(ACTION_KEYS) for x, y in samples)
    # Recording is fixed by seed: a second run writes identical replays.
    again = dataset.record(tmp_path / "again", games=3, seed=5, workers=1)
    assert [p.read_bytes() for p in again] == [p.read_bytes() for p in paths]


def test_samples_label_the_enemy_move():
    writer = ge.ReplayWriter()
    ge.play_match(ge.load_bot("bots/simple"), ge.load_bot("bots/random_bot"), 1, replay=writer)
    replay = writer.to_json()
    first = list(dataset.samples_from_replay(replay))[:2]
    moves = replay["turns"][0]["moves"]  # type: ignore[index]
    assert first[0][1] == action_index(moves["B"])
    assert first[1][1] == action_index(moves["A"])


def test_schedule_cycles_pairs_and_league_entrants_build():
    games = dataset.schedule(4, seed=0, entrants=("plain", "careful-4"))
    assert [(g.a, g.b) for g in games] == [("plain", "careful-4"), ("careful-4", "plain")] * 2
    assert dataset.league_entrant("careful-4", 0).loadout == {"weapon": "axe"}
    assert dataset.replay_files([Path("nowhere.json.gz")]) == [Path("nowhere.json.gz")]


# ---------------------------------------------------------------- balance tool


def test_balance_schedule_covers_loadouts_and_trick_bots():
    jobs = balance.schedule(1, seed=0)
    pairs = {(g.a, g.b) for g in jobs if "trick:" not in g.a + g.b}
    assert len(pairs) == 25
    tricks = [g for g in jobs if "trick:" in g.a + g.b]
    assert len(tricks) == 4 * len(balance.TRICK_BOTS)
    assert sum("hybrid:" in g.a + g.b for g in tricks) == 2 * len(balance.TRICK_BOTS)
    assert len({g.seed for g in jobs}) == len(jobs)


def _outcome(a, b, winner, gifts=(), turn=100):
    return balance.Outcome(balance.Game(a, b, 0), winner, turn, "knockout", tuple(gifts))


def test_summarise_computes_every_number():
    outcomes = []
    for i in range(5):
        for j in range(5):
            outcomes.append(_outcome(str(i), str(j), "A" if i == 0 and j else None))
    outcomes.append(_outcome("trick:turtle", "1", "B", [("A", "bread")]))
    outcomes.append(_outcome("2", "trick:turtle", "B", [("B", "helmet"), ("A", "laurel")]))
    outcomes.append(_outcome("hybrid:3", "trick:kiter", "B"))
    outcomes.append(_outcome("trick:kiter", "hybrid:0", "B"))
    report = balance.summarise(outcomes)
    assert report.numbers["pair:gladius+parma"] > 50
    assert report.numbers["dominant_picks"] == 1 and not report.checks["dominant_picks"]
    assert report.numbers["trick:turtle"] == 50.0 and "trick:turtle" not in report.checks
    assert report.numbers["trick_vs_hybrid:kiter"] == 50.0
    assert not report.checks["trick_vs_hybrid:kiter"]
    assert report.numbers["gift:bread"] == -50 and report.numbers["gift:helmet"] == 50
    assert report.matchups["gladius+parma"]["axe"] == 75  # a win as A, a tie as B
    assert report.match_length["median"] == 100
    assert not report.passed
    text = report.to_markdown()
    assert "TARGETS MISSED" in text and "| gladius+parma |" in text
    assert json.loads(balance.dumps(report))["passed"] is False


def test_balance_play_runs_a_real_game():
    outcome = balance.play(balance.Game("trick:turtle", "4", 3))
    assert outcome.turn > 0 and outcome.reason
    assert balance.play(balance.Game("hybrid:1", "trick:runner", 4)).turn > 0


def test_balance_run_in_process(monkeypatch):
    monkeypatch.setattr(balance, "schedule", lambda g, s: [balance.Game("trick:plain", "0", 1)])
    report = balance.run(1, workers=1)
    assert report.games == 1


def test_balance_plays_and_reports_other_rules():
    rules = ge.Rules(brace_damage=3)
    outcome = balance.play(balance.Game("0", "4", 5), rules)  # the careful bot looks ahead
    assert outcome.turn > 0
    report = balance.summarise([outcome], rules)
    assert report.changed_rules == {"brace_damage": 3}
    assert report.to_json()["rules_hash"] == ge.rules_hash(rules)
    assert "`brace_damage` = 3" in report.to_markdown()
    assert balance.summarise([outcome]).changed_rules == {}


# ---------------------------------------------------------------- Gymnasium wrapper


def test_gym_env_plays_a_full_episode():
    pytest.importorskip("gymnasium")
    from gymnasium.utils.env_checker import check_env

    from gladaitor_kit.env import GladaitorEnv
    from gladaitor_kit.house import HouseBot

    env = GladaitorEnv(lambda: HouseBot("plain"), side="B", render_mode="ansi")
    check_env(env, skip_render_check=True)
    obs, info = env.reset(seed=3)
    assert obs.shape == (FEATURE_COUNT,) and info["action_mask"].sum() > 0
    total, done = 0.0, False
    while not done:
        action = int(info["action_mask"].argmax())
        obs, reward, done, truncated, info = env.step(action)
        total += reward
        assert not truncated
    assert env.state is not None and env.state.outcome is not None
    assert "turn" in env.render()
    with pytest.raises(RuntimeError, match="match is over"):
        env.step(0)
    with pytest.raises(ValueError):
        GladaitorEnv(render_mode="human")
    fresh = GladaitorEnv()
    with pytest.raises(RuntimeError, match="reset"):
        fresh.step(0)
    fresh.reset()
    with pytest.raises(ValueError, match="action must be"):
        fresh.step(99)
    assert fresh.render() is None


# ---------------------------------------------------------------- command line


@pytest.mark.parametrize("template", sorted(TEMPLATES))
def test_cli_new_creates_a_loadable_bot(tmp_path, template, capsys):
    folder = tmp_path / template
    assert main(["new", str(folder), "--template", template]) == EXIT_OK
    assert ge.play_match(ge.load_bot(folder), ge.load_bot("bots/random_bot"), 1).turn > 0
    assert main(["new", str(folder)]) == EXIT_USAGE
    assert "already exists" in capsys.readouterr().err


def test_cli_house_list_record_and_train(tmp_path, capsys):
    assert main(["house", str(tmp_path / "h"), "--style", "plain"]) == EXIT_OK
    assert (tmp_path / "h/plain/main.py").exists()
    assert main(["list"]) == EXIT_OK
    assert "champion" in capsys.readouterr().out
    assert main(["record", str(tmp_path / "r"), "--games", "2", "--workers", "1"]) == EXIT_OK
    out = tmp_path / "model.json"
    args = ["train", str(tmp_path / "r"), "--out", str(out), "--epochs", "1", "--hidden", "4"]
    assert main(args) == EXIT_OK
    assert main([*args, "--from", str(out)]) == EXIT_OK
    assert main([*args, "--from", "pretrained"]) == EXIT_OK
    assert OpponentModel.load(out)
    assert main(["train", str(tmp_path / "missing.json.gz"), "--out", str(out)]) == EXIT_USAGE


def test_cli_balance_writes_reports_and_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(balance, "schedule", lambda g, s: [balance.Game("trick:turtle", "0", 1)])
    js, md = tmp_path / "new" / "b.json", tmp_path / "other" / "b.md"
    argv = ["balance", "--workers", "1", "--json", str(js), "--markdown", str(md)]
    assert main(argv) == EXIT_OK
    assert json.loads(js.read_text())["games"] == 1 and md.read_text().startswith("Balance")
    assert main([*argv, "--check"]) == EXIT_CHECK_FAILED


def test_cli_balance_takes_rules_from_a_file_and_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(balance, "schedule", lambda g, s: [balance.Game("trick:turtle", "0", 1)])
    rules_file, js = tmp_path / "rules.json", tmp_path / "b.json"
    rules_file.write_text('{"brace_damage": 4}')
    argv = ["balance", "--workers", "1", "--rules", str(rules_file), "--json", str(js)]
    assert main([*argv, "--set", "fire_ring_interval=12"]) == EXIT_OK
    changed = json.loads(js.read_text())["changed_rules"]
    assert changed == {"brace_damage": 4, "fire_ring_interval": 12}
    for bad in ("brace_damage", "brace_damage=six", "no_such_rule=1", "brace_damage=-1"):
        assert main(["balance", "--workers", "1", "--set", bad]) == EXIT_USAGE
    rules_file.write_text("[1]")
    assert main(argv) == EXIT_USAGE
    assert "JSON object" in capsys.readouterr().err


def test_cli_rejects_bad_numbers(capsys):
    with pytest.raises(SystemExit):
        main(["record", "x", "--games", "0"])
    with pytest.raises(SystemExit):
        main(["balance", "--seed", "-1"])
    assert "must be" in capsys.readouterr().err
