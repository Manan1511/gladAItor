"""Kit bots: board helpers, the careful bot, the house league and the hybrid baseline."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest

import gladaitor_engine as ge
from gladaitor_kit import board, house
from gladaitor_kit.baseline import HybridBot
from gladaitor_kit.careful import (
    WIN_SCORE,
    CarefulBot,
    burning_rings,
    evaluate,
    observation_seed,
    payoff_matrix,
    regret_matching,
    sample,
)
from gladaitor_kit.dataset import LOADOUTS

GLADIUS = ge.parse_loadout({"weapon": "gladius", "shield": "parma"})
SPEAR = ge.parse_loadout({"weapon": "spear", "shield": "scutum"})
AXE = ge.parse_loadout({"weapon": "axe"})


def _placed(a: tuple[int, int], b: tuple[int, int], *, turn: int = 0, loadouts=(GLADIUS, AXE)):
    state = ge.new_match(*loadouts, 42)
    ga, gb = state.gladiators
    return replace(
        state, turn=turn, gladiators=(replace(ga, pos=ge.Pos(*a)), replace(gb, pos=ge.Pos(*b)))
    )


# ---------------------------------------------------------------- board helpers


def test_geometry_helpers():
    obs = board.as_observation(ge.observation(_placed((6, 6), (6, 8)), ge.Side.A))
    assert board.pos(obs["you"]) == (6, 6)
    assert board.distance((0, 0), (3, 4)) == 7
    assert board.step_to((1, 1), "W") == (0, 1)
    assert board.centre(obs["board"]) == (6, 6)
    assert board.in_reach((6, 6), (6, 8), "spear")
    assert not board.in_reach((6, 6), (7, 7), "spear")
    assert board.in_reach((6, 6), (6, 7), "axe") and not board.in_reach((6, 6), (6, 8), "axe")
    burning = {"size": 13, "burning_rings": 2, "safe_min": 2, "safe_max": 10}
    assert board.fire_distance((0, 0), burning) == 4
    assert board.fire_distance((5, 5), burning) == 0
    assert board.gift_target({"floor": None, "incoming": None}) is None
    assert board.gift_target({"floor": None, "incoming": {"kind": "bread", "pos": [5, 6]}}) == (
        5,
        6,
    )
    assert board.gift_target({"floor": {"kind": "bread", "pos": [1, 2]}, "incoming": None}) == (
        1,
        2,
    )


def test_moves_by_target_skips_the_enemy_tile():
    obs = board.as_observation(ge.observation(_placed((6, 6), (6, 7)), ge.Side.A))
    targets = board.moves_by_target(obs)
    assert (6, 7) not in targets
    assert set(targets) == {(6, 5), (7, 6), (5, 6)}
    assert set(board.legal_by_type(obs)) >= {"move", "attack", "guard", "wait"}


# ---------------------------------------------------------------- careful bot


def test_regret_matching_solves_matching_pennies_and_dominance():
    mix_r, mix_c = regret_matching([[1, -1], [-1, 1]], 2000)
    assert mix_r == pytest.approx([0.5, 0.5], abs=0.05)
    assert mix_c == pytest.approx([0.5, 0.5], abs=0.05)
    dominant, _ = regret_matching([[3, 3], [0, 0]], 200)
    assert dominant[0] > 0.95


def test_evaluate_scores_outcomes_and_is_zero_sum():
    state = _placed((6, 6), (6, 9))
    assert evaluate(state, ge.Side.A) == pytest.approx(-evaluate(state, ge.Side.B))
    adjacent = _placed((6, 6), (6, 7))
    ga, gb = adjacent.gladiators
    adjacent = replace(adjacent, gladiators=(ga, replace(gb, hp=5)))
    attack, wait = ge.ALL_ACTIONS[4], ge.ALL_ACTIONS[-1]
    won = ge.step(adjacent, attack, wait).state
    assert won.outcome is not None and won.outcome.winner is ge.Side.A
    assert evaluate(won, ge.Side.A) == WIN_SCORE
    assert evaluate(won, ge.Side.B) == -WIN_SCORE


def test_evaluate_prefers_safety_and_ties_score_zero():
    rules = ge.DEFAULT_RULES
    assert burning_rings(rules.fire_start_turn - 1, rules) == 0
    assert burning_rings(rules.fire_start_turn, rules) == 1
    assert burning_rings(10_000, rules) == rules.board_size // 2
    edge = _placed((0, 6), (6, 6), turn=rules.fire_start_turn)
    middle = _placed((6, 5), (6, 7), turn=rules.fire_start_turn)
    assert evaluate(edge, ge.Side.A) < evaluate(middle, ge.Side.A)


def test_payoff_matrix_covers_every_legal_pair():
    obs = ge.observation(_placed((6, 6), (6, 8)), ge.Side.B)
    matrix = payoff_matrix(obs)
    assert len(matrix.scores) == len(matrix.ours)
    assert all(len(row) == len(matrix.theirs) for row in matrix.scores)


def test_careful_is_reproducible_and_legal():
    state = _placed((6, 5), (6, 7))
    obs = ge.observation(state, ge.Side.A)
    bot = CarefulBot()
    first = bot.act(obs)
    assert bot.act(obs) == first
    assert ge.parse_action(first) in ge.legal_moves(state, ge.Side.A)
    assert observation_seed(obs) == observation_seed(dict(obs))
    assert observation_seed(obs, 1) != observation_seed(obs, 2)


def test_careful_rejects_bad_loadouts_and_samples_only_real_weight():
    with pytest.raises(ge.InvalidLoadoutError):
        CarefulBot({"weapon": "axe", "shield": "parma"})
    actions = ge.ALL_ACTIONS[:3]
    rng = random.Random(0)
    assert {sample(actions, [0.0, 1.0, 0.0], rng) for _ in range(20)} == {actions[1]}


def test_careful_beats_the_idle_bot():
    result = ge.play_match(CarefulBot(), ge.load_bot("bots/random_bot"), 3)
    assert result.winner is ge.Side.A


# ---------------------------------------------------------------- house league


def test_league_has_twenty_unique_styles_with_mixed_loadouts():
    assert len(house.STYLES) >= 20
    assert len(set(house.STYLE_NAMES)) == len(house.STYLE_NAMES)
    assert {tuple(s.loadout.values()) for s in house.STYLES} == {
        tuple(lo.values()) for lo in LOADOUTS
    }
    assert set(house.TRICK_BOTS) == {"kiter", "turtle", "runner", "gift_hunter", "camper"}
    with pytest.raises(KeyError, match="unknown house style"):
        house.style("nope")


@pytest.mark.parametrize("name", house.STYLE_NAMES)
def test_every_style_plays_only_legal_moves(name):
    bot = house.HouseBot(name)
    state = ge.new_match(ge.parse_loadout(bot.loadout), SPEAR, 7)
    rng = random.Random(name)
    while state.outcome is None:
        obs = ge.observation(state, ge.Side.A)
        action = ge.parse_action(bot.act(obs))
        assert action in ge.legal_moves(state, ge.Side.A)
        state = ge.step(state, action, rng.choice(ge.legal_moves(state, ge.Side.B))).state


@pytest.mark.parametrize(
    ("name", "me", "enemy", "turn", "expected"),
    [
        ("plain", (6, 6), (6, 7), 1, {"type": "attack"}),
        ("plain", (6, 6), (6, 8), 1, {"type": "special"}),
        ("plain", (0, 6), (6, 6), 85, {"type": "move", "dir": "E"}),
        ("turtle", (6, 2), (6, 10), 1, {"type": "guard"}),
        ("counter", (6, 2), (6, 10), 1, {"type": "wait"}),
        ("slow_starter", (6, 2), (6, 10), 5, {"type": "wait"}),
        ("pikeman", (6, 6), (6, 8), 1, {"type": "attack"}),
        ("kiter", (6, 6), (6, 7), 1, {"type": "attack"}),
        ("camper", (6, 4), (6, 10), 1, {"type": "move", "dir": "S"}),
        ("camper", (6, 6), (6, 10), 1, {"type": "wait"}),
        ("runner", (6, 6), (6, 9), 1, {"type": "move", "dir": "S"}),
    ],
)
def test_style_decisions(name, me, enemy, turn, expected):
    spec = house.style(name)
    loadouts = (ge.parse_loadout(dict(spec.loadout)), GLADIUS)
    state = _placed(me, enemy, turn=turn - 1, loadouts=loadouts)
    assert house.HouseBot(name).act(ge.observation(state, ge.Side.A)) == expected


def test_runner_flees_when_ahead_and_gift_hunter_chases():
    state = _placed((6, 6), (6, 8), loadouts=(GLADIUS, GLADIUS))
    ga, gb = state.gladiators
    ahead = replace(state, gladiators=(ga, replace(gb, hp=50)))
    obs = ge.observation(ahead, ge.Side.A)
    move = house.HouseBot("runner").act(obs)
    assert move["type"] == "special" or move == {"type": "move", "dir": "N"}
    far = _placed((6, 2), (6, 10), loadouts=(GLADIUS, GLADIUS))
    far = replace(far, floor_gift=ge.Gift(ge.GiftKind.BREAD, ge.Pos(9, 2)))
    assert house.HouseBot("gift_hunter").act(ge.observation(far, ge.Side.A)) == {
        "type": "move",
        "dir": "E",
    }


def test_export_writes_loadable_folders(tmp_path):
    folders = house.export(tmp_path, ("plain", "champion"))
    assert [f.name for f in folders] == ["plain", "champion"]
    bot = ge.load_bot(folders[1])
    assert bot.loadout == dict(house.style("champion").loadout)
    assert ge.play_match(bot, ge.load_bot(folders[0]), 1).turn > 0
    with pytest.raises(FileExistsError):
        house.export(tmp_path, ("plain",))


# ---------------------------------------------------------------- hybrid baseline


def test_hybrid_is_legal_reproducible_and_resets_habits():
    state = _placed((6, 5), (6, 7))
    obs = ge.observation(state, ge.Side.A)
    bot = HybridBot()
    first = bot.act(obs)
    assert ge.parse_action(first) in ge.legal_moves(state, ge.Side.A)
    later = replace(state, turn=5)
    ga, gb = later.gladiators
    later = replace(later, gladiators=(ga, replace(gb, last_action=ge.ALL_ACTIONS[4])))
    bot.act(ge.observation(later, ge.Side.A))
    assert max(bot._habits) > 1
    assert bot.act(obs) == first  # turn 1 again: a new match, habits reset


def test_hybrid_belief_is_a_distribution():
    state = _placed((6, 5), (6, 7))
    obs = ge.observation(state, ge.Side.A)
    theirs = ge.legal_moves(state, ge.Side.B)
    belief = HybridBot().belief(obs, [1 / len(theirs)] * len(theirs), theirs)
    assert sum(belief) == pytest.approx(1)
    assert all(b > 0 for b in belief)


def test_hybrid_punishes_a_predictable_bot():
    wins = 0
    for seed in range(4):
        result = ge.play_match(HybridBot(), house.HouseBot("berserker"), seed)
        wins += result.winner is ge.Side.A
    assert wins >= 3
