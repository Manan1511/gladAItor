"""Atomic file writes: a reader or a crash never sees half a file."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Protocol


class EventFiles(Protocol):
    """The files belonging to one event, local or transaction-backed."""

    def exists(self, name: str) -> bool:
        """Check whether a file exists."""
        ...

    def read(self, name: str) -> bytes:
        """Read bytes from a file."""
        ...

    def write(self, name: str, data: bytes) -> None:
        """Replace a file's bytes."""
        ...

    def delete(self, name: str) -> None:
        """Remove a file if present."""
        ...

    def read_json(self, name: str) -> Any:
        """Read a JSON file."""
        ...

    def write_json(self, name: str, value: object) -> None:
        """Replace a JSON file."""
        ...


class FileStore:
    """Event files on a local filesystem, addressed relative to the event root."""

    def __init__(self, root: Path) -> None:
        """Use the given event directory."""
        self.root = root

    def exists(self, name: str) -> bool:
        """Whether an event file exists."""
        return (self.root / name).exists()

    def read(self, name: str) -> bytes:
        """Read an event file."""
        return (self.root / name).read_bytes()

    def write(self, name: str, data: bytes) -> None:
        """Replace an event file atomically."""
        write_bytes(self.root / name, data)

    def delete(self, name: str) -> None:
        """Remove an event file if it exists."""
        (self.root / name).unlink(missing_ok=True)

    def read_json(self, name: str) -> Any:
        """Read an event JSON file."""
        return json.loads(self.read(name))

    def write_json(self, name: str, value: object) -> None:
        """Replace an event JSON file."""
        self.write(name, json.dumps(value, separators=(",", ":")).encode())


def write_bytes(path: Path, data: bytes) -> None:
    """Replace ``path`` with ``data`` in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".pending-", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_json(path: Path, value: object) -> None:
    """Replace ``path`` with ``value`` as JSON in one step."""
    write_bytes(path, json.dumps(value, separators=(",", ":")).encode())


def read_json(path: Path) -> Any:
    """Read a JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))
