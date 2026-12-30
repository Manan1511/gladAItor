# GladAItor pixel-art viewer: original design brief

> **Archived brief:** this prompt predates the built viewer. Its constraints and art direction
> are retained for reference; current routes and build instructions are in
> [`web/README.md`](../../web/README.md).

> Paste everything below the line into a fresh Claude Code session opened at the repo root.
> Part 2 (submission page, leaderboard, admin panel, TV screen) is a separate prompt, written
> after the viewer exists. This prompt only builds the viewer and its art, and designs it so
> Part 2 can embed it without changes.

---

You are building the visuals for **GladAItor**: a bot-vs-bot gladiator game. Two Python bots
fight on a 13 × 13 sand grid in a ruined Colosseum, and the crowd throws gifts. The engine,
runner and bot kit are finished and tested. **Nothing visual exists yet.** Your job is a
pixel-art **replay viewer** that turns a replay file into a good-looking, readable match,
plus every sprite and effect it needs.

Read these first, in this order, before writing code:

1. `docs/rules.md`: the rulebook (arena, weapons, shields, gifts, fire, winning).
2. `schemas/replay.schema.json`, `schemas/loadout.schema.json`, `schemas/action.schema.json`:
   the only contract you depend on.
3. `engine/src/gladaitor_engine/events.py` and `engine/src/gladaitor_engine/config.py`
   (`Rules`): every event kind, and every number in the game.
4. `docs/art/arena.png` (624 × 351): **the arena. This is the actual artwork, not a mood
   reference.** A ruined, overgrown Colosseum seen from a raised front view: stone tiers on
   both sides, a gated arch in each side wall, red banners left and blue banners right, an
   emperor's box with red curtains at the top, and a sand floor in perspective.
5. `scripts/build_favicon.py` and `public/`: the existing pixel-art pipeline (text pixel map +
   palette, rendered with Pillow) and the existing palette (arena brown `#2b1810`, crest red
   `#d8362f`, steel greys, gold `#f6c244`). Stay in this family.
6. One real replay: `tests/engine/golden/axe-v-gladius.json.gz` (gzipped JSON).
   Run `uv run gladaitor show <replay> --turn 10 --board` to see what a turn looks like.

## Hard constraints

- **Do not modify** `engine/`, `schemas/`, `runner/`, `kit/`, `bots/` or `tests/`. The viewer
  only reads replay files. If you find a gap (a field you need that is missing), stop and
  report it with the exact field and why, instead of editing the engine.
- **The viewer never re-simulates the game.** No port of the engine to JavaScript. Draw from
  each turn's `state` snapshot (positions, HP, cooldowns, effects, gifts) and use that turn's
  `events` as animation cues. This keeps scrubbing, speed changes and "jump to turn N" trivial
  and keeps the viewer correct when rules change.
- **Take every number from the replay.** Read board size, max turns, fire timing and gift
  timing from `replay.rules` (`Rules` in `config.py`), never from constants in your code.
- **Everything is pixel art.** Arena, gladiators, weapons, effects, gifts, fire, crowd, HUD
  frames, numbers and text. No smooth gradients, no anti-aliased vector shapes, no blurred
  glows, no default browser fonts. Glows and shadows are dithered or banded pixels.
- **Works offline.** Bundle every asset and the pixel font. No CDN, no network calls at
  runtime. The TV machine may have no internet.
- **Deterministic look.** Any cosmetic randomness (particles, crowd bobbing offsets, screen
  shake, sand tile variants) comes from a small seeded PRNG keyed on `replay.seed`, so the
  same replay renders identically every time.
- Fixed Python tooling is `uv`. Do not add Python runtime dependencies to the engine
  packages. Pillow is allowed for the art scripts only (it is already used for the favicon).

## The decision on "sprite sheet or model": sprite atlases, built by a script

There are no 3D models. Use **2D sprite atlases**: PNG images with a JSON file that names each
frame's rectangle. Generate them with a script in the repo, the same way the favicon is built,
so the art is reproducible, reviewable in a diff, and recolourable:

- `web/art/` holds the source: pixel maps (text grids or small PNG layers) and `palette.json`.
- `scripts/build_sprites.py` turns them into `web/public/atlas/*.png` plus `*.json`.
- **Palette swap, not duplicate art.** Gladiator A is red, B is blue. Draw one set of frames
  with marker colours for tunic, plume and banner, and generate both teams from it.
- **Layered gladiators, not one sheet per loadout.** The 5 legal loadouts (gladius+parma,
  gladius+scutum, spear+parma, spear+scutum, axe) are built at runtime from a shared body
  sheet plus a weapon overlay and a shield overlay, so adding a weapon later is one overlay,
  not a full redo.
