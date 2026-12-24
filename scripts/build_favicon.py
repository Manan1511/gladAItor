"""Build the GladAItor favicon set from a single 32x32 pixel-art sprite.

The sprite is authored as the LEFT half of a gladiator helmet; the right half
is mirrored with the highlight tones dimmed, so the helmet is symmetric in
shape but lit from the left.

Usage:  python scripts/build_favicon.py
Needs:  Pillow  (pip install pillow)
Writes: public/favicon.svg, public/favicon.ico, public/apple-touch-icon.png
"""

from pathlib import Path

from PIL import Image

OUT_DIR = Path(__file__).resolve().parent.parent / "public"
SIZE = 32

PALETTE = {
    "B": "#2b1810",  # arena-brown background
    "b": "#4a2c1c",  # background rim
    "K": "#12080a",  # outline / visor
    "R": "#d8362f",  # crest red
    "h": "#f0584a",  # crest highlight
    "r": "#8f1f21",  # crest shadow
    "S": "#f1f4f8",  # steel highlight
    "s": "#aab4bf",  # steel
    "d": "#5f6b78",  # steel shadow
    "G": "#f6c244",  # gold brow
    "g": "#b9801c",  # gold shadow
}

# Highlight tones dimmed when mirroring to the shadow side.
SHADOW_SIDE = {"S": "s", "h": "R"}

# Left half (columns 0-15) of the 32x32 sprite. '.' is transparent.
LEFT_HALF = [
    "..bbbbbbbbbbbbbb",
    ".bBBBBBBBBBBBBBB",
    "bBBBBBBBBBBBBBBB",
    "bBBBBBBBBBBBBrRR",
    "bBBBBBBBBBBBrRRh",
    "bBBBBBBBBBBrRRhh",
    "bBBBBBBBBBBrRRRh",
    "bBBBBBBBBBrRRRRR",
    "bBBBBBBBBBrRRRRR",
    "bBBBBBBBKKKKKKKK",
    "bBBBBBKKSSSSSSSS",
    "bBBBBKSSSSSSSSSS",
    "bBBBKSSSSSSsssss",
    "bBBBKSSSssssssss",
    "bBBKSSssssssssss",
    "bBBKSsssssssssss",
    "bBBKGGGGGGGGGGGG",
    "bBBKgggggggggggg",
    "bBBKSsssssssssss",
    "bBBKSsddKKKKKKKK",
    "bBBKSsdKKKKKKKKK",
    "bBBKSssdddddKKKK",
    "bBBBKSsssssdKKKK",
    "bBBBKSsssssdKKKK",
    "bBBBKSssssssdKKK",
    "bBBBBKSssssdKKKK",
    "bBBBBBKSsssdKKKK",
    "bBBBBBBKKKKKKKKK",
    "bBBBBBBBBBBBBBBB",
    "bBBBBBBBBBBBBBBB",
    ".bBBBBBBBBBBBBBB",
    "..bbbbbbbbbbbbbb",
]


def build_grid() -> list[str]:
    assert len(LEFT_HALF) == SIZE, f"expected {SIZE} rows, got {len(LEFT_HALF)}"
    grid = []
    for y, left in enumerate(LEFT_HALF):
        assert len(left) == SIZE // 2, f"row {y} has {len(left)} columns"
        right = "".join(SHADOW_SIDE.get(c, c) for c in reversed(left))
        grid.append(left + right)
    return grid


def hex_to_rgba(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


def render(grid: list[str], full_bleed: bool = False) -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    for y, row in enumerate(grid):
        for x, c in enumerate(row):
            if full_bleed and c in ".b":
                c = "B"
            if c != ".":
                img.putpixel((x, y), hex_to_rgba(PALETTE[c]))
    return img


def write_svg(grid: list[str], path: Path) -> None:
    rects = []
    for y, row in enumerate(grid):
        x = 0
        while x < SIZE:
            c = row[x]
            if c == ".":
                x += 1
                continue
            end = x
            while end < SIZE and row[end] == c:
                end += 1
            rects.append(
                f'<rect x="{x}" y="{y}" width="{end - x}" height="1" fill="{PALETTE[c]}"/>'
            )
            x = end
    body = "\n  ".join(rects)
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SIZE} {SIZE}" '
        f'shape-rendering="crispEdges">\n  <title>GladAItor</title>\n  {body}\n</svg>\n',
        encoding="utf-8",
    )


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    grid = build_grid()
    write_svg(grid, OUT_DIR / "favicon.svg")

    icon = render(grid)
    # 16px is downscaled with an averaging filter; 32/48 stay pixel-sharp.
    sizes = [
        icon.resize((16, 16), Image.BOX),
        icon,
        icon.resize((48, 48), Image.NEAREST),
    ]
    sizes[0].save(
        OUT_DIR / "favicon.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48)],
        append_images=sizes[1:],
    )
    # iOS applies its own rounding, so the touch icon is full-bleed.
    render(grid, full_bleed=True).resize((180, 180), Image.NEAREST).save(
        OUT_DIR / "apple-touch-icon.png"
    )


if __name__ == "__main__":
    main()
