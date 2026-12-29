"""Start the match machine: ``gladaitor-host EVENT --server URL``."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from gladaitor_runner.event import Event, EventConfig, EventError

from .agent import Agent, AgentStoppedError


def check_server(url: str) -> str:
    """Refuse to send the token over an unencrypted network.

    Raises:
        ValueError: If ``url`` is not HTTPS and not this machine.
    """
    parts = urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError("the server address must start with https:// (or be on this machine)")
    return url


def open_event(args: argparse.Namespace) -> Event:
    """Open the event, creating it on the first start.

    Raises:
        EventError: If it cannot be created, or would run bots without Docker.
    """
    if not (args.event / "event.json").exists():
        config = EventConfig(
            name=args.event.name,
            seed=args.seed,
            backend="local" if args.unsafe_local else "docker",
            practice_games=args.practice_games,
            checkpoint_repetitions=args.checkpoint_repetitions,
            opponents=args.opponents,
            qualifiers=args.qualifiers,
        )
        Event.create(args.event, config, args.house)
    event = Event.open(args.event)
    if event.config.backend != "docker" and not args.unsafe_local:
        raise EventError("this event runs bots without Docker: use it for tests only")
    return event


async def _run(agent: Agent) -> None:
    loop = asyncio.get_running_loop()

    def stop(*_: object) -> None:
        print("finishing the running job, then stopping (again to stop now)", file=sys.stderr)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        loop.call_soon_threadsafe(agent.stop)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    await agent.run()


def main() -> int:
    """Create the event if needed and work until stopped."""
    parser = argparse.ArgumentParser(
        prog="gladaitor-host", description="The token comes from GLADAITOR_HOST_TOKEN."
    )
    parser.add_argument("event", type=Path, help="event folder, created on the first start")
    parser.add_argument("--server", required=True, help="https address of the web server")
    parser.add_argument("--backup", type=Path, help="folder for hourly backups of the event")
    new = parser.add_argument_group("settings fixed when the event is created")
    defaults = EventConfig(name="defaults")
    new.add_argument("--seed", type=int, default=0)
    new.add_argument("--house", type=Path, nargs="*", default=[], help="trusted bot folders")
    for name in ("practice_games", "checkpoint_repetitions", "opponents", "qualifiers"):
        flag = f"--{name.replace('_', '-')}"
        new.add_argument(flag, type=int, default=getattr(defaults, name))
    parser.add_argument(
        "--unsafe-local",
        action="store_true",
        help="TESTS ONLY: run submitted code without Docker, with full access to this machine",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args.event = args.event.resolve()

    async def work() -> None:
        open_event(args)
        token = os.environ.get("GLADAITOR_HOST_TOKEN", "")
        async with httpx.AsyncClient(
            base_url=check_server(args.server),
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(60.0, connect=10.0),
        ) as client:
            await _run(Agent(client, args.event, backups=args.backup))

    try:
        asyncio.run(work())
    except (EventError, AgentStoppedError, ValueError, OSError) as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
