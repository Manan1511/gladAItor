"""Same seed and moves give byte-identical replays (plan section 8.4)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from gladaitor_engine import ReplayWriter, play_match, verify_replay
from gladaitor_engine.builtin_bots import RandomBot
from gladaitor_engine.replay import dumps

from .strategies import LOADOUT_SPECS


def replay_bytes(seed: int) -> bytes:
    spec_a = LOADOUT_SPECS[seed % len(LOADOUT_SPECS)]
    spec_b = LOADOUT_SPECS[(seed // len(LOADOUT_SPECS)) % len(LOADOUT_SPECS)]
    writer = ReplayWriter()
    play_match(
        RandomBot(seed, loadout=_lo(spec_a)),
        RandomBot(seed + 7, loadout=_lo(spec_b)),
        seed,
        replay=writer,
    )
    return dumps(writer.to_json()).encode("utf-8")


def _lo(spec: str) -> dict[str, str]:
    weapon, _, shield = spec.partition("+")
    return {"weapon": weapon, "shield": shield} if shield else {"weapon": weapon}


def test_same_seed_same_replay_over_300_seeds():
    checksums = []
    for seed in range(300):
        data = replay_bytes(seed)
        assert data == replay_bytes(seed), seed
        checksums.append(f"{seed} {hashlib.sha256(data).hexdigest()}\n")

    # CI compares the same UTF-8 JSON bytes across OS, Python and hash seeds.
    if manifest := os.environ.get("REPLAY_MANIFEST"):
        Path(manifest).write_text("".join(checksums), encoding="ascii", newline="\n")


def test_replays_verify():
    for seed in range(0, 300, 30):
        writer = ReplayWriter()
        play_match(RandomBot(seed), RandomBot(seed + 1), seed, replay=writer)
        assert verify_replay(writer.to_json()) is not None
