"""The ``gladaitor-kit`` command: scaffold bots, export the league, balance, record, train.

Exit codes: 0 success, 1 a balance target missed under ``--check``, 2 a usage or input error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

import gladaitor_engine as ge

from . import __version__, balance, dataset, house
from .oppmodel import OpponentModel, pretrained, train

EXIT_OK: Final = 0
EXIT_CHECK_FAILED: Final = 1
EXIT_USAGE: Final = 2

TEMPLATES: Final = {
    "scripted": '''"""My GladAItor bot: a hand-written script to start from."""

LOADOUT = {"weapon": "gladius", "shield": "parma"}


def act(observation):
    """Attack when adjacent, otherwise step toward the enemy, otherwise wait."""
    me, enemy = observation["you"], observation["enemy"]
    (x, y), (ex, ey) = me["pos"], enemy["pos"]
    legal = observation["legal_moves"]
    if abs(x - ex) + abs(y - ey) == 1 and {"type": "attack"} in legal:
        return {"type": "attack"}
    for move in legal:
        if move["type"] == "move":
            dx, dy = {"N": (0, -1), "E": (1, 0), "S": (0, 1), "W": (-1, 0)}[move["dir"]]
            if abs(x + dx - ex) + abs(y + dy - ey) < abs(x - ex) + abs(y - ey):
                return move
    return {"type": "wait"}
''',
    "careful": '''"""My GladAItor bot, starting from the kit's careful bot."""

from gladaitor_kit.careful import CarefulBot, Weights

LOADOUT = {"weapon": "gladius", "shield": "parma"}
_BOT = CarefulBot(LOADOUT, weights=Weights())  # tune the weights, or replace act entirely


def act(observation):
    """One-turn look-ahead plus regret matching."""
    return _BOT.act(observation)
''',
    "hybrid": '''"""My GladAItor bot, starting from the kit's hybrid baseline.

``model.json`` beside this file is the opponent model. Retrain it from your own games with
``gladaitor-kit train replays/ --out model.json --from model.json``.
"""

from pathlib import Path

from gladaitor_kit.baseline import HybridBot
from gladaitor_kit.oppmodel import OpponentModel

LOADOUT = {"weapon": "gladius", "shield": "parma"}
_BOT = HybridBot(LOADOUT, model=OpponentModel.load(Path(__file__).with_name("model.json")))


def act(observation):
    """Careful look-ahead that punishes what the model expects the enemy to do."""
    return _BOT.act(observation)
