"""Who is asking: sessions, sign-in limits and constant-time checks."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from .files import read_json, write_json

SESSION_SECONDS: Final = 3 * 24 * 3600
_CODE_ALPHABET: Final = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # nothing that reads like 0/O or 1/I/L


@dataclass(frozen=True)
class Viewer:
    """The signed-in user, or the public. A ``screen`` is a TV that organisers set up."""

    role: Literal["public", "team", "screen", "admin"] = "public"
    team: str | None = None

    @property
    def audiences(self) -> frozenset[str]:
        """The live-update channels this viewer may hear."""
        names = {"public"}
        if self.role == "admin":
            names.add("admin")
        if self.team is not None:
            names.add(f"team:{self.team}")
        return frozenset(names)


PUBLIC: Final = Viewer()


class SessionStore(Protocol):
    """Operations required by the HTTP application's session handling."""

    def create(self, viewer: Viewer) -> str:
        """Create a session for this viewer."""
        ...

    def viewer(self, token: str | None) -> Viewer:
        """Resolve a token to its viewer."""
        ...

    def end(self, token: str | None) -> None:
        """End a single session."""
        ...

    def end_team(self, team: str) -> None:
        """End every session for a team."""
        ...


def same_secret(given: str, expected: str) -> bool:
    """Compare without leaking how much matched."""
    return hmac.compare_digest(given.encode(), expected.encode())


def new_join_code() -> str:
    """A code that is easy to type and too long to guess (about 59 bits)."""
    letters = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(12))
    return "-".join(letters[i : i + 4] for i in (0, 4, 8))


def normalise_code(code: str) -> str:
    """Accept a code typed in lower case or without dashes."""
    return "".join(c for c in code.upper() if c.isalnum())


class Sessions:
    """Sessions on disk by token hash, so a leaked file cannot be used to sign in."""

    def __init__(self, path: Path) -> None:
        """Load the sessions that survived a restart."""
        self._path = path
        self._records: dict[str, dict[str, Any]] = read_json(path) if path.exists() else {}

    def create(self, viewer: Viewer) -> str:
        """Start a session and return its secret token."""
        now = time.time()
        self._records = {k: r for k, r in self._records.items() if r["expires"] > now}
        token = secrets.token_urlsafe(32)
        self._records[self._key(token)] = {
            "role": viewer.role,
            "team": viewer.team,
            "expires": now + SESSION_SECONDS,
        }
        write_json(self._path, self._records)
        return token

    def viewer(self, token: str | None) -> Viewer:
        """Who holds ``token``; the public if it is unknown or expired."""
        record = self._records.get(self._key(token)) if token else None
        if record is None or record["expires"] <= time.time():
            return PUBLIC
        return Viewer(record["role"], record["team"])

    def end(self, token: str | None) -> None:
        """Sign out."""
        if token and self._records.pop(self._key(token), None) is not None:
            write_json(self._path, self._records)

    def end_team(self, team: str) -> None:
        """Sign a team out everywhere, for example after its join code was reset."""
        self._records = {k: r for k, r in self._records.items() if r["team"] != team}
        write_json(self._path, self._records)

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()


class Limiter:
    """At most ``limit`` events per key in a sliding window, in memory."""

    def __init__(
        self, limit: int, seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        """Remember events for ``seconds``."""
        self._limit, self._seconds, self._clock = limit, seconds, clock
        self._events: dict[str, deque[float]] = {}

    def blocked(self, key: str) -> bool:
        """Whether ``key`` has used up its events."""
        self._forget()
        return len(self._events.get(key, ())) >= self._limit

    def record(self, key: str) -> None:
        """Count one event."""
        self._events.setdefault(key, deque(maxlen=self._limit)).append(self._clock())

    def snapshot(self) -> dict[str, list[float]]:
        """Return the unexpired events for shared storage."""
        self._forget()
        return {key: list(events) for key, events in self._events.items()}

    def restore(self, records: dict[str, list[float]]) -> None:
        """Restore events saved with the same clock."""
        self._events = {key: deque(values, maxlen=self._limit) for key, values in records.items()}
        self._forget()

    def _forget(self) -> None:
        oldest = self._clock() - self._seconds
        for key in list(self._events):
            events = self._events[key]
            while events and events[0] <= oldest:
                events.popleft()
            if not events:
                del self._events[key]
