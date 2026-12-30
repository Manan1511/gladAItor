# GladAItor website

The production frontend serves the team Colosseum at `/`, standings at `/standings`, match
details at `/match`, organiser controls at `/admin`, and the live spectator screen at `/tv`.
The animated arena viewer is shared by the organiser and spectator screens. `dev.html` is a
local viewer harness; it is excluded from production. `npm run dev -- --mode b1` opens the
local team-room design preview.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer. In two terminals, from the
repository root:

```sh
uv run python scripts/demo.py        # the server with made-up data; prints the sign-ins
```

```sh
cd web
npm ci
npm run dev                          # http://localhost:5173
```

`demo.py --reveal 25` shows a finished event after round one and the draw, and `--host-offline` shows what
teams see when the match machine is away. To try the show, start it with `--reveal 0`, then open
`/admin` with the organisers' password and press "Present on the big screen". `/tv` without a sign-in
is what everyone else sees; `/tv?setup` signs in a hall screen on another computer. The data is made afresh on every start.

## Replay viewer

For local art and playback checks, only the Vite terminal is needed. Open these pages in
Firefox while `npm run dev` is running. The production build excludes the harness and samples.

- [Replay arena](http://localhost:5173/dev.html#arena) lets you select any of the 11 engine
  samples or drop a `.json.gz` file. You can also pass a URL in `dev.html?replay=...`.
  The viewer accepts up to 64 MiB of unpacked JSON. A turn lasts 600 ms at 1×.
  Focus the arena and use Space to play or pause and the arrow keys to step.
- [Playback and pixel checks](http://localhost:5173/dev.html?verify) plays every sample
  at 8×. Keep the tab active for about 90 seconds. The check verifies turn order and compares
  the opening, middle and final canvas pixels with the same turns after seeking.
- [Sprite playground](http://localhost:5173/dev.html#sprites) previews each row and direction.
  Start at 12 fps. In a match, actions fit the turn clock.

### Replace the art

Replace the matching PNGs in `art/sprite_sheets/{sideways,up,down}/`. Preserve names, the
[animation rows](art/sprite_sheets/readme.md) and 12 columns. Export at exactly 3× with
nearest-neighbour scaling. Native cells are 112 × 74 pixels sideways and 112 × 96 up and down.
Left-facing sprites use the mirrored sideways sheet. There is no manual frame cropping.

Run the following from the repository root, then reload the playground.

```sh
uv run --no-project --with pillow python scripts/build_sprites.py --gladiators-only
```

For the arena, fire or gifts, use the same command without `--gladiators-only`. The full build
also refreshes the review sheets. Edit `art/sprites/fire.txt` and `art/sprites/gifts.txt` for
those effects. Generated files live under `public/atlas/`. Legacy text sprites under
`art/sprites/old/` remain available to the generated review sheets; legacy atlases are not
shipped.

### Embed a replay

The admin preview uses the full player. The match page can use the same component after
`api.match(id)` returns a released match with `has_replay` set.

```tsx
import { ReplayFrame } from "../../ui";

<ReplayFrame match={match} mode="full" />;
```

`ReplayFrame` loads the file and team names and destroys the viewer on unmount.
Use `mode="thumbnail"` for a silent loop with no controls. Use `StageReplay` on TV so
the server clock controls playback and the stage presents the result. A signed-in hall
screen preloads the replay and its art. A public spectator receives batches of turns
and waits at the last available turn if the connection falls behind.

To check synchronization, start the demo with `--reveal 0`, open the Stage tab in
`/admin` and preview a match. Open `/tv` from the organiser window and again in a
private window. Play the next match, pause, change speed, resume and restart. Both
screens should follow the same turn, including when the private window joins late.

## Before you push

```sh
npm run format && npm run lint && npm run typecheck && npm test && npm run build
```

The dev server does not apply the real server's security policy. To check the built site under
it, run `npm run build`, then `uv run python scripts/demo.py --web web/dist` from the root and
open http://127.0.0.1:8000.

`npm run dev`, then http://localhost:5173/styles.html, shows every shared part in one place.

Check pages at 360 pixels wide too: `/admin` and `/tv` have phone and tablet layouts, and
`roman.css` adapts the shared parts.

## Folders

| Path                    | What                                                                                |
| ----------------------- | ----------------------------------------------------------------------------------- |
| `src/api/`              | The only code that talks to the server: `api.standings()`, `useLive(api.standings)` |
| `src/ui/`               | Shared parts. Build pages from these                                                |
| `src/styles/`           | The style sheet every page loads                                                    |
| `src/stage/`            | Keeping a page in step with the server's stage clock                                |
| `src/pages/`            | One folder per page, each with a `main.tsx`                                         |
| `src/viewer/`           | The replay viewer                                                                   |
| `art/`, `public/atlas/` | Sprite sources, and the atlases built from them                                     |
