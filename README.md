# GladAItor

A bot-vs-bot gladiator arena for the DevSpace track: two Python bots fight on a 13 × 13 sand
grid, and the crowd throws gifts.

- Rules: [`docs/rules.md`](docs/rules.md)
- Engine API: [`docs/api.md`](docs/api.md)
- Your first bot: [`docs/kit-walkthrough.md`](docs/kit-walkthrough.md)
- Participant handbook: [`public/handbook.html`](public/handbook.html)
- Starter kit: [`public/downloads/gladaitor-starter-kit.zip`](public/downloads/gladaitor-starter-kit.zip)
- Match runner, events and the sandbox: [`runner/README.md`](runner/README.md)
- Latest balance report: [`docs/balance/`](docs/balance/)

## Repository layout

| Path | Owner | What |
| --- | --- | --- |
| `engine/` | Person 1 | `gladaitor-engine`: deterministic, zero-dependency game engine |
| `schemas/` | Person 1 | JSON Schema contracts: action, loadout, observation, replay |
| `kit/` | Person 2 | `gladaitor-kit`: house league, careful bot, hybrid baseline, training, balance, Gymnasium |
| `bots/` | Person 2 | Ready-to-run bot folders: `random_bot`, `simple`, `careful`, `hybrid` |
| `runner/` | Person 3 | `gladaitor-runner`: bot protocol, clock, Docker sandbox, ZIP admission, events, Elo, backups |
| `docs/` | All | Rules, API, walkthrough, balance reports, ADRs, plans |
| `tests/` | All | `engine/`, `kit/`, `bots/` and `runner/` suites |
| `web/` | All | Team, standings, match, organiser, TV, and live match screens |
| `starter-kit/` | Participants | Copyable scripted and hybrid bot examples |

The website includes participant submissions, organiser controls and live match viewing. For
Vercel, Neon and a separate match machine, see
[`docs/vercel-neon-deployment.md`](docs/vercel-neon-deployment.md).

## The whole path on one machine

```sh
uv sync --all-groups
uv run gladaitor-kit house replays/house --style champion --style plain
uv run python -m gladaitor_runner event replays/dry-run init --name dry-run \
  --backend local --development --house replays/house/champion replays/house/plain
uv run python -m gladaitor_runner event replays/dry-run submit hybrid bots/hybrid
uv run python -m gladaitor_runner event replays/dry-run submit careful bots/careful
uv run python -m gladaitor_runner event replays/dry-run submit simple bots/simple
uv run python -m gladaitor_runner event replays/dry-run submit random bots/random_bot
uv run python -m gladaitor_runner event replays/dry-run checkpoint
uv run python -m gladaitor_runner event replays/dry-run lock
uv run python -m gladaitor_runner event replays/dry-run round-one
uv run python -m gladaitor_runner event replays/dry-run bracket
uv run python -m gladaitor_runner backup replays/dry-run replays/dry-run-backup
```

On the match machine, use the Docker backend (the default) and ZIP submissions instead.
See [`runner/README.md`](runner/README.md).

## Development

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-groups          # create .venv with every package and the dev tools
uv run pytest                 # fast suite (slow, fuzz and bench are opt-in: -m fuzz, ...)
uv run ruff check . && uv run mypy
uv run gladaitor play random random:axe --seed 1 --out replay.json
uv run gladaitor show replay.json --turn 10 --board
uv run gladaitor verify replay.json
uv run gladaitor play path/to/bot_folder random   # main.py with LOADOUT and act (trusted only)
```

If a golden replay test fails, game behaviour changed. If the change is intended, run
`uv run python scripts/regen_golden.py` and explain why in the PR.

Optional: `uv run pre-commit install`.

## Favicon

The favicon set in `public/` is generated from the pixel-art sprite in
[`scripts/build_favicon.py`](scripts/build_favicon.py):

```sh
pip install pillow
python scripts/build_favicon.py
```
