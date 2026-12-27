"""ZIP parsing, immutable publication, and runner integration regressions."""

import asyncio
import io
import json
import os
import stat
import struct
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

import pytest

from gladaitor_engine import parse_loadout
from gladaitor_runner import (
    ArchiveLimits,
    BotProcess,
    SubmissionError,
    SubmissionStore,
    archive,
    submission,
)
from gladaitor_runner.archive import inspect_zip
from gladaitor_runner.match import run_match
from gladaitor_runner.tournament import run_tournament

MAIN = b"LOADOUT={'weapon':'axe'}\ndef act(obs): return {'type':'wait'}\n"


def make_zip(entries, *, method=zipfile.ZIP_DEFLATED, streamed=False):
    class Nonseekable(io.BytesIO):
        def seek(self, *_):
            raise io.UnsupportedOperation

    buffer = Nonseekable() if streamed else io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=method) as out:
        for name, payload in entries:
            out.writestr(name, payload)
    return buffer.getvalue()


def save_zip(path, entries=None):
    path.write_bytes(make_zip(entries if entries is not None else [("main.py", MAIN)]))
    return path


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
@pytest.mark.parametrize("streamed", [False, True])
def test_extract_with_exact_budget(tmp_path, method, streamed):
    extra = b"X" * (archive._CHUNK * 3)
    data = make_zip(
        [("main.py", MAIN), ("pkg/data.bin", extra), ("pkg/", b"")],
        method=method,
        streamed=streamed,
    )
    size = len(extra) + len(MAIN)
    root = tmp_path / "stage"
    stats = inspect_zip(data, ArchiveLimits(size, 3, 1), root)
    assert stats.bytes == size and stats.entries == 3
    assert (root / "main.py").read_bytes() == MAIN
    assert (root / "pkg/data.bin").read_bytes() == extra
    with pytest.raises(SubmissionError, match="uncompressed") as exc:
        inspect_zip(data, ArchiveLimits(size - 1), tmp_path / "too-large")
    assert exc.value.code == "archive_limit"
    assert not (tmp_path / "too-large").exists()


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "a/../escape",
        "/absolute",
        "//server/path",
        "C:/bot",
        "a\\b",
        "a//b",
        "./b",
        "data.",
        "aux.txt",
        ".secret",
        "__pycache__/a",
        "\u03b1.py",
    ],
)
def test_rejects_unsafe_path(tmp_path, name):
    written_name = name.replace("\\", "/")
    data = make_zip([("main.py", MAIN), (written_name, b"bad")])
    if written_name != name:
        # zipfile normalizes Windows separators. Patch both on-disk filename fields.
        encoded = written_name.encode("ascii")
        assert data.count(encoded) == 2
        data = data.replace(encoded, name.encode("ascii"))
    with pytest.raises(SubmissionError, match="unsupported ZIP path"):
        inspect_zip(data, ArchiveLimits(), tmp_path / "stage")
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize("kind", [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR, stat.S_IFSOCK])
def test_rejects_non_regular_entry(kind):
    item = zipfile.ZipInfo("asset")
    item.create_system = 3
    item.external_attr = (kind | 0o644) << 16
    with pytest.raises(SubmissionError, match="special files"):
        inspect_zip(make_zip([("main.py", MAIN), (item, b"target")]), ArchiveLimits())


@pytest.mark.parametrize(
    "entries",
    [
        [("a", b"x"), ("a/b", b"x")],
        [("a/b", b"x"), ("a", b"x")],
        [("Pkg/a", b"x"), ("pkg/b", b"x")],
        [("A", b"x"), ("a", b"x")],
        [("a/", b"x")],
    ],
)
def test_rejects_collisions_and_directory_payload(entries):
    with pytest.raises(SubmissionError):
        inspect_zip(make_zip([("main.py", MAIN), *entries]), ArchiveLimits())


def test_duplicate_and_missing_entrypoint():
    with pytest.warns(UserWarning, match="Duplicate name"):
        data = make_zip([("main.py", MAIN), ("main.py", b"")])
    with pytest.raises(SubmissionError, match="duplicate"):
        inspect_zip(data, ArchiveLimits())
    with pytest.raises(SubmissionError, match="at its root"):
        inspect_zip(make_zip([("package/main.py", MAIN)]), ArchiveLimits())


def test_counts_and_depth_include_implicit_directories():
    data = make_zip([("main.py", MAIN), ("a/b/c", b"x")])
    with pytest.raises(SubmissionError, match="nesting"):
        inspect_zip(data, ArchiveLimits(max_depth=1))
    with pytest.raises(SubmissionError, match="including directories"):
        inspect_zip(data, ArchiveLimits(max_entries=3))
    assert inspect_zip(data, ArchiveLimits(max_entries=4, max_depth=2)).entries == 4
    with pytest.raises(SubmissionError, match="too many ZIP entries"):
        inspect_zip(data, ArchiveLimits(max_entries=1))


