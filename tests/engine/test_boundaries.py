"""Wrong-typed, out-of-range and hostile input at the public API boundary."""

from __future__ import annotations

import copy
import pickle

import pytest

from gladaitor_engine import (
    ALL_ACTIONS,
    Event,
    EventData,
    EventKind,
    InvalidRulesError,
    InvalidStateError,
    MatchState,
    Pos,
    ReplayWriter,
    Rules,
    Side,
    forfeit,
    legal_moves,
    new_match,
    observation,
    parse_action,
    play_match,
    state_from_observation,
    step,
)
from gladaitor_engine.actions import ATTACK, WAIT, Action, ActionType
from gladaitor_engine.builtin_bots import IdleBot
from gladaitor_engine.match import ask_bot

from .builders import gift, glad, loadout, make_state

GLAD, AXE = loadout("gladius+parma"), loadout("axe")


# ---------------------------------------------------------------------------- seeds


@pytest.mark.parametrize("seed", [True, False, 1.0, "1", None])
def test_new_match_rejects_non_int_seeds(seed):
    with pytest.raises(TypeError, match="seed must be an int"):
        new_match(GLAD, AXE, seed)


@pytest.mark.parametrize("seed", [-1, 2**63])
def test_new_match_rejects_out_of_range_seeds(seed):
    with pytest.raises(ValueError, match=r"2\*\*63"):
        new_match(GLAD, AXE, seed)


# ---------------------------------------------------------------------------- step, forfeit


@pytest.mark.parametrize("move", [{"type": "wait"}, "wait", None, 7])
def test_step_rejects_moves_that_are_not_actions(move):
    with pytest.raises(TypeError, match="Action objects"):
        step(make_state(), move, WAIT)


def test_forfeit_rejects_plain_ints_and_non_string_reasons():
    state = make_state()
    with pytest.raises(TypeError, match="Side members"):
        forfeit(state, [0], "x")
    with pytest.raises(TypeError, match="reason"):
        forfeit(state, [Side.A], None)


def test_forfeit_accepts_any_iterable_of_sides_once():
    done = forfeit(make_state(), iter([Side.B]), "timeout")
    assert done.outcome is not None and done.outcome.winner is Side.A


# ---------------------------------------------------------------------------- bot output


class _Hostile(dict):
    def get(self, *args):
        raise RuntimeError("hostile get")

    def __len__(self):
        raise RuntimeError("hostile len")


class _BadKey:
    def __hash__(self):
        return hash("type")

    def __eq__(self, other):
        raise RuntimeError("hostile eq")


def test_parse_action_is_total_for_hostile_dicts():
    assert parse_action(_Hostile(type="guard")) == ALL_ACTIONS[5]
    assert parse_action({_BadKey(): 1}) is None


class _Unprintable:
    def __repr__(self):
        raise RuntimeError("no repr")


class _UnprintableError(Exception):
    def __str__(self):
        raise RuntimeError("no str")


class _Bot(IdleBot):
    def __init__(self, act):
        super().__init__()
        self._act = act

    def act(self, observation):
        return self._act()


def _raise(exc):
    def act():
        raise exc

    return act


@pytest.mark.parametrize(
    ("act", "status", "text"),
    [
        (lambda: _Unprintable(), "invalid", "<unprintable _Unprintable>"),
        (_raise(_UnprintableError()), "crash", "_UnprintableError: <unprintable"),
        (_raise(SystemExit(3)), "crash", "SystemExit: 3"),
    ],
)
def test_ask_bot_never_lets_bot_code_escape(act, status, text):
    move, note = ask_bot(_Bot(act), {})
    assert move == WAIT and note["status"] == status
    assert text in (note.get("raw") or note.get("error"))


def test_keyboard_interrupt_still_stops_the_runner():
    with pytest.raises(KeyboardInterrupt):
        ask_bot(_Bot(_raise(KeyboardInterrupt())), {})


def test_play_match_survives_hostile_bots():
    outcome = play_match(_Bot(lambda: _Unprintable()), _Bot(_raise(SystemExit())), 1)
    assert outcome.turn >= 1


# ---------------------------------------------------------------------------- state ranges


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"pos": Pos(99, -5)}, "off the board"),
        ({"hp": 101}, "hp 101"),
        ({"hp": -1}, "hp -1"),
        ({"max_hp": 130}, "max_hp"),
        ({"helmet_absorb": 13}, "helmet_absorb"),
        ({"guard_streak": -1}, "counters"),
    ],
)
def test_states_reject_out_of_range_gladiators(change, message):
    with pytest.raises(InvalidStateError, match=message):
        make_state(glad(at=(0, 6), **change))


def test_states_reject_off_board_gifts_and_turns():
    with pytest.raises(InvalidStateError, match="gift"):
        make_state(floor_gift=gift("bread", (13, 0)))
    with pytest.raises(InvalidStateError, match="turn"):
        make_state(turn=Rules().max_turns + 1)


