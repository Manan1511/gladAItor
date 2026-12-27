from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

import gladaitor_engine as ge
from gladaitor_kit.careful import evaluate, payoff_matrix

BOTS = Path(__file__).resolve().parents[2] / "bots"
GLADIUS = ge.parse_loadout({"weapon": "gladius", "shield": "parma"})
AXE = ge.parse_loadout({"weapon": "axe"})


@pytest.mark.parametrize(("a", "b"), [("simple", "random_bot"), ("random_bot", "simple")])
@pytest.mark.parametrize("seed", [0, 42])
def test_clean_reproducible_matches(a: str, b: str, seed: int) -> None:
    def play() -> ge.JSONObject:
        writer = ge.ReplayWriter()
        result = ge.play_match(ge.load_bot(BOTS / a), ge.load_bot(BOTS / b), seed, replay=writer)
        replay = writer.to_json()
        assert ge.verify_replay(replay) == result
        turns = cast(list[dict[str, Any]], replay["turns"])
        assert turns
        for turn in turns:
            assert not turn.get("notes")
            assert all(event["kind"] != "illegal_action" for event in turn["events"])
        return replay

    assert play() == play()


def test_random_resets_when_reused() -> None:
    bot = ge.load_bot(BOTS / "random_bot")
    state = ge.new_match(GLADIUS, GLADIUS, 42)

    def sequence() -> list[ge.Action]:
        current = state
        moves = []
        for _ in range(12):
            action = ge.parse_action(bot.act(ge.observation(current, ge.Side.A)))
            assert action in ge.legal_moves(current, ge.Side.A)
            assert action is not None
            moves.append(action)
            current = ge.step(current, action, ge.ALL_ACTIONS[-1]).state
        return moves

    first = sequence()
    assert len(set(first)) > 1
    assert sequence() == first


@pytest.mark.parametrize(
    ("start", "enemy", "turn", "expected"),
    [
        ((6, 2), (6, 10), 1, {"type": "move", "dir": "S"}),
        ((6, 10), (6, 2), 1, {"type": "move", "dir": "N"}),
        ((0, 0), (4, 4), 1, {"type": "move", "dir": "E"}),
        ((6, 6), (5, 6), 1, {"type": "attack"}),
        ((6, 6), (4, 6), 1, {"type": "special"}),
        ((6, 6), (7, 5), 1, {"type": "special"}),
        ((0, 5), (0, 6), 80, {"type": "move", "dir": "E"}),
        ((0, 0), (6, 6), 95, {"type": "move", "dir": "E"}),
        ((1, 5), (2, 4), 80, {"type": "special"}),
        ((1, 1), (2, 0), 80, {"type": "move", "dir": "E"}),
        ((2, 5), (0, 5), 95, {"type": "wait"}),
    ],
)
def test_simple(
    start: tuple[int, int], enemy: tuple[int, int], turn: int, expected: dict[str, str]
) -> None:
    state = ge.new_match(GLADIUS, AXE, 42)
    a, b = state.gladiators
    state = replace(
        state,
        turn=turn - 1,
        gladiators=(replace(a, pos=ge.Pos(*start)), replace(b, pos=ge.Pos(*enemy))),
    )
    move = ge.load_bot(BOTS / "simple").act(ge.observation(state, ge.Side.A))
    assert move == expected
    assert ge.parse_action(move) in ge.legal_moves(state, ge.Side.A)


def test_lunge_on_cooldown() -> None:
    state = ge.new_match(GLADIUS, AXE, 42)
    a, b = state.gladiators
    state = replace(state, gladiators=(replace(a, pos=ge.Pos(6, 8), special_ready_turn=3), b))
    move = ge.load_bot(BOTS / "simple").act(ge.observation(state, ge.Side.A))
    assert move == {"type": "move", "dir": "S"}


def test_payoffs_match_real_steps_from_both_sides() -> None:
    state = ge.new_match(GLADIUS, AXE, 42)
    a, b = state.gladiators
    state = replace(state, gladiators=(replace(a, pos=ge.Pos(6, 9)), b))
    before = state.copy()
    obs_a = ge.observation(state, ge.Side.A)
    obs_b = ge.observation(state, ge.Side.B)
    left, right = payoff_matrix(obs_a), payoff_matrix(obs_b)
    assert left.ours == right.theirs == ge.legal_moves(state, ge.Side.A)
    assert left.theirs == right.ours == ge.legal_moves(state, ge.Side.B)
    for i, move_a in enumerate(left.ours):
        for j, move_b in enumerate(left.theirs):
            after = ge.step(state, move_a, move_b).state
            score = evaluate(after, ge.Side.A)
            assert left.scores[i][j] == pytest.approx(score)
            assert left.scores[i][j] == pytest.approx(-right.scores[j][i])
    assert state == before
    assert obs_a == ge.observation(state, ge.Side.A)
    assert obs_b == ge.observation(state, ge.Side.B)


@pytest.mark.parametrize("name", ["careful", "hybrid"])
def test_kit_bot_folders_play_clean_reproducible_matches(name: str) -> None:
    def play() -> ge.JSONObject:
        writer = ge.ReplayWriter()
        ge.play_match(ge.load_bot(BOTS / name), ge.load_bot(BOTS / "simple"), 5, replay=writer)
        return writer.to_json()

    replay = play()
    turns = cast(list[dict[str, Any]], replay["turns"])
    assert all(not turn.get("notes") for turn in turns)
    assert play() == replay
