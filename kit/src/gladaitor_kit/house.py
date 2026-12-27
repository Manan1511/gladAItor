"""The house bot league: scripted styles with mixed loadouts.

Every style is one :class:`Style`, a set of knobs on a single rule-based policy, so the
league covers the habits teams will meet (chargers, turtles, kiters, gift hunters, campers,
runners) without 20 copies of the same code. The trick bots from the design doc's balance
checks are styles here too.

Use a style in-process with :class:`HouseBot`, or write bot folders that the engine CLI and
the runner load with :func:`export`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from .board import (
    Action,
    Observation,
    Position,
    as_observation,
    centre,
    distance,
    fire_distance,
    gift_target,
    in_reach,
    legal_by_type,
    moves_by_target,
    pos,
)

GuardMode = Literal["never", "threat", "always"]
GiftMode = Literal["never", "closer", "always"]

GLADIUS_PARMA: Final = {"weapon": "gladius", "shield": "parma"}
GLADIUS_SCUTUM: Final = {"weapon": "gladius", "shield": "scutum"}
SPEAR_PARMA: Final = {"weapon": "spear", "shield": "parma"}
SPEAR_SCUTUM: Final = {"weapon": "spear", "shield": "scutum"}
AXE: Final = {"weapon": "axe"}


@dataclass(frozen=True, slots=True)
class Style:
    """One scripted style: a loadout and the knobs of the shared policy."""

    name: str
    loadout: Mapping[str, str]
    summary: str
    hold_range: int = 1
    """Preferred distance to the enemy; spears like 2."""
    approach: bool = True
    """Close in to ``hold_range``."""
    kite: bool = False
    """Step back when the enemy is closer than ``hold_range``."""
    guard: GuardMode = "never"
    """``threat``: guard when the enemy can hit us and we cannot hit it first."""
    retreat_below: float = 0.0
    """Run from the enemy below this fraction of max HP."""
    run_when_ahead: bool = False
    """Run once our HP is ahead."""
    gift: GiftMode = "never"
    """``closer``: go for a gift only when nearer to it than the enemy."""
    camp_centre: bool = False
    """Hold the centre tile and fight only what comes close."""
    use_special: bool = True
    patience: int = 0
    """Wait this many turns before moving at all."""
    tags: frozenset[str] = field(default_factory=frozenset)


STYLES: Final[tuple[Style, ...]] = (
    Style("plain", GLADIUS_PARMA, "Charges, lunges and attacks: the plain scripted bot."),
    Style("brawler", GLADIUS_SCUTUM, "Charges and trades blows behind a tall shield."),
    Style(
        "duelist",
        GLADIUS_PARMA,
        "Fights up close and guards when it is about to be hit.",
        guard="threat",
    ),
    Style("lunger", GLADIUS_PARMA, "Keeps two tiles away and lunges in.", hold_range=2, kite=True),
    Style("berserker", AXE, "Charges with the axe and never stops."),
    Style("woodsman", AXE, "Axe that goes for gifts it can reach first.", gift="closer"),
    Style("pikeman", SPEAR_SCUTUM, "Holds spear reach and pokes.", hold_range=2),
    Style(
        "hoplite",
        SPEAR_PARMA,
        "Holds spear reach, braces and guards under threat.",
        hold_range=2,
        guard="threat",
    ),
    Style(
        "kiter",
        SPEAR_PARMA,
        "Trick bot: steps back to keep its distance.",
        hold_range=2,
        kite=True,
        tags=frozenset({"trick"}),
    ),
    Style(
        "turtle",
        GLADIUS_SCUTUM,
        "Trick bot: guards at every chance.",
        guard="always",
        tags=frozenset({"trick"}),
    ),
    Style(
        "turtle_spear",
        SPEAR_SCUTUM,
        "Guards at every chance with a spear.",
        guard="always",
        hold_range=2,
    ),
    Style(
        "runner",
        GLADIUS_PARMA,
        "Trick bot: runs away once ahead.",
        run_when_ahead=True,
        tags=frozenset({"trick"}),
    ),
    Style(
        "runner_spear",
        SPEAR_SCUTUM,
        "Spear that runs once ahead.",
        hold_range=2,
        run_when_ahead=True,
    ),
    Style(
        "gift_hunter",
        GLADIUS_PARMA,
        "Trick bot: chases every gift.",
        gift="always",
        tags=frozenset({"trick"}),
    ),
    Style("gift_hunter_axe", AXE, "Axe that chases every gift.", gift="always"),
    Style(
        "camper",
        GLADIUS_SCUTUM,
        "Trick bot: camps the centre.",
        camp_centre=True,
        guard="threat",
        tags=frozenset({"trick"}),
    ),
    Style(
        "camper_spear",
        SPEAR_PARMA,
        "Camps the centre with a spear.",
        camp_centre=True,
        hold_range=2,
    ),
    Style(
        "counter",
        GLADIUS_PARMA,
        "Waits for the enemy to come, then punishes.",
        approach=False,
        guard="threat",
    ),
    Style(
        "coward",
        SPEAR_SCUTUM,
        "Spear that runs below 30% HP.",
        hold_range=2,
        retreat_below=0.3,
        guard="threat",
    ),
    Style("chaser", SPEAR_PARMA, "Spear that walks straight in and attacks.", hold_range=1),
    Style("slow_starter", AXE, "Axe that waits ten turns, then charges.", patience=10),
    Style("no_special", GLADIUS_PARMA, "Never lunges.", use_special=False),
    Style(
        "champion",
        GLADIUS_SCUTUM,
        "The practice-arena guardian: closes in behind a tall shield, guards when about "
        "to be hit and lunges. The strongest scripted style against the careful bot.",
        guard="threat",
    ),
)
"""The league. Names are unique and safe as folder names."""

STYLE_NAMES: Final = tuple(style.name for style in STYLES)
TRICK_BOTS: Final = tuple(style.name for style in STYLES if "trick" in style.tags)
_BY_NAME: Final = {style.name: style for style in STYLES}


def style(name: str) -> Style:
    """Look up a style by name.

    Raises:
        KeyError: If there is no such style.
    """
    try:
        return _BY_NAME[name]
    except KeyError:
        raise KeyError(f"unknown house style {name!r}; choose from {STYLE_NAMES}") from None


@dataclass(frozen=True, slots=True)
class _Turn:
    """Everything the rules read about one decision, computed once."""

    spec: Style
    obs: Observation
    here: Position
    there: Position
    gap: int
    legal: Mapping[str, Action]
    steps: Mapping[Position, Action]
    safe_steps: Mapping[Position, Action]

    @property
    def threatened(self) -> bool:
        """Whether the enemy can hit us this turn."""
        enemy = self.obs["enemy"]
        return in_reach(self.there, self.here, enemy["weapon"]) and enemy["attack_ready_in"] == 0

    def step_toward(self, goal: Position) -> Action | None:
        """The safe step that gets closest to ``goal``, if it gets closer."""
        best = _best(self.safe_steps, lambda t: distance(t, goal))
        if best is not None and distance(best[0], goal) < distance(self.here, goal):
            return best[1]
        return None

    def step_away(self) -> Action | None:
        """The safe step that gets furthest from the enemy, if it gets further."""
        best = _best(self.safe_steps, lambda t: -distance(t, self.there))
        if best is not None and distance(best[0], self.there) > self.gap:
            return best[1]
        return None


def _escape_fire(t: _Turn) -> Action | None:
    board = t.obs["board"]
    danger = fire_distance(t.here, board)
    if danger:
        for target, move in t.steps.items():
            if fire_distance(target, board) < danger:
                return move
    return None


def _always_guard(t: _Turn) -> Action | None:
    return t.legal.get("guard") if t.spec.guard == "always" else None


def _strike(t: _Turn) -> Action | None:
    can_hit = in_reach(t.here, t.there, t.obs["you"]["weapon"]) and "attack" in t.legal
    if t.spec.guard == "threat" and t.threatened and not can_hit and "guard" in t.legal:
        return t.legal["guard"]
    return t.legal["attack"] if can_hit else None


def _use_special(t: _Turn) -> Action | None:
    weapon = t.obs["you"]["weapon"]
    if t.spec.use_special and "special" in t.legal and _special(weapon, t.here, t.there, t.gap):
        return t.legal["special"]
    return None


def _flee(t: _Turn) -> Action | None:
    me, enemy = t.obs["you"], t.obs["enemy"]
    hurt = me["hp"] < t.spec.retreat_below * me["max_hp"]
    ahead = t.spec.run_when_ahead and me["hp"] > enemy["hp"]
    return t.step_away() if hurt or ahead else None


def _chase_gift(t: _Turn) -> Action | None:
    gift = gift_target(t.obs["gift"])
    if gift is None or t.spec.gift == "never":
        return None
    if t.spec.gift == "always" or distance(t.here, gift) < distance(t.there, gift):
        return t.step_toward(gift)
    return None


def _camp(t: _Turn) -> Action | None:
    if not t.spec.camp_centre:
        return None
    middle = centre(t.obs["board"])
    toward = t.step_toward(middle) if t.here != middle else None
    if toward is not None:
        return toward
    return t.legal.get("guard", t.legal["wait"]) if t.threatened else t.legal["wait"]


def _kite(t: _Turn) -> Action | None:
    return t.step_away() if t.spec.kite and t.gap < t.spec.hold_range else None


def _hold(t: _Turn) -> Action | None:
    if t.obs["turn"] <= t.spec.patience or not t.spec.approach:
        return t.legal["wait"]
    return None


def _approach(t: _Turn) -> Action | None:
    if t.gap <= t.spec.hold_range:
        return None
    best = _best(t.safe_steps, lambda tile: _approach_cost(tile, t.there, t.spec))
    current = _approach_cost(t.here, t.there, t.spec)
    if best is not None and _approach_cost(best[0], t.there, t.spec) < current:
        return best[1]
    return None


_RULES: Final[tuple[Callable[[_Turn], Action | None], ...]] = (
    _escape_fire,
    _always_guard,
    _strike,
    _use_special,
    _flee,
    _chase_gift,
    _camp,
    _kite,
    _hold,
    _approach,
)
"""The shared policy: the first rule with an answer decides; otherwise wait."""


def choose(spec: Style, raw: Mapping[str, object]) -> Action:
    """The style's action for one observation."""
    obs = as_observation(raw)
    here, there = pos(obs["you"]), pos(obs["enemy"])
    steps = moves_by_target(obs)
    board = obs["board"]
    turn = _Turn(
        spec=spec,
        obs=obs,
        here=here,
        there=there,
        gap=distance(here, there),
        legal=legal_by_type(obs),
        steps=steps,
        safe_steps={t: m for t, m in steps.items() if fire_distance(t, board) == 0},
    )
    for rule in _RULES:
        action = rule(turn)
        if action is not None:
            return action
    return turn.legal["wait"]


