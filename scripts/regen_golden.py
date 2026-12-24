"""Regenerate the golden replays in tests/engine/golden/ (plan section 8.4).

A changed golden replay is the signal that game behaviour changed. Only run this when a change
is intended, and say why in the PR.

    uv run python scripts/regen_golden.py          # rewrite files whose content changed
    uv run python scripts/regen_golden.py --check  # exit 1 if any file would change

A file is rewritten only if its uncompressed JSON bytes differ. Gzip bytes can vary between zlib
builds, so an unchanged replay is never rewritten just because it compresses differently.
"""

from __future__ import annotations

import argparse
import gzip
import random
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gladaitor_engine import (
    ALL_ACTIONS,
    Bot,
    JSONObject,
    ReplayWriter,
    Side,
    forfeit,
    new_match,
    observation,
    parse_loadout,
    play_match,
    save_replay,
    step,
)
from gladaitor_engine.builtin_bots import RandomBot
from gladaitor_engine.match import ask_bot
from gladaitor_engine.replay import dumps

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "tests" / "engine" / "golden"


def _loadout(spec: str) -> dict[str, str]:
    weapon, _, shield = spec.partition("+")
    return {"weapon": weapon, "shield": shield} if shield else {"weapon": weapon}


class HostileBot:
    """Mostly random legal moves, plus not-legal-now actions, malformed output and crashes.

    It exercises illegal_action events and replay notes.
    """

    def __init__(self, seed: int, spec: str) -> None:
        self.loadout = _loadout(spec)
        self._rng = random.Random(seed)

    def act(self, obs: dict[str, object]) -> object:
        roll = self._rng.random()
        if roll < 0.05:
            return {"type": "dance"}
        if roll < 0.08:
            raise RuntimeError("hostile bot crashed on purpose")
        if roll < 0.3:
            return self._rng.choice(ALL_ACTIONS).to_json()
        moves = obs["legal_moves"]
        assert isinstance(moves, list)
        return self._rng.choice(moves)


@dataclass(frozen=True)
class Case:
    """One golden replay."""

    name: str
    seed: int
    spec_a: str
    spec_b: str
    make_bot: Callable[[int, str], Bot] = lambda seed, spec: RandomBot(seed, _loadout(spec))
    forfeit_after: int | None = None  # play this many turns, then B forfeits


CASES = (
    Case("gladius-v-gladius", 101, "gladius+parma", "gladius+scutum"),
    Case("gladius-v-spear", 102, "gladius+scutum", "spear+parma"),
    Case("gladius-v-axe", 103, "gladius+parma", "axe"),
    Case("spear-v-gladius", 104, "spear+scutum", "gladius+parma"),
    Case("spear-v-spear", 105, "spear+parma", "spear+scutum"),
    Case("spear-v-axe", 106, "spear+scutum", "axe"),
    Case("axe-v-gladius", 107, "axe", "gladius+scutum"),
    Case("axe-v-spear", 108, "axe", "spear+parma"),
    Case("axe-v-axe", 109, "axe", "axe"),
    Case("hostile-bots", 110, "gladius+parma", "spear+scutum", HostileBot),
    Case("forfeit", 111, "spear+parma", "axe", HostileBot, forfeit_after=25),
)


def build(case: Case) -> JSONObject:
    """Play ``case`` and return its replay document."""
    bot_a = case.make_bot(2 * case.seed, case.spec_a)
    bot_b = case.make_bot(2 * case.seed + 1, case.spec_b)
    writer = ReplayWriter({"golden": case.name, "bot_a": case.spec_a, "bot_b": case.spec_b})
    if case.forfeit_after is None:
        play_match(bot_a, bot_b, case.seed, replay=writer)
        return writer.to_json()

    state = new_match(
        parse_loadout(dict(bot_a.loadout)), parse_loadout(dict(bot_b.loadout)), case.seed
    )
    writer.start(state)
    for _ in range(case.forfeit_after):
        move_a, note_a = ask_bot(bot_a, observation(state, Side.A))
        move_b, note_b = ask_bot(bot_b, observation(state, Side.B))
        stepped = step(state, move_a, move_b)
        notes = {s: n for s, n in ((Side.A, note_a), (Side.B, note_b)) if n["status"] != "ok"}
        writer.record_turn((move_a, move_b), stepped, notes)
        state = stepped.state
        if state.outcome is not None:
            raise SystemExit(f"{case.name}: match ended before the forfeit; pick another seed")
    state = forfeit(state, [Side.B], "3_crashes")
    writer.record_forfeit(state, [Side.B], "3_crashes")
    writer.finish(state)
    return writer.to_json()


def _current(path: Path) -> bytes | None:
    if not path.exists():
        return None
    return gzip.decompress(path.read_bytes())


def main() -> int:
    """Regenerate (or check) every golden replay. Returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only report what would change")
    args = parser.parse_args()

    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    expected = {f"{case.name}.json.gz" for case in CASES}
    changed = []
    for case in CASES:
        path = GOLDEN_DIR / f"{case.name}.json.gz"
        doc = build(case)
        if _current(path) != dumps(doc).encode("utf-8"):
            changed.append(path.name)
            if not args.check:
                save_replay(doc, path)
    stale = sorted(p.name for p in GOLDEN_DIR.glob("*.json.gz") if p.name not in expected)

    for name in changed:
        print(f"{'would change' if args.check else 'rewrote'}: {name}")
    for name in stale:
        print(f"not produced by any case (delete it if intended): {name}")
    if not changed and not stale:
        print(f"all {len(CASES)} golden replays are up to date")
    return 1 if args.check and (changed or stale) else 0


if __name__ == "__main__":
    sys.exit(main())