def test_record_mismatches_and_truncated_archive(tmp_path):
    good = make_zip([("main.py", MAIN), ("data", b"x")])
    bad_count = bytearray(good)
    struct.pack_into("<HH", bad_count, len(good) - 14, 1, 1)
    bad_name = bytearray(good)
    bad_name[30:37] = b"fake.py"
    nul_name = good.replace(b"main.py", b"main\x00py")
    for data in (b"not a zip", good[:-1], bad_count, bad_name, nul_name, good + b"tail"):
        with pytest.raises(SubmissionError) as exc:
            inspect_zip(bytes(data), ArchiveLimits(), tmp_path / "stage")
        assert exc.value.code in {"invalid_archive", "missing_main"}
        assert not (tmp_path / "stage").exists()


def test_crc_and_underreported_deflate_size(tmp_path):
    stored = bytearray(make_zip([("main.py", MAIN)], method=zipfile.ZIP_STORED))
    stored[37] ^= 1
    with pytest.raises(SubmissionError, match="CRC"):
        inspect_zip(bytes(stored), ArchiveLimits(), tmp_path / "crc")

    # A bounded fixture that expands beyond both its declared size and the limit.
    data = bytearray(make_zip([("main.py", b"x" * (archive._CHUNK * 4))]))
    central = data.index(b"PK\x01\x02")
    struct.pack_into("<I", data, 22, 32)  # local uncompressed size
    struct.pack_into("<I", data, central + 24, 32)
    assert inspect_zip(bytes(data), ArchiveLimits(32)).bytes == 32
    with pytest.raises(SubmissionError, match="expanded past"):
        inspect_zip(bytes(data), ArchiveLimits(32), tmp_path / "lying")
    assert (tmp_path / "lying/main.py").stat().st_size == 0


def test_default_limit_and_bounded_archive_input(tmp_path, monkeypatch):
    assert ArchiveLimits().max_bytes == 5_000_000
    path = save_zip(tmp_path / "submission.zip")
    monkeypatch.setattr(archive, "MAX_ARCHIVE_BYTES", path.stat().st_size - 1)
    with pytest.raises(SubmissionError, match="file exceeds"):
        archive.read_archive(path)


def test_default_five_megabyte_boundary(tmp_path):
    limits = ArchiveLimits()
    exact = b"x" * (limits.max_bytes - len(MAIN))
    data = make_zip([("main.py", MAIN), ("asset", exact)])
    assert inspect_zip(data, limits, tmp_path / "exact").bytes == 5_000_000
    assert (tmp_path / "exact/asset").stat().st_size == len(exact)
    too_large = make_zip([("main.py", MAIN), ("asset", exact + b"x")])
    with pytest.raises(SubmissionError, match="5000000 uncompressed bytes"):
        inspect_zip(too_large, limits, tmp_path / "too-large")
    assert not (tmp_path / "too-large").exists()


@pytest.fixture
def valid_worker(monkeypatch):
    calls = []

    async def validate(source):
        calls.append(source.digest)
        assert isinstance(source.content, bytes)
        return parse_loadout({"weapon": "axe"})

    monkeypatch.setattr(submission, "_validate", validate)
    return calls


def test_store_duplicate_versions_and_tamper_checks(tmp_path, valid_worker):
    path = save_zip(tmp_path / "submission.zip")
    original = path.read_bytes()
    store = SubmissionStore(tmp_path / "store")
    first = asyncio.run(store.ingest(path))
    assert first.source.digest == sha256(original).hexdigest()
    assert first == store.get(first.source.identifier)
    assert first == asyncio.run(store.ingest(path))
    assert valid_worker == [first.source.digest]
    with pytest.raises(SubmissionError, match="uncompressed"):
        asyncio.run(store.ingest(path, limits=ArchiveLimits(max_bytes=1)))
    with pytest.raises(SubmissionError, match="SHA-256"):
        store.get("../submission.zip")

    save_zip(path, [("main.py", MAIN + b"# revision")])
    second = asyncio.run(store.ingest(path))
    assert first.source.digest != second.source.digest
    first.source.stage(tmp_path / "staged")
    assert (tmp_path / "staged/main.py").read_bytes() == MAIN
    assert first.source.content.read_bytes() == original
    if os.name == "posix":
        assert not first.source.content.stat().st_mode & 0o222
        assert not first.source.content.parent.stat().st_mode & 0o222
    first.source.content.chmod(0o644)  # simulate an operator with write access
    first.source.content.write_bytes(path.read_bytes())
    with pytest.raises(SubmissionError, match="validated digest") as exc:
        first.source.stage(tmp_path / "corrupt")
    assert exc.value.code == "integrity"
    assert not (tmp_path / "corrupt").exists()
    path.write_bytes(original)
    with pytest.raises(SubmissionError, match="validated digest"):
        asyncio.run(store.ingest(path))


