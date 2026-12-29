# GladAItor web server

Takes uploads, keeps the job queue and serves results. It never runs, unpacks or imports a
submission: the [match machine](../host/README.md) does that. The design and API list are in
[docs/plans/webapp-plan.md](../docs/plans/webapp-plan.md). The pages are in [web/](../web/README.md).

```sh
export GLADAITOR_ADMIN_PASSWORD='at least 12 characters'
export GLADAITOR_HOST_TOKEN="$(openssl rand -hex 32)"   # the match machine needs the same one
(cd web && npm ci && npm run build)
uv run gladaitor-server replays/web-data --web web/dist --dev   # http://127.0.0.1:8000
```

To work on the pages with made-up data instead, use `uv run python scripts/demo.py`.

On Windows, `./scripts/start-server.ps1 -Dev` builds and starts a local-only server after the
two environment variables above are set. For an HTTPS proxy, use `-Proxy PROXY_IP` instead.
See the [organiser runbook](../docs/organiser-runbook.md) before an event.

`--dev` allows sign-in over plain HTTP. In production leave it out, put an HTTPS proxy that
keeps the `Host` header in front, and name the proxy's address with `--proxy`. Run one process
only: all state is in the data folder and in that process.
