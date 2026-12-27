"""Command line for the local or Docker match and tournament runner."""

import argparse
import asyncio
import json
import sys
from dataclasses import fields
from pathlib import Path

from .archive import ArchiveLimits, SubmissionError
from .competition import CompetitionPolicy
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


async def _run(args: argparse.Namespace) -> int:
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
    match.add_argument("--replay", type=Path, default=Path("replays/match.json.gz"))
    tournament.add_argument("--repetitions", type=int, default=1)
    tournament.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command != "ingest" and not 0 <= args.seed < 2**63:
        parser.error("seed must be in [0, 2**63)")
    try:
        return asyncio.run(_run(args))
    except SubmissionError as exc:
        print(json.dumps({"error": exc.to_json()}), file=sys.stderr)
        return 1
    except (MatchError, OSError, ValueError) as exc:
        print(f"{args.command} failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
