# Web app plan (historical implementation record)

> **Archived snapshot:** this plan records the early server and host-agent implementation. The
> project has moved on since then; use [`web/README.md`](../../web/README.md),
> [`docs/vercel-neon-deployment.md`](../vercel-neon-deployment.md), and
> [`docs/organiser-runbook.md`](../organiser-runbook.md) for current entry points. The API notes
> below remain useful as historical design context.

The remaining work is divided between two people in [webapp-split.md](webapp-split.md).

## Shape

```
browser ── HTTPS ──> server/ (FastAPI, one process, JSON files)
                        ^
                        │  outgoing requests only, host token
                     host/ (one job at a time) ──> gladaitor_runner.Event ──> Docker
```

- `server/`: accounts, uploads, job queue, reveal and stage state, copies of results and
  replays. Never imports runner execution code, never unpacks a ZIP.
- `host/`: pulls jobs, runs them through `Event`, pushes results and replays back.
- `web/`: the viewer project, plus the site pages that mount the viewer.

## Order of work

1. `server/` and `host/`: sign-in, upload, queue, practice. Tests with a fake runner, then one
   real ZIP through Docker. Does not depend on the viewer.
2. Style sheet and mocks of the upload and standings pages, for approval.
3. Team and standings pages.
4. Admin panel and tournament controls.
5. Stage, `/tv`, reveal. Needs a working viewer.
6. Hardening, rehearsal script, runbook, deployment.

## API

All JSON. Sessions are HttpOnly, same-site cookies. State-changing browser requests also
check `Origin`. Unrevealed results and other teams' data answer 404.

| Who | Method and path | Purpose |
| --- | --- | --- |
| public | `GET /api/session`, `POST /api/session/team`, `POST /api/session/admin`, `DELETE /api/session` | Who am I, sign in (rate limited) and out |
| public | `GET /api/standings` | Practice Elo, latest checkpoint, round one as far as it has been shown, revealed part of the bracket |
| public | `GET /api/runs/{checkpoint or round_one}/matches`, `GET /api/matches/{id}` | Released matches of a round robin; one match |
| public | `GET /api/matches/{id}/replay` | Released, or your own, or admin |
| public | `GET /api/events` (SSE) | "Something you may see changed" |
| public | `GET /api/example.zip` | Example submission |
| team | `POST /api/team/uploads` | Upload a ZIP as the raw request body (size capped before reading) |
| team | `GET /api/team` | Versions, queue position, practice results and errors |
| admin | `GET /api/admin` | Teams, uploads, queue and progress, allowed controls, host status, runs |
| admin | `POST /api/admin/teams`, `POST .../teams/{name}/code`, `.../teams/{name}/disqualify` | Manage teams |
| admin | `POST /api/admin/jobs` (`checkpoint`, `lock`, `round_one`, `bracket`, `backup`, `clear_lock`) | Tournament controls |
| admin | `DELETE /api/admin/jobs/{id}`, `POST .../jobs/{id}/retry` | Cancel waiting, retry failed |
| admin | `GET /api/admin/matches` | Every match, unrevealed ones included |
| admin | `POST /api/admin/matches/{id}/ruling` (`win`, `again`, `nobody`) | Decide about a tournament match that did not finish. `undecided` in `GET /api/admin` lists them |
| admin | `GET /api/admin/uploads/{id}` | Download submitted code |
| host | `POST /api/host/jobs/next` (long poll) | Lease one job; also reports a leftover lock and the last backup |
| host | `GET /api/host/uploads/{id}` | The ZIP. Its SHA-256 comes with the job |
| host | `POST /api/host/jobs/{id}/progress`, `.../result` | Idempotent by job ID; progress also shows the host is alive |
| host | `PUT /api/host/jobs/{id}/replays/{name}` | Idempotent by job and file name |
| public | `POST /api/session/screen` | The organisers' password, for a session that can only watch the stage |
| public | `GET /api/stage` | What `/tv` shows; organisers also get the playlist |
| public | `GET /api/stage/turns?match=&after=` | The match on stage, turn by turn, at most 4 s ahead and without its result |
| admin | `POST /api/admin/stage` | One order: `play`, `add`, `remove`, `pause`, `resume`, `restart`, `skip`, `speed`, `show`, `reveal` (with `auto`, the whole round), `stop_auto` |

With `--web web/dist` the server also serves the built pages at `/`, `/standings`, `/match`,
`/admin` and `/tv`.

