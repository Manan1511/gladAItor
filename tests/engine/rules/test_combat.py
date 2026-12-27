"""Attacks, weapons, shields, guard and brace (rules R3-R6, R8-R10, R13, R15, R26, R27)."""

from __future__ import annotations

from gladaitor_engine import DEFAULT_RULES, EventKind, Pos, Side, legal_moves
from gladaitor_engine.actions import ATTACK, GUARD, MOVE_E, MOVE_N, MOVE_S, SPECIAL, WAIT

from ..builders import glad, kinds, make_state, of_kind, run


def hp(state):
    return [g.hp for g in state.gladiators]


# ------------------------------------------------------------------ reach and timing (R4, R5)


def test_r4_attack_hits_the_start_tile_even_if_the_target_steps_away():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)))
    out = run(s, ATTACK, MOVE_S)
    assert hp(out.state) == [100, 86]
    assert out.state.glad(Side.B).pos == Pos(6, 8)


def test_r4_attack_whiffs_when_out_of_reach_at_turn_start():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 8)))
    out = run(s, ATTACK, MOVE_N)
    assert hp(out.state) == [100, 100]
    assert EventKind.ATTACK_MISSED in kinds(out.events)


def test_r5_spear_reaches_one_and_two_in_a_line_but_not_diagonally():
    for b_at, hit in [((6, 7), True), ((6, 8), True), ((6, 9), False), ((7, 7), False)]:
        s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad(at=b_at))
        assert (run(s, ATTACK, WAIT).state.glad(Side.B).hp < 100) is hit, b_at


def test_r14_simultaneous_trades_both_take_damage():
    s = make_state(a=glad(at=(6, 6)), b=glad(at=(6, 7)))
    assert hp(run(s, ATTACK, ATTACK).state) == [86, 86]


# ------------------------------------------------------------------ spear push (R8, R27)


def test_r8_push_along_the_attack_direction():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad(at=(6, 8)))
    out = run(s, ATTACK, WAIT)
    assert out.state.glad(Side.B).pos == Pos(6, 9)
    assert EventKind.PUSHED in kinds(out.events)


def test_r8_push_follows_a_target_that_sidestepped():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad(at=(6, 8)))
    out = run(s, ATTACK, MOVE_E)
    assert out.state.glad(Side.B).pos == Pos(7, 9)


def test_r8_push_off_the_board_is_blocked():
    s = make_state(a=glad("spear+parma", at=(6, 10)), b=glad(at=(6, 12)))
    out = run(s, ATTACK, WAIT)
    assert out.state.glad(Side.B).pos == Pos(6, 12)
    assert EventKind.PUSH_BLOCKED in kinds(out.events)


def test_r8_two_spears_push_each_other_apart():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad("spear+parma", at=(6, 7)))
    out = run(s, ATTACK, ATTACK)
    assert [g.pos for g in out.state.gladiators] == [Pos(6, 5), Pos(6, 8)]


def test_r27_guarded_spear_hit_still_pushes():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad("gladius+scutum", at=(6, 8)))
    out = run(s, ATTACK, GUARD)
    assert out.state.glad(Side.B).hp == 100 - 2  # 8 * 20% = 1.6, rounds to 2
    assert out.state.glad(Side.B).pos == Pos(6, 9)


# ------------------------------------------------------------------ gladius lunge (R3, R12)


def test_r3_lunge_steps_then_strikes_the_start_tile():
    s = make_state(a=glad(at=(6, 5)), b=glad(at=(6, 7)))
    out = run(s, SPECIAL, MOVE_E)
    assert out.state.glad(Side.A).pos == Pos(6, 6)
    assert out.state.glad(Side.B).hp == 86
    assert of_kind(out.events, EventKind.ATTACK_HIT)[0].data["strike"] == "lunge"


def test_r12_lunge_cooldown_boundary():
    s = make_state(a=glad(at=(0, 0)), b=glad(at=(12, 12)))
    s = run(s, SPECIAL, WAIT).state  # turn 1
    for _ in range(3):  # turns 2, 3, 4
        assert SPECIAL not in legal_moves(s, Side.A)
        s = run(s, WAIT, WAIT).state
    assert SPECIAL in legal_moves(s, Side.A)  # turn 5 = 1 + 4


# ------------------------------------------------------------------ spear brace (R9)


def test_r9_brace_damages_and_stops_a_mover_that_ends_adjacent():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad(at=(6, 8)))
    out = run(s, SPECIAL, MOVE_N)
    assert out.state.glad(Side.B).pos == Pos(6, 8)
    assert out.state.glad(Side.B).hp == 100 - DEFAULT_RULES.brace_damage
    assert EventKind.BRACED_HIT in kinds(out.events)


def test_r9_brace_cancels_a_lunge_including_its_strike():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad(at=(6, 8)))
    out = run(s, SPECIAL, SPECIAL)
    assert out.state.glad(Side.B).pos == Pos(6, 8)
    assert hp(out.state) == [100, 100 - DEFAULT_RULES.brace_damage]
    assert EventKind.ATTACK_HIT not in kinds(out.events)


