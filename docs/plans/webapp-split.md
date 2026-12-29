# Web app: work split for two people

Status: **updated 2026-12-29.** The organiser, TV and team pages are connected to the server;
the animated viewer, production deployment, backup reconciliation and event-day verification
remain open. The team pages need full browser and real-device coverage. [webapp-prompt.md](webapp-prompt.md) says what to
build and [webapp-plan.md](webapp-plan.md) says how the server works. This file says who builds
which part, what they agree on first, and how the parts are joined.

## The split in one table

| | **Person A: running the show** (@Manan1511) | **Person B: what teams and visitors see** |
| --- | --- | --- |
| Pages | `/admin`, `/tv` | `/`, `/standings`, `/match` |
| Shared | Project setup, API client, server | Style sheet, shared parts, bracket and standings components |
| Server | All of `server/`, `host/` and the agreed runner changes | None |
| At the end | Deployment, rehearsal script, runbook | Browser tests, screenshots, accessibility pass |
| Needs to know | Python, TypeScript | TypeScript, CSS, an eye for pixel art |

The split is by page, not "backend and frontend", so each person can finish and show whole
features. Only A edits Python, so B never needs Docker, WSL2 or the match machine.

The **replay viewer has its own, third owner** ([frontend-handoff.md](frontend-handoff.md)).
Neither A nor B edits it. Both work against a stand-in until it is ready.

## Already built

- `server/`: sign-in, uploads, job queue, practice, tournament steps, standings, live updates.
- `host/`: the match machine agent, tested with real Docker.
- Pixel art in `web/art/` and `web/public/atlas/`.

- Stage control, reveals, `/admin` and `/tv`, on the stand-in viewer.
- The Roman style sheet, `web/src/styles/roman.css` (B1).

The normal build uses the Colosseum at `/`, with team sign-in, upload and real standings and
matches, plus `/standings` and `/match`. The stand-in viewer remains. Browser tests, production
deployment, automatic recovery from an older host backup and the venue rehearsal remain open.
See the [organiser runbook](../organiser-runbook.md) for operational limits.

## Phase 0: before the work divides

**Done by A.** `glad-ai-tor-devspace.md` must never be committed and git does not ignore it, so
always add files by name.

1. Pushed `feat/webapp`.
2. Set up `web/`: Vite, strict TypeScript, Preact, ESLint, Prettier and Vitest, with one HTML
   file per page (`index`, `standings`, `match`, `admin`, `tv`) and `dev.html` for the viewer owner.
3. Make the server serve `web/dist` at `/`, `/standings`, `/match`, `/admin` and `/tv`.
4. Write `web/src/api/` (contract 1), the stand-in viewer (contract 4) and empty versions of the
   shared parts (contract 5), so both can import them from the first day.
5. Write `scripts/demo.py`: serves the API with teams, uploads in every state, a checkpoint, and
   on request the whole tournament at a chosen reveal step, using the golden replays.
6. Add a CI job for `web/`: lint, type check, test, build.

**B does not wait for this.** B starts with the style sheet and the upload and standings mocks as
plain HTML and CSS, which need approval before any page is built.

**All three agree** on contract 4 and on one pixel font, licensed for bundling.

## Contracts

Changing one needs both people's agreement and is its own small pull request.

### 1. API client: `web/src/api/`, owned by A

- `types.ts` describes every answer the server gives. `client.ts` has one function per endpoint
  and turns `{"error": "..."}` into an `ApiError` with `status` and `message`.
- `live.ts` wraps `/api/events`. A message only says that *something* changed, so the page fetches
  its data again. It also fetches again after a reconnect.
- Pages never call `fetch` themselves.

