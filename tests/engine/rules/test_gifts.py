"""Gifts: schedule, landing, pickup and effects (rules R12, R17-R19)."""

from __future__ import annotations

from dataclasses import replace

from gladaitor_engine import (
    DEFAULT_RULES,
    EventKind,
    GiftKind,
    IncomingGift,
    Pos,
    Rules,
    Side,
    new_match,
    observation,
)
from gladaitor_engine.actions import ATTACK, MOVE_N, MOVE_S, WAIT
from gladaitor_engine.geometry import center
from gladaitor_engine.phases.gifts import landing_tiles

from ..builders import gift, glad, kinds, loadout, make_state, of_kind, run


def incoming(kind: str, at: tuple[int, int], lands_on: int) -> IncomingGift:
    return IncomingGift(GiftKind(kind), Pos(*at), lands_on)


def test_r17_landing_turns():
    landings = [t for t in range(1, 201) if DEFAULT_RULES.is_gift_landing_turn(t)]
    assert landings == list(range(10, 200, 20))


def test_r17_announced_exactly_three_turns_before_landing():
    s = new_match(loadout("gladius+parma"), loadout("axe"), seed=7)
    for _ in range(5):
        s = run(s, WAIT, WAIT).state
    assert observation(s, Side.A)["gift"]["incoming"] is None  # deciding turn 6
    out = run(s, WAIT, WAIT)  # turn 6 = 10 - 4: the draw happens here
    announced = of_kind(out.events, EventKind.GIFT_ANNOUNCED)
    assert len(announced) == 1 and announced[0].data["lands_on"] == 10
    s = out.state
    for turn in (7, 8, 9):
        obs = observation(s, Side.B)
        assert obs["turn"] == turn and obs["gift"]["incoming"]["lands_on"] == 10
        s = run(s, WAIT, WAIT).state
    landed = run(s, WAIT, WAIT)  # turn 10
    assert EventKind.GIFT_LANDED in kinds(landed.events)
    assert landed.state.incoming_gift is None and landed.state.floor_gift is not None


def test_r17_gift_tiles_are_near_the_centre_and_never_burning_on_landing():
    tiles = landing_tiles(make_state(), 10)
    mid = center(13)
    assert len(tiles) == 25
    assert all(max(abs(p.x - mid.x), abs(p.y - mid.y)) <= 2 for p in tiles)
    hot = Rules(fire_start_turn=1, fire_ring_interval=1)
    assert landing_tiles(make_state(rules=hot), 50) == [mid]


def test_r18_gift_landing_on_an_occupied_tile_is_collected_at_once():
    s = make_state(a=glad(at=(6, 6), hp=50), turn=9, incoming_gift=incoming("bread", (6, 6), 10))
    out = run(s, WAIT, WAIT)
    assert out.state.glad(Side.A).hp == 65
    assert out.state.floor_gift is None
    assert kinds(out.events)[:2] == [EventKind.GIFT_LANDED, EventKind.GIFT_PICKED]


def test_r18_next_landing_replaces_a_floor_gift_and_both_can_coexist():
    s = make_state(
        turn=29,
        floor_gift=gift("helmet", (5, 5)),
        incoming_gift=incoming("laurel", (7, 7), 30),
    )
    obs = observation(s, Side.A)["gift"]
    assert obs["floor"]["kind"] == "helmet" and obs["incoming"]["kind"] == "laurel"
    out = run(s, WAIT, WAIT)
    assert out.state.floor_gift == gift("laurel", (7, 7))
    assert of_kind(out.events, EventKind.GIFT_LANDED)[0].data["replaced"] is True


def test_r18_pushed_onto_a_gift_collects_it():
    s = make_state(
        a=glad("spear+parma", at=(6, 4)), b=glad(at=(6, 6), hp=50), floor_gift=gift("bread", (6, 7))
    )
    out = run(s, ATTACK, WAIT)
    assert out.state.glad(Side.B).pos == Pos(6, 7)
    assert out.state.glad(Side.B).hp == 50 - 8 + 15


