"""Transactional PostgreSQL storage primitives for a shared tournament server.

This module is intentionally independent of the HTTP application while the latter is
being migrated. A transaction locks the event row before any event data is changed.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.types.json import Jsonb

from .access import PUBLIC, SESSION_SECONDS, Sessions, Viewer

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
CREATE TABLE IF NOT EXISTS gladaitor_sessions (
    token_hash text PRIMARY KEY,
    event_id text NOT NULL DEFAULT 'main',
    role text NOT NULL CHECK (role IN ('team', 'screen', 'admin')),
    team text,
    expires_at timestamptz NOT NULL
);
ALTER TABLE gladaitor_sessions ADD COLUMN IF NOT EXISTS event_id text NOT NULL DEFAULT 'main';
CREATE INDEX IF NOT EXISTS gladaitor_sessions_team ON gladaitor_sessions (team);
CREATE INDEX IF NOT EXISTS gladaitor_sessions_expiry ON gladaitor_sessions (expires_at);
CREATE INDEX IF NOT EXISTS gladaitor_sessions_event_team ON gladaitor_sessions (event_id, team);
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
        return (int(row[0]), row[1]) if row is not None else (0, {})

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

    def has_object(self, key: str) -> bool:
        """Check for an object without transferring its bytes."""
        return (
            self._connection.execute(
                "SELECT 1 FROM gladaitor_objects WHERE event_id = %s AND object_key = %s",
                (self.event_id, key),
            ).fetchone()
            is not None
        )

    def delete_object(self, key: str) -> None:
        """Delete one object belonging to this event."""
        self._connection.execute(
            "DELETE FROM gladaitor_objects WHERE event_id = %s AND object_key = %s",
            (self.event_id, key),
        )


class PostgresEventFiles:
    """The event's JSON documents and binary objects inside one transaction."""

    def __init__(self, transaction: EventTransaction) -> None:
        """Load the event snapshot after its database row is locked."""
        self._tx = transaction
        _, snapshot = transaction.state()
        self._documents: dict[str, Any] = snapshot.get("documents", {})
        self._dirty = False

    def exists(self, name: str) -> bool:
        """Check for an event document or object."""
        return name in self._documents or self._tx.has_object(name)

    def read(self, name: str) -> bytes:
        """Read a binary object or JSON document."""
        if name in self._documents:
            return json.dumps(self._documents[name], separators=(",", ":")).encode()
        body = self._tx.get_object(name)
        if body is None:
            raise FileNotFoundError(name)
        return body

    def write(self, name: str, data: bytes) -> None:
        """Write a binary object within the current transaction."""
        if name in self._documents:
            raise ValueError("cannot replace a JSON document with a binary object")
        self._tx.put_object(name, data)

    def delete(self, name: str) -> None:
        """Remove an event document or object if present."""
        if name in self._documents:
            del self._documents[name]
            self._dirty = True
        else:
            self._tx.delete_object(name)

    def read_json(self, name: str) -> Any:
        """Read an independent copy of a JSON document."""
        return json.loads(self.read(name))

    def write_json(self, name: str, value: object) -> None:
        """Replace a JSON document in the event snapshot."""
        copied = json.loads(json.dumps(value))
        if name not in self._documents or self._documents[name] != copied:
            self._documents[name] = copied
            self._dirty = True

    def flush(self) -> None:
        """Persist the modified snapshot in the current transaction."""
        if self._dirty:
            self._tx.save({"documents": self._documents})
            self._dirty = False


