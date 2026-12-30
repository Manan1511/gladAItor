# GladAItor web app: original implementation brief

> **Archived brief:** this prompt describes the initial build request. The current product and
> its routes are documented in [`web/README.md`](../../web/README.md), and deployment details
> are in [`docs/vercel-neon-deployment.md`](../vercel-neon-deployment.md).

> Run this **after** Part 1 (`frontend-visuals-prompt.md`) is built and you are happy with the
> viewer. Paste everything below the line into a fresh Claude Code session at the repo root.

---

Build the **GladAItor web app**: the site teams use to submit bots, the standings and bracket
pages, the organisers' admin panel, and the spectator screen. Organisers press **Play** in the
admin panel and the match appears on the big screen.

The game, the match runner and the pixel-art replay viewer already exist. Your job is a thin
layer over them, not a second implementation of anything.

Read these before writing code, then tell me your plan and wait for my go-ahead:

1. `glad-ai-tor-devspace.md`: the tournament format, the testing flow, the rules for teams.
   (It has large embedded images; search it instead of reading it whole.)
2. `runner/README.md`, including the threat model.
3. `runner/src/gladaitor_runner/`: `event.py`, `submission.py`, `archive.py`, `tournament.py`,
   `ratings.py`, `backup.py`, `__main__.py`.
4. `web/README.md` and the viewer's `mountViewer` API.
5. `docs/kit-walkthrough.md`: what a team knows about making a bot.

> **Format change, December 29:** the tournament now has three rounds and no seeds. Where this
> prompt says final round robin or top 4, follow
> [ADR 0003](../adr/0003-tournament-format.md).

## Two machines, two programs

**The web server never runs a bot or loads a model.** Teams submit through the web app, and
every bot runs on a separate **host machine** that the organisers control.

- **Web server** (`server/`): small and cheap. Serves the site, accepts and stores ZIPs, keeps
  sign-ins, the job queue, reveal and stage state, and serves replays. It does not import
  `gladaitor_runner` execution code, needs no Docker or ML libraries, and never unpacks or
  imports a submission.
- **Host agent** (`host/`): a program on the host machine. It asks the server for the next
  job, downloads the ZIP, runs it with the runner's `Event` class in Docker, and uploads
  statuses, results, standings and replays. Only the host has the event folder.

Rules for the link between them:

- The host **only makes outgoing requests**, so it needs no open ports and works whether the
  server is on the venue LAN or on the internet. The server address is one setting.
- The host authenticates with its own secret token, separate from admin and team sign-ins.
  It verifies each downloaded ZIP's SHA-256 before using it.
- Every step survives a lost connection, a restart of either side and a repeated request:
  a job is never lost or run twice into the standings. Results are kept on the host and
  re-sent until the server confirms them.
- If the host is off or unreachable, uploads are still accepted and timestamped. Teams see
  "waiting for the match machine", and admins see when the host was last heard from.
- Bot containers have no network access, as the runner already enforces.

**The web server is deployed online**, because teams will be on different networks (venue
Wi-Fi, mobile data) and there is no organiser router. This replaces the proposal's offline
venue network; bots still run with no network at all.

- Deploy to one small always-on server or container host with a **persistent disk** and
  support for long-lived connections (server-sent events). Serverless functions are not a fit.
  Recommend an option with its cost and let me choose. Do not deploy or create accounts or
  paid resources without my go-ahead.
- HTTPS only, secure cookies, secrets from environment variables, and it is exposed to the
  whole internet: treat every request as hostile. Only teams with a join code can upload.
- The host machine, the screens and the teams need internet. The viewer keeps a loaded match
  playing if the connection drops, and preloads the next one.
- Include a tested **fallback** that runs the server on the host machine itself for the case
  where the internet fails on the day.
- Still bundle every asset: no CDN, external fonts, analytics or third-party login.

ZIP submissions need the runner's Docker backend on the host, verified on macOS with Docker
Desktop and targeting native Linux. Development on Windows may use the `local` backend with
trusted example bots only, behind an explicit dev flag that the production start command
refuses.

## Stack

