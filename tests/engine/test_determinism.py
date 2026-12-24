"""Same seed and moves give byte-identical replays (plan section 8.4)."""

from __future__ import annotations

from gladaitor_engine import ReplayWriter, play_match, verify_replay
from gladaitor_engine.builtin_bots import RandomBot
from gladaitor_engine.replay import dumps

from .strategies import LOADOUT_SPECS


def replay_bytes(seed: int) -> str:
    spec_a = LOADOUT_SPECS[seed % len(LOADOUT_SPECS)]
    spec_b = LOADOUT_SPECS[(seed // len(LOADOUT_SPECS)) % len(LOADOUT_SPECS)]
    writer = ReplayWriter()
    play_match(
        RandomBot(seed, loadout=_lo(spec_a)),
        RandomBot(seed + 7, loadout=_lo(spec_b)),
        seed,
        replay=writer,
    )
    doc = writer.to_json()
    doc.pop("meta")
    return dumps(doc)


def _lo(spec: str) -> dict[str, str]:
    weapon, _, shield = spec.partition("+")
    return {"weapon": weapon, "shield": shield} if shield else {"weapon": weapon}


def test_same_seed_same_replay_over_300_seeds():
    for seed in range(300):
        assert replay_bytes(seed) == replay_bytes(seed), seed


def test_replays_verify():
    for seed in range(0, 300, 30):
        writer = ReplayWriter()
        play_match(RandomBot(seed), RandomBot(seed + 1), seed, replay=writer)
        assert verify_replay(writer.to_json()) is not None
