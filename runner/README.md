# GladAItor match and tournament runner

Choose `--backend docker` to run each worker in a restricted Linux container. The default `--backend local` runs **trusted code only** with host filesystem access. Docker mode never silently falls back to local execution. Read the [threat model](#threat-model) before choosing a backend. A directory needs a `main.py` with `LOADOUT` and `act(observation)`. See the [engine contract](../docs/api.md#bot-folders) and [examples](examples).

## Controlled internal testing

Use Python 3.11, a trusted operator and a dedicated or otherwise quiet test host. The verified setup is macOS ARM64 with Docker Desktop running Linux ARM64 containers. The runner also targets a native Linux Docker host with cgroup v2, which needs its own verification before timing-sensitive use. Use Docker for every ZIP submission and give each event a fresh output directory on an operator-controlled local filesystem. Record the host and worker image ID, and leave the image tag fixed from admission through the final pairing.

Run one match at a time for timing-sensitive tests. Use concurrency two only with lightweight workloads, and keep concurrency four to diagnostic benchmarks. Treat the [provisional competition defaults](#provisional-competition-mode) and timing-dependent results as test data. Public competition deployment remains out of scope.

## Local quick start

From the workspace root, use Python 3.11 and the uv workspace. The local worker needs both workspace packages installed.

```sh
uv sync --frozen --all-groups
.venv/bin/python -m gladaitor_runner match runner/examples/charger runner/examples/sentinel --seed 42 --timeout 1 --replay replays/duel.json.gz
.venv/bin/gladaitor verify replays/duel.json.gz
.venv/bin/python -m gladaitor_runner tournament runner/examples/charger runner/examples/sentinel runner/examples/idle --seed 42 --timeout 1 --repetitions 2 --output replays/cup
```

A successful match replaces the named replay atomically. The default is `replays/match.json.gz`. Use a fresh or empty directory for each tournament. Default seed is 0, default action timeout is 5 seconds, and default repetitions is 1. Elapsed time includes startup, processing, shutdown, verification and saving.

Try a malformed game action and a timeout with these commands. The second command is expected to exit with status 1.

```sh
.venv/bin/python -m gladaitor_runner match runner/examples/invalid runner/examples/charger --seed 42 --replay replays/invalid.json.gz
.venv/bin/python -m gladaitor_runner match runner/examples/slow runner/examples/idle --timeout 0.1 --replay replays/timeout.json.gz
```

## Match behavior

1. `gladaitor_runner.match.run_match` launches two workers and passes their parsed loadouts and the seed to `new_match`.
2. It builds both observations from one state, then awaits both actions concurrently in A/B order. Each worker handles one exchange at a time.
3. `parse_action` handles game JSON. Malformed game actions become wait with an `invalid` note. The engine resolves currently illegal moves and emits its own events.
4. Each step goes to `ReplayWriter`. After terminal state and worker cleanup the runner checks the document with `verify_replay`, then saves it using the engine. The public async API returns a `CompletedMatch` with result, seed, elapsed seconds and path.
5. In development mode, failed exchanges abort the game without awarding a result or writing a new replay. `MatchError.failures` records phase, exception kind, message and available side, turn and exit code. A prior file at the same path remains unchanged. Both workers finish their exchange or time out before the failed turn is reported. Cancellation propagates after cleanup.

## Tournaments

`gladaitor_runner.tournament.run_tournament` plays every pair sequentially with fresh workers. Input order identifies entrants. For each repetition, unordered pairs follow input index order. Side orientation balances appearances to within one per entrant and flips on every repeat. Each scheduled game advances the seed by one modulo 2^63, even if the game fails.

The tournament claims a new or pre-created empty output directory before starting its first worker. A hidden `.gladaitor-tournament` marker reserves that directory for the run, including after an interruption. Use a fresh directory for a rerun.

`results.json` records settings, standings and each attempted pairing's sources, seed and either result and relative replay name, or failures. An ordinary failed game increments both participants' failed counts without assigning a loss, draw or win. The CLI proceeds to the next pair and returns 1 if any failed. If Docker cleanup remains uncertain, the tournament stops scheduling, atomically publishes the partial manifest when possible, and reports the cleanup error. A successful tournament publishes the same manifest format atomically at the end. Already saved replays are available if publication is interrupted. Rows are displayed by wins, then draws, then input order. This is a local display convention. There are no official tie-breaks or tournament resume facility.

## Provisional competition mode

Both commands accept `--competition` on either backend. Without it the runner uses development behavior and accepts `--timeout` in seconds. Competition settings require explicit opt-in. These defaults are experimental and need organizer approval before official use.

After the [Docker setup](#docker-quick-start), try a third-crash forfeit and simultaneous bank exhaustion.

```sh
.venv/bin/python -m gladaitor_runner match runner/examples/crash runner/examples/idle --backend docker --competition --seed 42 --replay replays/policy-crash.json.gz
.venv/bin/python -m gladaitor_runner match runner/examples/slow runner/examples/slow --backend docker --competition --action-ms 50 --bank-ms 75 --replay replays/policy-double.json.gz
.venv/bin/gladaitor verify replays/policy-crash.json.gz replays/policy-double.json.gz
.venv/bin/python -m gladaitor_runner tournament runner/examples/charger runner/examples/sentinel runner/examples/crash --backend docker --competition --seed 42 --output replays/policy-cup
```

Pass `competition=CompetitionPolicy()` to `run_match` or `run_tournament` in Python. Import `CompetitionPolicy` from `gladaitor_runner`. Its keyword names match the CLI options with underscores.

| Option | Default | Behavior |
| --- | --- | --- |
| `--action-ms` | 100 | Base allowance for each attempt |
| `--bank-ms` | 10000 | Fresh bank for each side in each match |
| `--bank-mode` | `total` | Limit each action to the smaller of allowance and bank. Deduct all elapsed time. An empty bank triggers the limit policy. With `overtime`, allow the base plus remaining bank and charge only excess over the base. An empty bank still leaves the base allowance. |
| `--timeout-limit` | 3 | Cumulative timeouts per side |
| `--crash-limit` | 3 | Cumulative crashes per side |
| `--invalid-limit` | 0 | Cumulative invalid actions per side |
| `--timeout-recovery` | `restart` | Retire the worker and start fresh if play continues. With `abort`, any timeout aborts the game even if a limit was reached. |
| `--on-limit` | `forfeit` | Apply the public engine forfeit API or choose `abort` to end without a result or new replay. |

Each failure threshold is independent. Zero disables that threshold, one triggers it immediately. Counters survive successful actions and worker replacement. Total bank exhaustion takes precedence if the same side reaches two limits at once.

### Clock and recovery boundaries

- Both observations use the same pre-turn state. Only the receiving side's `clock` is included, with `action_ms`, `bank_mode`, `remaining_ns` and `budget_ns`. The runner prepares the requests before timing the exchanges.
- Each absolute deadline starts immediately before writing the request. The complete reply must arrive **strictly before** the deadline. The runner charges elapsed monotonic time through frame receipt or exit, capped at the budget. Timeouts consume the full budget. Pipe backpressure, worker codecs, Docker transport and scheduling delays count. This measures round-trip wall time. Host load can affect outcomes.
- Both clocks stop before the runner decodes and validates replies. Startup, observation construction, engine work, replay processing, shutdown and restarts are outside the clocks. The runner adjudicates both sides before stepping. A limit ends the game at the previous completed turn. Two limits on the same attempt yield one double forfeit, recorded separately from wins, losses and draws.
- Below a limit, timeouts, action exceptions, confirmed early exits and invalid outputs substitute a wait with a replay note. Exceptions and confirmed exits count as crashes. Worker-reported serialization errors count as invalid. The engine parses game actions and resolves legality. A malformed game action counts as invalid and leaves a healthy session running.
- Timed-out, crashed and serialization-failed sessions are closed and reaped. Only affected sides restart, with fresh pipes, fresh request IDs and no bot memory. The original loadout must match. No attempt is retried. Keep bot sources stable throughout a match.
- Startup or restart failures, malformed protocol frames, unconfirmed disconnects, engine errors and cleanup failures abort without awarding a win. Docker exit attribution checks the container state and attach client exit code. External termination can still resemble a crash. Review host incidents before treating results as authoritative.

The CLI, `CompletedMatch.accounting` and tournament `results.json` expose per-side attempts, elapsed and remaining nanoseconds, failure counts and restarts for completed games. Attempts include the final unplayed attempt on a forfeit. Replays carry `meta.provisional_competition`, normalized moves, status notes and any engine forfeit. Engine verification reproduces game outcomes. It cannot independently establish real elapsed time or the cause of a worker exit.

## Limits and diagnostics

- The protocol uses UTF-8 JSONL. The default frame limit is 1 MiB including newline. The worker minimum is 128 bytes to fit correlated errors. Each request gets a fresh 128-bit random token. Tokens and elapsed times stay out of replays.
- Plain JSON values only. Depth is limited to 32, nodes to 4,096 including keys, and integers to 4,096 bits. A conservative preflight rejects frames with more than 4,096 opening braces, opening brackets and commas combined, including inside strings. Malformed wire frames abort the game. Competition mode can recover from worker-reported action serialization failures.
- The worker reserves a protocol descriptor before loading code. Diagnostics including ordinary stdout go to stderr. `BotProcess.stderr_text` exposes a 64 KiB tail by default.
- Both modes use monotonic deadlines. Synchronous work can delay scheduling. Cleanup has separate one-second stages. Local processes have no CPU quota. On POSIX the runner starts a dedicated local process group and kills remaining group members at cleanup. A detached child can escape that group. A stuck inherited pipe triggers a cleanup error and a CPython transport close after the parent exits. Reproducibility requires deterministic bots and successful exchanges.

### Local execution on Windows

A CPython virtual environment can launch a redirector process that starts the actual interpreter and waits for it. The redirector can keep the stdout pipe open after the interpreter closes its own writer. If the reader is still waiting for EOF at the action deadline, the exchange times out. The live-EOF test runs its standard-library peer with the base interpreter so the process under test owns the write end directly.

`LocalExecution` starts the interpreter from the active environment so it can import the installed runner and engine. On Windows the tracked PID can therefore be the redirector. Cleanup targets the tracked process, and the runner provides process-group cleanup only on POSIX. Treat Windows local execution as trusted development mode and avoid bots that leave descendants holding inherited pipes.

## Docker quick start

Use a local Docker Engine with Linux containers, BuildKit, cgroup v2 (including swap accounting), the Docker CLI and a POSIX Python 3.11 host. On Apple Silicon use Docker Desktop's Linux VM. On Linux build on the target machine. No architecture override is needed. The bind source is a private staging directory under the host's system temporary directory, which must be accessible to Docker. Remote daemons and native Windows hosts are unsupported.

From the repository root, install the workspace as above. Build or rebuild after changes to the engine or runner. The Dockerfile-specific ignore file allows only package Python sources into the build context. Building needs the Python base image. Match execution requires a prebuilt local image and disables pulls.

```sh
docker build -f runner/Dockerfile -t gladaitor-worker:dev .
docker image inspect gladaitor-worker:dev --format '{{.Id}}'
.venv/bin/python -m gladaitor_runner match runner/examples/charger runner/examples/sentinel --backend docker --seed 42 --timeout 1 --replay replays/container-duel.json.gz
.venv/bin/gladaitor verify replays/container-duel.json.gz
.venv/bin/python -m gladaitor_runner tournament runner/examples/charger runner/examples/sentinel runner/examples/idle --backend docker --seed 42 --timeout 1 --repetitions 2 --output replays/container-cup
.venv/bin/gladaitor verify replays/container-cup/*.gz
GLADAITOR_DOCKER_TESTS=1 .venv/bin/python -X dev -m pytest -q tests/runner
```

The async APIs `BotProcess`, `run_match` and `run_tournament` accept `backend="docker"`. The tournament summary records the backend. The engine replay format is unchanged.

### Lifecycle

- Each worker owns one backend. Docker stages a fresh copy of the selected bot and creates a named, labeled container. It starts the returned ID once with attached stdin, stdout and stderr and no TTY. Both backends use the same JSONL, request IDs, deadlines, diagnostic tail, action normalization and replay path.
- Staging copies regular files and sibling packages, skips dotfiles, hidden directories and `__pycache__`, and rejects visible links, special files and filesystem device changes. Budget per bot is 16 MiB, 1,024 entries and 32 levels. Supply a dedicated, stable bot directory containing only intended code and data. A `main.py` argument selects its directory. Do not use a home directory, checkout root, directory with mounted filesystems or a directory under concurrent modification.
- Startup covers staging, Docker creation, attachment and readiness. A timeout or cancellation retires the worker. Cleanup joins a pending create, closes stdin, drains and reaps the attached client, then explicitly force-removes the container by ID even if the client died. The private PID namespace and init cover descendants including children using a new session. The client exit status alone does not prove removal.
- Docker management calls have individual 10-second limits. Cleanup can outlast an exchange deadline. If the first removal attempt fails, the runner retries once. It reconciles against the exact ownership label, so a successful removal with a lost response counts as clean when the daemon confirms absence. Match finalization attempts cleanup for both workers, even if one fails. ZIP admission waits for cleanup before publishing a receipt. Cancellation propagates after the bounded recovery and retains any cleanup error.
- If the retry fails, the error reports the exact `org.gladaitor.worker=<name>` label and container ID when known. Pause the event and inspect the reported label with `docker ps -a --no-trunc --filter 'label=org.gladaitor.worker=<name>'`. Confirm ownership and inactivity before removing the specific orphan. A caller holding the worker may explicitly call `close()` again after fixing the daemon. A daemon outage, a late daemon operation or an abruptly killed runner can still leave containers or staging files. Never bulk-remove other jobs.

## ZIP submissions

Use `ingest` to admit a participant ZIP and obtain a `sha256:` submission ID. The existing restricted Docker worker checks the root `main.py`, including the engine's `LOADOUT` and callable `act` requirements. Admission loads the bot and checks that the worker shuts down cleanly. It does not call `act`, which first runs during a match. ZIP IDs require both `--store` and `--backend docker` for matches and tournaments. Trusted bot folders still work as before.

After the Docker build above, run these commands from the repository root. Use a fresh output directory for each tournament.

```sh
mkdir -p replays/zip-demo
.venv/bin/python -m zipfile -c replays/zip-demo/charger.zip runner/examples/charger/main.py
.venv/bin/python -m zipfile -c replays/zip-demo/sentinel.zip runner/examples/sentinel/main.py

bot_a=$(.venv/bin/python -m gladaitor_runner ingest replays/zip-demo/charger.zip --store replays/zip-demo/store |
  .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["id"])')
bot_b=$(.venv/bin/python -m gladaitor_runner ingest replays/zip-demo/sentinel.zip --store replays/zip-demo/store |
  .venv/bin/python -c 'import json, sys; print(json.load(sys.stdin)["id"])')

.venv/bin/python -m gladaitor_runner match "$bot_a" "$bot_b" --store replays/zip-demo/store --backend docker --competition --seed 42 --replay replays/zip-demo/match.json.gz
.venv/bin/gladaitor verify replays/zip-demo/match.json.gz
.venv/bin/python -m gladaitor_runner tournament "$bot_a" "$bot_b" --store replays/zip-demo/store --backend docker --competition --seed 42 --repetitions 2 --output replays/zip-demo/cup
.venv/bin/gladaitor verify replays/zip-demo/cup/match-*.json.gz
```

The same IDs can be given to `tournament` with `--store`, `--backend docker`, `--competition` and `--output`. The Python API uses `await SubmissionStore(root).ingest(path)` and `SubmissionStore(root).get(id)`. Pass the returned `Submission.source` to `run_match` or `run_tournament`. Admission prints a JSON receipt on success and a JSON error with a stable code on failure. Replays carry the submitted IDs in `meta.submissions`.

- The default limit is 5,000,000 uncompressed bytes, 1,024 paths including implicit directories and 32 directory levels. `--max-bytes`, `--max-entries` and `--max-depth` configure admission within the runner's staging limits. Compressed input is separately capped at 20 MiB. Both headers and actual decoded bytes are checked.
- Submit a single-disk classic ZIP with stored or deflated entries. Put `main.py` at the archive root. Use ASCII letters, digits, underscores, hyphens and interior dots in path components. Hidden entries, `__pycache__`, platform device names, case collisions, links, special files, encrypted entries and ZIP64 are rejected. Original file permissions and extra metadata are never applied. Nested archives are treated as data.
- The store keeps the original ZIP bytes and a validation receipt in a read-only `v1/<digest>` revision. Identical ZIP bytes deduplicate. Repacking the same files can produce a different ID. The store publishes a complete revision by renaming a private directory on the same filesystem. Cancellation before publication leaves no revision. If cancellation races publication, the complete revision may already be present. Retrying is safe.
- Every launch and restart hashes the same bytes it will extract into the worker's private read-only mount. The worker must report the same loadout that it reported at admission. Changes to the upload cannot affect the published revision. Changes to the stored ZIP fail the digest check, and an already running worker uses its staged copy.
- Keep the store and its parent directories under the operator's control on a local filesystem. Read-only modes and digest checks protect against accidental changes and stale bytes. The host operator can change permissions or replace receipts, so the store does not authenticate participants or protect against an attacker with the runner's host privileges. Use a controlled worker image. A receipt describes a startup check under the image used at admission. It does not certify bot behavior or future image compatibility.
- Admission limits apply per ZIP. An operator still needs to control the number of concurrent uploads and retained revisions. A hard stop or daemon outage can leave temporary files or containers for operator cleanup as described above.

## Events, ratings and backups

`python -m gladaitor_runner event FOLDER ...` runs the design doc's tournament structure from
one event folder. Every match seed comes from the event seed plus a counter in
`state.json`, so an event replays exactly. Only one command may change an event at a time.
A `.lock` file guards it, and an interrupted command says so instead of corrupting state.
If a `practice`, `checkpoint`, `round-one` or `bracket` is interrupted, run it again: its partial
output is kept as `<folder>.interrupted-N`, and all but practice rerun with the same seeds. After a hard
kill, delete `.lock` first.

```sh
.venv/bin/gladaitor-kit house replays/house                 # the house league as bot folders
.venv/bin/python -m gladaitor_runner event replays/devspace init --name devspace --seed 42 \
  --house replays/house/champion replays/house/plain replays/house/kiter
.venv/bin/python -m gladaitor_runner event replays/devspace submit red-team red.zip
.venv/bin/python -m gladaitor_runner event replays/devspace checkpoint
.venv/bin/python -m gladaitor_runner event replays/devspace lock
.venv/bin/python -m gladaitor_runner event replays/devspace round-one
.venv/bin/python -m gladaitor_runner event replays/devspace bracket
.venv/bin/python -m gladaitor_runner event replays/devspace status
.venv/bin/python -m gladaitor_runner backup replays/devspace /mnt/backup/devspace --every 3600
```

| Step | What happens | Saved in |
| --- | --- | --- |
| `init` | Fixes the settings, copies the house bots in | `event.json`, `house/` |
| `submit TEAM PATH` | A ZIP goes through the submission store (Docker). A folder is copied in for trusted testing. Then the new version practises straight away (`--no-practice` skips it) | `store/` or `bots/TEAM/NNNN/` |
| `practice TEAM` | The latest version plays every house bot and every other team's latest version, from both sides. The Elo table updates | `practice/NNNNN-TEAM/` |
| `checkpoint` | Round robin of every team's latest version. Practice standings: it does not count | `checkpoints/NAME/` |
| `lock` | Closes submissions and freezes each team's latest version | `state.json` |
| `round-one` | Every locked version plays `--opponents` (6) random others once | `round-one/` |
| `bracket` | The best `--qualifiers` (8) are drawn at random and play best-of-3 series down to a champion. Tied games are played again, up to `tie_replays` (3) extra games; then the better round-one result goes through | `bracket-1/` |

`round-one` and `bracket` take `--without TEAM ...` for disqualified teams. If a team that won a
series is disqualified afterwards, run `bracket --without TEAM` again: its opponent goes through
and only the series that change are played, into `bracket-2/`. The format and its reasons are in
[ADR 0003](../docs/adr/0003-tournament-format.md).

If only one bot does not start in `round-one` or `bracket`, the match has `failures` and the
opponent is `awarded` the win. This is provisional. The web app asks an organiser before it
counts; without the web app, look for `awarded` in the results. `Event.rule` plays such a match
again or takes the win away, and in the bracket plays only the games that this changes.

The defaults use Docker and the competition clock. `init --backend local --development`
runs trusted folders without containers for rehearsals. Standings rank by points (a win is
1, a draw is ½), then health left in all matches together, then Elo, then name. Elo starts at 1500 with K = 24, and a
double forfeit changes no rating. `ratings.json` and every `results.json` and
`standings.json` are written atomically, so the leaderboard screens can read them at any
time.

`backup` copies new and changed files only, lands each file atomically and never deletes
anything at the destination. Point it at a mounted share or a folder another tool syncs to
the backup machine. With `--every 3600` it runs hourly, and a failed pass is retried at
the next interval.

## Runner benchmarks

On a POSIX host with the worker image built, run from the repository root. Use a fresh directory under `replays/` to keep results and submitted code out of Git.

```sh
.venv/bin/python scripts/benchmark_runner.py --backend docker --matches 7 --concurrency 1 --output replays/benchmark-smoke
.venv/bin/python scripts/benchmark_runner.py --backend docker --matches 40 --concurrency 1 2 4 --output replays/benchmark-matrix
```

`--matches` is the count **per concurrency level**. Each level runs the same schedule. The default Docker mix includes scripted and ZIP-stored bots, 70 ms of process CPU time per heavy bot action, deliberate slow/crashing/invalid bots, and identical-seed repeats. `--seed` supplies a space-separated seed cycle. Repeat `--workload` for a custom workload cycle, or use `--bot A B` with directories, `main.py` files, ZIP files, or `id:sha256:<digest>` references. Use `--store` for existing IDs. `--backend local` runs trusted bots and the default mix omits ZIPs. Benchmark competition uses the normal 100 ms action cap with an explicit three-invalid-action forfeit threshold to exercise that path.

`results.json` records per-match and pooled latency, bot penalties, runner failures, replay verification and hashes, and resource audits. Wall time includes the normal match, worker lifecycle, and runner replay verification and save. ZIP admission and independent on-disk replay verification are timed separately. Response samples cover received frames, including error replies. Timeouts are counted separately. Worker startup is measured through readiness and worker shutdown includes cleanup. Host CPU covers the runner and reaped child processes, and RSS is the runner's high-water mark for the CLI invocation. Docker worker and VM resource use require a separate measurement.

The CLI writes partial results and waits for runner cleanup on SIGINT and SIGTERM. Its audit checks owned Docker labels, worker and attach process groups, and private staging. Forced host termination, a daemon outage, or a local worker detached from its process group can leave resources. A nonzero exit can indicate an unexpected fixture outcome, replay discrepancy, runner failure, or cleanup problem. The JSON distinguishes those from expected competition forfeits.

The existing Docker matrix measured 0.704, 1.305 and 1.305 matches per second at concurrency one, two and four. Heavy workloads missed wall-clock deadlines under load. Side bias remains unresolved and native Linux timing remains unverified. Keep the host, worker image and workload with published timing data.

## Deferred review findings

- R03–R05 cover protocol fault attribution, recording immutable worker image provenance, and rendering participant diagnostics safely. Keep the image fixed and review protocol failures and diagnostic text with an operator during the pilot.
- R06–R07 cover native Linux Docker CI, Windows worker-tree limitations, and additional isolation and aggregate resource measurements. The current Docker setup is for controlled internal testing.
- R08–R09 cover receipt count validation and retention of completed worker state in long benchmark batches. The stored ZIP digest is checked at launch. Use the documented small smoke workload for routine checks.

## Threat model

The host runner, operator-selected bot paths, workspace, Docker CLI, context, daemon, kernel and worker image are trusted. Bot behavior and wire data are treated as potentially faulty or abusive. Docker is a containment layer for local evaluation. It has not been audited for hostile multi-tenant submissions.

| Control | Docker worker policy |
| --- | --- |
| Identity | UID/GID 65532, all capabilities dropped, no new privileges, Docker default seccomp policy expected |
| Network | Docker network `none`, loopback inside its own network namespace |
| CPU and memory | One CPU worth of quota, 512 MiB RAM, swap allowance zero |
| Processes | Private PID namespace with init, 64 tasks including threads, core dumps disabled |
| Files | Read-only root and single read-only staged submission bind, recursive binds disabled |
| Temporary writes | Private 16 MiB `/tmp` with noexec, nosuid and nodev. IPC disabled. Docker also provides virtual filesystems and devices |
| Secrets and logs | No Docker socket, home, host workspace, host environment file or credentials mounted. Proxy variables explicitly cleared. Docker log storage disabled. Parent retains a bounded diagnostic tail |

The worker checks the effective identity, capability masks, no-new-privileges bit, active interfaces, read-only mounts, temporary capacity and cgroup limits before importing the bot. A failed check aborts startup. The live tests inspect Docker settings and kernel values, try writes, fill temporary storage, test network routing without sending packets, and exercise termination, cancellation, detached descendants, lost clients and replay parity.

**Residual risks.** Docker shares a Linux kernel. Daemon access is privileged. Use a dedicated machine or VM and a controlled, patched image for higher-risk code. The development image tag and base tag are mutable. The staging filter cannot identify secrets embedded in ordinary submitted files. Worker and bot share an interpreter, so code can tamper with its own worker or protocol. Quotas do not guarantee fairness or prevent timing channels, diagnostic floods, pressure on the host runner or kernel vulnerabilities. Do not use local mode to retry a failed Docker submission. There is no public admission system or official competition policy.

See Docker's [resource constraints](https://docs.docker.com/engine/containers/resource_constraints/), [bind mounts](https://docs.docker.com/engine/storage/bind-mounts/) and [security model](https://docs.docker.com/engine/security/).