- The atlas JSON is the contract. If the team later replaces any generated art with
  hand-drawn PNGs, nothing in the viewer code should change.

## Visual spec (defaults, adjust after your first mock and tell me why)

**Arena.** Use `docs/art/arena.png` as the background plate. Do not redraw or restyle it.
The mockup has things baked into the floor that the viewer must not show, so
`scripts/build_sprites.py` produces a **clean plate** (`web/public/atlas/arena.png`) with the
floor repainted in matching sand, keeping the walls, banners and edge shadow:
- The baked grid lines are uneven and several rows are missing. Remove them all and draw the
  grid from code.
- **Remove the four dark squares.** They marked pillars, which have been cut from the game.
  There are no pillars or obstacles: do not draw any, on the plate or as sprites. The sand
  there must be indistinguishable from the rest of the floor.
- The blue square at the top and red square at the bottom are placeholders and have the
  colours the wrong way round for the rules (**A is red and starts at the top**). Remove them.

**Projection.** The floor is a trapezoid, so the 13 × 13 board is a perspective grid, not
squares. Approximate corners in plate pixels: top-left `(148, 94)`, top-right `(473, 94)`,
bottom-left `(58, 298)`, bottom-right `(547, 298)`. Measure them properly, keep them in one
JSON file, and derive every tile quad from one `project(x, y)` function (a homography). Faint
grid lines, fire, gift markers and floor effects follow the tile quads. Gladiators and gifts
are upright sprites anchored at the tile's foot point, drawn back to front by row. Render the
board size from `replay.rules`.

**Resolution and responsiveness.** The viewer must look right on **every desktop size**,
from a 1024 × 600 window to 4K and ultrawide, including browser zoom and Windows display
scaling of 100 to 200%. The logical canvas is the plate's **624 × 351**.
- Fill the largest 16:9 area that fits the container. Do not restrict the size to whole
  multiples: a 1366 × 768 laptop with browser chrome would drop to a tiny 1× picture.
- Keep pixels crisp at fractional sizes: draw at 624 × 351, upscale nearest-neighbour to the
  next integer multiple of the device-pixel size, then let the browser downscale that to fit.
  At exact multiples this is pure nearest-neighbour.
- Re-fit on window resize, fullscreen, zoom and `devicePixelRatio` changes (moving the window
  to another monitor) using `ResizeObserver` and `matchMedia`, without restarting playback.
- Never stretch, crop the board or show a scrollbar. Fill leftover space (ultrawide, 16:10,
  4:3) with arena brown.
- Playback controls are HTML outside the canvas. They wrap on narrow windows and the canvas
  shrinks to keep them on screen. In fullscreen and `tv` mode they are hidden.
- HUD text stays legible at the smallest supported size.

Tiles run from about 25 px wide at the back to 38 px at the front and are only 11 to 22 px
tall, so gladiators are about **32 × 32** frames with room for weapons to overhang. Never
scale individual sprites by a fraction to fake depth.

**Facings.** Four (down, up, left, right with right mirrored from left). Facing comes from the
last move or attack, otherwise toward the enemy. Each weapon needs its own silhouette, so a
spear still reads as a spear from the back of the hall.

**Crowd (animated layer).** The stands in the plate are empty. Add rows of tiny spectators
along the tiers, following their curve, with 2-frame idle bobbing. They react: cheer on a
hit, a big cheer on a knockout, a throwing gesture when a gift is announced.

**Gladiators.** Animations: idle (2 frames), walk (4), attack/strike (3 to 4, per facing),
guard (shield raised, 1 to 2 frames), lunge (dash with afterimage), brace (planted spear
stance), hurt (2), knocked out (4, then stays down), victory (4). Weapon overlays sweep with
the strike frames. Team colour must not be the only way to tell A from B: give each a
distinct plume or emblem shape, because red/blue is a poor choice for colour-blind viewers.

**Effects (all pixel sprites or pixel particles).** Slash arc (small for gladius, large for
axe), spear thrust line (reach 1 or 2), hit spark, block clang with shield flash, parma
riposte spark, helmet "ping" with gold shards, brace shockwave, push dust, move dust, lunge
trail, floating damage numbers (pixel font, red for damage, green `+15` for bread), laurel
glow around the gladiator, helmet bubble, knockout poof, victory confetti, screen shake on
heavy hits (axe, and any hit over 20), brief white hit-flash on the victim.

