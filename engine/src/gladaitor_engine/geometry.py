"""Board geometry: distances, reach and fire rings. Orthogonal metric everywhere (R5, R6)."""

from __future__ import annotations

from .config import Rules
from .types import Dir, Pos, Weapon


def in_bounds(pos: Pos, size: int) -> bool:
    """Whether ``pos`` is on a ``size`` x ``size`` board."""
    return 0 <= pos.x < size and 0 <= pos.y < size


def manhattan(a: Pos, b: Pos) -> int:
    """Orthogonal (taxicab) distance."""
    return abs(a.x - b.x) + abs(a.y - b.y)


def adjacent(a: Pos, b: Pos) -> bool:
    """Orthogonally adjacent ("the next tile", R6)."""
    return manhattan(a, b) == 1


def center(size: int) -> Pos:
    """The centre tile of an odd-sized board."""
    return Pos(size // 2, size // 2)


def straight_direction(src: Pos, dst: Pos) -> Dir | None:
    """Cardinal direction from ``src`` to ``dst`` if they share a row or column, else None."""
    if src == dst:
        return None
    if src.x == dst.x:
        return Dir.S if dst.y > src.y else Dir.N
    if src.y == dst.y:
        return Dir.E if dst.x > src.x else Dir.W
    return None


def in_reach(attacker: Pos, target: Pos, weapon: Weapon, rules: Rules) -> bool:
    """Whether ``weapon`` at ``attacker`` reaches ``target`` (R5).

    Gladius and axe hit an orthogonally adjacent tile. The spear hits 1 to ``spear_reach``
    tiles away in a straight row or column, never diagonally.
    """
    if weapon is Weapon.SPEAR:
        return (
            straight_direction(attacker, target) is not None
            and manhattan(attacker, target) <= rules.spear_reach
        )
    return adjacent(attacker, target)


def lunge_direction(src: Pos, enemy: Pos) -> Dir:
    """Auto-step direction toward the enemy (R2): the axis with the larger gap, vertical on ties.

    Stepping toward a tile that is on the board never leaves the board, so R2's "try the other
    axis if off the board" fallback cannot trigger and is not implemented.
    """
    dx, dy = enemy.x - src.x, enemy.y - src.y
    if abs(dy) >= abs(dx):
        return Dir.S if dy > 0 else Dir.N
    return Dir.E if dx > 0 else Dir.W


def ring_of(pos: Pos, size: int) -> int:
    """Ring index: 0 is the outermost ring, ``size // 2`` is the centre tile."""
    return min(pos.x, pos.y, size - 1 - pos.x, size - 1 - pos.y)


def burning_rings(turn: int, rules: Rules) -> int:
    """Number of outer rings burning on ``turn`` (R20). The centre tile never burns."""
    if turn < rules.fire_start_turn:
        return 0
    lit = (turn - rules.fire_start_turn) // rules.fire_ring_interval + 1
    return min(lit, rules.board_size // 2)


def is_burning(pos: Pos, turn: int, rules: Rules) -> bool:
    """Whether ``pos`` burns on ``turn``."""
    return ring_of(pos, rules.board_size) < burning_rings(turn, rules)
