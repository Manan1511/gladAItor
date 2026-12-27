"""Bounded ZIP validation and extraction for Docker submission staging."""

from __future__ import annotations

import io
import os
import re
import stat
import struct
import zipfile
import zlib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    from gladaitor_engine import Loadout

MAX_ARCHIVE_BYTES = 20 * 1024**2
_CHUNK = 64 * 1024
_END = struct.Struct("<4s4H2IH")
_LOCAL = struct.Struct("<4s5H3I2H")
_CENTRAL = struct.Struct("<4s6H3I5H2I")
_DESCRIPTOR = struct.Struct("<3I")
_COMPONENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,254}")
_DOS_DEVICE = re.compile(r"(?i:con|prn|aux|nul|(?:com|lpt)[0-9])(?:\..*)?")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class SubmissionError(ValueError):
    """An archive, storage or Docker validation failure with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        """Record an error that can be returned to a submission client."""
        super().__init__(message)
        self.code = code

    def to_json(self) -> dict[str, str]:
        """Return structured error details."""
        return {"code": self.code, "message": str(self)}


@dataclass(frozen=True)
class ArchiveLimits:
    """Bound payload size, path count including parents, and nesting."""

    max_bytes: int = 5_000_000
    max_entries: int = 1024
    max_depth: int = 32

    def __post_init__(self) -> None:
        """Reject configurations outside the runner's staging budget."""
        for value, cap in (
            (self.max_bytes, 16 * 1024**2),
            (self.max_entries, 1024),
            (self.max_depth, 32),
        ):
            if type(value) is not int or not 1 <= value <= cap:
                raise ValueError(f"archive limits must be positive integers at most {cap}")


@dataclass(frozen=True)
class ArchiveSource:
    """A digest-pinned ZIP passed through the Docker worker lifecycle."""

    content: bytes | Path
    digest: str
    limits: ArchiveLimits
    loadout: Loadout | None = None

    @property
    def identifier(self) -> str:
        """Return the stable identifier used in results and replays."""
        return f"sha256:{self.digest}"

    def stage(self, root: Path) -> None:
        """Verify and extract the same in-memory input to a private Docker mount."""
        data = read_archive(self.content) if isinstance(self.content, Path) else self.content
        if sha256(data).hexdigest() != self.digest:
            raise SubmissionError("integrity", "submission ZIP differs from its validated digest")
        inspect_zip(data, self.limits, root)


@dataclass(frozen=True)
class ArchiveStats:
    """Size and path counts derived from a validated central directory."""

    bytes: int
    entries: int


def digest_from(identifier: str) -> str:
    """Accept a canonical SHA-256 identifier without using raw input as a path."""
    digest = identifier.removeprefix("sha256:")
    if not _SHA256.fullmatch(digest):
        raise SubmissionError("invalid_id", "expected a lowercase SHA-256 submission identifier")
    return digest


def read_archive(path: Path) -> bytes:
    """Read a regular input without following links or blocking on a FIFO."""
    return read_regular(path, MAX_ARCHIVE_BYTES, "archive_limit")


