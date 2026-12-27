"""Loading bots for local play: bot folders and the built-in bots.

A bot folder holds a ``main.py`` that defines (R30)::

    LOADOUT = {"weapon": "spear", "shield": "scutum"}

    def act(observation: dict) -> dict:
        return {"type": "wait"}

**Trusted code only.** Loading executes ``main.py`` in this process, with no sandbox, time
limit or memory limit. Person 3's runner is the only safe path for submitted bots.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import itertools
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from types import ModuleType
from typing import Final

from .builtin_bots import IdleBot, RandomBot
from .errors import BotLoadError, InvalidLoadoutError
from .match import Bot, _describe
from .types import JSONObject, JSONValue, parse_loadout

BOT_ENTRY: Final = "main.py"
BUILTIN_BOTS: Final = ("random", "idle")
_DEFAULT_LOADOUT: Final[Mapping[str, JSONValue]] = {"weapon": "gladius", "shield": "parma"}
_MODULE_SUFFIXES: Final = tuple(importlib.machinery.all_suffixes())
"""Source, bytecode and compiled-extension suffixes: every file ``import`` can load."""
_module_ids = itertools.count()
_import_lock = RLock()


@dataclass(frozen=True, slots=True)
class FolderBot:
    """A bot loaded from a folder: its ``LOADOUT`` and its module-level ``act``."""

    name: str
    loadout: Mapping[str, JSONValue]
    _act: Callable[[JSONObject], object]

    def act(self, observation: JSONObject) -> object:
        """Delegate to the bot's ``act`` function."""
        return self._act(observation)


def _import_roots(folder: Path) -> set[str]:
    """Top-level names an ``import`` could resolve inside ``folder``.

    That is every importable file (``helper.py``, ``fast.pyd``, ``fast.cpython-311.so``) and
    every directory, because a directory without ``__init__.py`` still imports as a
    namespace package.
    """
    roots: set[str] = set()
    for path in folder.iterdir():
        if path.is_dir():
            name = path.name
        else:
            suffix = next((s for s in _MODULE_SUFFIXES if path.name.endswith(s)), None)
            if suffix is None:
                continue
            # ``fast.cpython-311-x86_64-linux-gnu.so`` imports as ``fast``.
            name = path.name[: -len(suffix)].partition(".")[0]
        if name.isidentifier():
            roots.add(name)
    return roots


@contextmanager
def _importable_from(folder: Path) -> Iterator[None]:
    """Temporarily isolate sibling imports, including cached package submodules."""
    roots = _import_roots(folder)

    def local_names() -> list[str]:
        return [name for name in tuple(sys.modules) if name.partition(".")[0] in roots]

    # These interpreter-wide changes must not overlap another folder load.
    with _import_lock:
        # Path finders cache directory listings; without this a namespace package could
        # still resolve to the previous bot's folder. Invalidate before the folder joins
        # sys.path: invalidate_caches() can import standard-library modules lazily
        # (importlib.metadata pulls in tempfile, which imports random), and those must not
        # resolve to the bot's siblings.
        importlib.invalidate_caches()
        saved = {name: sys.modules.pop(name) for name in local_names()}
        sys.path.insert(0, str(folder))
        try:
            yield
        finally:
            sys.path.remove(str(folder))
            for name in local_names():
                del sys.modules[name]
            sys.modules.update(saved)
            importlib.invalidate_caches()


def _execute(entry: Path) -> ModuleType:
    # A unique module name, so two bots never share a module object or a cache entry.
    name = f"_gladaitor_bot_{next(_module_ids)}"
    spec = importlib.util.spec_from_file_location(name, entry)
    if spec is None or spec.loader is None:
        raise BotLoadError(f"{entry} cannot be loaded as a Python module")
    module = importlib.util.module_from_spec(spec)
    with _importable_from(entry.parent):
        # Dataclasses resolve postponed annotations through the defining module.
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except (Exception, SystemExit) as exc:
            raise BotLoadError(
                f"{entry} failed to import: {type(exc).__name__}: {_describe(exc, str)}"
            ) from exc
        finally:
            sys.modules.pop(name, None)
    return module


def load_bot(path: str | Path) -> FolderBot:
    """Load a bot folder (or its ``main.py`` directly).

    Helper modules beside ``main.py`` can be imported at the top of ``main.py``. They are
    looked up only while ``main.py`` runs, so ``act`` should not import them lazily.

    Raises:
        BotLoadError: If there is no ``main.py``, it fails to import, ``LOADOUT`` is missing
            or invalid, or ``act`` is missing or not callable.
    """
    target = Path(path)
    entry = target / BOT_ENTRY if target.is_dir() else target
    if not entry.is_file():
        raise BotLoadError(f"no {BOT_ENTRY} found at {target}")
    module = _execute(entry.resolve())

    loadout = getattr(module, "LOADOUT", None)
    if not isinstance(loadout, dict):
        raise BotLoadError(f"{entry} must define LOADOUT as a dict")
    try:
        parse_loadout(loadout)
    except InvalidLoadoutError as exc:
        raise BotLoadError(f"{entry}: {exc}") from exc
    act = getattr(module, "act", None)
    if not callable(act):
        raise BotLoadError(f"{entry} must define a callable act(observation)")
    name = (target if target.is_dir() else target.parent).name
    return FolderBot(name, dict(loadout), act)


def resolve_bot(spec: str, seed: int) -> Bot:
    """Turn a command-line bot argument into a bot.

    ``spec`` is a bot folder path, or a built-in name with an optional loadout:
    ``random``, ``idle:axe``, ``random:spear+scutum``. ``seed`` seeds ``random``. A folder
    named like a built-in must be written as a path (``./random``).

    Raises:
        BotLoadError: If ``spec`` is neither a loadable folder nor a valid built-in, or is
            ambiguous between the two.
    """
    name, colon, gear = spec.partition(":")
    if name not in BUILTIN_BOTS:
        if Path(spec).exists():
            return load_bot(spec)
        raise BotLoadError(f"unknown bot {spec!r}: give a bot folder or one of {BUILTIN_BOTS}")
    if Path(spec).exists():
        raise BotLoadError(
            f"{spec!r} is a built-in bot and a path here: write ./{spec} for the path"
        )
    loadout: Mapping[str, JSONValue] = _DEFAULT_LOADOUT
    if colon:
        weapon, plus, shield = gear.partition("+")
        if plus and not shield:
            raise BotLoadError(f"bot {spec!r}: nothing after '+' (name a shield or drop the '+')")
        loadout = {"weapon": weapon, "shield": shield} if shield else {"weapon": weapon}
        try:
            parse_loadout(dict(loadout))
        except InvalidLoadoutError as exc:
            raise BotLoadError(f"bot {spec!r}: {exc}") from exc
    if name == "random":
        return RandomBot(seed=seed, loadout=dict(loadout))
    return IdleBot(loadout=dict(loadout))