The host repeats a result until the server confirms it. Before running a job it checks its
journal and the event state, so a restart cannot submit a version or run a checkpoint twice.

## Data files (server)

One data folder; every file is written to a temporary name, then renamed.

| File | Holds |
| --- | --- |
| `state.json` | Teams and join codes, uploads, job queue, event progress, stage, what is revealed. One file, so a change to several of them is atomic |
| `uploads/{id}.zip` | Uploaded bytes |
| `runs/{job}.json` | Results of one practice, checkpoint, round one or bracket, with its match IDs |
| `replays/{job}/{name}` | Replay copies |
| `sessions.json` | Hashed session tokens and expiry |

The host keeps the event folder (the source of truth) and an `outbox/` of results the server
has not confirmed yet.

## What the code says differently from the prompt

1. **No runner change is needed for team names.** Practice and bracket results already use
   team names, and each round robin's `standings.json` pairs every source label (`bot`) with
   its `team`. The viewer still needs the names passed into `load`.
2. **A hard kill during practice blocked all later practice.** Fixed in `runner/` with a test:
   the leftover folder is now set aside, as for round robins.
3. **The Docker backend does not run on native Windows**, and the event machine is Windows.
   The host runs in WSL2 (Ubuntu 24.04 with its own Docker), set up by `host/setup-wsl.sh`.
   All 214 runner tests pass there, Docker ones included.
4. **Timing, measured on this machine in WSL2:** 56 competition matches between 8 quick
   scripted bots took 56 s, so **1.0 s per match**. With 30 teams and 3 house bots:

   | Run | Matches | Time |
   | --- | --- | --- |
   | Practice for one upload (2 seeds, both sides) | 128 | about 2 min |
   | Practice if all 30 teams upload together | 3,840 | about 1 h |
   | Checkpoint (2 repetitions) | 870 | about 15 min |
   | Round one (6 random opponents each) | 90 | about 2 min, then about 2 h on the big screen |

   Slow bots cost more: two bots that use their whole 10 s bank can add up to 20 s to a match.
   `practice_games=1` halves practice.

## Found on the second pass

- **The Elo table would leak round one.** `round_one` updates the ratings, so the public table
  only takes ratings from practice and checkpoints and stays frozen after the lock.
- **Match counts and IDs would leak a series.** Match IDs are random, and live-update messages
  only go to people allowed to see what changed.
- **A newer upload must not replace one that is still unchecked.** If the newer ZIP turned out
  to be broken, the team would lose a good version. Only waiting *practice* is replaced.
- **Uploads close when the organiser presses lock**, not when the job runs. Checking uploads
  always goes before the lock in the queue. Waiting practice is dropped at that point.
- **A leftover `.lock` would fail every queued job.** The host reports it and the server holds
  the queue until an admin clears it.
- **Stopping the host during the bracket used to re-roll it.** It now starts over with the same
  draw and seeds. The host still finishes a running job before it stops.
- **The duplicate-ZIP error names the other team.** The site shows a neutral message.
- **Upload cap is 6 MiB**, not the runner's 20 MiB: a 5 MB bot can never need more.
- **Team names must differ by more than upper and lower case.**
- **A killed host leaves its two bot containers behind.** In a real test they exited by
  themselves, so they only take up space. The runbook should still check that none is running
  before the lock is cleared.

## Gaps that need a decision

- **Why a bot crashed.** The runner records that a bot crashed or timed out and on which turn,
  but not the error text, so teams will see counts and turns only.
- **Moving to the backup machine.** Backups are hourly, so the restored event can be missing
  recent uploads. The server still has them; step 6 adds re-sending them.
- **Fallback without internet.** Teams on mobile data could not reach a server at the venue,
  so the fallback covers the screens and admin, plus uploads by hand.

## Choices assumed unless changed

- A practice match is visible to **both** teams in it, so each sees the other's weapon.
- Submissions are ZIPs only. The `local` backend sits behind an unsafe flag for tests.
- Work happens on `feat/webapp`, branched from `feat/replay-viewer`, uncommitted.
- Hosting is chosen later, with costs, before anything is created.

## Shared with the viewer owner

The Vite project exists, with a stand-in viewer. Still to agree with its owner: the two additions
to `mountViewer` (contract 4 in [webapp-split.md](webapp-split.md)) and the pixel font.