**Gifts.** Bread, helmet and laurel each get a small distinct icon. `gift_announced` shows a
dashed landing marker on the target tile with a **3 → 2 → 1 countdown** (the replay gives
`lands_on`), and a crowd member throws it. `gift_landed` drops it in with a thud and dust.
`gift_picked` bursts into sparkles and starts the matching aura on the gladiator.
`gift_burned` shows it crumbling in flames. An uncollected gift stays visible on the floor.

**Fire.** Not stored in `state`. Drive it from `fire_spread` events (the `rings` field says how
many rings are burning) and the ring timing in `replay.rules`. Verify against
`engine/src/gladaitor_engine/phases/fire.py` which tiles belong to a ring (ring 0 is the
outer edge, the centre tile never burns). Burning tiles loop a 4-frame flame animation with
drifting embers. The tile row about to ignite flickers for the 3 turns before it lights, so
the crowd can see the ring closing. `fire_damage` flashes the victim.

**HUD (readable from across a room).** A's panel sits over the left stands under the red
banners, B's over the right stands under the blue banners. It must not cover the floor.
- Name and loadout icons, big HP bar with the number (`hp / max_hp`), chunked in pixels.
- Helmet remaining absorb (`helmet_absorb`) while active, laurel timer, both as icons with
  remaining turns. Remember effects store **absolute** turn numbers: remaining =
  `until - turn`.
- Cooldown pips for the special (`special_ready_turn`), axe recovery (`attack_ready_turn`)
  and guard streak, shown as ready or "N turns".
- Top: `TURN 57 / 200`. Bottom, over the front wall: a one-line **announcer ticker** generated from the events
  ("Axe lands a 24 on Gladius!", "Spear braces. Gladius runs into it!", "The crowd throws a
  laurel: 3 turns!", "Fire reaches the second ring!"). Keep the wording in one table so it
  can be edited.
- A small status icon above a gladiator when `turns[i].notes[side].status` is `timeout`,
  `crash` or `invalid`, and a small `?` puff on an `illegal_action` event. Organisers will
  want to see bot failures at a glance.
- End screen from `result`: winner banner, reason (knockout, timeout on HP, tiebreak, tie,
  forfeit, double forfeit), final HP, total turns. Handle `forfeit` replays that stop early.

**Timing.** One turn is a **beat** of about 600 ms at 1× speed. Inside a beat, play the
turn's events in resolution order as short tweens (moves about 150 ms, strikes 200 to 300 ms,
effects overlap). Controls: play/pause, speed 0.5×, 1×, 2×, 4×, step back/forward one turn,
scrub bar, jump to turn. Scrubbing snaps instantly to a turn's `state` snapshot and animates
forward from there.

**Accessibility.** A `reduce motion` option (no shake, no flashes, shorter tweens). HP is
always shown as a number, never only as a bar. All text is the bundled pixel font at sizes
that stay legible at 1080p on a TV.

## Architecture

Build in a new top-level `web/` folder. Vite + TypeScript, no UI framework for the viewer.
Use plain Canvas 2D for the arena and native browser features where they exist: load
`.json.gz` replays with `fetch` + `DecompressionStream('gzip')`, and validate replays against
`schemas/replay.schema.json` on load (reject with a clear message, never half-render).

Split it so the logic is testable without a browser:

1. `replay/` — types, loader, validation, and a pure `compileTimeline(replay)` that turns each
   turn into an ordered list of animation cues. **No DOM here.** This is where the unit
   tests live.
2. `render/` — the canvas renderer: layers (static arena, floor items, fire, gladiators,
   effects, crowd, HUD), atlas loader, seeded PRNG, tween system.
3. `player/` — transport state (turn, beat progress, speed, paused) and the controls.
4. `index.html` + `dev.ts` — a **dev harness page**: drag a replay file onto it, or open
   `?replay=<url>`, and it plays. It must also have a "pick a golden replay" dropdown fed by
   the 11 files in `tests/engine/golden/`, so I can look at every weapon matchup quickly.

**Make the viewer embeddable** so Part 2 does not need a rewrite. Export one entry point:

```ts
mountViewer(el: HTMLElement, opts: {
  mode: "full" | "tv" | "thumbnail";   // full = controls, tv = no controls + big text, thumbnail = tiny autoplay loop
  reduceMotion?: boolean;
}): {
  load(replay: Replay): Promise<void>;
  play(): void; pause(): void; seek(turn: number): void; setSpeed(x: number): void;
  on(event: "turn" | "end", cb: (info) => void): () => void;
  destroy(): void;
}
```

