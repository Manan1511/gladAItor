"""Copy an event's results, replays and submissions to a backup location.

The design doc asks for an hourly copy to a backup machine. Point ``dest`` at a mounted
share or a folder that another tool syncs off the machine, and run
``python -m gladaitor_runner backup EVENT DEST --every 3600``.

The copy is incremental and safe to interrupt: a file is copied only when it is new or its
size or modification time changed, each file lands atomically (temporary name, then
rename), and nothing in ``dest`` is ever deleted, so a mistake at the source cannot erase
the backup.
"""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

SKIPPED_NAMES: Final = frozenset({".lock"})
"""Files never copied: the event lock is meaningful only on the match machine."""


@dataclass(frozen=True, slots=True)
class BackupReport:
    """What one pass did."""

    copied: int
    unchanged: int
    bytes_copied: int


def _skip(path: Path) -> bool:
    name = path.name
    return name in SKIPPED_NAMES or name.endswith(".tmp") or name == "__pycache__"


def backup(source: str | Path, dest: str | Path) -> BackupReport:
    """Copy new and changed regular files from ``source`` into ``dest``.

    Symbolic links and special files are skipped. ``dest`` must not be inside ``source``.

    Raises:
        ValueError: If ``source`` is not a directory or ``dest`` is inside it.
    """
    root, target = Path(source).resolve(), Path(dest).resolve()
    if not root.is_dir():
        raise ValueError(f"backup source {root} is not a directory")
    if target == root or target.is_relative_to(root):
        raise ValueError("the backup destination must be outside the source")
    copied = unchanged = size = 0
    for folder, directories, files in os.walk(root):
        here = Path(folder)
        directories[:] = sorted(
            d for d in directories if not _skip(here / d) and not (here / d).is_symlink()
        )
        for name in sorted(files):
            path = here / name
            if _skip(path) or path.is_symlink() or not path.is_file():
                continue
            out = target / path.relative_to(root)
            info = path.stat()
            if out.is_file():
                mine = out.stat()
                if mine.st_size == info.st_size and mine.st_mtime_ns == info.st_mtime_ns:
                    unchanged += 1
                    continue
            out.parent.mkdir(parents=True, exist_ok=True)
            temp = out.with_name(f".{out.name}.backup.tmp")
            try:
                shutil.copy2(path, temp)
                temp.replace(out)
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
            copied += 1
            size += info.st_size
    return BackupReport(copied, unchanged, size)


def backup_forever(
    source: str | Path,
    dest: str | Path,
    *,
    every: float,
    passes: int | None = None,
    report: Callable[[BackupReport], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Back up every ``every`` seconds, ``passes`` times (forever when ``None``).

    A failed pass is reported and retried at the next interval rather than ending the loop,
    since a backup share that drops for a moment should not stop backups for the night.
    """
    if not every > 0:
        raise ValueError("the backup interval must be positive")
    done = 0
    while passes is None or done < passes:
        try:
            result = backup(source, dest)
        except OSError as exc:
            print(f"backup failed, retrying in {every:g}s: {exc}", flush=True)
        else:
            if report is not None:
                report(result)
        done += 1
        if passes is None or done < passes:
            sleep(every)
