"""Validate and publish immutable ZIP revisions using the Docker worker."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import stat
import tempfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from gladaitor_engine import InvalidLoadoutError, JSONObject, Loadout, parse_loadout

from .archive import (
    MAX_ARCHIVE_BYTES,
    ArchiveLimits,
    ArchiveSource,
    ArchiveStats,
    SubmissionError,
    digest_from,
    inspect_zip,
    read_archive,
    read_regular,
)
from .process import BotLoadError, BotProcess, StartupTimeoutError

_VERSION = 1
_DEFAULT_LIMITS = ArchiveLimits()


@dataclass(frozen=True)
class Submission:
    """A validated revision and the source accepted by Docker matches."""

    source: ArchiveSource
    archive_bytes: int
    stats: ArchiveStats
    loadout: Loadout

    def to_json(self) -> JSONObject:
        """Return stable metadata without exposing host paths."""
        return {
            "storage_version": _VERSION,
            "id": self.source.identifier,
            "archive_bytes": self.archive_bytes,
            "uncompressed_bytes": self.stats.bytes,
            "entries": self.stats.entries,
            "loadout": self.loadout.to_json(),
        }


def _prepare(path: Path, limits: ArchiveLimits) -> tuple[bytes, str, ArchiveStats]:
    data = read_archive(path)
    return data, sha256(data).hexdigest(), inspect_zip(data, limits)


async def _validate(source: ArchiveSource) -> Loadout:
    try:
        worker = BotProcess(source, backend="docker")
    except ValueError as exc:
        raise SubmissionError("validation_unavailable", str(exc)) from exc
    try:
        # start() already closes on failure or cancellation. Close explicitly
        # after readiness, before a receipt can be published.
        loadout = await worker.start()
        await worker.close(retry_uncertain=False)
    except Exception as exc:
        if (cleanup := worker.cleanup_error) is not None:
            message = str(cleanup)
            if cleanup is not exc:
                message += f". Validation also failed: {exc}"
            raise SubmissionError("validation_cleanup", message) from exc
        if isinstance(exc, SubmissionError):
            raise
        if isinstance(exc, BotLoadError):
            raise SubmissionError("invalid_bot", str(exc)) from exc
        if isinstance(exc, StartupTimeoutError):
            raise SubmissionError("validation_timeout", str(exc)) from exc
        raise SubmissionError("validation_unavailable", str(exc)) from exc
    if worker.returncode != 0:
        raise SubmissionError("validation_unavailable", "validation worker did not exit cleanly")
    return loadout


def _directory(path: Path, *, private: bool = False) -> None:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise SubmissionError("storage", "submission store contains a linked or non-directory path")
    if os.name == "posix" and (info.st_uid != os.getuid() or (private and info.st_mode & 0o077)):
        raise SubmissionError("storage", "submission store must be private and owned by the runner")


class SubmissionStore:
    """Store byte-identical revisions under a private, operator-owned directory."""

    def __init__(self, root: str | Path) -> None:
        """Select the store without creating it until publication."""
        self._root = Path(root).absolute()
        self._version = self._root / f"v{_VERSION}"

    def get(self, identifier: str) -> Submission:
        """Load a validation receipt and a reference that rechecks bytes at staging."""
        digest = digest_from(identifier)
        target = self._version / digest
        try:
            for directory in (self._root, self._version, target):
                _directory(directory, private=directory != target)
        except FileNotFoundError as exc:
            raise SubmissionError(
                "unknown_submission", f"unknown revision sha256:{digest}"
            ) from exc
        except OSError as exc:
            raise SubmissionError("storage", "could not open submission store") from exc
        try:
            record = json.loads(read_regular(target / "receipt.json", 4096, "storage"))
            if record["storage_version"] != _VERSION or record["id"] != f"sha256:{digest}":
                raise ValueError("receipt identity mismatch")
            loadout = parse_loadout(record["loadout"])
            size = record["archive_bytes"]
            if type(size) is not int or not 1 <= size <= MAX_ARCHIVE_BYTES:
                raise ValueError("invalid ZIP size in receipt")
            limits = ArchiveLimits(max_bytes=max(1, record["uncompressed_bytes"]))
            total, entries = record["uncompressed_bytes"], record["entries"]
            if (
                type(total) is not int
                or total < 0
                or type(entries) is not int
                or not 1 <= entries <= 1024
            ):
                raise ValueError("invalid ZIP counts in receipt")
        except (ValueError, TypeError, KeyError, InvalidLoadoutError) as exc:
            raise SubmissionError("storage", "invalid submission validation receipt") from exc
        source = ArchiveSource(target / "submission.zip", digest, limits, loadout)
        return Submission(source, size, ArchiveStats(total, entries), loadout)

    def _cached(self, digest: str) -> Submission | None:
        if not os.path.lexists(self._version / digest):
            return None
        existing = self.get(digest)
        assert isinstance(existing.source.content, Path)
        if sha256(read_archive(existing.source.content)).hexdigest() != digest:
            raise SubmissionError("integrity", "stored ZIP differs from its validated digest")
        return existing

    def _publish(
        self, data: bytes, source: ArchiveSource, stats: ArchiveStats, loadout: Loadout
    ) -> Submission:
        target = self._version / source.digest
        try:
            self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
            _directory(self._root, private=True)
            self._version.mkdir(mode=0o700, exist_ok=True)
            _directory(self._version, private=True)
            existing = self._cached(source.digest)
            if existing is not None:
                return existing
            with tempfile.TemporaryDirectory(dir=self._version, prefix=".pending-") as pending:
                bundle = Path(pending)
                receipt = Submission(source, len(data), stats, loadout)
                (bundle / "submission.zip").write_bytes(data)
                (bundle / "receipt.json").write_text(
                    json.dumps(receipt.to_json()), encoding="utf-8"
                )
                for file in bundle.iterdir():
                    file.chmod(0o444)
                bundle.chmod(0o555)
                try:
                    # On the supported POSIX hosts rename cannot replace an
                    # existing nonempty directory. A concurrent winner is immutable.
                    bundle.rename(target)
                except OSError as exc:
                    # macOS can report EACCES when the winner is read-only.
                    if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY, errno.EACCES):
                        raise
                    existing = self._cached(source.digest)
                    if existing is None:
                        raise
                    return existing
            return self.get(source.digest)
        except OSError as exc:
            raise SubmissionError("storage", "could not publish submission revision") from exc

    async def ingest(
        self, path: str | Path, *, limits: ArchiveLimits = _DEFAULT_LIMITS
    ) -> Submission:
        """Inspect input, validate it in Docker, and publish one complete revision.

        Validation may run concurrently for the same digest. Only the winner
        publishes, and callers receive the winner's complete receipt.
        """
        data, digest, stats = await asyncio.to_thread(_prepare, Path(path), limits)
        existing = await asyncio.to_thread(self._cached, digest)
        if existing is not None:
            return existing
        source = ArchiveSource(data, digest, limits)
        loadout = await _validate(source)
        # Once publication starts it can commit. Join it even on cancellation
        # so the caller never leaves a background writer or a pending bundle.
        task = asyncio.create_task(asyncio.to_thread(self._publish, data, source, stats, loadout))
        cancelled = None
        while not task.done():
            try:
                await asyncio.wait((task,))
            except asyncio.CancelledError as exc:
                cancelled = exc
        if cancelled is not None:
            raise cancelled from task.exception()
        return task.result()
