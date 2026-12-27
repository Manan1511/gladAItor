"""Observation types and board geometry shared by every kit bot.

Everything here reads the engine's observation JSON (see ``docs/api.md``), so it works the
same inside a sandboxed worker and in a local training loop.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final, TypedDict, cast

Position = tuple[int, int]
Action = dict[str, str]

DELTAS: Final[Mapping[str, Position]] = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}
SPEAR_REACH: Final = 2
"""The default rules' spear reach. Every other weapon reaches one tile."""


class Helmet(TypedDict):
    """An active bronze helmet."""

    absorb: int
    turns_left: int


class Laurel(TypedDict):
    """An active laurel of fury."""

    turns_left: int


class Effects(TypedDict):
    """Gift effects on a gladiator."""

    helmet: Helmet
    laurel: Laurel


class Fighter(TypedDict):
    """One gladiator as the observation shows it."""

    side: str
    pos: list[int]
    hp: int
    max_hp: int
    weapon: str
    shield: str | None
    special_ready_in: int
    attack_ready_in: int
    guard_streak: int
    damage_dealt: int
    effects: Effects
    last_action: Action | None


class Board(TypedDict):
    """Board size and the safe zone (inclusive bounds on both axes)."""

    size: int
    burning_rings: int
    safe_min: int
    safe_max: int


class GiftSpot(TypedDict, total=False):
    """A gift on the floor (``kind``, ``pos``) or incoming (plus ``lands_on``)."""

    kind: str
    pos: list[int]
    lands_on: int


class GiftInfo(TypedDict):
    """The floor gift and the announced incoming gift, either possibly ``None``."""

    floor: GiftSpot | None
    incoming: GiftSpot | None


class Observation(TypedDict):
    """The observation JSON a bot's ``act`` receives."""

    schema_version: int
    rules_hash: str
    turn: int
    max_turns: int
    board: Board
    you: Fighter
    enemy: Fighter
    gift: GiftInfo
    legal_moves: list[Action]


def as_observation(raw: Mapping[str, object]) -> Observation:
    """View engine observation JSON through the typed shape (no copy, no validation)."""
    return cast(Observation, raw)


def pos(fighter: Fighter) -> Position:
    """Return a fighter's ``[x, y]`` as a tuple."""
    x, y = fighter["pos"]
    return x, y


def distance(a: Position, b: Position) -> int:
    """Count orthogonal steps between two tiles."""
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def step_to(origin: Position, direction: str) -> Position:
    """Return the tile one step from ``origin`` in ``direction``."""
    dx, dy = DELTAS[direction]
    return origin[0] + dx, origin[1] + dy


def fire_distance(tile: Position, board: Board) -> int:
    """Steps from ``tile`` back into the safe zone; 0 means the tile is safe."""
    low, high = board["safe_min"], board["safe_max"]
    return sum(max(low - coord, 0, coord - high) for coord in tile)


def centre(board: Board) -> Position:
    """The middle tile of the board."""
    middle = board["size"] // 2
    return middle, middle


def in_reach(attacker: Position, target: Position, weapon: str) -> bool:
    """Whether ``weapon`` at ``attacker`` hits ``target`` (spears strike in straight lines)."""
    gap = distance(attacker, target)
    if weapon == "spear":
        return 1 <= gap <= SPEAR_REACH and (attacker[0] == target[0] or attacker[1] == target[1])
    return gap == 1


def gift_target(gift: GiftInfo) -> Position | None:
    """The tile of the gift on the floor, else of the incoming one, else ``None``."""
    for spot in (gift["floor"], gift["incoming"]):
        if spot is not None and "pos" in spot:
            x, y = spot["pos"]
            return x, y
    return None


def moves_by_target(observation: Observation) -> dict[Position, Action]:
    """Legal moves keyed by destination, in the engine's legal-move order.

    Moves onto the enemy's tile are left out: they are legal but always blocked.
    """
    here, enemy = pos(observation["you"]), pos(observation["enemy"])
    targets: dict[Position, Action] = {}
    for move in observation["legal_moves"]:
        if move["type"] == "move":
            target = step_to(here, move["dir"])
            if target != enemy:
                targets[target] = move
    return targets


def legal_by_type(observation: Observation) -> dict[str, Action]:
    """The first legal action of each type (``move``, ``attack``, ``guard``, ...)."""
    found: dict[str, Action] = {}
    for move in observation["legal_moves"]:
        found.setdefault(move["type"], move)
    return found
