# GladAItor match machine

Asks the [web server](../server/README.md) for jobs, runs them one at a time through the
[runner](../runner/README.md) in Docker, and sends back results and replays. It opens no ports.

## Windows machine

Bots only run on Linux, so use WSL2. In PowerShell, at the repository root:

```powershell
wsl --install Ubuntu-24.04 --no-launch
wsl -d Ubuntu-24.04 -u root -- bash host/setup-wsl.sh
wsl --terminate Ubuntu-24.04
wsl -d Ubuntu-24.04 --cd ~
```

Then clone the repository inside Linux (not under `/mnt/c`, which is slow and cannot hold the
private submission store). Keep Windows from sleeping while the event runs.

## Start

```sh
uv sync --frozen --all-groups
docker build -f runner/Dockerfile -t gladaitor-worker:dev .
uv run gladaitor-kit house replays/house
export GLADAITOR_HOST_TOKEN=...   # the server's token
uv run gladaitor-host ~/devspace --server https://ARENA --backup /mnt/d/devspace-backup \
  --seed 42 --house replays/house/champion replays/house/plain replays/house/kiter
```

The first start creates the event; later starts reopen it and ignore the event settings.
Results wait in `~/devspace.outbox` until the server confirms them, so either side can restart.
`bash scripts/start-host.sh` wraps the host command, checks Docker and the token, and accepts the
same arguments. See the [organiser runbook](../docs/organiser-runbook.md) for recovery limits.

- **Stop:** press Ctrl+C once. It finishes the running job first, because an interrupted
  one starts over.
- **After a crash or power cut:** start it again. If the event is still locked it says so on
  the admin panel. Check that `docker ps --filter label=org.gladaitor.worker` lists no
  running containers, then clear the lock. The interrupted job runs again.
