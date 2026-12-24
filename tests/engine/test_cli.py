"""The gladaitor command line (plan section 7.1)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from gladaitor_engine import load_replay
from gladaitor_engine.cli import EXIT_BOT_LOAD, EXIT_MISMATCH, EXIT_OK, EXIT_USAGE, main


def test_play_show_verify(tmp_path, capsys):
    out = tmp_path / "r.json.gz"
    assert main(["play", "random", "idle:axe", "--seed", "4", "--out", str(out)]) == EXIT_OK
    captured = capsys.readouterr()
    assert "no sandbox" in captured.err
    assert "'reason'" in captured.out
    assert main(["show", str(out), "--turn", "1", "--board"]) == EXIT_OK
    shown = capsys.readouterr().out
    assert "turn 1:" in shown and "turn 2:" not in shown and "result:" in shown
    assert main(["verify", str(out)]) == EXIT_OK
    assert capsys.readouterr().out.startswith("ok")


def test_verify_fails_on_a_tampered_replay(tmp_path, capsys):
    out = tmp_path / "r.json"
    main(["play", "random", "random", "--seed", "1", "--out", str(out), "--quiet"])
    doc = json.loads(out.read_text(encoding="utf-8"))
    doc["turns"][0]["moves"]["A"] = (
        {"type": "wait"} if doc["turns"][0]["moves"]["A"] != {"type": "wait"} else {"type": "guard"}
    )
    out.write_text(json.dumps(doc), encoding="utf-8")
    capsys.readouterr()
    assert main(["verify", str(out)]) == EXIT_MISMATCH
    assert capsys.readouterr().out.startswith("FAIL")


def test_play_with_custom_rules(tmp_path, capsys):
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps({"max_turns": 5}), encoding="utf-8")
    assert main(["play", "idle", "idle", "--rules", str(rules)]) == EXIT_OK
    assert "'turn': 5" in capsys.readouterr().out


@pytest.mark.parametrize("spec", ["unknown", "random:axe+parma", "random:bow"])
def test_bad_bots_exit_3(spec):
    assert main(["play", spec, "idle", "--quiet"]) == EXIT_BOT_LOAD


def test_missing_replay_is_a_usage_error(tmp_path):
    assert main(["show", str(tmp_path / "missing.json")]) == EXIT_USAGE


def test_bench_runs(capsys):
    assert main(["bench", "--matches", "2"]) == EXIT_OK
    assert "turns/s" in capsys.readouterr().out


def _finished_replay(tmp_path, name="good.json"):
    path = tmp_path / name
    assert main(["play", "random", "random", "--seed", "3", "--out", str(path), "--quiet"]) == 0
    return path


@pytest.mark.parametrize("seed", ["-1", str(2**63), "ten"])
def test_play_rejects_bad_seeds_without_a_traceback(seed, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["play", "idle", "idle", "--seed", seed])
    assert exc.value.code == EXIT_USAGE
    assert "--seed" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["{oops", '{"board_size": 12}', "[1]", '{"max_turns": "x"}'])
def test_play_reports_bad_rules_files(tmp_path, capsys, text):
    rules = tmp_path / "rules.json"
    rules.write_text(text, encoding="utf-8")
    assert main(["play", "idle", "idle", "--rules", str(rules), "--quiet"]) == EXIT_USAGE
    assert capsys.readouterr().err.splitlines()[-1].startswith("error:")


@pytest.mark.parametrize("args", [["--matches", "0"], ["--matches", "-3"], ["--seed", "-1"]])
def test_bench_rejects_bad_arguments(args):
    with pytest.raises(SystemExit) as exc:
        main(["bench", *args])
    assert exc.value.code == EXIT_USAGE


def test_bench_rejects_seeds_past_the_range(capsys):
    assert main(["bench", "--matches", "2", "--seed", str(2**63 - 1)]) == EXIT_USAGE
    assert "exceed" in capsys.readouterr().err


def test_verify_keeps_going_and_returns_the_worst_status(tmp_path, capsys):
    good = _finished_replay(tmp_path)
    corrupt = tmp_path / "bad.json.gz"
    corrupt.write_bytes(b"not gzip")
    overrun = tmp_path / "overrun.json"
    doc = json.loads(good.read_text(encoding="utf-8"))
    doc["turns"].append(doc["turns"][-1])
    overrun.write_text(json.dumps(doc), encoding="utf-8")
    capsys.readouterr()

    status = main(["verify", str(corrupt), str(tmp_path), str(overrun), str(good)])
    lines = capsys.readouterr().out.splitlines()
    assert status == EXIT_USAGE
    assert [line[:4] for line in lines] == ["FAIL", "FAIL", "FAIL", "ok  "]
    assert "after the match ended" in lines[2]
    assert main(["verify", str(overrun), str(good)]) == EXIT_MISMATCH


def test_verify_reports_invalid_embedded_rules(tmp_path, capsys):
    path = _finished_replay(tmp_path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["rules"]["board_size"] = 12
    path.write_text(json.dumps(doc), encoding="utf-8")
    capsys.readouterr()
    assert main(["verify", str(path)]) == EXIT_MISMATCH
    assert "rules are invalid" in capsys.readouterr().out


@pytest.mark.parametrize("text", ['{"schema_version": 1}', "[" * 100_000 + "]" * 100_000])
def test_show_reports_malformed_replays(tmp_path, capsys, text):
    path = tmp_path / "r.json"
    path.write_text(text, encoding="utf-8")
    assert main(["show", str(path)]) == EXIT_USAGE
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.startswith("error:")


def test_verify_continues_after_invalid_forfeit_side(tmp_path, capsys):
    good = Path(__file__).parent / "golden" / "forfeit.json.gz"
    doc = load_replay(good)
    doc["forfeit"]["sides"] = [{}]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(doc), encoding="utf-8")
    assert main(["verify", str(bad), str(good)]) == EXIT_MISMATCH
    assert "ok   " in capsys.readouterr().out


def test_json_integer_limit_is_a_clean_input_error(tmp_path, capsys):
    limit = sys.get_int_max_str_digits()
    if not limit:
        pytest.skip("interpreter integer digit limit disabled")
    bad = tmp_path / "bad.json"
    bad.write_text('{"seed":' + "9" * (limit + 1) + "}", encoding="utf-8")
    good = Path(__file__).parent / "golden" / "forfeit.json.gz"
    assert main(["verify", str(bad), str(good)]) == EXIT_USAGE
    assert "ok   " in capsys.readouterr().out
    assert main(["play", "idle", "idle", "--rules", str(bad)]) == EXIT_USAGE


def test_play_checks_the_output_path_before_playing(tmp_path, capsys, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("the match must not be played")

    monkeypatch.setattr("gladaitor_engine.cli.play_match", never)
    missing = tmp_path / "missing" / "r.json"
    assert main(["play", "idle", "idle", "--out", str(missing)]) == EXIT_USAGE
    assert "does not exist" in capsys.readouterr().err
    assert main(["play", "idle", "idle", "--out", str(tmp_path)]) == EXIT_USAGE
    assert "is a folder" in capsys.readouterr().err


def test_play_rejects_rules_beyond_the_limits(tmp_path, capsys):
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps({"max_turns": 10**9}), encoding="utf-8")
    assert main(["play", "idle", "idle", "--rules", str(rules), "--quiet"]) == EXIT_USAGE
    assert "max_turns" in capsys.readouterr().err
