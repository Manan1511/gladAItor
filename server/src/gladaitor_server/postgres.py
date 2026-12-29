"""Transactional PostgreSQL storage primitives for a shared tournament server.

This module is intentionally independent of the HTTP application while the latter is
being migrated. A transaction locks the event row before any event data is changed.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.types.json import Jsonb

SCHEMA = """
CREATE TABLE IF NOT EXISTS gladaitor_events (
    event_id text PRIMARY KEY,
    revision bigint NOT NULL DEFAULT 0,
    state jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE IF NOT EXISTS gladaitor_objects (
    event_id text NOT NULL REFERENCES gladaitor_events(event_id),
    object_key text NOT NULL,
    body bytea NOT NULL,
    PRIMARY KEY (event_id, object_key)
);
"""


class EventTransaction:
    """One locked event and its objects; changes commit or roll back together."""

    def __init__(self, connection: Connection[Any], event_id: str) -> None:
        """Keep the locked connection and event identifier."""
        self._connection = connection
        self.event_id = event_id

    def state(self) -> tuple[int, dict[str, Any]]:
        """Return the current revision and JSON event state."""
        row = self._connection.execute(
            "SELECT revision, state FROM gladaitor_events WHERE event_id = %s",
            (self.event_id,),
        ).fetchone()
        assert row is not None
        return row[0], row[1]

    def save(self, state: dict[str, Any]) -> int:
        """Replace the state and increment its revision inside this transaction."""
        row = self._connection.execute(
            "UPDATE gladaitor_events SET state = %s, revision = revision + 1 "
            "WHERE event_id = %s RETURNING revision",
            (Jsonb(state), self.event_id),
        ).fetchone()
        assert row is not None
        return int(row[0])

    def put_object(self, key: str, body: bytes) -> None:
        """Save an uploaded bot, replay or other event object."""
        self._connection.execute(
            "INSERT INTO gladaitor_objects (event_id, object_key, body) VALUES (%s, %s, %s) "
            "ON CONFLICT (event_id, object_key) DO UPDATE SET body = EXCLUDED.body",
            (self.event_id, key, body),
        )

    def get_object(self, key: str) -> bytes | None:
        """Read an object without accepting a filesystem path from a client."""
        row = self._connection.execute(
            "SELECT body FROM gladaitor_objects WHERE event_id = %s AND object_key = %s",
            (self.event_id, key),
        ).fetchone()
        return bytes(row[0]) if row is not None else None


class PostgresStore:
    """Database-backed state with cross-process event-level serialization."""

    def __init__(self, database_url: str) -> None:
        """Store the connection string without opening a connection."""
        self._database_url = database_url

    def initialize(self) -> None:
        """Create missing storage tables without altering existing data."""
        with psycopg.connect(self._database_url) as connection:
            connection.execute(SCHEMA)

    @contextmanager
    def transaction(self, event_id: str) -> Iterator[EventTransaction]:
        """Lock an event until the transaction commits; exceptions roll it back."""
        if not event_id:
            raise ValueError("event_id must not be empty")
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                "INSERT INTO gladaitor_events (event_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (event_id,),
            )
            connection.execute(
                "SELECT event_id FROM gladaitor_events WHERE event_id = %s FOR UPDATE",
                (event_id,),
            )
            yield EventTransaction(connection, event_id)
