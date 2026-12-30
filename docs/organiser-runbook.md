# Organiser runbook

This guide covers the current server and match machine. For Vercel and Neon, start with the
[deployment guide](vercel-neon-deployment.md).

## Before event day

1. Choose the public HTTPS address and configure a reverse proxy with a valid certificate. The
   proxy must preserve the `Host` header and forward the original scheme. Run one server process;
   trust forwarded headers only from that proxy's address. The example commands below bind the
   server to localhost. `--dev` is for a local demonstration only, not a public or venue network.
2. Install the versions of Node, npm, Python, uv and Linux Docker described in the project READMEs.
   On the Linux match machine, build `gladaitor-worker:dev` from `runner/Dockerfile`, generate the
   house bots and prepare a separate backup location. Keep the match machine awake. Use the same
   release on the server and the match machine so the host can claim live tournament jobs.
3. Set a unique `GLADAITOR_ADMIN_PASSWORD` (at least 12 characters) and a random
   `GLADAITOR_HOST_TOKEN` (at least 32 characters) in the server's environment. Set the same host
   token on the match machine. Keep both private and distribute team codes privately. Do not put
   secrets in the repository, commands recorded in a guide, or a shared screenshot.
4. On the Windows server, from the repository root, `./scripts/start-server.ps1 -Proxy 127.0.0.1`
   builds the site and starts the server with its persistent data in `replays/web-data`. Change
   `-Proxy` to the actual trusted proxy IP. For a local-only test, use `-Dev` instead and open
   `http://127.0.0.1:8000`. This does not configure HTTPS or make the server public.
5. On the Linux match machine, from the repository root, start the agent with
   `bash scripts/start-host.sh ~/gladaitor-event --server https://YOUR-ADDRESS --backup ~/gladaitor-backup --house replays/house/champion replays/house/plain replays/house/kiter`.
   Prepare those house-bot directories first as described in [host/README.md](../host/README.md).
   Event settings and house bots are fixed on first creation. Do not use `--unsafe-local` for
   submissions. The backup location must be on another machine or separately protected storage to
   survive failure of the match machine.
6. Run `uv run python scripts/rehearse.py` on Linux with the Docker worker image available. This
   uses temporary test data and exercises the server, agent and runner; it is not a rehearsal of
   your live event, proxy, projector, network or devices. `--local` runs trusted test bots without
   Docker and cannot verify the sandbox.
7. Before accepting real entries, rehearse with real devices: team sign-in and upload, archive
   validation, lock, round one, bracket, each reveal and a champion. Test the hall
   display, audience phones, network capacity, accessibility and the final viewer when available.
   Confirm backups and document who can recover the machines.

## During the event

- At `/admin`, create teams and distribute join codes. Monitor the match machine, failed jobs and
  the backup time. Teams sign in at `/` and submit ZIPs at the Armoury.
- When ready, lock submissions and open the projector view. Start
  round one from **Tournament**. Use **Start Round 2** to play through the quarterfinals,
  then **Start Round 3** for the semifinals and final. With fewer than eight qualifiers,
  skip Round 2 and start Round 3 directly.
  Each fight plays live on `/tv`. The organisers, projector and spectators see the result on
  the same stage. Standings and saved replays are published when the round is recorded.
- If **Live fight needs your decision** appears, the show waits. Confirm the opponent's win,
  retry the fight, or award no points. Confirmed wins and no-points decisions are final.
- Use **Present on the big screen**, move its window to the projector and select full screen.
  Spectators use **Watch live** on their own devices. Verify both against the hall display.
- The match machine's backup is made between jobs. The displayed time only reflects the last
  successful host backup, not a backup of the web server or proof of a restorable copy.

## If something fails

- **A bot does not start:** the round waits for an organiser's decision; inspect the reported
  failure and confirm the proposed winner, replay, or give no points. If both bots failed, no
  winner is offered. Investigate machine failures before attributing them to a team.
- **A queued job fails:** read its error on `/admin`; fix the cause, then use retry if offered.
  Do not start a second agent against the same event. A graceful stop waits for the current job.
- **The host or a container is interrupted:** stop and confirm there is no other active agent or
  runner. Check `docker ps --filter label=org.gladaitor.worker`; investigate any running worker.
  Restart the host. Clear a reported leftover lock from `/admin` only after confirming nothing is
  using the event. A job that finished but was not acknowledged may be retried from the outbox.
- **The server restarts:** restart it with the same data folder and secrets. A live fight waits
  while the host cannot deliver turns and resumes from the saved stage when the server returns.
  If the match machine itself dies mid-round, its interrupted round may restart from the first
  fight. Check the stage and the match machine before continuing the show.
- **Moving to a backup host:** stop the original host and preserve its event folder and sibling
  outbox if accessible. The backup is an incremental copy, not a verified transactional snapshot;
  the outbox is separate and is not included. The server may have accepted uploads or jobs after
  that backup. **Automatic reconciliation is not implemented.** Do not resume the tournament from
  an older backup until an operator has compared event state, server jobs, uploads and any outbox;
  doing so can lose entries or produce inconsistent results. Practise a recovery using copies
  before event day. Keep a separate backup of the server data folder as well; a host backup alone
  cannot restore the website.
- **Internet fails:** local fallback serving and a safe upload-transfer procedure are not yet
  implemented. Pause the show and use the organiser's contingency plan; do not expose `--dev` on
  the venue network as an improvised replacement for HTTPS.

## Evidence and limits

The host and server test suites cover duplicate results, reconnects, access control and reveal
boundaries. `scripts/rehearse.py` runs selected integration checks, including a Docker event when
run without `--local`. The audience network, separate backup machine, actual projector, real phone
browsers and production HTTPS must be tested in their intended environment.
