"""Tactical hybrid behavior at the engine boundary."""

from collections import Counter

import gladaitor_engine as ge
from gladaitor_kit.tactical_hybrid import TacticalHybrid


def test_distinct_hybrids_engage_and_land_attacks():
    for seed in (1, 7, 42):
        bots = [TacticalHybrid("pressure"), TacticalHybrid("spacing")]
        state = ge.new_match(*(ge.parse_loadout(bot.loadout) for bot in bots), seed=seed)
        actions = Counter()
        while ge.result(state) is None:
            moves = [
                bot.act(ge.observation(state, side))
                for bot, side in zip(bots, ge.Side, strict=True)
            ]
            for move in moves:
                actions[move["type"]] += 1
            state, _ = ge.step(state, *(ge.parse_action(move) for move in moves))
        result = ge.result(state)
        assert result is not None
        assert actions["attack"] >= 5
        assert max(result.hp) < 130


def test_tactics_attack_when_adjacent_and_attack_is_legal():
    for style in ("pressure", "spacing"):
        bot = TacticalHybrid(style)
        obs = {
            "turn": 1,
            "you": {"pos": [5, 5]},
            "enemy": {"pos": [5, 6]},
            "board": {"size": 13, "safe_min": 0, "safe_max": 12},
            "legal_moves": [{"type": "attack"}, {"type": "wait"}],
        }
        assert bot.act(obs) == {"type": "attack"}


def test_pressure_can_defeat_spear_on_both_starting_sides():
    for styles in (("pressure", "spacing"), ("spacing", "pressure")):
        bots = [TacticalHybrid(style) for style in styles]
        state = ge.new_match(*(ge.parse_loadout(bot.loadout) for bot in bots), seed=0)
        while ge.result(state) is None:
            moves = [
                ge.parse_action(bot.act(ge.observation(state, side)))
                for bot, side in zip(bots, ge.Side, strict=True)
            ]
            state, _ = ge.step(state, *moves)
        winner = ge.result(state).winner
        assert winner is not None and styles[winner.value] == "pressure"