The full endpoint list is in [webapp-plan.md](webapp-plan.md#api).

### 2. Revealed results in `GET /api/standings`: built, shown by B

**Changed on December 29** with the new format ([ADR 0003](../adr/0003-tournament-format.md)):
three rounds, no seeds, and every match is shown on stage.

```ts
round_one: null | {                // null until round one has been played
  played: number;                  // matches shown so far
  total: number;
  standings: StandingRow[];        // counts shown matches only; level teams share a place
}
bracket: null | {                  // rounds two and three. Null until the draw has been shown
  series: {                        // round by round; in each round, neighbours meet next
    id: string;                    // "quarter-1" ... "semi-2", "final"
    round: "last-16" | "quarter" | "semi" | "final";
    teams: [string | null, string | null];  // null until the series before is decided
    wins: Record<string, number>;  // counts revealed games only
    winner: string | null;
    decided_by: "wins" | "round_one" | "walkover" | null;
    games: Match[];                // revealed games only
  }[];
  champion: string | null;
}
```

Match lists are fetched only when needed, from `GET /api/runs/checkpoint/matches` and
`GET /api/runs/round_one/matches` (shown matches only). `GET /api/matches/{id}` describes one match
for `/match?id=...`.

The page always says "best of 3", never "game 2 of 2": the count would give away the winner.
A tied game counts for nobody and is played again, so a series can show more than three games.

A match can count without a fight: `awarded` in `Match` is the side that won because the other bot
did not start (`result` is then null and there is no replay). `outcome()` puts it into words.

**Reveal order:** every round-one match, the draw, then every bracket game, series by series.

### 3. Stage: built and used by A

- `GET /api/stage` gives the scene (`idle`, `intro`, `match`, `result`, `standings`, `bracket`,
  `champion`), the match, current turn, speed and whether it is playing.
- The server works out the current turn from its own clock, so a refreshed screen resumes in the
  right place and two screens agree. This needs a fixed turn length from the viewer (contract 4).
- **Anyone can watch on `/tv`, in step with the hall.** A replay contains its own result, so a
  viewer without a sign-in never gets the file before the match has ended. It asks
  `GET /api/stage/turns?match=&after=` every 1.5 s and gets turns up to 4 s ahead of the stage,
  without the result. `streamed: true` in the stage says so, and `next` is then always null,
  because it would give away whether a best-of-three goes on.
- **The hall's own screen loads whole matches ahead,** so it plays on if the network drops. It
  does so when signed in: as an organiser ("Present on the big screen" on `/admin`), or on a
  separate computer through `/tv?setup`, with a *screen* session that can only watch.
- A match becomes public after it ends on stage, not when it starts.

### 4. Viewer: `web/src/viewer/`, owned by the viewer owner

As in the viewer's spec, with these additions to ask its owner for:

```ts
mountViewer(el, { mode, reduceMotion }): Viewer
viewer.load(replay, names?: { A: string; B: string }): Promise<void>  // new: team names
export const BEAT_MS = 600                                            // new: one turn at 1x speed
viewer.append(turns): void                                            // new: more turns of a live match
```

A live match is loaded with the turns so far and `replay.total`, the number it will have, and
without `result`. When the viewer runs out of turns before `total`, it waits without firing `end`,
and goes on when `append` brings more.

Until it is ready, `web/src/viewer/` holds a stand-in with the same functions that shows the names
and a turn counter and fires `turn` and `end` on time. The real one replaces it with no page changes.
The viewer's test page moves from `index.html` to `dev.html`, because `/` is the team page.

### 5. Shared parts: `web/src/ui/`, owned by B

A builds `/admin` and `/tv` from these and adds only layout of its own, in `admin.css` and `tv.css`.
`ReplayFrame` takes an optional `load`, so `/tv` can fetch replays ahead of time. `/tv` uses
`web/src/pages/team/b1/art/arena.webp`: update `tv.css` if that file moves.


- **Basics:** `Panel`, `Button`, `Field`, `Table`, `Dialog` (with a confirm version), `Tabs`,
  `Status` (icon and word, never colour alone), `Progress`, `Notice`, `Loading`, `Empty`.
- **Game pieces:** `Banner` (team name, red or blue), `WeaponIcon`, `Laurel`, `Confetti`.
- **Bigger pieces, also used on `/tv`:** `StandingsTable`, `BracketView`, `MatchList`,
  `ReplayFrame` (loads a replay and mounts the viewer), each with a `large` option for the hall.

## Person A's work

| # | Work | Done when |
| --- | --- | --- |
| A1 | Phase 0 | **Done.** B can run `npm run dev` with demo data and see all five empty pages |
| A2 | **Done.** The "reveal next" action (what each step shows is built and tested) | Tests show no public or team request can reach an unrevealed result at any reveal step |
| A3 | **Done.** Stage state, playlist and *screen* session (contract 3) | Server restart in mid-match resumes at the right turn |
| A4 | **Built.** Runner changes: the three-round format, disqualifications, series that only tie | Runner tests pass on Windows and in WSL2 with Docker |
| A5 | **Built.** `/admin`: teams and join codes, tournament controls, queue with progress, host status and backup, clear lock | Every step that cannot be undone asks first; disabled buttons say why |
| A6 | **Built.** `/admin`: browse and preview matches, play now, playlist, pause, speed, skip, play the next match or a whole round | An organiser can run the whole closing show from this page |
| A7 | **Built.** `/tv`: all scenes, preloading the next match, quiet reconnect | Two screens show the same turn; a lost connection does not stop the match |
| A8 | One-command start, HTTPS deployment files, fallback on the match machine, re-sending uploads after moving to the backup machine | Tested on this PC; nothing is deployed or paid for without approval |
| A9 | Rehearsal script and organiser runbook | The script goes from creating teams to a revealed champion |

A2 to A4 need no shared parts, so A is not held up while B builds them.

## Person B's work

| # | Work | Done when |
| --- | --- | --- |
| B1 | **Done** (`npm run dev -- --mode b1`). Style sheet of the shared parts, and mocks of the upload and standings pages | **@Manan1511 has approved them** |
| B2 | Shared parts (contract 5), basics first, on a `/styles.html` page used only in development | A can build `/admin` from them |
| B3 | `/` signed out: the gate, with team name and join code | Wrong code and too many attempts give clear messages |
| B4 | `/` signed in: drag-and-drop upload, layout help, example ZIP, steps from received to done | Every state in the demo data is shown, including "waiting for the match machine" |
| B5 | `/`: version history, own matches with timeouts, crashes and illegal moves, replays | A rejected upload shows its reason in plain words |
| B6 | `/standings`: practice Elo, checkpoint, round 1 and the bracket, live updates | Readable on a second monitor; every reveal step looks right |
| B7 | `BracketView`, the champion moment, and `/match?id=...` with the full viewer | Works at every reveal step without hinting at what comes next |
| B8 | Browser tests with Playwright; screenshots at 1366 × 768, 1920 × 1080, 3440 × 1440 and 360 × 740 (phone); keyboard, reduced motion and zoom checks | Covers **all** pages, A's included |

**Send the basics of B2 early**, even if plain. A5 is the first work that depends on them.

## Who owns which files

| Path | Owner |
| --- | --- |
| `server/`, `host/`, `tests/server/`, `tests/host/`, `scripts/demo.py` | A |
| `web/` settings files, `web/src/api/` | A |
| `web/src/pages/admin/`, `web/src/pages/tv/`, `web/src/stage/` | A |
| `web/src/ui/`, `web/src/styles/` | B |
| `web/src/pages/team/`, `web/src/pages/standings/`, `web/src/pages/match/`, `web/e2e/` | B |
| `web/src/viewer/`, `web/art/`, `web/public/atlas/`, `scripts/build_sprites.py` | Viewer owner |
| `engine/`, `schemas/`, `kit/`, `bots/` | Nobody: frozen |

To change a file you do not own, ask its owner or send them a small pull request.

## Traps for both

- **The server's security policy blocks inline styles, inline scripts and `data:` images and
  fonts.** Vite inlines small files by default, so set `build.assetsInlineLimit: 0`. Set changing
  values from script, not with a `style="..."` attribute in HTML. The development server does not
  apply this policy, so check the built site too.
- **The development proxy must keep the `Host` header.** The server refuses changes when `Origin`
  and `Host` differ. Use the long form, `{ target, changeOrigin: false }`: the short form changes it.
- **Team names and rejection reasons are written by strangers.** Show them as text, never as HTML.
- **Hiding something in the page does not make it secret.** If a page receives a result it should not
  show yet, that is a server bug: report it to A.
- No CDN, outside fonts or analytics. No rounded cards, smooth gradients or soft shadows.

## Working together

- `feat/webapp` is the shared branch. A works on `feat/webapp-stage`, B on `feat/webapp-public`.
- Send small pull requests into `feat/webapp` as each numbered item is finished. The other person
  reviews, CI must pass, and both then update their own branch.
- Do not save everything for one big merge at the end. The last phase should test, not untangle.

**Meeting points**

1. **After Phase 0 and B1:** contracts agreed, style approved.
2. **After A3 and B2:** A starts `/admin` and `/tv` with the real shared parts.
3. **After A7 and B7:** all pages built. @Manan1511 reviews `/admin` and `/tv` side by side.
4. **When the viewer is ready**, at any point after Phase 0: swap out the stand-in.

## Integration at the end

Do these together, in order:

1. Merge both branches and the viewer into `feat/webapp`. All checks pass on Windows and WSL2.
2. Start the built site and the match machine with their one-command starts, not in development mode.
3. Upload a real ZIP and follow it through Docker to its replay in the real viewer.
4. Run the rehearsal: teams, uploads, practice, checkpoint, lock, round one, bracket, reveal to champion,
   with `/admin`, `/tv`, `/standings` and a team page all open.
5. Try to spoil it: signed out and as a team, ask for unrevealed results and replays at every step.
6. Break it on purpose: restart the server in mid-match, kill the match machine, unplug the TV,
   upload during a checkpoint and just before the lock.
7. Run the browser tests and take the screenshots of every page.
8. Practise the fallback and the move to the backup machine, using only the runbook.
9. Merge `feat/webapp` into `main` by pull request.

Finished means every point under "Definition of done" in the prompt is checked, or is listed
plainly as not verified.

## Decisions needed from @Manan1511

| Question | Suggested answer | Holds up |
| --- | --- | --- |
| Show teams the error message from a crash? | Yes, but only if there is time: it is a larger runner change | nothing |

Decided: the tournament format ([ADR 0003](../adr/0003-tournament-format.md)); the pages use Preact, and the viewer stays plain TypeScript.

## Prompt for Person B's coding assistant

> Read `docs/plans/webapp-split.md`, then `docs/plans/webapp-prompt.md` and
> `docs/art/STYLE.md`. I am Person B. Work only in the files listed as B's and follow the contracts
> exactly. Start with B1, the style sheet and the upload and standings mocks, and stop for approval
> before building any page. Never commit `glad-ai-tor-devspace.md`.
