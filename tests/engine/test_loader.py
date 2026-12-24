"""Bot folders and built-in bot names (loader.py, rule R30)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from gladaitor_engine import BotLoadError, load_bot, play_match
from gladaitor_engine.builtin_bots import IdleBot, RandomBot
from gladaitor_engine.cli import EXIT_BOT_LOAD, EXIT_OK, main
from gladaitor_engine.loader import resolve_bot

BOTS = Path(__file__).parent / "fixtures" / "bots"


def test_loads_a_folder_with_helper_imports():
    bot = load_bot(BOTS / "spear_bot")
    assert bot.name == "spear_bot"
    assert bot.loadout == {"weapon": "spear", "shield": "scutum"}
    assert play_match(bot, IdleBot(), 1).turn >= 1
    assert str(BOTS / "spear_bot") not in sys.path  # the import path is not left behind


def test_loads_main_py_directly_and_twice_independently():
    first, second = load_bot(BOTS / "spear_bot" / "main.py"), load_bot(BOTS / "spear_bot")
    assert first.name == second.name == "spear_bot"
    assert first._act is not second._act


@pytest.mark.parametrize(
    ("folder", "message"),
    [
        ("no_act", "callable act"),
        ("not_callable", "callable act"),
        ("bad_loadout", "two-handed"),
        ("broken_import", "failed to import: ImportError"),
        ("does_not_exist", "no main.py"),
    ],
)
def test_bad_folders_raise_bot_load_error(folder, message):
    with pytest.raises(BotLoadError, match=message):
        load_bot(BOTS / folder)


def test_missing_loadout(tmp_path):
    (tmp_path / "main.py").write_text("def act(o):\n    return {'type': 'wait'}\n", "utf-8")
    with pytest.raises(BotLoadError, match="LOADOUT"):
        load_bot(tmp_path)


def test_resolve_builtins_and_folders():
    assert isinstance(resolve_bot("random:axe", 1), RandomBot)
    assert resolve_bot("idle:spear+parma", 1).loadout == {"weapon": "spear", "shield": "parma"}
    assert resolve_bot(str(BOTS / "spear_bot"), 1).loadout["weapon"] == "spear"
    with pytest.raises(BotLoadError, match="unknown bot"):
        resolve_bot("nobody", 1)
    with pytest.raises(BotLoadError):
        resolve_bot("random:axe+parma", 1)


def test_cli_plays_bot_folders(capsys):
    assert main(["play", str(BOTS / "spear_bot"), "random", "--quiet"]) == EXIT_OK
    assert main(["play", str(BOTS / "broken_import"), "random"]) == EXIT_BOT_LOAD
    assert "failed to import" in capsys.readouterr().err
