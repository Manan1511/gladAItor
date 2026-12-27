# GladAItor match and tournament runner

Choose `--backend docker` to run each worker in a restricted Linux container. The default `--backend local` runs **trusted code only** with host filesystem access. Docker mode never silently falls back to local execution. Read the [threat model](#threat-model) before choosing a backend. A directory needs a `main.py` with `LOADOUT` and `act(observation)`. See the [engine contract](../docs/api.md#bot-folders) and [examples](examples).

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

`results.json` records settings, standings and each pairing's paths, seed and either result and relative replay name, or failures. A failed game increments both participants' failed counts without assigning a loss, draw or win. The CLI continues with the next pair and returns 1 if any failed. Rows are displayed by wins, then draws, then input order. This is a local display convention. There are no official tie-breaks. The summary is written at the end. Interrupted tournaments have no resume facility.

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
- **Engine loader issue for Person 1** on engine-v0.1.0, macOS Python 3.11.18. In a fresh interpreter, add an unused `random.py` containing `local = 1` beside the idle bot. Loading can fail before `main.py` runs because `loader.py:92` invalidates import caches while the sibling shadows the standard library. The same fixture loaded at runner checkpoint `2c4e1d0`. Reproduce in a fresh worker as well as a warm test process. Avoid that helper name for now. The runner continues to use public `load_bot`.

### Local execution on Windows

A CPython virtual environment can launch a redirector process that starts the actual interpreter and waits for it. The redirector can keep the stdout pipe open after the interpreter closes its own writer. If the reader is still waiting for EOF at the action deadline, the exchange times out. The live-EOF test runs its standard-library peer with the base interpreter so the process under test owns the write end directly.

`LocalExecution` starts the interpreter from the active environment so it can import the installed runner and engine. On Windows the tracked PID can therefore be the redirector. Cleanup targets the tracked process, and the runner provides process-group cleanup only on POSIX. Treat Windows local execution as trusted development mode and avoid bots that leave descendants holding inherited pipes.

## Docker quick start

Use a local Docker Engine with Linux containers, BuildKit, cgroup v2 (including swap accounting), the Docker CLI and a POSIX Python 3.11 host. On Apple Silicon use Docker Desktop's Linux VM. On Linux build on the target machine. No architecture override is needed. The bind source is a private staging directory under the host's system temporary directory, which must be accessible to Docker. Remote daemons and native Windows hosts are unsupported.

From the repository root, install the workspace as above. Build or rebuild after changes to the engine or runner. The Dockerfile-specific ignore file allows only package Python sources into the build context. Building needs the Python base image. Match execution requires a prebuilt local image and disables pulls.

```sh
docker build -f runner/Dockerfile -t gladaitor-worker:dev .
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
- Docker management calls have individual 10-second limits. Cleanup can outlast an exchange deadline. A failed removal reports the unique worker name and can be retried with `close()`. If the create response is lost, cleanup looks up the exact random ownership label. A daemon outage, a late daemon operation or an abruptly killed host runner can still leave containers or staging files. Inspect `docker ps -a --filter label=org.gladaitor.worker` and confirm ownership and inactivity before removing a specific orphan. Never bulk-remove other jobs.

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
