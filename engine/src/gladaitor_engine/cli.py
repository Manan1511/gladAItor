"""``gladaitor`` command line: ``play``, ``show``, ``verify`` and ``bench`` (stdlib only).

Exit codes: 0 ok, 1 verify mismatch, 2 usage error, 3 bot load error.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final, TextIO, cast

from .builtin_bots import IdleBot, RandomBot
from .config import DEFAULT_RULES, Rules
from .errors import GladaitorError, InvalidStateError, ReplayMismatchError, RulesMismatchError
from .geometry import burning_rings, ring_of
from .match import Bot, play_match
from .replay import ReplayWriter, load_replay, verify_replay
from .types import JSONObject, JSONValue, Pos

EXIT_OK: Final = 0
EXIT_MISMATCH: Final = 1
EXIT_USAGE: Final = 2
EXIT_BOT_LOAD: Final = 3

_SANDBOX_WARNING: Final = (
    "warning: `gladaitor play` runs bot code in this process with no sandbox. "
    "Only use it with bots you trust."
)


class BotSpecError(ValueError):
    """A bot argument could not be turned into a bot."""


def parse_bot_spec(spec: str, seed: int) -> Bot:
    """Build a built-in bot from ``name[:weapon[+shield]]``, e.g. ``random:spear+scutum``.

    Bot folders (``main.py`` with ``LOADOUT`` and ``act``) are loaded by ``loader.py`` (M2).
    """
    name, _, gear = spec.partition(":")
    loadout: dict[str, JSONValue] = {"weapon": "gladius", "shield": "parma"}
    if gear:
        weapon, _, shield = gear.partition("+")
        loadout = {"weapon": weapon} if not shield else {"weapon": weapon, "shield": shield}
    if name == "random":
        return RandomBot(seed=seed, loadout=loadout)
    if name == "idle":
        return IdleBot(loadout=loadout)
    raise BotSpecError(f"unknown bot {spec!r}: use random or idle (bot folders arrive in M2)")


# ---------------------------------------------------------------------------- show


# ``show`` reads replays that ``load_replay`` accepted and the replay schema describes, so
# it treats them as loosely typed JSON (``Any``) instead of re-validating every field.


def _fmt_glad(glad: dict[str, Any]) -> str:
    gear = "+".join(str(v) for v in glad["loadout"].values())
    effects = []
    if glad["helmet_absorb"]:
        effects.append(f"helmet {glad['helmet_absorb']} until t{glad['helmet_until']}")
    if glad["laurel_until"]:
        effects.append(f"laurel until t{glad['laurel_until']}")
    return (
        f"{glad['side']} {gear:<14} at {tuple(glad['pos'])!s:<8} hp {glad['hp']:>3}/"
        f"{glad['max_hp']}  special@t{glad['special_ready_turn']}"
        f"  attack@t{glad['attack_ready_turn']}  guard x{glad['guard_streak']}"
        + (f"  [{', '.join(effects)}]" if effects else "")
    )


def _fmt_event(event: dict[str, Any]) -> str:
    who = f"{event['side']} " if "side" in event else ""
    details = ", ".join(f"{k}={v}" for k, v in event.items() if k not in ("kind", "turn", "side"))
    return f"  - {who}{event['kind']}" + (f" ({details})" if details else "")


def _board(state: dict[str, Any], rules: Rules) -> list[str]:
    marks: dict[tuple[int, int], str] = {}
    if state["floor_gift"]:
        x, y = state["floor_gift"]["pos"]
        marks[(x, y)] = "*"
    for glad in state["gladiators"]:
        x, y = glad["pos"]
        marks[(x, y)] = glad["side"]
    rings = burning_rings(state["turn"], rules)
    rows = []
    for y in range(rules.board_size):
        cells = (
            marks.get((x, y), "#" if ring_of(Pos(x, y), rules.board_size) < rings else ".")
            for x in range(rules.board_size)
        )
        rows.append("    " + " ".join(cells))
    return rows


def render_replay(doc: JSONObject, out: TextIO, *, first: int, last: int, board: bool) -> None:
    """Print turns ``first``..``last`` of a replay as plain text."""
    replay = cast(dict[str, Any], doc)
    rules = Rules.from_json(replay["rules"])
    meta = replay.get("meta") or {}
    out.write(f"seed {replay['seed']}  rules {replay['rules_hash']}")
    out.write(f"  engine {replay['engine_version']}" + (f"  {meta}\n" if meta else "\n"))
    for entry in replay["turns"]:
        if not first <= entry["turn"] <= last:
            continue
        moves, state = entry["moves"], entry["state"]
        out.write(f"\nturn {entry['turn']}: A {moves['A']}  B {moves['B']}\n")
        for glad in state["gladiators"]:
            out.write(f"  {_fmt_glad(glad)}\n")
        gifts = [f"{k}: {state[k]}" for k in ("floor_gift", "incoming_gift") if state[k]]
        if gifts:
            out.write(f"  gifts: {'; '.join(gifts)}\n")
        if entry.get("notes"):
            out.write(f"  notes: {entry['notes']}\n")
        for event in entry["events"]:
            out.write(_fmt_event(event) + "\n")
        if board:
            out.write("\n".join(_board(state, rules)) + "\n")
    if "forfeit" in replay:
        out.write(f"\nforfeit: {replay['forfeit']}\n")
    out.write(f"\nresult: {replay.get('result')}\n")


# ---------------------------------------------------------------------------- commands


def _cmd_play(args: argparse.Namespace) -> int:
    print(_SANDBOX_WARNING, file=sys.stderr)
    try:
        bot_a = parse_bot_spec(args.bot_a, args.seed)
        bot_b = parse_bot_spec(args.bot_b, args.seed + 1)
    except BotSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BOT_LOAD
    rules = DEFAULT_RULES
    if args.rules:
        rules = Rules.from_json(json.loads(Path(args.rules).read_text(encoding="utf-8")))
    writer = ReplayWriter({"bot_a": args.bot_a, "bot_b": args.bot_b})
    try:
        outcome = play_match(bot_a, bot_b, args.seed, rules=rules, replay=writer)
    except GladaitorError as exc:  # e.g. an invalid loadout in the bot spec
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BOT_LOAD
    if args.out:
        writer.save(args.out)
    if not args.quiet:
        print(outcome.to_json())
    return EXIT_OK


def _cmd_show(args: argparse.Namespace) -> int:
    doc = load_replay(args.replay)
    first, last = args.from_turn, args.to_turn
    if args.turn is not None:
        first = last = args.turn
    render_replay(doc, sys.stdout, first=first, last=last, board=args.board)
    return EXIT_OK


def _cmd_verify(args: argparse.Namespace) -> int:
    status = EXIT_OK
    for path in args.replays:
        try:
            outcome = verify_replay(load_replay(path))
        except (ReplayMismatchError, RulesMismatchError, InvalidStateError) as exc:
            print(f"FAIL {path}: {exc}")
            status = EXIT_MISMATCH
        else:
            print(f"ok   {path}: {outcome.to_json()}")
    return status


def _cmd_bench(args: argparse.Namespace) -> int:
    turns = 0
    started = time.perf_counter()
    for i in range(args.matches):
        seed = args.seed + i
        outcome = play_match(RandomBot(seed), RandomBot(seed + 1), seed)
        turns += outcome.turn
    elapsed = time.perf_counter() - started
    print(
        f"{args.matches} matches, {turns} turns in {elapsed:.2f}s: "
        f"{turns / elapsed:,.0f} turns/s, {elapsed / turns * 1e6:.1f} us per turn "
        "(includes observation and bot time)"
    )
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    """The ``gladaitor`` argument parser."""
    parser = argparse.ArgumentParser(prog="gladaitor", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    play = sub.add_parser("play", help="play two trusted bots locally (no sandbox)")
    play.add_argument("bot_a", help="built-in bot: random|idle[:weapon[+shield]]")
    play.add_argument("bot_b", help="built-in bot: random|idle[:weapon[+shield]]")
    play.add_argument("--seed", type=int, default=0)
    play.add_argument("--out", type=Path, help="write the replay here (.json or .json.gz)")
    play.add_argument("--rules", type=Path, help="rules JSON (defaults otherwise)")
    play.add_argument("--quiet", action="store_true")
    play.set_defaults(func=_cmd_play)

    show = sub.add_parser("show", help="print a replay as text")
    show.add_argument("replay", type=Path)
    show.add_argument("--turn", type=int)
    show.add_argument("--from", dest="from_turn", type=int, default=0)
    show.add_argument("--to", dest="to_turn", type=int, default=sys.maxsize)
    show.add_argument("--board", action="store_true", help="add an ASCII board per turn")
    show.set_defaults(func=_cmd_show)

    verify = sub.add_parser("verify", help="re-simulate replays and compare")
    verify.add_argument("replays", type=Path, nargs="+")
    verify.set_defaults(func=_cmd_verify)

    bench = sub.add_parser("bench", help="measure random-match throughput")
    bench.add_argument("--matches", type=int, default=200)
    bench.add_argument("--seed", type=int, default=0)
    bench.set_defaults(func=_cmd_bench)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except (OSError, InvalidStateError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return code


if __name__ == "__main__":
    sys.exit(main())