- **Server:** Python, FastAPI, a new `server/` package in the uv workspace. One process.
- **Host agent:** Python, a new `host/` package that depends on the runner.
- **Frontend:** the existing Vite + TypeScript project in `web/`, built to static files that
  the server serves. Reuse the viewer through `mountViewer`; do not fork it.
- **Storage:** the host's event folder is the source of truth for tournament results. The
  server keeps uploads, team codes, job queue, reveal and stage state, and copies of results
  and replays in its own data folder, as atomically written files. No database.
- **Live updates:** server-sent events to browsers. The host polls or long-polls the server.
  No WebSockets.

## Facts about the runner that shape the design

Check each against the code.

- `Event.changing()` takes an exclusive lock and **fails immediately** if it is held, and
  `submit` takes it too. So the server needs **one job queue with one worker** for every event
  command. So the server keeps **one job queue** and the host runs **one job at a time**. A
  team uploading during a checkpoint must never see an error.
- On upload the server only checks size and that the file is a ZIP. The host validates it
  with `SubmissionStore.ingest` as a short priority job, so an idle host answers in seconds,
  then runs `submit` and `practice`. The time the **server** received the upload decides
  whether it beat the deadline, and `lock` runs only after the host has submitted every
  upload received before it.
- A newer upload replaces that team's still-waiting practice job. Organiser jobs (checkpoint,
  lock, final, bracket) go ahead of practice jobs.
- Run **one match at a time**. Bot timing is measured, so keep the host agent idle while a
  match runs and do not use the host for anything heavy.
- `final` and `bracket` each run once and compute every result before anyone watches. See
  "Spoilers" below.
- Round-robin `results.json` identifies bots by source label, not team name, and replays may
  not carry team names. The viewer needs names. You may make a **small, tested** change in
  `runner/` to record team names per match. Prefer that over guessing labels in the server.
  Pass names to the viewer, extending `load` if needed.
- A crash can leave `.lock` behind on the host. Report it to the admin panel with an
  explanation and a confirmed "clear lock" action. Never delete it automatically.

Change nothing else in `engine/`, `schemas/`, `runner/`, `kit/` or `bots/`. If you need more,
stop and ask.

## Pages

**Team (`/`)**
- Sign in with team name and the **join code** an organiser gave them. A team can only submit
  as itself.
- Upload one ZIP by drag and drop. Show the required layout on the page: `main.py` at the root
  with `LOADOUT` and `act(observation)`, helper and model files beside it, **5 MB unzipped**.
  Offer a downloadable example ZIP.
