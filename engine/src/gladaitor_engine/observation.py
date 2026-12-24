"""What a bot sees each turn (contract: ``schemas/observation.schema.json``)."""

from __future__ import annotations

from collections.abc import Mapping

from . import _json
from .actions import Action, parse_action
from .config import DEFAULT_RULES, Rules, rules_hash
from .errors import InvalidStateError, RulesMismatchError
from .geometry import burning_rings
from .legal import legal_moves
from .rng import Pcg32
from .state import Gift, Gladiator, IncomingGift, MatchState
from .types import JSONObject, JSONValue, Loadout, Pos, Shield, Side, Weapon, require_side
from .version import SCHEMA_VERSION

LOOKAHEAD_SEED = 0
"""Seed of the dummy PRNG in rebuilt states (R25). Bots never see the real PRNG."""


def _gladiator_view(glad: Gladiator, turn: int) -> JSONObject:
    helmet_on = glad.helmet_active(turn)
    return {
        "side": glad.side.name,
        "pos": glad.pos.to_json(),
        "hp": glad.hp,
        "max_hp": glad.max_hp,
        "weapon": glad.loadout.weapon.value,
        "shield": None if glad.loadout.shield is None else glad.loadout.shield.value,
        "special_ready_in": max(0, glad.special_ready_turn - turn),
        "attack_ready_in": max(0, glad.attack_ready_turn - turn),
        "guard_streak": glad.guard_streak,
        "damage_dealt": glad.damage_dealt,
        "effects": {
            "helmet": {
                "absorb": glad.helmet_absorb if helmet_on else 0,
                "turns_left": glad.helmet_until - turn + 1 if helmet_on else 0,
            },
            "laurel": {"turns_left": max(0, glad.laurel_until - turn + 1)},
        },
        "last_action": None if glad.last_action is None else glad.last_action.to_json(),
    }


def observation(state: MatchState, side: Side) -> JSONObject:
    """Build ``side``'s view of the turn being decided (``turn`` is ``state.turn + 1``).

    Fresh dicts and lists every call, so a bot mutating its input cannot touch the engine.

    Raises:
        TypeError: If ``side`` is not a :class:`Side`.
    """
    require_side(side)
    rules = state.rules
    turn = state.turn + 1
    rings = burning_rings(turn, rules)
    floor, incoming = state.floor_gift, state.incoming_gift
    return {
        "schema_version": SCHEMA_VERSION,
        "rules_hash": rules_hash(rules),
        "turn": turn,
        "max_turns": rules.max_turns,
        "board": {
            "size": rules.board_size,
            "burning_rings": rings,
            "safe_min": rings,
            "safe_max": rules.board_size - 1 - rings,
        },
        "you": _gladiator_view(state.glad(side), turn),
        "enemy": _gladiator_view(state.glad(side.other()), turn),
        "gift": {
            "floor": None if floor is None else floor.to_json(),
            "incoming": None if incoming is None else incoming.to_json(),
        },
        "legal_moves": [a.to_json() for a in legal_moves(state, side)],
    }


def _gladiator_from_view(view: JSONObject, turn: int) -> Gladiator:
    shield_raw = view.get("shield")
    loadout = Loadout(
        _json.get_enum(view, "weapon", Weapon),
        None if shield_raw is None else _json.get_enum(view, "shield", Shield),
    )
    effects = _json.as_object(view.get("effects"), "effects")
    helmet = _json.as_object(effects.get("helmet"), "helmet")
    laurel = _json.as_object(effects.get("laurel"), "laurel")
    helmet_left = _json.get_int(helmet, "turns_left")
    laurel_left = _json.get_int(laurel, "turns_left")
    last = view.get("last_action")
    last_action: Action | None = None if last is None else parse_action(last)
    if last is not None and last_action is None:
        raise InvalidStateError(f"invalid last_action {last!r}")
    return Gladiator(
        side=_json.get_enum(view, "side", Side.__getitem__),
        loadout=loadout,
        pos=Pos(*_json.get_int_pair(view, "pos")),
        hp=_json.get_int(view, "hp"),
        max_hp=_json.get_int(view, "max_hp"),
        guard_streak=_json.get_int(view, "guard_streak"),
        special_ready_turn=turn + _json.get_int(view, "special_ready_in"),
        attack_ready_turn=turn + _json.get_int(view, "attack_ready_in"),
        helmet_absorb=_json.get_int(helmet, "absorb") if helmet_left else 0,
        helmet_until=turn + helmet_left - 1 if helmet_left else 0,
        laurel_until=turn + laurel_left - 1 if laurel_left else 0,
        damage_dealt=_json.get_int(view, "damage_dealt"),
        last_action=last_action,
    )


def state_from_observation(
    obs: Mapping[str, JSONValue], *, rules: Rules = DEFAULT_RULES
) -> MatchState:
    """Rebuild a state ``step`` accepts, for look-ahead bots (R25).

    The PRNG is a fixed dummy, so stepping the rebuilt state is exact except for the tile and
    kind of a gift newly announced during the stepped turn.

    Raises:
        RulesMismatchError: If ``obs`` was produced under different rules.
        InvalidStateError: If ``obs`` is malformed.
    """
    obj = _json.as_object(dict(obs), "observation")
    if obj.get("rules_hash") != rules_hash(rules):
        raise RulesMismatchError("observation rules_hash does not match the given rules")
    turn = _json.get_int(obj, "turn")
    you = _gladiator_from_view(_json.as_object(obj.get("you"), "you"), turn)
    enemy = _gladiator_from_view(_json.as_object(obj.get("enemy"), "enemy"), turn)
    a, b = (you, enemy) if you.side is Side.A else (enemy, you)
    gift = _json.as_object(obj.get("gift"), "gift")
    return MatchState(
        rules=rules,
        seed=LOOKAHEAD_SEED,
        turn=turn - 1,
        gladiators=(a, b),
        rng=Pcg32.from_seed(LOOKAHEAD_SEED),
        floor_gift=_json.get_optional(gift, "floor", Gift.from_json),
        incoming_gift=_json.get_optional(gift, "incoming", IncomingGift.from_json),
    )
