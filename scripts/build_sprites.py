"""Build the viewer's atlases and review sheets from the art sources in ``web/art/``.

Writes ``public/atlas/`` (the clean arena plate and one PNG plus JSON per sprite layer,
team-coloured layers once per team) and ``docs/art/review/`` (contact sheet, grid check and a
composed mock). The output depends only on the sources, so rebuilding changes nothing.

Usage:  uv run --no-project --with pillow python scripts/build_sprites.py
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "web" / "art"
ATLAS = ROOT / "public" / "atlas"
REVIEW = ROOT / "docs" / "art" / "review"
PLATE = ROOT / "docs" / "art" / "arena.png"
COLUMNS = 8

Point = tuple[float, float]
Frames = dict[str, list[str]]


# ---------------------------------------------------------------- projection


def homography(quad: list[Point]) -> list[float]:
    """Coefficients mapping the unit square onto ``quad`` (tl, tr, br, bl)."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = quad
    dx1, dx2, dx3 = x1 - x2, x3 - x2, x0 - x1 + x2 - x3
    dy1, dy2, dy3 = y1 - y2, y3 - y2, y0 - y1 + y2 - y3
    det = dx1 * dy2 - dx2 * dy1
    g = (dx3 * dy2 - dx2 * dy3) / det
    h = (dx1 * dy3 - dx3 * dy1) / det
    return [x1 - x0 + g * x1, x3 - x0 + h * x3, x0, y1 - y0 + g * y1, y3 - y0 + h * y3, y0, g, h]


def project(coef: list[float], u: float, v: float) -> Point:
    """Plate position of ``(u, v)``, both in [0, 1] across the floor."""
    a, b, c, d, e, f, g, h = coef
    w = g * u + h * v + 1
    return (a * u + b * v + c) / w, (d * u + e * v + f) / w


def floor_quad() -> list[Point]:
    floor = json.loads((ART / "geometry.json").read_text(encoding="utf-8"))["floor"]
    return [tuple(floor[k]) for k in ("topLeft", "topRight", "bottomRight", "bottomLeft")]


# ---------------------------------------------------------------- clean plate


def clean_plate() -> Image.Image:
    """The arena with the baked grid, pillar squares and start markers repainted as sand."""
    plate = Image.open(PLATE).convert("RGB")
    (tlx, tly), (trx, try_), (brx, bry), (blx, bly) = floor_quad()
    inside = Image.new("L", plate.size, 0)
    ImageDraw.Draw(inside).polygon(
        [(tlx - 2, tly - 2), (trx + 2, try_ - 2), (brx + 2, bry + 2), (blx - 2, bly + 2)], fill=255
    )
    # Anything clearly different from the sand around it (a line or a marker) is repainted.
    local = plate.filter(ImageFilter.MedianFilter(41))
    channels = ImageChops.difference(plate, local).split()
    delta = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    mask = ImageChops.multiply(delta.point(lambda v: 255 if v > 17 else 0), inside)
    mask = mask.filter(ImageFilter.MaxFilter(3))

    rng = random.Random(0)
    src, bad, out = plate.load(), mask.load(), plate.copy()
    dst = out.load()
    allowed = inside.load()
    for y in range(plate.height):
        for x in range(plate.width):
            if not bad[x, y] or not allowed[x, y]:
                continue
            for _ in range(200):  # borrow clean sand from nearby on about the same row
                sx = x + rng.choice((-1, 1)) * rng.randint(2, 36)
                sy = y + rng.randint(-3, 3)
                if (
                    0 <= sx < plate.width
                    and 0 <= sy < plate.height
                    and allowed[sx, sy]
                    and not bad[sx, sy]
                ):
                    dst[x, y] = src[sx, sy]
                    break
            else:
                dst[x, y] = local.getpixel((x, y))
    return out


# ---------------------------------------------------------------- sprites


def parse_sprites(path: Path, palette: set[str]) -> tuple[tuple[int, int], tuple[int, int], Frames]:
    """Read one sprite source file, rejecting wrong sizes and unknown characters."""
    size = anchor = None
    frames: Frames = {}
    rows: list[str] | None = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        where = f"{path.name}:{number}"
        if line.startswith("@size "):
            size = tuple(map(int, line.split()[1:3]))
        elif line.startswith("@anchor "):
            anchor = tuple(map(int, line.split()[1:3]))
        elif line.startswith("@frame "):
            name = line.split()[1]
            if name in frames:
                raise ValueError(f"{where}: duplicate frame {name}")
            rows = frames[name] = []
        elif not line or (line.startswith("#")):
            continue
        else:
            if size is None or rows is None or len(line) != size[0]:
                raise ValueError(f"{where}: a row outside a frame or of the wrong width")
            if unknown := set(line) - palette - {"."}:
                raise ValueError(f"{where}: unknown palette characters {sorted(unknown)}")
            rows.append(line)
    if size is None or anchor is None:
        raise ValueError(f"{path.name}: missing @size or @anchor")
    for name, rows in frames.items():
        if len(rows) != size[1]:
            raise ValueError(f"{path.name}: frame {name} has {len(rows)} rows, not {size[1]}")
    return size, anchor, frames