def read_regular(path: Path, limit: int, limit_code: str) -> bytes:
    """Bound a single immutable read of an operator-selected regular file."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise SubmissionError("not_regular", "expected a regular file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise SubmissionError("not_regular", "file changed while opening it")
            data = stream.read(limit + 1)
    except OSError as exc:
        raise SubmissionError("read_failed", f"could not read {path.name}") from exc
    if len(data) > limit:
        raise SubmissionError(limit_code, f"file exceeds {limit} bytes")
    return data


def _invalid(message: str) -> SubmissionError:
    return SubmissionError("invalid_archive", message)


def _directory(data: bytes, limits: ArchiveLimits) -> int:
    # Preflight the physical directory before ZipFile creates ZipInfo objects.
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - _END.size - 65535))
    if end < 0 or end + _END.size > len(data):
        raise _invalid("missing ZIP end record")
    _, disk, central_disk, here, count, size, offset, comment = _END.unpack_from(data, end)
    if (
        disk
        or central_disk
        or here != count
        or offset + size != end
        or end + _END.size + comment != len(data)
        or count == 65535
    ):
        raise _invalid("expected a single-disk classic ZIP")
    if count > limits.max_entries:
        raise SubmissionError("archive_limit", "too many ZIP entries")
    position = offset
    for _ in range(count):
        if position + _CENTRAL.size > end:
            raise _invalid("truncated ZIP directory")
        fields = _CENTRAL.unpack_from(data, position)
        if fields[0] != b"PK\x01\x02" or fields[13]:
            raise _invalid("invalid ZIP directory entry")
        position += _CENTRAL.size + fields[10] + fields[11] + fields[12]
    if position != end:
        raise _invalid("ZIP entry count or directory size mismatch")
    return int(offset)


def _check_extra(data: bytes) -> None:
    # Never restore metadata. Reject formats that can encode links or alternate sizes.
    offset = 0
    while offset + 4 <= len(data):
        kind, length = struct.unpack_from("<HH", data, offset)
        if kind in (0x0001, 0x000D, 0x756E):
            raise _invalid("ZIP64 and Unix link extensions are unsupported")
        offset += 4 + length
    if offset != len(data):
        raise _invalid("malformed ZIP extra fields")


def _entry(info: zipfile.ZipInfo, limits: ArchiveLimits) -> tuple[tuple[str, ...], bool]:
    name = info.orig_filename
    directory = name.endswith("/")
    mode = stat.S_IFMT(info.external_attr >> 16)
    if mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG):
        raise _invalid("links, special files and conflicting entry types are forbidden")
    if info.external_attr & 0x408 or (info.external_attr & 0x10 and not directory):
        raise _invalid("invalid DOS file attributes")
    parts = tuple(name.removesuffix("/").split("/"))
    if len(name) > 1024 or any(
        not _COMPONENT.fullmatch(part)
        or part.endswith(".")
        or _DOS_DEVICE.fullmatch(part)
        or part.lower() == "__pycache__"
        for part in parts
    ):
        raise _invalid(f"unsupported ZIP path {name[:120]!r}")
    if len(parts) - (not directory) > limits.max_depth:
        raise SubmissionError("archive_limit", "ZIP directory nesting exceeds the limit")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise _invalid("ZIP entries must use store or deflate")
    if info.flag_bits & ~0x80E or (directory and info.file_size):
        raise _invalid("unsupported ZIP flags or directory data")
    _check_extra(info.extra)
    return parts, directory


def _data_start(data: bytes, info: zipfile.ZipInfo, end: int) -> int:
    pos = info.header_offset
    if pos < 0 or pos + _LOCAL.size > end:
        raise _invalid("invalid ZIP local header offset")
    values = _LOCAL.unpack_from(data, pos)
    sig, _, flags, method, _, _, crc, compressed, size, name_len, extra_len = values
    name_start = pos + _LOCAL.size
    extra_start = name_start + name_len
    start = extra_start + extra_len
    finish = start + info.compress_size
    if (
        sig != b"PK\x03\x04"
        or finish > end
        or flags != info.flag_bits
        or method != info.compress_type
        or data[name_start:extra_start] != info.orig_filename.encode("ascii")
    ):
        raise _invalid("ZIP local header disagrees with the directory")
    _check_extra(data[extra_start:start])
    expected = (info.CRC, info.compress_size, info.file_size)
    if flags & 8:
        if end - finish not in (12, 16):
            raise _invalid("invalid ZIP data descriptor length")
        descriptor = data[finish:end]
        if len(descriptor) == 16 and descriptor.startswith(b"PK\x07\x08"):
            descriptor = descriptor[4:]
        if (
            len(descriptor) != _DESCRIPTOR.size
            or _DESCRIPTOR.unpack(descriptor) != expected
            or (crc, compressed, size) not in ((0, 0, 0), expected)
        ):
            raise _invalid("invalid ZIP data descriptor")
    elif finish != end or (crc, compressed, size) != expected:
        raise _invalid("ZIP size, CRC or entry boundary mismatch")
    if method == zipfile.ZIP_STORED and info.compress_size != info.file_size:
        raise _invalid("stored ZIP sizes disagree")
    return int(start)


def _extract(
    data: bytes, start: int, info: zipfile.ZipInfo, out: BinaryIO | None, budget: int
) -> int:
    # ZipExtFile stops at the declared size. Check the entire compressed stream
    # so an understated size cannot hide additional output or a truncated stream.
    inflater = zlib.decompressobj(-zlib.MAX_WBITS) if info.compress_type else None
    remaining = min(budget, info.file_size)
    crc = 0
    stop = start + info.compress_size
    for offset in range(start, stop, _CHUNK):
        pending = data[offset : min(offset + _CHUNK, stop)]
        while pending:
            if inflater is None:
                chunk, pending = pending, b""
            else:
                if inflater.eof:
                    raise _invalid("trailing data in a deflate entry")
                chunk = inflater.decompress(pending, min(_CHUNK, remaining + 1))
                if inflater.unused_data:
                    raise _invalid("trailing data in a deflate entry")
                pending = inflater.unconsumed_tail
            remaining -= len(chunk)
            if remaining < 0:
                raise SubmissionError(
                    "archive_limit", "ZIP expanded past its declared size or budget"
                )
            crc = zlib.crc32(chunk, crc)
            if out is not None:
                out.write(chunk)
    if remaining or crc != info.CRC or (inflater is not None and not inflater.eof):
        raise _invalid("ZIP payload length, stream end or CRC mismatch")
    return info.file_size


def inspect_zip(data: bytes, limits: ArchiveLimits, root: Path | None = None) -> ArchiveStats:
    """Inspect ZIP metadata, and when staging, extract while checking actual output."""
    if len(data) > MAX_ARCHIVE_BYTES:
        raise SubmissionError("archive_limit", "compressed ZIP exceeds the archive limit")
    central = _directory(data, limits)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _process_entries(data, archive.infolist(), central, limits, root)
    except (zipfile.BadZipFile, struct.error, UnicodeError, NotImplementedError, zlib.error) as exc:
        raise _invalid("malformed ZIP archive or deflate payload") from exc


def _layout(
    infos: list[zipfile.ZipInfo], limits: ArchiveLimits
) -> tuple[list[tuple[zipfile.ZipInfo, tuple[str, ...], bool]], ArchiveStats]:
    paths: dict[str, tuple[str, bool]] = {}
    explicit: set[str] = set()
    layout = []
    total = 0
    for info in sorted(infos, key=lambda entry: entry.header_offset):
        parts, directory = _entry(info, limits)
        path = "/".join(parts)
        if path in explicit:
            raise _invalid("duplicate ZIP path")
        explicit.add(path)
        for i in range(1, len(parts) + 1):
            canonical = "/".join(parts[:i])
            node = (canonical, i < len(parts) or directory)
            if paths.setdefault(canonical.lower(), node) != node:
                raise _invalid("ZIP file-directory conflict or case collision")
            if len(paths) > limits.max_entries:
                raise SubmissionError("archive_limit", "too many ZIP paths including directories")
        total += info.file_size
        if total > limits.max_bytes:
            raise SubmissionError(
                "archive_limit", f"ZIP exceeds {limits.max_bytes} uncompressed bytes"
            )
        layout.append((info, parts, directory))
    if paths.get("main.py") != ("main.py", False):
        raise SubmissionError("missing_main", "ZIP must have main.py at its root")
    if layout[0][0].header_offset != 0:
        raise _invalid("unexpected data before the first ZIP entry")
    return layout, ArchiveStats(total, len(paths))


def _process_entries(
    data: bytes,
    infos: list[zipfile.ZipInfo],
    central: int,
    limits: ArchiveLimits,
    root: Path | None,
) -> ArchiveStats:
    layout, stats = _layout(infos, limits)
    offsets = [info.header_offset for info, _, _ in layout[1:]] + [central]
    starts = [_data_start(data, entry[0], end) for entry, end in zip(layout, offsets, strict=True)]
    if root is None:
        return stats
    root.mkdir(mode=0o755)
    root.chmod(0o755)
    budget = limits.max_bytes
    for (info, parts, directory), start in zip(layout, starts, strict=True):
        target = root.joinpath(*parts)
        if directory:
            target.mkdir(parents=True, exist_ok=True)
            budget -= _extract(data, start, info, None, budget)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                budget -= _extract(data, start, info, out, budget)
            target.chmod(0o444)
    # Docker runs as a different UID even if the host uses a restrictive umask.
    for folder, _, _ in os.walk(root):
        Path(folder).chmod(0o755)
    return stats
