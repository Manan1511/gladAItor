"""Start the web server: ``gladaitor-server DATA``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

from .app import create_app
from .settings import SettingsError, from_environment


def main() -> int:
    """Serve one event from one process."""
    parser = argparse.ArgumentParser(
        prog="gladaitor-server",
        description="Secrets come from GLADAITOR_ADMIN_PASSWORD and GLADAITOR_HOST_TOKEN.",
    )
    parser.add_argument("data", type=Path, help="folder for uploads, results and sessions")
    parser.add_argument("--web", type=Path, help="the built site to serve, usually web/dist")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--proxy", help="address of the HTTPS proxy whose X-Forwarded headers to trust"
    )
    parser.add_argument(
        "--dev", action="store_true", help="allow sign-in over plain HTTP (never in production)"
    )
    args = parser.parse_args()
    try:
        app = create_app(from_environment(args.data, web=args.web, development=args.dev))
    except SettingsError as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 1
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        workers=1,
        server_header=False,
        proxy_headers=args.proxy is not None,
        forwarded_allow_ips=args.proxy,
        timeout_graceful_shutdown=5,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