def test_decoders_inherit_the_range_checks():
    state = new_match(GLAD, AXE, 1)
    raw = state.to_json()
    raw["gladiators"][1]["hp"] = 999
    with pytest.raises(InvalidStateError, match="hp 999"):
        type(state).from_json(raw, state.rules)
    obs = observation(state, Side.A)
    obs["you"]["pos"] = [50, 50]
    with pytest.raises(InvalidStateError, match="off the board"):
        state_from_observation(obs)


# ---------------------------------------------------------------------------- events


def test_event_data_is_read_only_and_copied():
    source = {"pos": [1, 2]}
    event = Event(EventKind.GIFT_BURNED, 3, None, source)
    source["pos"].append(3)
    assert event.data == {"pos": [1, 2]}
    event.data["pos"].append(4)  # a copy: the event is unchanged
    assert event.data == {"pos": [1, 2]} and event.to_json()["pos"] == [1, 2]
    with pytest.raises(TypeError):
        event.data["pos"] = [0, 0]  # type: ignore[index]


def test_events_are_hashable_picklable_and_round_trip():
    out = step(new_match(GLAD, AXE, 1), ALL_ACTIONS[2], ALL_ACTIONS[0])
    assert len(set(out.events)) == len(out.events)
    for event in out.events:
        assert isinstance(event.data, EventData)
        assert Event.from_json(event.to_json()) == event
        assert hash(Event.from_json(event.to_json())) == hash(event)
        assert pickle.loads(pickle.dumps(event)) == event == copy.deepcopy(event)


# ---------------------------------------------------------------------------- ReplayWriter


def test_replay_writer_hands_out_copies():
    writer = ReplayWriter({"bot": ["a"]})
    play_match(IdleBot(), IdleBot(), 1, rules=Rules(max_turns=2), replay=writer)
    writer.to_json()["turns"].clear()
    writer.to_json()["meta"]["bot"].append("b")
    assert len(writer.to_json()["turns"]) == 2 and writer.to_json()["meta"] == {"bot": ["a"]}


def test_replay_writer_enforces_its_call_order():
    state = new_match(GLAD, AXE, 1)
    stepped = step(state, WAIT, WAIT)
    fresh = ReplayWriter()
    with pytest.raises(RuntimeError, match="start"):
        fresh.record_turn((WAIT, WAIT), stepped)

    forfeited = ReplayWriter()
    forfeited.start(state)
    forfeited.record_forfeit(state, [Side.A], "x")
    with pytest.raises(RuntimeError, match="after record_forfeit"):
        forfeited.record_turn((WAIT, WAIT), stepped)
    with pytest.raises(RuntimeError, match="twice"):
        forfeited.record_forfeit(state, [Side.A], "x")

    finished = ReplayWriter()
    finished.start(state)
    finished.finish(forfeit(state, [Side.A], "x"))
    for call in (
        lambda: finished.record_turn((WAIT, WAIT), stepped),
        lambda: finished.record_forfeit(state, [Side.B], "y"),
        lambda: finished.finish(forfeit(state, [Side.B], "y")),
    ):
        with pytest.raises(RuntimeError, match="after finish"):
            call()


@pytest.mark.parametrize("action", ALL_ACTIONS)
def test_action_requires_enum_members(action):
    with pytest.raises(TypeError):
        Action(action.type.value, action.dir)
    if action.type is ActionType.MOVE:
        with pytest.raises(TypeError):
            Action(action.type, action.dir.name)


@pytest.mark.parametrize("dead", [True, False])
def test_decoders_reject_terminal_state_without_outcome(dead):
    state = new_match(GLAD, AXE, 0)
    doc = state.to_json()
    obs = observation(state, Side.B)
    if dead:
        doc["gladiators"][0]["hp"] = obs["enemy"]["hp"] = 0
    else:
        doc["turn"] = state.rules.max_turns
        obs["turn"] = state.rules.max_turns + 1
    with pytest.raises(InvalidStateError):
        MatchState.from_json(doc, state.rules)
    with pytest.raises(InvalidStateError):
        state_from_observation(obs)


def test_outcome_matches_state_and_allows_early_forfeit():
    state = forfeit(new_match(GLAD, AXE, 0), [Side.A], "exit")
    doc = state.to_json()
    assert MatchState.from_json(doc, state.rules).to_json() == doc
    for key, value in [("turn", 1), ("hp", [1, 1]), ("reason", "knockout"), ("winner", "X")]:
        bad = copy.deepcopy(doc)
        bad["outcome"][key] = value
        with pytest.raises(InvalidStateError):
            MatchState.from_json(bad, state.rules)


@pytest.mark.parametrize("key", ["start_a", "start_b"])
def test_rules_reject_boolean_coordinates(key):
    with pytest.raises(InvalidRulesError):
        Rules.from_json({key: [True, 2]})


def test_hostile_class_and_repr_do_not_stop_match():
    class Bad:
        @property
        def __class__(self):
            raise RuntimeError("unavailable")

        def __repr__(self):
            raise SystemExit(1)

    assert parse_action(Bad()) is None
    action, note = ask_bot(_Bot(Bad), {})
    assert action == WAIT and note["status"] == "invalid"


