# GladAItor

A bot-vs-bot gladiator arena for the DevSpace track: two Python bots fight on a 13 × 13 sand
grid, and the crowd throws gifts.

- Track proposal: [`glad-ai-tor-devspace.md`](glad-ai-tor-devspace.md)
- Rules: [`docs/rules.md`](docs/rules.md)
- Engine API: [`docs/api.md`](docs/api.md)
- Person 1 plan (engine and rules): [`docs/plans/person-1-engine-and-rules.md`](docs/plans/person-1-engine-and-rules.md)

## Repository layout

| Path | Owner | What |
| --- | --- | --- |
| `engine/` | Person 1 | `gladaitor-engine`: deterministic, zero-dependency game engine |
| `schemas/` | Person 1 | JSON Schema contracts: action, loadout, observation, replay |
| `docs/` | Person 1 | Rules, API reference, ADRs, plans |
| `tests/engine/` | Person 1 | Engine test suite |
| `bots/`, `kit/`, `runner/` | Persons 2 and 3 | Coming later |

## Development

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-groups          # create .venv with the engine and dev tools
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