def test_r9_brace_does_nothing_to_a_gladiator_that_stays_put():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad(at=(6, 7)))
    assert hp(run(s, SPECIAL, WAIT).state) == [100, 100]


def test_r9_brace_cooldown_boundary():
    s = make_state(a=glad("spear+parma", at=(0, 0)), b=glad(at=(12, 12)))
    s = run(s, SPECIAL, WAIT).state
    for _ in range(4):
        assert SPECIAL not in legal_moves(s, Side.A)
        s = run(s, WAIT, WAIT).state
    assert SPECIAL in legal_moves(s, Side.A)  # turn 6 = 1 + 5


# ------------------------------------------------------------------ axe (R10, R14, R26)


def test_r10_axe_hits_24_then_must_recover_one_turn():
    s = make_state(a=glad("axe", at=(6, 6)), b=glad(at=(6, 7)))
    s = run(s, ATTACK, WAIT).state
    assert s.glad(Side.B).hp == 76
    assert ATTACK not in legal_moves(s, Side.A)
    out = run(s, ATTACK, WAIT)  # attempted anyway: becomes wait
    assert of_kind(out.events, EventKind.ILLEGAL_ACTION)[0].data["reason"] == "recovering"
    assert out.state.glad(Side.B).hp == 76
    assert ATTACK in legal_moves(out.state, Side.A)


def test_r10_axe_recovers_after_a_whiff_too():
    s = run(make_state(a=glad("axe", at=(0, 0)), b=glad(at=(12, 12))), ATTACK, WAIT).state
    assert ATTACK not in legal_moves(s, Side.A)


def test_r14_axe_ignores_half_of_a_block():
    s = make_state(a=glad("axe", at=(6, 6)), b=glad("gladius+parma", at=(6, 7)))
    out = run(s, ATTACK, GUARD)
    assert out.state.glad(Side.B).hp == 100 - 18  # 24 * 75%
    assert of_kind(out.events, EventKind.BLOCKED)[0].data["block_pct"] == 25


def test_r26_axe_cannot_guard_or_use_a_special():
    s = make_state(a=glad("axe", at=(6, 6)), b=glad(at=(6, 9)))
    moves = legal_moves(s, Side.A)
    assert GUARD not in moves and SPECIAL not in moves
    out = run(s, GUARD, WAIT)
    assert of_kind(out.events, EventKind.ILLEGAL_ACTION)[0].data["reason"] == "no_shield"


def test_r24_axe_has_130_hp():
    assert glad("axe").max_hp == 130


# ------------------------------------------------------------------ shields (R13, R15)


def test_r15_parma_blocks_half_and_ripostes_adjacent_attackers():
    s = make_state(a=glad(at=(6, 6)), b=glad("gladius+parma", at=(6, 7)))
    out = run(s, ATTACK, GUARD)
    assert hp(out.state) == [94, 93]
    assert EventKind.RIPOSTE in kinds(out.events)


def test_r15_riposte_hits_a_lunger_measured_after_its_step():
    s = make_state(a=glad("gladius+parma", at=(6, 6)), b=glad(at=(6, 8)))
    out = run(s, GUARD, SPECIAL)
    assert out.state.glad(Side.B).pos == Pos(6, 7)
    assert hp(out.state) == [93, 94]


def test_r15_no_riposte_at_distance_two():
    s = make_state(a=glad("gladius+parma", at=(6, 6)), b=glad("spear+parma", at=(6, 8)))
    out = run(s, GUARD, ATTACK)
    assert hp(out.state) == [96, 100]
    assert EventKind.RIPOSTE not in kinds(out.events)


def test_r15_riposte_even_when_the_helmet_absorbs_the_hit():
    defender = glad("gladius+parma", at=(6, 7), helmet_absorb=12, helmet_until=20)
    out = run(make_state(a=glad(at=(6, 6)), b=defender), ATTACK, GUARD)
    assert out.state.glad(Side.B).hp == 100
    assert out.state.glad(Side.A).hp == 94


def test_scutum_blocks_80_percent_at_any_distance():
    s = make_state(a=glad("spear+parma", at=(6, 6)), b=glad("spear+scutum", at=(6, 8)))
    assert run(s, ATTACK, GUARD).state.glad(Side.B).hp == 98


def test_r13_guard_limit_two_in_a_row_then_reset():
    s = make_state(a=glad(at=(0, 0)), b=glad(at=(12, 12)))
    s = run(run(s, GUARD, WAIT).state, GUARD, WAIT).state
    assert GUARD not in legal_moves(s, Side.A)
    out = run(s, GUARD, WAIT)
    assert of_kind(out.events, EventKind.ILLEGAL_ACTION)[0].data["reason"] == "guard_limit"
    assert GUARD in legal_moves(out.state, Side.A)  # the forced wait reset the streak