''',
}


def _new(args: argparse.Namespace) -> int:
    folder: Path = args.folder
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError(f"{folder} already exists and is not empty")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "main.py").write_text(TEMPLATES[args.template], encoding="utf-8", newline="\n")
    if args.template == "hybrid":
        pretrained().save(folder / "model.json")
    ge.load_bot(folder)  # the scaffold must load as written
    print(f"Created {folder} from the {args.template} template.")
    print(f"Try it: gladaitor play {folder} random --seed 1")
    return EXIT_OK


def _house(args: argparse.Namespace) -> int:
    names = tuple(args.style) if args.style else house.STYLE_NAMES
    for folder in house.export(args.folder, names):
        print(folder)
    return EXIT_OK


def _list(_: argparse.Namespace) -> int:
    for spec in house.STYLES:
        gear = "+".join(spec.loadout.values())
        trick = " (trick bot)" if "trick" in spec.tags else ""
        print(f"{spec.name:16} {gear:15} {spec.summary}{trick}")
    return EXIT_OK


def _rules(path: Path | None, settings: Sequence[str]) -> ge.Rules:
    """The rules file (missing keys take their defaults), then each ``NAME=VALUE``."""
    data: object = {} if path is None else json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: rules must be a JSON object")
    for setting in settings:
        name, sep, value = setting.partition("=")
        if not sep or not name:
            raise ValueError(f"--set {setting!r}: expected NAME=VALUE")
        try:
            data[name] = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"--set {setting!r}: the value must be JSON, e.g. 10") from exc
    return ge.Rules.from_json(data)


def _balance(args: argparse.Namespace) -> int:
    rules = _rules(args.rules, args.set)
    for path in (args.json, args.markdown):  # fail now, not after a long run
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
    report = balance.run(args.games, seed=args.seed, workers=args.workers, rules=rules)
    text = report.to_markdown()
    print(text, end="")
    if args.json:
        args.json.write_text(balance.dumps(report), encoding="utf-8", newline="\n")
    if args.markdown:
        args.markdown.write_text(text, encoding="utf-8", newline="\n")
    return EXIT_CHECK_FAILED if args.check and not report.passed else EXIT_OK


def _record(args: argparse.Namespace) -> int:
    paths = dataset.record(args.folder, games=args.games, seed=args.seed, workers=args.workers)
    print(f"Saved {len(paths)} replays in {args.folder}")
    return EXIT_OK


def _train(args: argparse.Namespace) -> int:
    samples = dataset.load_samples(args.replays)
    start = None
    if args.start == "pretrained":
        start = pretrained()
    elif args.start is not None:
        start = OpponentModel.load(args.start)
    model, report = train(
        samples,
        hidden=args.hidden,
        epochs=args.epochs,
        rate=args.rate,
        seed=args.seed,
        start=start,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    model.save(args.out)
    print(json.dumps(report, indent=2))
    print(f"Saved {args.out} ({args.out.stat().st_size:,} bytes)")
    return EXIT_OK


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _seed(text: str) -> int:
    value = int(text)
    if not 0 <= value < 2**63:
        raise argparse.ArgumentTypeError("must be in [0, 2**63)")
    return value


def parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    root = argparse.ArgumentParser(prog="gladaitor-kit", description=__doc__)
    root.add_argument("--version", action="version", version=f"gladaitor-kit {__version__}")
    commands = root.add_subparsers(dest="command", required=True)

    new = commands.add_parser("new", help="create a bot folder from a template")
    new.add_argument("folder", type=Path)
    new.add_argument("--template", choices=sorted(TEMPLATES), default="scripted")
    new.set_defaults(handler=_new)

    exported = commands.add_parser("house", help="write the house bots as bot folders")
    exported.add_argument("folder", type=Path)
    exported.add_argument("--style", action="append", choices=house.STYLE_NAMES)
    exported.set_defaults(handler=_house)

    listing = commands.add_parser("list", help="list the house styles")
    listing.set_defaults(handler=_list)

    report = commands.add_parser("balance", help="run the balance checks")
    report.add_argument("--games", type=_positive, default=4, help="games per pairing")
    report.add_argument("--seed", type=_seed, default=0)
    report.add_argument("--workers", type=_positive)
    report.add_argument("--json", type=Path, help="also write the report as JSON")
    report.add_argument("--markdown", type=Path, help="also write the report as Markdown")
    report.add_argument("--check", action="store_true", help="exit 1 if a target is missed")
    report.add_argument(
        "--rules", type=Path, help="play under this rules JSON (missing keys take defaults)"
    )
    report.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="override one rules field, e.g. --set fire_ring_interval=12 (repeatable)",
    )
    report.set_defaults(handler=_balance)

    rec = commands.add_parser("record", help="play league games and save their replays")
    rec.add_argument("folder", type=Path)
    rec.add_argument("--games", type=_positive, default=200)
    rec.add_argument("--seed", type=_seed, default=0)
    rec.add_argument("--workers", type=_positive)
    rec.set_defaults(handler=_record)

    fit = commands.add_parser("train", help="train the opponent model from replays")
    fit.add_argument("replays", nargs="+", type=Path, help="replay files or folders")
    fit.add_argument("--out", type=Path, required=True)
    fit.add_argument(
        "--from",
        dest="start",
        help="fine-tune this model file, or 'pretrained' for the kit's baseline",
    )
    fit.add_argument("--hidden", type=_positive, default=32)
    fit.add_argument("--epochs", type=_positive, default=4)
    fit.add_argument("--rate", type=float, default=0.02)
    fit.add_argument("--seed", type=_seed, default=0)
    fit.set_defaults(handler=_train)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; returns the exit code."""
    args = parser().parse_args(argv)
    try:
        code: int = args.handler(args)
    except (OSError, ValueError, KeyError, ge.GladaitorError) as exc:
        print(f"gladaitor-kit {args.command}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
