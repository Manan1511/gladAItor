"""Vercel's ASGI entry point for the shared Neon-backed application."""

import os
from pathlib import Path

from gladaitor_server.app import create_app
from gladaitor_server.postgres import PostgresStore
from gladaitor_server.settings import from_environment

root = Path(__file__).resolve().parent
database_url = os.environ.get("DATABASE_URL")
if not database_url:
    raise RuntimeError("DATABASE_URL must be configured for the Vercel deployment")

event_id = os.environ.get("GLADAITOR_EVENT_ID")
if not event_id:
    environment = os.environ.get("VERCEL_ENV", "development")
    if environment == "production":
        event_id = "main"
    elif environment == "preview":
        commit = os.environ.get("VERCEL_GIT_COMMIT_SHA", "")
        if not commit:
            raise RuntimeError("Preview deployments require GLADAITOR_EVENT_ID or a Git commit SHA")
        event_id = "preview-" + commit
    else:
        event_id = "development"

settings = from_environment(Path("/tmp/gladaitor"), web=root / "web" / "dist")
app = create_app(
    settings,
    shared_store=PostgresStore(database_url),
    event_id=event_id,
)