def test_event_hash_respects_nested_mapping_equality():
    first = EventData({"x": [{"n": True}], "y": -0.0})
    second = EventData({"y": 0, "x": [{"n": 1.0}]})
    assert first == second
    assert len({first, second}) == 1


@pytest.mark.parametrize(("hp_a", "hp_b"), [(14, 15), (14, 14), (13, 14)])
def test_knockout_snapshots_round_trip(hp_a, hp_b):
    state = make_state(glad(at=(5, 6), hp=hp_a), glad(at=(6, 6), hp=hp_b))
    doc = step(state, ATTACK, ATTACK).state.to_json()
    assert MatchState.from_json(doc, state.rules).to_json() == doc
    doc["outcome"]["winner"] = "A" if hp_a == hp_b else None
    with pytest.raises(InvalidStateError):
        MatchState.from_json(doc, state.rules)


def test_timeout_snapshot_checks_tiebreak_and_rejects_late_forfeit():
    rules = Rules(max_turns=1, secondary_tiebreak="damage_dealt")
    state = make_state(glad(at=(0, 0), damage_dealt=5), rules=rules)
    doc = step(state, WAIT, WAIT).state.to_json()
    assert MatchState.from_json(doc, rules).to_json() == doc
    doc["outcome"]["winner"] = "B"
    with pytest.raises(InvalidStateError):
        MatchState.from_json(doc, rules)
    doc["outcome"]["reason"] = "forfeit"
    with pytest.raises(InvalidStateError):
        MatchState.from_json(doc, rules)


# ---------------------------------------------------------------------------- rules limits


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"board_size": 101}, "board_size"),
        ({"max_turns": 10_001}, "max_turns"),
        ({"base_hp": 10**12}, "base_hp"),
        ({"fire_start_turn": 10**4000}, "fire_start_turn"),
    ],
)
def test_rules_have_upper_limits(change, message):
    with pytest.raises(InvalidRulesError, match=message):
        Rules(**change)


def test_rules_limits_are_inclusive():
    from gladaitor_engine import MAX_BOARD_SIZE, MAX_TURNS_LIMIT

    rules = Rules(board_size=MAX_BOARD_SIZE, max_turns=MAX_TURNS_LIMIT)
    assert (rules.board_size, rules.max_turns) == (MAX_BOARD_SIZE, MAX_TURNS_LIMIT)


# ---------------------------------------------------------------------------- argument types


@pytest.mark.parametrize("side", [0, 1, 2, "A", None])
def test_observation_and_legal_moves_require_a_side(side):
    state = make_state()
    with pytest.raises(TypeError, match="side must be"):
        observation(state, side)
    with pytest.raises(TypeError, match="side must be"):
        legal_moves(state, side)


def test_legal_moves_checks_the_side_even_after_the_match():
    done = forfeit(make_state(), [Side.A], "x")
    assert legal_moves(done, Side.B) == ()
    with pytest.raises(TypeError):
        legal_moves(done, 1)


def test_new_match_requires_loadouts_and_rules_objects():
    with pytest.raises(TypeError, match="loadout_a must be a Loadout"):
        new_match({"weapon": "axe"}, AXE, 1)
    with pytest.raises(TypeError, match="rules must be a Rules"):
        new_match(GLAD, AXE, 1, rules={"max_turns": 5})


def test_step_rejects_a_state_that_is_not_a_match_state():
    with pytest.raises(TypeError, match="MatchState"):
        step(make_state().to_json(), WAIT, WAIT)


# ---------------------------------------------------------------------------- in-place changes


def test_step_rechecks_a_state_changed_in_place():
    state = new_match(GLAD, AXE, 1)
    state.turn = 999
    with pytest.raises(InvalidStateError, match="turn"):
        step(state, WAIT, WAIT)
    state = new_match(GLAD, AXE, 1)
    state.gladiators[0].hp = -50
    with pytest.raises(InvalidStateError, match="hp -50"):
        step(state, WAIT, WAIT)


def test_validate_is_public_and_replace_checks_at_once():
    import dataclasses

    state = new_match(GLAD, AXE, 1)
    state.validate()
    with pytest.raises(InvalidStateError):
        dataclasses.replace(state, turn=-1)


def test_helmet_with_absorb_left_cannot_have_expired():
    with pytest.raises(InvalidStateError, match="expired on turn 4"):
        make_state(glad(at=(0, 6), helmet_absorb=5, helmet_until=4), turn=5)
    with pytest.raises(InvalidStateError, match="expired"):
        make_state(glad(at=(0, 6), helmet_absorb=5, helmet_until=5), turn=5)
    # Still running on the last turn of the helmet, and a spent helmet may keep any timer.
    make_state(glad(at=(0, 6), helmet_absorb=5, helmet_until=6), turn=5)
    make_state(glad(at=(0, 6), helmet_absorb=0, helmet_until=4), turn=5)
