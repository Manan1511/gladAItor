# GladAItor website

The team, standings, match, organiser and TV pages, and the replay viewer they share.

- Who builds what, and the contracts between the parts:
  [webapp-split.md](../docs/plans/webapp-split.md)
- The replay viewer and its art: [frontend-handoff.md](../docs/plans/frontend-handoff.md)

**State:** `/admin` and `/tv` work; `/`, `/standings` and `/match` are empty. `src/viewer/` is a
stand-in that only counts turns. `npm run dev -- --mode b1` shows the design preview at `/`.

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
