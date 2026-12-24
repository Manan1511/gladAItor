"""The gladaitor command line (plan section 7.1)."""

from __future__ import annotations

import json

import pytest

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
