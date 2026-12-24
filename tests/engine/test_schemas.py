"""Everything the engine and the stub emit validates against schemas/ (plan section 8.6)."""

from __future__ import annotations

import pytest
from jsonschema import ValidationError

from gladaitor_engine import (
    ALL_ACTIONS,
    GiftKind,
    IncomingGift,
    Pos,
    ReplayWriter,
    Side,
    forfeit,
    observation,
    play_match,
    stub,
)
from gladaitor_engine.builtin_bots import IdleBot, RandomBot

from .builders import gift, glad, make_state
from .strategies import LOADOUT_SPECS


@pytest.mark.parametrize("action", ALL_ACTIONS)
def test_action_schema_accepts_every_action(validate, action):
    validate("action", action.to_json())


@pytest.mark.parametrize("raw", [{"type": "move"}, {"type": "wait", "dir": "N"}, {"type": "x"}])
def test_action_schema_rejects_malformed(validate, raw):
    with pytest.raises(ValidationError):
        validate("action", raw)


@pytest.mark.parametrize("spec", LOADOUT_SPECS)
def test_loadout_schema(validate, spec):
    weapon, _, shield = spec.partition("+")
    validate("loadout", {"weapon": weapon, "shield": shield} if shield else {"weapon": weapon})


def test_loadout_schema_rejects_axe_with_shield(validate):
    with pytest.raises(ValidationError):
        validate("loadout", {"weapon": "axe", "shield": "parma"})


def test_observation_schema_with_both_gift_slots(validate):
    s = make_state(
        a=glad(at=(6, 4), laurel_until=50, helmet_absorb=5, helmet_until=50),
        turn=47,
        floor_gift=gift("bread", (6, 6)),
        incoming_gift=IncomingGift(GiftKind.BREAD, Pos(6, 5), 50),
    )
    for side in Side:
        validate("observation", observation(s, side))


@pytest.mark.parametrize("engine", [None, stub], ids=["real", "stub"])
def test_replay_schema_and_per_turn_observations(validate, engine):
    writer = ReplayWriter({"bot_a": "random", "bot_b": "idle"})

    class Checked(RandomBot):
        def act(self, obs):
            validate("observation", obs)
            return super().act(obs)

    player = play_match if engine is None else engine.play_match
    player(Checked(3), IdleBot(loadout={"weapon": "axe"}), 3, replay=writer)
    validate("replay", writer.to_json())


def test_replay_schema_with_notes_and_forfeit(validate):
    class Broken(RandomBot):
        def act(self, obs):
            raise RuntimeError("boom")

    writer = ReplayWriter()
    play_match(Broken(1), IdleBot(), 1, replay=writer)
    doc = writer.to_json()
    assert doc["turns"][0]["notes"]["A"]["status"] == "crash"
    validate("replay", doc)

    s = make_state(turn=3)
    w = ReplayWriter()
    w.start(s)
    done = forfeit(s, [Side.B], "3_crashes")
    w.record_forfeit(done, [Side.B], "3_crashes")
    w.finish(done)
    validate("replay", w.to_json())
