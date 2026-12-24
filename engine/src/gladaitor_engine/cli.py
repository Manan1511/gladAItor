"""``gladaitor`` command line: ``play``, ``show``, ``verify`` and ``bench`` (stdlib only).

Exit codes: 0 ok, 1 verify mismatch, 2 usage error or unreadable input, 3 bot load error.
Bad input is reported in one line on stderr, never as a traceback.
"""

from __future__ import annotations

import argparse
import io
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final, TextIO, cast

from . import _json
from .builtin_bots import RandomBot
from .config import DEFAULT_RULES, Rules
from .errors import (
    BotLoadError,
    GladaitorError,
    InvalidStateError,
    ReplayMismatchError,
    RulesMismatchError,
)
from .geometry import burning_rings, ring_of
from .loader import resolve_bot
from .match import play_match
from .replay import ReplayWriter, load_replay, verify_replay
from .rng import MAX_SEED
from .types import JSONObject, Pos

EXIT_OK: Final = 0
EXIT_MISMATCH: Final = 1
EXIT_USAGE: Final = 2
EXIT_BOT_LOAD: Final = 3

_SANDBOX_WARNING: Final = (
    "warning: `gladaitor play` runs bot code in this process with no sandbox. "
    "Only use it with bots you trust."
)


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


def _seed(text: str) -> int:
    """``argparse`` type for a match seed."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from None
    if not 0 <= value < MAX_SEED:
        raise argparse.ArgumentTypeError(f"must be in [0, 2**63), got {value}")
    return value


def _positive(text: str) -> int:
    """``argparse`` type for a count of at least one."""
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return value


def _load_rules(path: Path) -> Rules:
    """Read a rules file. Every way it can be wrong is a ``GladaitorError`` or ``OSError``."""
    return Rules.from_json(_json.decode_document(path.read_bytes(), str(path)))


def _check_output_path(path: Path) -> None:
    """Fail before a match if ``path`` clearly cannot be written.

    Permission problems still surface at save time; this catches the common typos.
    """
    if path.is_dir():
        raise IsADirectoryError(f"--out {path} is a folder; give a file name")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"--out folder {path.parent} does not exist")


def _cmd_play(args: argparse.Namespace) -> int:
    print(_SANDBOX_WARNING, file=sys.stderr)
    # Cheap checks first: a typo should not wait for bot code to be imported or a match
    # to be played.
    if args.out is not None:
        _check_output_path(args.out)
    rules = _load_rules(args.rules) if args.rules else DEFAULT_RULES
    try:
        bot_a = resolve_bot(args.bot_a, args.seed)
        bot_b = resolve_bot(args.bot_b, args.seed + 1)
    except BotLoadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BOT_LOAD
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
    # Render into a buffer, so a malformed replay prints an error and no half a printout.
    buffer = io.StringIO()
    try:
        render_replay(doc, buffer, first=first, last=last, board=args.board)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        # ``show`` reads loosely typed JSON; any of these means a field is missing or odd.
        detail = f"missing field {exc}" if isinstance(exc, KeyError) else str(exc)
        print(f"error: {args.replay} is not a well-formed replay ({detail})", file=sys.stderr)
        return EXIT_USAGE
    sys.stdout.write(buffer.getvalue())
    return EXIT_OK


def _cmd_verify(args: argparse.Namespace) -> int:
    """Check every file, even after a failure; the exit code is the worst seen."""
    status = EXIT_OK
    for path in args.replays:
        try:
            doc = load_replay(path)
        except (OSError, InvalidStateError) as exc:
            print(f"FAIL {path}: cannot read replay: {exc}")
            status = max(status, EXIT_USAGE)
            continue
        try:
            outcome = verify_replay(doc)
        except (ReplayMismatchError, RulesMismatchError, InvalidStateError) as exc:
            print(f"FAIL {path}: {exc}")
            status = max(status, EXIT_MISMATCH)
        else:
            print(f"ok   {path}: {outcome.to_json()}")
    return status


def _cmd_bench(args: argparse.Namespace) -> int:
    if args.seed + args.matches > MAX_SEED:
        print(
            f"error: seeds {args.seed}..{args.seed + args.matches - 1} exceed 2**63",
            file=sys.stderr,
        )
        return EXIT_USAGE
    turns = 0
    started = time.perf_counter()
    for i in range(args.matches):
        seed = args.seed + i
        outcome = play_match(RandomBot(seed), RandomBot(seed + 1), seed)
        turns += outcome.turn
    elapsed = max(time.perf_counter() - started, 1e-9)  # coarse clocks can report 0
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
    play.add_argument("bot_a", help="bot folder, or random|idle[:weapon[+shield]]")
    play.add_argument("bot_b", help="bot folder, or random|idle[:weapon[+shield]]")
    play.add_argument("--seed", type=_seed, default=0, help="match seed in [0, 2**63)")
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
    bench.add_argument("--matches", type=_positive, default=200)
    bench.add_argument("--seed", type=_seed, default=0)
    bench.set_defaults(func=_cmd_bench)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the process exit code."""
    args = build_parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except (OSError, GladaitorError) as exc:  # unreadable files, invalid rules or replays
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return code


if __name__ == "__main__":
    sys.exit(main())
