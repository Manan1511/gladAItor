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


def test_folder_helpers_are_private_even_with_cached_names(tmp_path, monkeypatch):
    from types import ModuleType

    original = ModuleType("strategy")
    monkeypatch.setitem(sys.modules, "strategy", original)
    bots = []
    for action in ("attack", "wait"):
        folder = tmp_path / action
        folder.mkdir()
        (folder / "strategy.py").write_text(f"choice = {action!r}", encoding="utf8")
        (folder / "main.py").write_text(
            "import strategy\nLOADOUT = {'weapon':'axe'}\n"
            "def act(obs): return {'type': strategy.choice}\n",
            encoding="utf8",
        )
        bots.append(load_bot(folder))
        assert sys.modules["strategy"] is original
    assert [bot.act({}) for bot in bots] == [{"type": "attack"}, {"type": "wait"}]


def test_dataclass_with_postponed_annotations(tmp_path):
    (tmp_path / "main.py").write_text(
        "from __future__ import annotations\nfrom dataclasses import dataclass\n"
        "@dataclass\nclass Config:\n    choice: str = 'wait'\n"
        "LOADOUT = {'weapon':'axe'}\ndef act(obs): return {'type': Config().choice}\n",
        encoding="utf8",
    )
    assert load_bot(tmp_path).act({}) == {"type": "wait"}


def test_failed_import_cleans_up_package_and_entry(tmp_path):
    package = tmp_path / "bot_helpers"
    package.mkdir()
    (package / "__init__.py").write_text("from . import nested", encoding="utf8")
    (package / "nested.py").touch()
    (tmp_path / "main.py").write_text(
        "import bot_helpers\nraise RuntimeError('oops')", encoding="utf8"
    )
    before = set(sys.modules)
    with pytest.raises(BotLoadError, match="oops"):
        load_bot(tmp_path)
    assert not any(
        name.startswith(("bot_helpers", "_gladaitor_bot_")) for name in set(sys.modules) - before
    )
    assert str(tmp_path) not in sys.path


def _write_bot(folder: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return folder


def test_namespace_package_helpers_stay_private(tmp_path):
    # ``utils/`` has no __init__.py, so it imports as a namespace package.
    bots = [
        load_bot(
            _write_bot(
                tmp_path / choice,
                {
                    "utils/strategy.py": f"CHOICE = {choice!r}\n",
                    "main.py": "from utils import strategy\nLOADOUT = {'weapon': 'axe'}\n"
                    "def act(o):\n    return {'type': strategy.CHOICE}\n",
                },
            )
        )
        for choice in ("attack", "guard")
    ]
    assert [bot.act({}) for bot in bots] == [{"type": "attack"}, {"type": "guard"}]
    assert not any(name == "utils" or name.startswith("utils.") for name in sys.modules)


def test_siblings_shadowing_the_standard_library_are_restored(tmp_path):
    import json
    import random

    bot = load_bot(
        _write_bot(
            tmp_path / "shadow",
            {
                "random.py": "VALUE = 'mine'\n",
                "main.py": "import random\nLOADOUT = {'weapon': 'axe'}\n"
                "def act(o):\n    return {'type': 'wait', 'v': random.VALUE}\n",
            },
        )
    )
    assert bot.act({})["v"] == "mine"
    assert sys.modules["random"] is random and sys.modules["json"] is json


def test_standard_library_siblings_load_in_a_fresh_interpreter(tmp_path):
    # A warm test process has already imported what importlib.invalidate_caches() pulls in
    # lazily, so only a fresh interpreter shows a sibling shadowing those imports.
    import subprocess

    folder = _write_bot(
        tmp_path / "fresh",
        {
            "random.py": "local = 1\n",
            "main.py": "LOADOUT = {'weapon': 'axe'}\ndef act(o):\n    return {'type': 'wait'}\n",
        },
    )
    code = "import sys, gladaitor_engine as ge; print(ge.load_bot(sys.argv[1]).name)"
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, str(folder)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "fresh"


def test_import_roots_cover_compiled_and_bytecode_siblings(tmp_path):
    from importlib.machinery import EXTENSION_SUFFIXES

    from gladaitor_engine.loader import _import_roots

    # The platform's own compiled suffixes, e.g. ``.cp311-win_amd64.pyd`` or
    # ``.cpython-311-x86_64-linux-gnu.so``; a foreign one is not importable here.
    native = [f"native{i}{suffix}" for i, suffix in enumerate(EXTENSION_SUFFIXES)]
    for name in (*native, "cached.pyc", "plain.py"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "notes.txt").write_text("", encoding="utf-8")
    (tmp_path / "not-an-identifier").mkdir()
    expected = {f"native{i}" for i in range(len(EXTENSION_SUFFIXES))}
    assert _import_roots(tmp_path) >= {*expected, "cached", "plain", "pkg"}
    assert "notes" not in _import_roots(tmp_path)
    assert "not-an-identifier" not in _import_roots(tmp_path)


def test_folder_named_like_a_builtin_is_ambiguous(tmp_path, monkeypatch):
    _write_bot(
        tmp_path / "random",
        {"main.py": "LOADOUT = {'weapon': 'axe'}\ndef act(o):\n    return {'type': 'guard'}\n"},
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(BotLoadError, match=r"write \./random"):
        resolve_bot("random", 1)
    assert resolve_bot("./random", 1).loadout == {"weapon": "axe"}


@pytest.mark.parametrize("spec", ["random:", "idle:", "random:spear+", "idle:+parma"])
def test_empty_builtin_loadout_parts_are_rejected(spec):
    with pytest.raises(BotLoadError):
        resolve_bot(spec, 1)


def test_import_exit_is_a_load_error(tmp_path):
    (tmp_path / "main.py").write_text("raise SystemExit(0)", encoding="utf-8")
    with pytest.raises(BotLoadError, match="SystemExit"):
        load_bot(tmp_path)
    assert str(tmp_path) not in sys.path
