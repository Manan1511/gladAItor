"""Command line for the local or Docker match and tournament runner."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import fields
from pathlib import Path

from .archive import ArchiveLimits, SubmissionError
from .backup import backup_forever
from .competition import CompetitionPolicy
from .event import Event, EventConfig, EventError
from .execution import BotSource
from .match import MatchError, run_match
from .submission import SubmissionStore
from .tournament import run_tournament


def _sources(args: argparse.Namespace) -> list[BotSource]:
    sources: list[BotSource] = []
    for bot in args.bots:
        if bot.startswith("sha256:"):
            if args.backend != "docker" or args.store is None:
                raise SubmissionError(
                    "submission_options", "submission IDs require --store and --backend docker"
                )
            sources.append(SubmissionStore(args.store).get(bot).source)
        else:
            sources.append(Path(bot))
    return sources


def _print(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


async def _event(args: argparse.Namespace) -> int:
    action = args.action
    if action == "init":
        config = EventConfig(
            name=args.name,
            seed=args.seed,
            backend=args.backend,
            competition=not args.development,
            timeout=args.timeout,
            practice_games=args.practice_games,
            checkpoint_repetitions=args.checkpoint_repetitions,
            opponents=args.opponents,
            qualifiers=args.qualifiers,
            best_of=args.best_of,
        )
        event = Event.create(args.root, config, house=args.house or ())
        _print(event.status())
        return 0
    event = Event.open(args.root)
    if action == "submit":
        _print(await event.submit(args.team, args.path))
        if not args.no_practice:
            _print(await event.practice(args.team))
    elif action == "practice":
        _print(await event.practice(args.team))
    elif action == "checkpoint":
        _print(await event.checkpoint(args.name))
    elif action == "lock":
        _print(event.lock())
    elif action == "round-one":
        _print(await event.round_one(args.without))
    elif action == "bracket":
        _print(await event.bracket(args.without))
    else:
        _print(event.status())
    return 0


async def _run(args: argparse.Namespace) -> int:
    if args.command == "event":
        return await _event(args)
    if args.command == "backup":
        backup_forever(
            args.source,
            args.dest,
            every=args.every or 1.0,
            passes=None if args.every else 1,
            report=lambda r: print(
                f"backup: {r.copied} copied ({r.bytes_copied:,} bytes), {r.unchanged} unchanged",
                flush=True,
            ),
        )
        return 0
    if args.command == "ingest":
        try:
            limits = ArchiveLimits(args.max_bytes, args.max_entries, args.max_depth)
        except ValueError as exc:
            raise SubmissionError("archive_limits", str(exc)) from exc
        result = await SubmissionStore(args.store).ingest(args.archive, limits=limits)
        print(json.dumps(result.to_json()))
        return 0
    sources = _sources(args)
    options = {
        f.name: vars(args)[f.name]
        for f in fields(CompetitionPolicy)
        if vars(args)[f.name] is not None
    }
    if options and not args.competition:
        raise ValueError("competition settings require --competition")
    policy = CompetitionPolicy(**options) if args.competition else None
    timeout = args.timeout if args.timeout is not None else 5.0
    if policy:
        print(f"Provisional competition policy: {policy}")
    if args.command == "match":
        game = await run_match(
            sources[0],
            sources[1],
            seed=args.seed,
            backend=args.backend,
            timeout=timeout,
            competition=policy,
            replay=args.replay,
        )
        winner = game.result.winner
        label = "draw" if winner is None else f"{winner.name} ({Path(args.bots[winner]).name})"
        if game.result.reason.value == "double_forfeit":
            label = "none"
        print(
            f"winner={label} reason={game.result.reason.value} turns={game.result.turn} "
            f"elapsed={game.elapsed:.3f}s replay={game.replay} (verified)"
        )
        if game.accounting:
            if game.result.detail:
                print(f"Limit reached: {game.result.detail}")
            for side, stats in game.accounting.items():
                print(side, " ".join(f"{key}={value}" for key, value in stats.items()))
        return 0
    rows = await run_tournament(
        sources,
        seed=args.seed,
        repetitions=args.repetitions,
        backend=args.backend,
        timeout=timeout,
        competition=policy,
        output=args.output,
    )
    print(" W   L   D  Failed  " + ("Double-forfeits  " if policy else "") + "Bot")
    for row in rows:
        extra = f"{row.double_forfeits:15}  " if policy else ""
        print(f"{row.wins:2} {row.losses:3} {row.draws:3} {row.failed:6}  {extra}{row.bot}")
    print(f"Results and failure details in {args.output / 'results.json'}")
    return int(any(row.failed for row in rows))


def _event_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    event = commands.add_parser("event", help="run an event: submissions, practice, rounds")
    event.add_argument("root", type=Path, help="the event folder")
    actions = event.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init", help="create the event")
    init.add_argument("--name", required=True)
    init.add_argument("--seed", type=int, default=0)
    init.add_argument("--backend", choices=("local", "docker"), default="docker")
    init.add_argument(
        "--development", action="store_true", help="no competition clock (trusted testing)"
    )
    init.add_argument("--timeout", type=float, default=5.0, help="development seconds per action")
    init.add_argument("--practice-games", type=int, default=2)
    init.add_argument("--checkpoint-repetitions", type=int, default=2)
    init.add_argument("--opponents", type=int, default=6, help="round-one opponents per team")
    init.add_argument("--qualifiers", type=int, default=8, help="teams in the bracket")
    init.add_argument("--best-of", type=int, default=3)
    init.add_argument("--house", type=Path, nargs="*", help="house bot folders to copy in")
    submit = actions.add_parser("submit", help="hand in a ZIP or bot folder, then practise")
    submit.add_argument("team")
    submit.add_argument("path", type=Path)
    submit.add_argument("--no-practice", action="store_true")
    practice = actions.add_parser("practice", help="replay a team's practice matches")
    practice.add_argument("team")
    checkpoint = actions.add_parser("checkpoint", help="round robin of the latest versions")
    checkpoint.add_argument("--name")
    for name, text in (
        ("lock", "close submissions"),
        ("status", "show teams, ratings and progress"),
    ):
        actions.add_parser(name, help=text)
    for name, text in (
        ("round-one", "every locked version plays random opponents"),
        ("bracket", "knockouts and playoffs; run again after a disqualification"),
    ):
        command = actions.add_parser(name, help=text)
        command.add_argument(
            "--without", nargs="*", default=[], metavar="TEAM", help="disqualified teams"
        )


def main() -> int:
    """Run a local event and exit nonzero on any failure."""
    parser = argparse.ArgumentParser(
        prog="python -m gladaitor_runner", description="Local (trusted only) or Docker workers."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    match = commands.add_parser("match")
    tournament = commands.add_parser("tournament")
    ingest = commands.add_parser("ingest", help="validate a ZIP in Docker and store its revision")
    ingest.add_argument("archive", type=Path)
    ingest.add_argument("--store", required=True, type=Path)
    defaults = ArchiveLimits()
    ingest.add_argument("--max-bytes", type=int, default=defaults.max_bytes)
    ingest.add_argument("--max-entries", type=int, default=defaults.max_entries)
    ingest.add_argument("--max-depth", type=int, default=defaults.max_depth)
    for command in (match, tournament):
        command.add_argument("bots", nargs=2 if command is match else "+")
        command.add_argument("--store", type=Path, help="private store for sha256: submission IDs")
        command.add_argument(
            "--backend",
            choices=("local", "docker"),
            default="local",
            help="default: local (trusted bots only)",
        )
        command.add_argument("--seed", type=int, default=0)
        mode = command.add_mutually_exclusive_group()
        mode.add_argument(
            "--timeout", type=float, help="development seconds per action (default 5)"
        )
        mode.add_argument(
            "--competition", action="store_true", help="use provisional clocks and penalties"
        )
        policy = command.add_argument_group("provisional settings for --competition")
        policy.add_argument("--action-ms", type=int, help="allowance per action (default 100)")
        policy.add_argument("--bank-ms", type=int, help="initial bank per side (default 10000)")
        policy.add_argument("--bank-mode", choices=("total", "overtime"))
        policy.add_argument("--timeout-recovery", choices=("restart", "abort"))
        for kind in ("timeout", "crash", "invalid"):
            policy.add_argument(
                f"--{kind}-limit", type=int, help="1 ends immediately, 0 disables the threshold"
            )
        policy.add_argument("--on-limit", choices=("forfeit", "abort"))
    _event_parser(commands)
    saver = commands.add_parser("backup", help="copy an event folder to a backup location")
    saver.add_argument("source", type=Path)
    saver.add_argument("dest", type=Path)
    saver.add_argument(
        "--every", type=float, help="repeat every N seconds (3600 for hourly); default once"
    )
    match.add_argument("--replay", type=Path, default=Path("replays/match.json.gz"))
    tournament.add_argument("--repetitions", type=int, default=1)
    tournament.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command in ("match", "tournament") and not 0 <= args.seed < 2**63:
        parser.error("seed must be in [0, 2**63)")
    try:
        return asyncio.run(_run(args))
    except SubmissionError as exc:
        print(json.dumps({"error": exc.to_json()}), file=sys.stderr)
        return 1
    except (EventError, MatchError, OSError, ValueError) as exc:
        print(f"{args.command} failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