def _special(weapon: str, here: Position, there: Position, gap: int) -> bool:
    """Lunge from two tiles away; brace when the enemy is about to step adjacent."""
    if weapon == "gladius":
        return gap == 2
    if weapon == "spear":
        return gap == 2 and not in_reach(here, there, weapon)
    return False


def _approach_cost(tile: Position, enemy: Position, spec: Style) -> int:
    """How far ``tile`` is from a tile at ``hold_range`` in a straight line (spears)."""
    gap = distance(tile, enemy)
    if spec.hold_range >= 2 and tile[0] != enemy[0] and tile[1] != enemy[1]:
        gap += 1  # spears only hit along rows and columns
    return abs(gap - spec.hold_range)


def _best(
    steps: Mapping[Position, Action], key: Callable[[Position], int]
) -> tuple[Position, Action] | None:
    """The step minimising ``key``, ties broken by the engine's legal-move order."""
    return min(steps.items(), key=lambda item: key(item[0]), default=None)


class HouseBot:
    """A house style as an in-process bot (``loadout`` plus ``act``)."""

    def __init__(self, name: str) -> None:
        """Create the bot for style ``name``."""
        self.style = style(name)
        self.loadout: dict[str, str] = dict(self.style.loadout)

    def act(self, observation: Observation | Mapping[str, object]) -> Action:
        """Choose this turn's action."""
        return choose(self.style, observation)


_FOLDER_TEMPLATE: Final = '''"""House bot {name!r}: {summary}"""

from gladaitor_kit.house import HouseBot

_BOT = HouseBot({name!r})
LOADOUT = _BOT.loadout


def act(observation):
    """Delegate to the kit's {name!r} style."""
    return _BOT.act(observation)
'''


def export(target: str | Path, names: tuple[str, ...] = STYLE_NAMES) -> list[Path]:
    """Write one bot folder per style under ``target`` and return the folders.

    The folders import ``gladaitor_kit``, so they run wherever the kit is installed: a
    laptop, the engine CLI and the runner's worker image.

    Raises:
        FileExistsError: If a folder for one of the styles already exists.
    """
    root = Path(target)
    written = []
    for name in names:
        spec = style(name)
        folder = root / name
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "main.py").write_text(
            _FOLDER_TEMPLATE.format(name=name, summary=spec.summary),
            encoding="utf-8",
            newline="\n",
        )
        written.append(folder)
    return written