@pytest.mark.skipif(os.name != "posix", reason="store publication targets macOS and Linux")
def test_concurrent_publication_deduplicates_atomically(tmp_path, monkeypatch, valid_worker):
    path = save_zip(tmp_path / "submission.zip")
    store = SubmissionStore(tmp_path / "store")
    original_rename = Path.rename
    barrier = threading.Barrier(2)

    def race(bundle, target):
        if bundle.name.startswith(".pending-"):
            barrier.wait(timeout=5)
        return original_rename(bundle, target)

    monkeypatch.setattr(Path, "rename", race)
    with ThreadPoolExecutor(2) as pool:
        pending = [pool.submit(lambda: asyncio.run(store.ingest(path))) for _ in range(2)]
        results = [job.result(timeout=10) for job in pending]
    assert results[0] == results[1]
    assert len(valid_worker) == 2
    assert [p.name for p in (tmp_path / "store/v1").iterdir()] == [results[0].source.digest]


def test_failed_publication_cleans_pending_bundle(tmp_path, monkeypatch, valid_worker):
    path = save_zip(tmp_path / "submission.zip")
    store = SubmissionStore(tmp_path / "store")

    def broken(*_):
        raise PermissionError("fixture")

    monkeypatch.setattr(Path, "rename", broken)
    with pytest.raises(SubmissionError, match="publish"):
        asyncio.run(store.ingest(path))
    assert not list((tmp_path / "store/v1").iterdir())


def test_cancellation_during_validation_publishes_nothing(tmp_path, monkeypatch):
    path = save_zip(tmp_path / "submission.zip")
    root = tmp_path / "store"

    async def run():
        entered = asyncio.Event()

        async def validate(_):
            entered.set()
            await asyncio.Future()

        monkeypatch.setattr(submission, "_validate", validate)
        task = asyncio.create_task(SubmissionStore(root).ingest(path))
        async with asyncio.timeout(3):
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())
    assert not root.exists()


def test_cancellation_joins_atomic_publication(tmp_path, monkeypatch, valid_worker):
    path = save_zip(tmp_path / "submission.zip")
    store = SubmissionStore(tmp_path / "store")
    rename = Path.rename
    release = threading.Event()

    async def run():
        waiting = asyncio.Event()
        loop = asyncio.get_running_loop()

        def slow_rename(bundle, target):
            loop.call_soon_threadsafe(waiting.set)
            if not release.wait(3):
                raise TimeoutError("test did not release publication")
            return rename(bundle, target)

        monkeypatch.setattr(Path, "rename", slow_rename)
        task = asyncio.create_task(store.ingest(path))
        try:
            async with asyncio.timeout(3):
                await waiting.wait()
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert asyncio.all_tasks() == {asyncio.current_task()}
        finally:
            release.set()

    asyncio.run(run())
    digest = sha256(path.read_bytes()).hexdigest()
    assert store.get(digest).source.digest == digest
    assert [p.name for p in (tmp_path / "store/v1").iterdir()] == [digest]


def test_no_local_execution_or_tournament_for_zip(tmp_path, valid_worker):
    store = SubmissionStore(tmp_path / "store")
    result = asyncio.run(store.ingest(save_zip(tmp_path / "submission.zip")))
    with pytest.raises(ValueError, match="require Docker"):
        BotProcess(result.source)
    with pytest.raises(ValueError, match="require Docker"):
        asyncio.run(run_match(result.source, tmp_path, replay=tmp_path / "never.gz"))
    with pytest.raises(ValueError, match="require Docker"):
        asyncio.run(run_tournament([result.source, tmp_path], output=tmp_path / "cup"))
    assert not (tmp_path / "cup").exists()


def test_cli_reports_structured_archive_error(tmp_path, capsys, monkeypatch):
    from gladaitor_runner.__main__ import main

    archive_path = tmp_path / "invalid.zip"
    archive_path.write_bytes(b"garbage")
    store = tmp_path / "store"
    monkeypatch.setattr(
        sys, "argv", ["gladaitor_runner", "ingest", str(archive_path), "--store", str(store)]
    )
    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error"]["code"] == "invalid_archive"
    assert not store.exists()