- Show each step: received, checked (or rejected, with the runner's reason in plain words),
  queued with position, practising, done.
- Version history, practice results, and replays of **their own** matches, with their bot's
  timeouts, crashes and illegal actions per match.

**Standings (`/standings`)**, also used on the second monitor
- Practice Elo table, latest checkpoint standings, final standings and top 4, bracket.
- Released replays open in the viewer (`full` mode).
- Updates live.

**Admin (`/admin`)**, password from an environment variable
- Teams: create, show and reset join codes, disqualify (hidden from public pages and the
  stage; do not rewrite event history).
- Tournament controls in order: checkpoint, lock, final, bracket. Disable what the event
  state does not allow, and confirm anything that cannot be undone.
- Job queue with progress and an estimate (count replay files as they appear), failures with
  their messages, and cancel for jobs that have not started.
- **Stage control:** browse any match, preview it, "Play now" or add to a playlist, then
  pause, resume, restart, skip and change speed. A "reveal next" button steps through the
  final standings and the bracket game by game.
- Host status: connected or not, current job, last backup time, and a backup button. The host
  also backs up its event folder every hour.

**Spectator (`/tv`)**
- Fullscreen, no controls, viewer in `tv` mode, readable from the back of a hall.
- Scenes: idle (loop featured released matches with standings beside them), match intro
  (team names and weapons), match, result, bracket.
- The server holds the stage state, so a refreshed or reconnected screen resumes the current
  scene at the current turn. If the connection drops, keep playing and reconnect quietly.
- Two screens opened on `/tv` show the same thing.

## Spoilers and secrets

The server enforces these. Hiding things in the browser is not enough.

- Final and bracket results, replays and standings stay **admin-only until revealed** on the
  stage. A best-of-3 reveals one game at a time, and the series score and the number of games
  left must not give away the winner.
- Loadouts are picked in secret: never show a team another team's weapon before that match is
  public.
- A team sees its own errors and logs, never another team's.
- Submitted code and ZIPs are never downloadable by anyone except an admin.

## Security

The site is public and some people will try things.

- Server-side authorisation on every admin and team endpoint, HttpOnly same-site cookies, rate
  limits on sign-in and upload, and join codes long enough not to be guessed.
- Cap upload size before reading the body; let the runner's archive checks do the rest. Never
  extract or import a submitted file on the server. On the host, never call `load_bot` on a
  team's upload outside the runner's container.
- Build replay paths from known match IDs, never from a client-supplied path.
- Errors shown to users contain no host paths or stack traces.

## Look and size

**The whole website looks like it belongs to the game: pixel-art, gladiator-themed, every
page, admin included.** It must never look like a generic dashboard with a pixel font on top.

- Reuse the viewer's palette, pixel font, atlases and `docs/art/arena.png`. New art goes
  through the same `scripts/build_sprites.py` pipeline.
- Build one small set of shared parts and use it everywhere: stone-slab panels, carved frames,
  buttons that press in, red and blue banners, parchment tables, laurel-wreath ranks, pixel
  icons for weapons and statuses, scrollbars, form fields, dialogs and focus outlines. No
  default browser controls, rounded cards, smooth gradients or soft shadows.
- Give pages their place in the Colosseum: sign-in at the gate, upload as handing your
  gladiator in at the armoury (progress steps as a gate rising), standings on a hall-of-fame
  wall, bracket with banners, loading and empty states with small pixel animations, the
  champion with laurel and confetti.
- Readability comes first. Tables, errors and admin controls sit on calm, high-contrast
  surfaces; decoration stays in the frames and headers. Long text and error details may use a
  larger, easy-to-read pixel font.
- Respect reduce-motion, keyboard use and visible focus, and never show status by colour alone.
- Every page works on **all desktop sizes** from 1024 × 600 to 4K and ultrawide, with browser
  zoom. Frames stretch by tiling (nine-slice), never by blurring or distorting pixels.

Before building the pages, show me a style sheet of the shared parts and a mock of the upload
and standings pages, and wait for my approval.

## Build order

1. Plan, API list and data files. **Stop for my approval.**
2. Server and host agent: upload, team sign-in, job queue, practice, with tests.
3. Team and standings pages.
4. Admin panel and tournament controls.
5. Stage state, `/tv`, reveal flow. **Stop and show me** `/admin` and `/tv` side by side.
6. Hardening, README, one-command start.

## Definition of done

- One documented command builds the frontend and starts the server; one command on the host
  machine creates the event and starts the agent.
- A rehearsal script runs a whole event with the example bots: create teams, submit, practise,
  checkpoint, lock, final, bracket, reveal to the champion. Run it and show me the result.
- Tests cover: upload during a running checkpoint; upload just before and just after lock;
  server or host restart with queued jobs and mid-match on stage; host offline during uploads and
  reconnecting; a result sent twice; a wrong host token; TV reconnect; every admin and team
  endpoint rejecting the wrong user; unrevealed results unreachable by any public endpoint;
  oversized and malformed ZIPs; one team uploading repeatedly.
- With Docker, a real ZIP goes through upload to replay. If you cannot run Docker, say so
  plainly; do not call it verified.
- Screenshots of every page at 1366 × 768, 1920 × 1080 and 3440 × 1440,
  and at 360 × 740 for phones.
- A short **organiser runbook**: before the event, during, and what to do if a match, the
  server or the machine fails, including moving to the backup machine.
- Measure one round robin with 8 bots and estimate the time for the final with 30 teams, so I
  can pick the repetition count.
- Do not commit; leave the work for me to review.

## Report back with

What you built and verified, what you could not verify, every change made to `runner/`, the
security limits that remain, and anything in the proposal
that the software does not yet support.

## Out of scope

Audience voting, judging panels for special awards.