Part 2 will use `tv` mode on the spectator screen (an admin presses "play match" and the TV
loads and plays it) and `full` mode on the public match page, so do not bake the harness's
assumptions into the viewer.

## Build order, with checkpoints

Stop and show me at the two marked checkpoints, because the art needs my taste and is
expensive to redo.

1. **Plan.** Write `docs/art/STYLE.md`: resolution, tile and frame sizes, the palette (aim for
   sprite colours sampled from `docs/art/arena.png` and the favicon palette so they sit on the
   plate),
   outline and shading rules, light direction, and the full frame list with frame counts.
2. **Asset pipeline.** `scripts/build_sprites.py`, the pixel maps and the first atlases. Start
   with: the clean arena plate and projected grid, one gladiator body with idle, walk and strike, the
   gladius and axe overlays, the three gift icons, fire tiles. Render a contact sheet PNG of
   every frame at 4× so I can review it.
   **CHECKPOINT 1: show me the contact sheet, the clean plate with your grid on it, and one
   composed mock with both gladiators.**
3. **Timeline compiler + tests.** `compileTimeline` and Vitest tests over all 11 golden
   replays: every event kind maps to a cue, no unknown kinds, turn counts match, the
   final HP matches `result.hp`. Add a test that two loads of the same replay give identical
   cue lists.
4. **Renderer and player** with the first assets, then fill in the rest of the art: spear and
   shields, guard, lunge, brace, hurt, knockout, victory, every effect, crowd, fire.
   **CHECKPOINT 2: show me screenshots of the key moments** (opening positions, an axe hit
   with shake, a parma riposte, a spear push into the wall, a gift countdown and pickup,
   fire in the third ring, the end screen), taken with the harness.
5. **HUD, announcer ticker, end screen, controls, reduce-motion.**
6. **Hardening.** Hostile and odd replays: a forfeit that stops early, a tie, a double
   knockout, notes with `timeout` and `crash`, an `illegal_action`, a replay that fails
   schema validation (clear error screen), a window resize mid-playback.

## Definition of done

- `cd web && npm run build` and `npm test` pass, and `npm run dev` opens the harness.
- All 11 golden replays play start to finish with no console errors or warnings.
- Visual check with real screenshots (use the browser tools, not a guess) for at least: opening frame, mid-fight, each of the three gift kinds,
  the fire ring, a knockout, the end screen.
- Steady 60 fps on a mid-range laptop at 4× speed with all effects on; no per-frame
  allocations in the render loop that you can avoid.
- Responsive: screenshots at 1024 × 600, 1280 × 720, 1366 × 768, 1440 × 900 (16:10),
  1920 × 1080, 2560 × 1440, 3440 × 1440 (ultrawide) and 3840 × 2160, plus one at 150% zoom.
  In each: whole arena visible, no scrollbar, no distortion, sharp sprites, readable text,
  controls reachable.
- Deterministic: the same replay at the same turn renders the same pixels (compare a canvas
  hash in a test).
- `web/README.md` explains how to run the harness, rebuild the atlases, and swap in
  hand-drawn art.
- Nothing outside `web/`, `scripts/build_sprites.py`, `docs/art/` and (optionally) a CI job
  for `web/` has changed. Do not commit; leave the work for me to review.

## Report back with

What you built, what you verified and how, anything you decided differently from this spec
and why, and every gap or oddity you found in the replay format.

## For later (Part 2, do not build now, but keep the viewer compatible)

- **Everything runs on the venue network with no internet** (proposal doc). "The website" is a
  server on the match machine that teams and screens reach over the LAN.
- **Submission page.** Teams upload one **ZIP** (5 MB unzipped, code and weights together) whose root holds `main.py` (module-level
  `LOADOUT` and `act(observation)`) plus any helper files and trained model files. A trained
  model is just a file inside that ZIP that `main.py` loads, so the viewer never sees models.
  The runner already admits ZIPs (`runner/src/gladaitor_runner/submission.py`, size and entry
  limits in `archive.py`) and runs practice matches on upload.
- **Leaderboard and bracket pages.** Read `state.json`, `ratings.json`, and the
  `standings.json` / `results.json` files in the event folder, and link each row to a replay.
- **Admin panel (login-gated).** Buttons for practice, checkpoint, lock, final and bracket, and
  a "Play on stage" button next to any match.
- **Spectator/TV screen.** Fullscreen, no controls, listens for the admin's "play on stage"
  command over a server-sent-events stream, plays the match in `tv` mode, and loops
  featured matches in between.
- Thin Python web service (FastAPI is a fine fit) in front of the runner's `Event` class.
