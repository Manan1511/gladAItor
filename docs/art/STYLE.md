# GladAItor art style

Everything in the viewer is pixel art on a logical canvas of **624 x 351**, the size of
[`arena.png`](arena.png). Source art lives in `web/art/`, and `scripts/build_sprites.py` turns
it into the atlases in `web/public/atlas/`.

## Sizes

| Thing | Frame | Anchor (foot point) | Drawn size |
| --- | --- | --- | --- |
| Gladiator body and overlays | 48 x 48 | (24, 40) | body about 30 tall and 18 wide; weapons may use the margin |
| Gift icon | 16 x 16 | (8, 14) | about 12 x 12 |
| Fire tile flame | 32 x 24 | (16, 21) | fills the bottom of the frame |

A tile is 25 to 38 px wide and 11 to 22 px tall, so a gladiator stands taller than a tile.
Sprites are never scaled by a fraction to fake depth.

## Rules

- **Outline:** 1 px, `K`, around every silhouette. Inner detail lines use `k` sparingly.
- **Light:** from the upper left. Highlights sit on top and left edges, shadows on the bottom
  and right. Three tones per material at most.
- **No anti-aliasing, gradients or half-transparent pixels.** A pixel is opaque or empty.
  Shadows under feet are drawn by the renderer as a dithered ellipse, not in the sprite.
- **Palette:** only the characters in `web/art/palette.json`. It draws on the sand and stone
  of the arena and on the favicon (steel, gold, crest red).
- **Teams:** tunic, plume and shield face use the marker characters `1` (light), `2` (mid) and
  `3` (dark), which the build swaps for red (A) or blue (B). Never use `R` for team parts.
- **Not colour alone:** A wears a tall **front-to-back crest**, B a wide **side-to-side
  crest**. They are separate overlay layers (`crest-a`, `crest-b`), readable in every facing.
- **Weapons read from the back row:** gladius is a short broad blade, the spear is longer than
  the body is tall, the axe has a large head clearly wider than its haft. Scutum is a tall
  rectangle, parma a small round shield.

## Frame list

Facings are `down`, `up` and `right`. `left` is `right` mirrored at runtime.

| Animation | Frames | Facings | Layers |
| --- | --- | --- | --- |
| idle | 2 | 3 | body, crests, every weapon and shield |
| walk | 4 | 3 | body, crests, every weapon and shield |
| strike | 4 (wind-up, swing, impact, recover) | 3 | body, crests, weapons, shields |
| guard | 2 | 3 | body, crests, weapons, shields |
| lunge | 3 | 3 | body, crests, gladius, shields |
| brace | 2 | 3 | body, crests, spear, shields |
| hurt | 2 | 3 | body, crests, weapons, shields |
| ko | 4 (last frame stays) | down only | body, crests, weapons, shields |
| victory | 4 | down only | body, crests, weapons, shields |
| gift icons | 1 each | — | bread, helmet, laurel |
| fire | 4 (loop) | — | flame |

**Checkpoint 1** covers idle, walk and strike for the body, both crests, the gladius and the
axe, plus the three gift icons and the fire loop.

## Sprite source format

One text file per layer in `web/art/sprites/`, for example `body.txt` or `axe.txt`:

```
@size 48 48
@anchor 24 40
@frame idle/down/0
................................................
... exactly `height` rows of exactly `width` characters ...
@frame idle/down/1
...
```

`.` is transparent. Lines starting with `#` outside a frame are comments. Every other
character must be in the palette. All layers of a gladiator share the frame size and anchor,
so they stack with no offsets: draw a weapon where the body's hand is in that same frame.

## Draw order

`web/art/layers.json` gives the order per facing. Facing `up` draws the weapon behind the
body; `down` and `right` draw it in front.
