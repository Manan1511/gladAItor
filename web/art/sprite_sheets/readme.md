# Gladiator sprite sheets

Use **12 frames per second (FPS)** for all animations until individual timings are tuned.

## Animation rows

Count rows from the top, starting at 1. Read frames from left to right.
The same layout applies to both teams and all three directions (`down`, `sideways`, and `up`).

| Row | Axe | Gladius | Spear |
| --- | --- | --- | --- |
| 1 | Idle | Idle | Idle |
| 2 | Walk | Attack | Attack |
| 3 | Attack | Walk | Walk |
| 4 | Hurt | Hurt | Hurt |
| 5 | Knocked back by a spear | Knocked back by a spear | Knocked back by a spear |
| 6 | — | Lunge | Brace |
| 7 | — | Block | Block |

Axe sheets end at row 5. Gladius and spear sheets use row 7 for blocking with either shield (Parma or Scutum).

## Knockout

For every loadout and direction, hold **row 5, frame 6** of the spear knockback
animation permanently (zero-based row 4, column 5). Normal knockback still
plays through the recovery frames.

## Victory

Loop the idle animation (row 1) until dedicated victory art is available.

## Preview and rebuild

Each row contains 12 frames. Sideways cells measure 336 × 222 pixels and up/down
cells measure 336 × 288. The builder removes the 3× export scaling, packs all
three directions per loadout, and records a shared foot anchor. Left mirrors right.

From the repository root, rebuild only the gladiator atlases after editing the art.

```sh
uv run --no-project --with pillow python scripts/build_sprites.py --gladiators-only
```

Run `npm ci` once in `web/`, then `npm run dev` and open
[the sprite playground](http://localhost:5173/dev.html).
