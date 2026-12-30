"""Build the participant downloads from canonical project sources.

Usage: python scripts/build_starter_kit.py
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
MODEL = ROOT / "kit" / "src" / "gladaitor_kit" / "data" / "oppmodel.json"


def archive_bytes(files: dict[str, bytes]) -> bytes:
    """Write a small deterministic classic ZIP archive in memory."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, contents in sorted(files.items()):
            entry = zipfile.ZipInfo(name, date_time=(2026, 12, 30, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, contents)
    packed = output.getvalue()
    with zipfile.ZipFile(io.BytesIO(packed)) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("ZIP integrity check failed")
    return packed


def read(path: Path) -> bytes:
    return path.read_bytes()


def write_atomic(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(contents)
    temporary.replace(path)


def participant_wheels() -> dict[str, bytes]:
    """Build both wheels from this checkout in a fresh directory."""
    with tempfile.TemporaryDirectory(prefix="gladaitor-wheels-") as folder:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "wheel",
                "--no-deps",
                "--wheel-dir",
                folder,
                str(ROOT / "engine"),
                str(ROOT / "kit"),
            ],
            check=True,
        )
        files = {}
        for package in ("gladaitor_engine", "gladaitor_kit"):
            wheels = list(Path(folder).glob(f"{package}-*-py3-none-any.whl"))
            if len(wheels) != 1:
                raise RuntimeError(f"Expected one portable wheel for {package}, got {wheels}")
            wheel = wheels[0]
            files[f"wheels/{wheel.name}"] = read(wheel)
        return files


def main() -> None:
    scripted = ROOT / "starter-kit" / "examples" / "scripted" / "main.py"
    hybrid = ROOT / "starter-kit" / "examples" / "hybrid" / "main.py"
    model = read(MODEL)
    hybrid_main = read(hybrid)
    bot_zip = archive_bytes({"main.py": hybrid_main, "model.json": model})

    online_html = read(PUBLIC / "handbook.html").decode("utf-8")
    offline_html = online_html.replace('href="/handbook.css"', 'href="handbook.css"')
    offline_html = offline_html.replace('href="/favicon.svg"', 'href="favicon.svg"')
    offline_html = re.sub(
        r'href="downloads/gladaitor-starter-kit\.zip"\s+download\s*>.*?</a\s*>',
        'href="README.md">Open the setup guide</a>',
        offline_html,
        flags=re.DOTALL,
    )
    offline_html = offline_html.replace(
        'href="downloads/gladaitor-starter-bot.zip"',
        'href="examples/starter-bot.zip"',
    ).encode("utf-8")
    files = {
        "README.md": read(ROOT / "starter-kit" / "README.md"),
        "handbook.html": offline_html,
        "handbook.css": read(PUBLIC / "handbook.css"),
        "favicon.svg": read(PUBLIC / "favicon.svg"),
        "examples/scripted/main.py": read(scripted),
        "examples/hybrid/main.py": hybrid_main,
        "examples/hybrid/model.json": model,
        "examples/starter-bot.zip": bot_zip,
        "references/api.md": read(ROOT / "docs" / "api.md"),
        "references/rules.md": read(ROOT / "docs" / "rules.md"),
        "references/tournament-format.md": read(
            ROOT / "docs" / "adr" / "0003-tournament-format.md"
        ),
        "references/kit-walkthrough.md": read(ROOT / "docs" / "kit-walkthrough.md"),
    }
    files.update(
        {
            asset.relative_to(PUBLIC).as_posix(): read(asset)
            for asset in (PUBLIC / "handbook-media").iterdir()
            if asset.is_file()
        }
    )
    files.update(participant_wheels())
    ready_bot = PUBLIC / "downloads" / "gladaitor-starter-bot.zip"
    full_kit = PUBLIC / "downloads" / "gladaitor-starter-kit.zip"
    write_atomic(ready_bot, bot_zip)
    write_atomic(full_kit, archive_bytes(files))

    with zipfile.ZipFile(io.BytesIO(bot_zip)) as archive:
        names = archive.namelist()
        if names != ["main.py", "model.json"]:
            raise RuntimeError(f"unexpected starter bot paths: {names}")
        if sum(info.file_size for info in archive.infolist()) > 5_000_000:
            raise RuntimeError("starter bot exceeds the upload size limit")
    print(f"Wrote {ready_bot.relative_to(ROOT)} ({len(bot_zip):,} bytes)")
    print(
        f"Wrote {full_kit.relative_to(ROOT)} "
        f"({(PUBLIC / 'downloads' / 'gladaitor-starter-kit.zip').stat().st_size:,} bytes)"
    )


if __name__ == "__main__":
    main()
