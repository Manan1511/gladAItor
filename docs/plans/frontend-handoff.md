# Replay viewer: original handover

> **Archived snapshot:** this handover describes the project state on 2026-12-28, before the
> production viewer and art pipeline were completed. Its progress table and branch instructions
> are historical. Current frontend entry points are in [`web/README.md`](../../web/README.md);
> remaining art work stays in [`replay-art-todo.md`](replay-art-todo.md).

State on 2026-12-28, for whoever takes over **Part 1 of the frontend**, the pixel-art replay
viewer. Work from the branch `feat/replay-viewer`.

## The two parts

| Part | What | Spec | Owner |
| --- | --- | --- | --- |
| 1 | Replay viewer in `web/` | [frontend-visuals-prompt.md](frontend-visuals-prompt.md) | you |
| 2 | Web app: submissions, standings, admin, TV screen | [webapp-prompt.md](webapp-prompt.md) | @Manan1511 |

**The spec is the source of truth for what to build.** This file only says how far it has got.

The one contract between the parts is `mountViewer(el, options)`, described in the Part 1
spec. Part 2 builds on it, so tell its owner before changing it.

The engine, kit and runner are finished (engine API frozen at 1.0.0). Part 1 must not modify
`engine/`, `schemas/`, `runner/`, `kit/`, `bots/` or `tests/`.

## Progress against the spec's build order

| Step | Content | Status |
| --- | --- | --- |
| 1 | Art style guide | Done: [docs/art/STYLE.md](../art/STYLE.md) |
| 2 | Asset pipeline and first atlases (checkpoint 1) | Built and revised from feedback. **Final sign-off still open** |
| 3 | `compileTimeline` and tests over the golden replays | **Not started. Next.** |
| 4 | Renderer, player and the rest of the art (checkpoint 2) | Not started |
| 5 | HUD, ticker, end screen, controls, reduce-motion | Not started |
| 6 | Hardening and edge cases | Not started |

The **Vite project is set up** on the branch `feat/webapp`: merge that branch before you start.
`web/src/viewer/` holds a stand-in with the agreed exports, which the site pages already use.
Replace what is in that folder and keep the exports. Your test page is `web/dev.html` (not
`index.html`, which is the team page). Two additions to the spec's contract: `load` takes the
team names as a second argument, and `BEAT_MS` is exported because the server will keep time
with it. See contract 4 in [webapp-split.md](webapp-split.md).

## What exists

| Path | What it is |
| --- | --- |
| `docs/art/arena.png` | Source arena, 624 x 351 |
| `docs/art/review/` | Generated contact sheet, grid check and composed mock. Look here first |
| `web/art/sprites/` | Hand-editable text sprites, one file per layer |
| `web/art/palette.json` | Colours and the team colour swap |
| `web/art/layers.json` | Draw order per facing |
| `web/art/geometry.json` | The four floor corners used to project the board grid |
| `public/atlas/` | Generated PNG and JSON atlases, plus the arena with its baked grid removed |
| `scripts/build_sprites.py` | Builds both generated folders |

Rebuild after any art change (needs [uv](https://docs.astral.sh/uv/); Pillow is fetched for the
run only):

```
uv run --no-project --with pillow python scripts/build_sprites.py
```

The output is deterministic. Do not edit generated files by hand. Each atlas JSON is
`{"anchor": [x, y], "frames": {"walk/right/2": [x, y, w, h]}}`; `left` is `right` mirrored.

### Drawn so far

- Gladiator body and both team crests, with gladius, spear and axe: idle, walk and strike
  facing down, up and right; guard, lunge, brace and hurt facing **right only**.
- Gift icons (bread, helmet, laurel) and the four-frame fire loop.

### Art still missing

- **Both shields** (parma and scutum). `compose()` in the build script draws no `shield` layer
  yet, so add it there too.
- Knocked-out and victory animations.
- Down and up facings for guard, lunge, brace and hurt.
- Effects, crowd, gift landing marker, HUD icons and pixel font (see the spec).

### Known weak spots

- The side view still looks more lightly armoured than the front and back.
- Spear, facing down: the first and last strike frames are easy to miss beside the skirt.

## How to pick it up

1. Read the Part 1 spec, then [docs/art/STYLE.md](../art/STYLE.md).
2. Run the build command above and look at `docs/art/review/`.
3. Get the art approved, then start step 3. The golden replays are in `tests/engine/golden/`,
   the replay format is in `schemas/replay.schema.json`, and [docs/api.md](../api.md) and
   [docs/rules.md](../rules.md) explain what the fields mean.

Art was drawn by editing the text sprites (using AI agents), and checked on the contact sheet
at 1x and 4x. Keep every frame name, size and anchor so that the layers still stack.

## Not in the repo

`glad-ai-tor-devspace.md`, the project proposal that the Part 2 spec refers to, is kept out of
this public repository on purpose. Ask @Manan1511 for a copy if you need it.