def test_r18_knocked_out_gladiator_cannot_collect():
    s = make_state(a=glad(at=(7, 8)), b=glad(at=(6, 8), hp=10), floor_gift=gift("bread", (6, 7)))
    out = run(s, ATTACK, MOVE_N)
    assert out.state.glad(Side.B).hp == 0
    assert out.state.floor_gift == gift("bread", (6, 7))


def test_r19_bread_heal_is_capped_at_max_hp():
    s = make_state(a=glad(at=(6, 5), hp=95), floor_gift=gift("bread", (6, 6)))
    assert run(s, MOVE_S, WAIT).state.glad(Side.A).hp == 100


def test_r12_helmet_absorbs_then_hp_and_expires_on_the_exact_turn():
    s = make_state(a=glad(at=(6, 5)), b=glad(at=(6, 12)), floor_gift=gift("helmet", (6, 6)))
    s = run(s, MOVE_S, WAIT).state  # picked up on turn 1: active turns 2..11
    a = s.glad(Side.A)
    assert (a.helmet_absorb, a.helmet_until) == (12, 11)
    for _ in range(10):  # turns 2..11
        out = run(s, WAIT, WAIT)
        s = out.state
    assert EventKind.EFFECT_EXPIRED in kinds(out.events)
    assert s.glad(Side.A).helmet_absorb == 0


def test_r14_helmet_absorbs_before_hp_and_can_be_depleted():
    s = make_state(a=glad("axe", at=(6, 6)), b=glad(at=(6, 7), helmet_absorb=12, helmet_until=50))
    out = run(s, ATTACK, WAIT)
    assert out.state.glad(Side.B).hp == 100 - 12
    assert out.state.glad(Side.B).helmet_absorb == 0
    assert out.state.glad(Side.A).damage_dealt == 12  # only HP actually removed counts


def test_r12_laurel_lasts_exactly_four_turns_of_combat():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)), floor_gift=gift("laurel", (6, 6)))
    # The laurel is on A's tile: collected at the end of turn 1, active on turns 2..5.
    s = run(s, WAIT, WAIT).state
    damages = []
    for _ in range(5):
        before = s.glad(Side.B).hp
        s = run(s, ATTACK, WAIT).state
        damages.append(before - s.glad(Side.B).hp)
    assert damages == [18, 18, 18, 18, 14]


def test_r19_refresh_does_not_stack_and_effects_are_independent():
    a = glad(at=(6, 5), helmet_absorb=4, helmet_until=8, laurel_until=6)
    s = make_state(a=a, turn=5, floor_gift=gift("helmet", (6, 6)))
    after = run(s, MOVE_S, WAIT).state.glad(Side.A)
    assert (after.helmet_absorb, after.helmet_until) == (12, 16)
    assert after.laurel_until == 6


def test_r20_gift_on_a_burning_tile_is_destroyed():
    rules = replace(DEFAULT_RULES, fire_start_turn=1)
    s = make_state(rules=rules, floor_gift=gift("bread", (0, 5)))
    out = run(s, WAIT, WAIT)
    assert out.state.floor_gift is None
    assert EventKind.GIFT_BURNED in kinds(out.events)


def test_helmet_only_protects_from_next_turn_even_on_refresh():
    for remaining in (0, 3):
        state = make_state(
            a=glad(at=(6, 5), helmet_absorb=remaining, helmet_until=140 if remaining else 0),
            turn=139,
            floor_gift=gift("helmet", (6, 4)),
        )
        picked = run(state, MOVE_N, WAIT).state
        a = picked.glad(Side.A)
        assert (a.hp, a.helmet_absorb, a.helmet_until) == (95 + remaining, 12, 150)
        after = run(picked, WAIT, WAIT).state.glad(Side.A)
        assert (after.hp, after.helmet_absorb) == (a.hp, 7)


def test_next_announcement_can_coincide_with_landing():
    state = make_state(rules=Rules(gift_interval=4))
    for _ in range(10):
        state = run(state, WAIT, WAIT).state
    assert state.floor_gift is not None
    assert state.incoming_gift.lands_on == 14
