"""Run mirrored strategy cross-play samples for spear and axe bots.

Usage:
    python scripts/spear_axe_crossplay.py --games-per-side 20 --seed 20261230 --out report.json

Each listed pairing gets the requested number of seeds in each starting side.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import gladaitor_engine as ge
from gladaitor_kit.baseline import HybridBot
from gladaitor_kit.careful import CarefulBot
from gladaitor_kit.house import HouseBot
from gladaitor_kit.tactical_hybrid import TacticalHybrid

SPEARS = {
    "careful-parma": lambda seed: CarefulBot(
        {"weapon": "spear", "shield": "parma"}, salt=seed
    ),
    "careful-scutum": lambda seed: CarefulBot(
        {"weapon": "spear", "shield": "scutum"}, salt=seed
    ),
    "hybrid-parma": lambda seed: HybridBot(
        {"weapon": "spear", "shield": "parma"}
    ),
    "hybrid-scutum": lambda seed: HybridBot(
        {"weapon": "spear", "shield": "scutum"}
    ),
    "house-pikeman": lambda seed: HouseBot("pikeman"),
    "house-hoplite": lambda seed: HouseBot("hoplite"),
    "house-kiter": lambda seed: HouseBot("kiter"),
    "tactical-spacing": lambda seed: TacticalHybrid("spacing"),
}
AXES = {
    "careful": lambda seed: CarefulBot({"weapon": "axe"}, salt=seed),
    "hybrid": lambda seed: HybridBot({"weapon": "axe"}),
    "house-berserker": lambda seed: HouseBot("berserker"),
    "tactical-pressure": lambda seed: TacticalHybrid("pressure"),
}
PAIRS = (
    ("careful-parma", "careful"),
    ("careful-scutum", "careful"),
    ("hybrid-parma", "hybrid"),
    ("hybrid-scutum", "hybrid"),
    ("house-pikeman", "house-berserker"),
    ("house-hoplite", "house-berserker"),
    ("house-kiter", "tactical-pressure"),
    ("careful-parma", "tactical-pressure"),
    ("careful-scutum", "tactical-pressure"),
    ("hybrid-scutum", "tactical-pressure"),
    ("tactical-spacing", "tactical-pressure"),
)


def play(
    spear_name: str, axe_name: str, seed: int, spear_is_a: bool
) -> tuple[float, int]:
    """Play a match and return the spear's score plus its length."""
    spear = SPEARS[spear_name](seed + 31)
    axe = AXES[axe_name](seed + 79)
    bot_a, bot_b = (spear, axe) if spear_is_a else (axe, spear)
    state = ge.new_match(
        ge.parse_loadout(dict(bot_a.loadout)),
        ge.parse_loadout(dict(bot_b.loadout)),
        seed,
    )
    while state.outcome is None:
        a = ge.observation(state, ge.Side.A)
        b = ge.observation(state, ge.Side.B)
        move_a = ge.parse_action(bot_a.act(a)) or ge.ALL_ACTIONS[-1]
        move_b = ge.parse_action(bot_b.act(b)) or ge.ALL_ACTIONS[-1]
        state = ge.step(state, move_a, move_b).state

    winner = state.outcome.winner
    if winner is None:
        score = 0.5
    else:
        score = float((winner is ge.Side.A) == spear_is_a)
    return score, state.outcome.turn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games-per-side", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20261230)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.games_per_side < 1:
        parser.error("--games-per-side must be positive")

    rows = []
    for index, (spear_name, axe_name) in enumerate(PAIRS):
        scores, turns = [], []
        for repeat in range(args.games_per_side):
            seed = args.seed + index * 1000 + repeat
            for spear_is_a in (True, False):
                side_seed = seed if spear_is_a else seed + 100_000
                score, turn = play(spear_name, axe_name, side_seed, spear_is_a)
                scores.append(score)
                turns.append(turn)
        row = {
            "spear": spear_name,
            "axe": axe_name,
            "games": len(scores),
            "spear_score_pct": round(100 * statistics.fmean(scores), 1),
            "median_turn": statistics.median(turns),
        }
        rows.append(row)
        print(
            f"{spear_name:20s} vs {axe_name:20s}: "
            f"{row['spear_score_pct']:5.1f}% spear ({len(scores)} games)",
            flush=True,
        )

    payload = {
        "games_per_side": args.games_per_side,
        "seed": args.seed,
        "rules_hash": ge.rules_hash(ge.DEFAULT_RULES),
        "results": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
