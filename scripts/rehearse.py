"""Exercise the event using isolated test data, never a live event folder.

Run on Linux after building gladaitor-worker:dev:
    uv run python scripts/rehearse.py
Use --local only for trusted development bots; it runs them without Docker.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="trusted test bots only; no sandbox")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    mode = "local" if args.local else "docker"
    whole = (
        "test_a_whole_event_runs_through_the_server"
        if args.local
        else "test_a_whole_event_runs_in_docker"
    )
    tests = [
        f"tests/host/test_host.py::{whole}",
        f"tests/host/test_host.py::test_team_upload_through_http_to_practice_replay[{mode}]",
        f"tests/host/test_host.py::test_a_no_show_is_settled_through_the_server[{mode}]",
        "tests/server/test_server.py::test_each_reveal_step_shows_one_more_thing",
    ]
    env = os.environ.copy()
    if not args.local:
        env["GLADAITOR_DOCKER_TESTS"] = "1"
    print(f"Rehearsal: {mode} backend, isolated temporary data", flush=True)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", *tests], cwd=root, env=env, check=False
    )
    if result.returncode == 0:
        print(
            "Rehearsal checks passed. This does not test the venue, real devices, "
            "or the replay viewer."
        )
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
