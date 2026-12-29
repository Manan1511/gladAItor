"""Two tactical wrappers around the trained hybrid opponent model."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from .baseline import HybridBot

DELTAS = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}


class TacticalHybrid:
    """A pressure axe or spacing spear with trained-model fallback decisions."""

    def __init__(self, style: Literal["pressure", "spacing"]) -> None:
        """Select the plan and its loadout."""
        self.style = style
        self.loadout = (
            {"weapon": "axe"} if style == "pressure" else {"weapon": "spear", "shield": "scutum"}
        )
        self.hybrid = HybridBot(self.loadout)
        self._previous: tuple[int, int] | None = None
        self._stuck = 0
        self._turn = 0
        self._last_move: str | None = None

    def act(self, observation: Mapping[str, Any]) -> dict[str, str]:
        """Attack at real reach, avoid fire, and reposition when approaches stall."""
        me, enemy, board = observation["you"], observation["enemy"], observation["board"]
        position, target = tuple(me["pos"]), tuple(enemy["pos"])
        turn = observation["turn"]
        if turn <= self._turn:
            self._previous, self._stuck = None, 0
        self._stuck = self._stuck + 1 if position == self._previous else 0
        self._previous, self._turn = position, turn
        legal = observation["legal_moves"]
        distance = abs(position[0] - target[0]) + abs(position[1] - target[1])
        straight = position[0] == target[0] or position[1] == target[1]
        attack = {"type": "attack"}
        in_range = distance == 1 or (self.style == "spacing" and straight and distance == 2)
        if in_range and attack in legal:
            return attack
        if self.style == "pressure" and enemy["weapon"] == "spear" and distance <= 4:
            return self.hybrid.act(observation)

        candidates = []
        centre = (board["size"] - 1) / 2
        for direction, (dx, dy) in DELTAS.items():
            action = {"type": "move", "dir": direction}
            if action not in legal:
                continue
            x, y = position[0] + dx, position[1] + dy
            if (x, y) == target:
                continue
            gap = abs(x - target[0]) + abs(y - target[1])
            outside = sum(max(board["safe_min"] - c, 0, c - board["safe_max"]) for c in (x, y))
            future_fire = min(x, y, board["size"] - 1 - x, board["size"] - 1 - y)
            goal = gap if self.style == "pressure" else abs(gap - 2)
            alignment = 0 if x == target[0] or y == target[1] else 0.7
            score = 20 * outside + goal + 0.03 * (abs(x - centre) + abs(y - centre))
            if self.style == "spacing":
                score += alignment
            elif enemy["weapon"] == "spear" and gap >= 2 and (x == target[0] or y == target[1]):
                # Approach diagonally: entering a spear's row at reach two lets it
                # push us back before we can attack. Close from an offset instead.
                score += 3
            if self._stuck >= 1 and direction == self._last_move:
                score += 3
            score -= 0.01 * future_fire
            candidates.append((score, direction, action))
        if candidates and (distance > 1 or self._stuck >= 2):
            selected = min(candidates, key=lambda item: (item[0], item[1]))[2]
            self._last_move = selected["dir"]
            return selected
        self._last_move = None
        return self.hybrid.act(observation)