class PostgresStore:
    """Database-backed state with cross-process event-level serialization."""

    def __init__(self, database_url: str) -> None:
        """Store the connection string without opening a connection."""
        self._database_url = database_url
        self._live_lock = threading.Lock()
        self._live_cache: dict[
            tuple[str, int], tuple[float, tuple[str, Any, list[Any]] | None]
        ] = {}

    def initialize(self) -> None:
        """Create missing storage tables without altering existing data."""
        with psycopg.connect(self._database_url) as connection:
            connection.execute(SCHEMA)

    def sessions(self, event_id: str = "main") -> PostgresSessions:
        """Create a session store using the same database."""
        return PostgresSessions(self._database_url, event_id)

    def live_turns(self, event_id: str, after: int) -> tuple[str, Any, list[Any]] | None:
        """Read only published turns of an active live fight, without loading the whole event."""
        key = (event_id, after)
        # Public spectators often ask for the same turn at once. Coalesce these requests
        # briefly per function instance; the cached value contains only published data.
        with self._live_lock:
            cached = self._live_cache.get(key)
            if cached is not None and cached[0] > time.monotonic():
                return cached[1]
            result = self._read_live_turns(event_id, after)
            if len(self._live_cache) >= 256:
                self._live_cache.clear()
            self._live_cache[key] = (time.monotonic() + 0.25, result)
            return result

    def _read_live_turns(self, event_id: str, after: int) -> tuple[str, Any, list[Any]] | None:
        """Fetch the current published live-turn range from PostgreSQL."""
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                """
                SELECT live->'match'->>'id', live->'start',
                       COALESCE((SELECT jsonb_agg(t.value ORDER BY t.ordinality)
                                 FROM jsonb_array_elements(live->'turns')
                                 WITH ORDINALITY AS t(value, ordinality)
                                 WHERE t.ordinality > %s), '[]'::jsonb)
                FROM gladaitor_events AS e
                CROSS JOIN LATERAL (SELECT e.state #> '{documents,live-stage.json}' AS live) AS s
                WHERE e.event_id = %s AND live IS NOT NULL
                  AND EXISTS (
                    SELECT 1 FROM jsonb_array_elements(
                        COALESCE(e.state #> '{documents,state.json,jobs}', '[]'::jsonb)
                    ) AS job
                    WHERE job->>'id' = live->>'job' AND job->>'state' = 'running'
                      AND job->'live' = 'true'::jsonb
                  )
                """,
                (after, event_id),
            ).fetchone()
        if row is None:
            return None
        return str(row[0]), row[1], list(row[2])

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

    @contextmanager
    def read_transaction(self, event_id: str) -> Iterator[EventTransaction]:
        """Read a consistent snapshot without blocking event writers."""
        if not event_id:
            raise ValueError("event_id must not be empty")
        with psycopg.connect(self._database_url) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield EventTransaction(connection, event_id)


class PostgresSessions:
    """Shared revocable sessions, with only hashes of bearer tokens stored."""

    def __init__(self, database_url: str, event_id: str = "main") -> None:
        """Keep the connection string private to this store."""
        self._database_url = database_url
        self._event_id = event_id

    def create(self, viewer: Viewer) -> str:
        """Create a session whose lifetime is enforced by the database clock."""
        if viewer.role == "public":
            raise ValueError("public viewers do not need a session")
        token = secrets.token_urlsafe(32)
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                "DELETE FROM gladaitor_sessions WHERE expires_at <= CURRENT_TIMESTAMP"
            )
            connection.execute(
                "INSERT INTO gladaitor_sessions (token_hash, event_id, role, team, expires_at) "
                "VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP + %s)",
                (
                    Sessions._key(token),
                    self._event_id,
                    viewer.role,
                    viewer.team,
                    timedelta(seconds=SESSION_SECONDS),
                ),
            )
        return token

    def viewer(self, token: str | None) -> Viewer:
        """Resolve a valid session or return the public viewer."""
        if not token:
            return PUBLIC
        with psycopg.connect(self._database_url) as connection:
            row = connection.execute(
                "SELECT role, team FROM gladaitor_sessions "
                "WHERE token_hash = %s AND event_id = %s AND expires_at > CURRENT_TIMESTAMP",
                (Sessions._key(token), self._event_id),
            ).fetchone()
        if row is None:
            return PUBLIC
        role, team = row
        if role not in ("team", "screen", "admin"):
            return PUBLIC
        return Viewer(role, team)

    def end(self, token: str | None) -> None:
        """Revoke one session."""
        if token:
            with psycopg.connect(self._database_url) as connection:
                connection.execute(
                    "DELETE FROM gladaitor_sessions WHERE token_hash = %s AND event_id = %s",
                    (Sessions._key(token), self._event_id),
                )

    def end_team(self, team: str) -> None:
        """Revoke a team's sessions after its join code changes."""
        with psycopg.connect(self._database_url) as connection:
            connection.execute(
                "DELETE FROM gladaitor_sessions WHERE event_id = %s AND team = %s",
                (self._event_id, team),
            )
