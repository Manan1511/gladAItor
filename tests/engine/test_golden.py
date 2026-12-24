"""Golden replays: committed matches the engine must reproduce exactly (plan section 8.4).

CI runs this on Linux and Windows, so it also proves replays are identical across platforms.
If a test here fails, game behaviour changed: fix the engine, or, if the change is intended,
run ``uv run python scripts/regen_golden.py`` and explain why in the PR.
"""

from __future__ import annotations

import gzip
import itertools
from pathlib import Path

import pytest

from gladaitor_engine import load_replay, verify_replay
from gladaitor_engine.replay import dumps

GOLDEN = sorted((Path(__file__).parent / "golden").glob("*.json.gz"))


def test_golden_set_covers_every_weapon_pairing():
    pairings = set()
    for path in GOLDEN:
        loadouts = load_replay(path)["loadouts"]
        pairings.add((loadouts["A"]["weapon"], loadouts["B"]["weapon"]))
    assert set(itertools.product(("gladius", "spear", "axe"), repeat=2)) <= pairings


@pytest.mark.parametrize("path", GOLDEN, ids=lambda p: p.name.removesuffix(".json.gz"))
def test_golden_replay_verifies_and_matches_the_schema(path, validate):
    doc = load_replay(path)
    validate("replay", doc)
    assert verify_replay(doc).to_json() == doc["result"]
    # The canonical encoding is stable too: re-serialising gives the stored text exactly.
    assert dumps(doc) == gzip.decompress(path.read_bytes()).decode("utf-8")


def test_golden_set_exercises_notes_illegal_actions_and_forfeit():
    docs = [load_replay(p) for p in GOLDEN]
    turns = [t for d in docs for t in d["turns"]]
    assert any("notes" in t for t in turns)
    assert any(e["kind"] == "illegal_action" for t in turns for e in t["events"])
    assert any("forfeit" in d for d in docs)
