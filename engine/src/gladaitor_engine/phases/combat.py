"""Phase 3: strikes against start tiles, then the pending ledger.

Rules R3, R4, R10, R14, R15 and R28.
"""

from __future__ import annotations

from ..actions import ActionType
from ..events import EventKind
from ..geometry import adjacent, in_reach, straight_direction
from ..state import MatchState
from ..types import Shield, Side, Weapon
from .context import PendingDamage, SpearHit, TurnContext
from .damage import apply_damage, compute_damage


def run(state: MatchState, ctx: TurnContext) -> None:
    """Resolve every strike from the start-of-turn picture, then apply all damage at once."""
    rules = state.rules
    for side in Side:
        is_attack = ctx.actions[side].type is ActionType.ATTACK
        if not (is_attack or ctx.lunging[side]):
            continue
        attacker, target = state.glad(side), state.glad(side.other())
        weapon = attacker.loadout.weapon if is_attack else Weapon.GLADIUS
        origin = ctx.start_pos[side] if is_attack else attacker.pos
        target_tile = ctx.start_pos[target.side]
        strike = "attack" if is_attack else "lunge"
        if not in_reach(origin, target_tile, weapon, rules):
            ctx.emit(EventKind.ATTACK_MISSED, side, strike=strike)
            continue

        guarded = ctx.guarding[target.side]
        block = rules.block_pct(target.loadout.shield) if guarded else 0
        if weapon is Weapon.AXE:
            block //= 2
        laurel = rules.laurel_pct if attacker.laurel_active(ctx.turn) else 100
        amount = compute_damage(rules.weapon_damage(weapon), laurel, block)
        ctx.ledger.append(PendingDamage(side, target.side, amount))
        ctx.emit(EventKind.ATTACK_HIT, side, strike=strike, target=target.side.name, damage=amount)
        if guarded and block > 0:
            ctx.emit(EventKind.BLOCKED, target.side, block_pct=block)
            if target.loadout.shield is Shield.PARMA and adjacent(attacker.pos, target.pos):
                ctx.ledger.append(PendingDamage(target.side, side, rules.riposte_damage))
                ctx.emit(EventKind.RIPOSTE, target.side, damage=rules.riposte_damage)
        if weapon is Weapon.SPEAR:
            direction = straight_direction(origin, target_tile)
            assert direction is not None  # spear reach is a straight line
            ctx.spear_hits.append(SpearHit(side, target.side, direction))

    for pending in ctx.ledger:
        removed = apply_damage(state.glad(pending.target), pending.amount, ctx)
        state.glad(pending.source).damage_dealt += removed