def rgba(colour: str) -> tuple[int, int, int, int]:
    return (*bytes.fromhex(colour.lstrip("#")), 255)


def draw(rows: list[str], colours: dict[str, str]) -> Image.Image:
    image = Image.new("RGBA", (len(rows[0]), len(rows)), (0, 0, 0, 0))
    for y, row in enumerate(rows):
        for x, char in enumerate(row):
            if char != ".":
                image.putpixel((x, y), rgba(colours[char]))
    return image


def build_atlases() -> dict[str, dict[str, Image.Image]]:
    """Write every layer's atlas and return the frame images by atlas name."""
    spec = json.loads((ART / "palette.json").read_text(encoding="utf-8"))
    markers = set(spec["teamMarkers"])
    palette = set(spec["colours"]) | markers
    images: dict[str, dict[str, Image.Image]] = {}
    # The original layered fighters still appear in the legacy review sheets.
    source = ART / "sprites"
    for path in sorted(source.glob("*.txt")) + sorted((source / "old").glob("*.txt")):
        # Legacy layers still feed the review contact sheet, but the viewer does not use
        # their generated PNG/JSON atlases. Keep those outputs out of public/atlas.
        output = None if path.parent == source / "old" else ATLAS
        if output is not None:
            output.mkdir(parents=True, exist_ok=True)
        (width, height), anchor, frames = parse_sprites(path, palette)
        team = any(markers & set("".join(rows)) for rows in frames.values())
        for suffix, extra in (
            [(f"-{t}", c) for t, c in spec["teams"].items()] if team else [("", {})]
        ):
            name = path.stem + suffix
            colours = {**spec["colours"], **extra}
            images[name] = {frame: draw(rows, colours) for frame, rows in frames.items()}
            lines = -(-len(frames) // COLUMNS)
            sheet = Image.new("RGBA", (COLUMNS * width, lines * height), (0, 0, 0, 0))
            boxes = {}
            for index, (frame, image) in enumerate(images[name].items()):
                x, y = index % COLUMNS * width, index // COLUMNS * height
                sheet.paste(image, (x, y))
                boxes[frame] = [x, y, width, height]
            if output is not None:
                sheet.save(output / f"{name}.png")
                (output / f"{name}.json").write_text(
                    json.dumps({"anchor": anchor, "frames": boxes}, indent=1) + "\n",
                    encoding="utf-8",
                    newline="\n",
                )
    return images


# ---------------------------------------------------------------- review sheets


def compose(images, frame: str, team: str, weapon: str) -> Image.Image | None:
    """One gladiator frame with its layers in the facing's draw order."""
    order = json.loads((ART / "layers.json").read_text(encoding="utf-8"))[frame.split("/")[1]]
    names = {"body": f"body-{team}", "crest": f"crest-{team.lower()}-{team}", "weapon": weapon}
    out = None
    for layer in order:
        name = names.get(layer)
        if name and name not in images:
            name = f"{name}-{team}"
        sprite = images.get(name, {}).get(frame) if name else None
        if sprite is not None:
            out = sprite.copy() if out is None else Image.alpha_composite(out, sprite)
    return out


def contact_sheet(images, sand: tuple[int, int, int]) -> None:
    """Every frame of every gladiator combination and prop, at 4x."""
    rows: list[list[Image.Image]] = []
    body = images.get("body-A", {})
    for team in ("A", "B"):
        for weapon in ("gladius", "axe", "spear"):
            for anim in dict.fromkeys(frame.split("/")[0] for frame in body):
                row = [
                    compose(images, frame, team, weapon)
                    for frame in body
                    if frame.startswith(anim + "/")
                ]
                rows.append([r for r in row if r])
    for name in ("gifts", "fire"):
        rows.append(list(images.get(name, {}).values()))
    rows = [r for r in rows if r]
    if not rows:
        return
    scale, pad = 4, 4
    width = max(sum(i.width * scale + pad for i in r) for r in rows)
    height = sum(max(i.height for i in r) * scale + pad for r in rows)
    sheet = Image.new("RGBA", (width, height), (*sand, 255))
    y = 0
    for row in rows:
        x = 0
        for image in row:
            big = image.resize((image.width * scale, image.height * scale), Image.NEAREST)
            sheet.alpha_composite(big, (x, y))
            x += big.width + pad
        y += max(i.height for i in row) * scale + pad
    sheet.convert("RGB").save(REVIEW / "contact-sheet.png")


def grid_check(plate: Image.Image, images, board: int = 13) -> None:
    """The clean plate with the projected grid, and a mock turn with both gladiators."""
    coef = homography(floor_quad())
    grid = plate.copy()
    pen = ImageDraw.Draw(grid, "RGBA")
    for i in range(board + 1):
        t = i / board
        for a, b in (((t, 0), (t, 1)), ((0, t), (1, t))):
            pen.line([project(coef, *a), project(coef, *b)], fill=(98, 60, 40, 90))
    grid.resize((grid.width * 2, grid.height * 2), Image.NEAREST).save(REVIEW / "plate-grid.png")

    mock = grid.convert("RGBA")

    def place(image, anchor, tile):
        x, y = project(coef, (tile[0] + 0.5) / board, (tile[1] + 0.72) / board)
        mock.alpha_composite(image, (round(x) - anchor[0], round(y) - anchor[1]))

    for frame in ("flame/0", "flame/1", "flame/2", "flame/3"):
        if "fire" in images:
            index = int(frame[-1])
            place(images["fire"][frame], (16, 21), (index, 12))
    for index, gift in enumerate(("bread", "helmet", "laurel")):
        if gift in images.get("gifts", {}):
            place(images["gifts"][gift], (8, 14), (4 + index * 2, 6))
    for team, weapon, frame, tile in (
        ("A", "gladius", "idle/down/0", (6, 2)),
        ("B", "axe", "idle/up/0", (6, 10)),
        ("A", "axe", "strike/right/2", (5, 8)),
        ("B", "gladius", "walk/right/1", (9, 4)),
    ):
        sprite = compose(images, frame, team, weapon)
        if sprite:
            place(sprite, (24, 40), tile)
    mock.convert("RGB").resize((mock.width * 2, mock.height * 2), Image.NEAREST).save(
        REVIEW / "mock.png"
    )


def build_gladiators() -> None:
    """Pack the original pixel grids with one frame map per weapon."""
    source = ART / "sprite_sheets"
    for weapon in ("Axe", "Gladius", "Spear"):
        rows = ["idle", "attack", "walk", "hurt", "knockback"]
        if weapon == "Axe":
            rows[1], rows[2] = rows[2], rows[1]
        else:
            rows.extend(["lunge" if weapon == "Gladius" else "brace", "block"])
        # Offsets within each direction are shared by both teams and shields.
        layout = {}
        offset = 0
        directions = [("sideways", "right", 74), ("up", "up", 96), ("down", "down", 96)]
        for _, facing, height in directions:
            layout[facing] = {"y": offset, "height": height}
            offset += height * len(rows)
        for team in ("Red", "Blue"):
            for shield in ("",) if weapon == "Axe" else ("-Parma", "-Scutum"):
                name = f"{team}-{weapon}{shield}"
                atlas = Image.new("RGBA", (112 * 12, offset))
                for folder, facing, height in directions:
                    suffix = "" if facing == "right" else f"-{facing.title()}"
                    path = source / folder / f"{name}{suffix}.png"
                    with Image.open(path) as image:
                        size = (atlas.width, height * len(rows))
                        if image.size != (size[0] * 3, size[1] * 3):
                            raise ValueError(f"Unexpected grid size in {path}")
                        original = image.convert("RGBA")
                        grid = original.resize(size, Image.Resampling.NEAREST)
                        restored = grid.resize(original.size, Image.Resampling.NEAREST)
                        if restored.tobytes() != original.tobytes():
                            raise ValueError(f"Expected an exact 3x pixel export in {path}")
                        atlas.paste(grid, (0, layout[facing]["y"]))
                atlas.save(ATLAS / f"{name}.png")
        # Anchor at the midpoint between boots, independent of weapon overhang.
        metadata = {
            "anchor": [44, 68],
            "width": 112,
            "columns": 12,
            "rows": rows,
            "directions": layout,
        }
        (ATLAS / f"gladiator-{weapon.lower()}.json").write_text(
            json.dumps(metadata, indent=2) + "\n"
        )


def main() -> None:
    ATLAS.mkdir(parents=True, exist_ok=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gladiators-only", action="store_true")
    args = parser.parse_args()
    build_gladiators()
    if args.gladiators_only:
        return
    REVIEW.mkdir(parents=True, exist_ok=True)
    plate = clean_plate()
    plate.save(ATLAS / "arena.png")
    images = build_atlases()
    contact_sheet(images, (247, 180, 100))
    grid_check(plate, images)
    print(f"built {len(images)} sprite atlases in {ATLAS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
