# Changelog

All notable changes to `gladaitor-engine` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow SemVer, with
tags named `engine-vX.Y.Z`.

## [Unreleased]

## [1.0.0] - 2026-12-28

API freeze (M4). The engine code and rules are the same as 0.2.0 (rules hash
`75ec00f2caa70330`). From this version, a breaking API change needs a new major version.

### Changed

- Persons 1, 2 and 3 signed off on the rules (ADRs 0001 and 0002).
- `docs/api.md` now covers every public name.
- The kit requires `gladaitor-engine>=1.0,<2`.

## [0.2.0] - 2026-12-28

Balance pass 1 and the integration fixes. Rules defaults are still proposed (ADRs 0001 and
0002) until all three people confirm them.

### Changed

- Balance pass 1 ([ADR 0002](docs/adr/0002-balance-pass-1.md)), from the first balance runs
  on the real engine. `rules_hash` changes, so replays recorded under the old defaults fail
  `verify`. The golden replays are regenerated.
  - `brace_damage` 12 → 6: the axe won 42% overall and 17% against a spear with a parma.
    It now wins 48%, and the worst single matchup is 31%.
  - `fire_ring_interval` 15 → 10 (the placeholder is now confirmed, and `fire_damage` stays
    5): 90% of matches end by turn 135, not 158. The doc measured 132.

### Fixed

- `load_bot` now invalidates the import caches before the bot folder joins `sys.path`.
  `importlib.invalidate_caches()` can import standard-library modules lazily (for example
  `tempfile`, which imports `random`), so a helper named `random.py` beside `main.py` made
  the load fail in a fresh interpreter. Reported by the runner team.

## [0.1.0] - 2026-12-24

Rules lock candidate (M1), plus the bot loader, golden replays and the review fixes made
before the first tag. Rules defaults are still pending the interface meeting (ADR 0001).

### Added

- Rules v0 (`docs/rules.md`) and ADR 0001 with the R1–R30 defaults, pending the interface
  meeting.
- JSON Schema contracts: `action`, `loadout`, `observation`, `replay`.
- Engine:
  - `new_match`, `legal_moves`, `step` (the 7-phase pure resolver), `observation`,
    `state_from_observation`, `result`, `forfeit`, `parse_action` and `parse_loadout`
  - the `play_match` loop, with built-in `RandomBot` and `IdleBot`
- PCG32 PRNG, the `Rules` config with `rules_hash`, and an exact JSON round-trip for state,
  events and results.
- Replay writer, loader and verifier, plus the `gladaitor play | show | verify | bench`
  commands.
- Stub engine (`gladaitor_engine.stub`), with the same API and a fake `step`.
- Tests:
  - per-rule tests
  - Hypothesis invariants
  - the 64-pair matrix
  - the exact mirror test
  - determinism over 300 seeds
  - schema tests
  - fuzzing (`-m fuzz`)
  - the 4σ side-bias gate (`-m slow`)
- `loader.py`: `load_bot(path)` loads bot folders (`main.py` with `LOADOUT` and `act`), with
  helper-module imports. `gladaitor play` accepts bot folders. Adds a new `BotLoadError`.
- Golden replays (`tests/engine/golden/`, 11 matches: every weapon pairing, plus hostile bots
  and a forfeit), `scripts/regen_golden.py` and tests that verify them on Linux and Windows.
- CI:
  - an offline `pip install` check of the engine wheel on Windows, macOS and Linux
  - actions bumped to their Node 24 releases
  - tests also run on Python 3.13
- `docs/perf-baseline.md`: the speed baseline for v0.1.0. All §9 targets are met without
  optimisation.

### Fixed

Found in code review and edge-case testing before the first tag:

- Cap rules values (board 99, turns 10,000, other integers 1,000,000), so a
  mistyped rules file cannot stall gift draws or make a match run forever.
- `step` (real and stub) re-checks its input state, so a state changed in place
  cannot be played. `MatchState.validate()` is public. A helmet with absorb left
  cannot have expired.
- `observation`, `legal_moves` and `new_match` raise `TypeError` for wrongly typed
  arguments.
- `ReplayWriter` checks `meta` and `notes` when given; replays are saved atomically
  with normal file permissions; `play` checks `--out` before playing.
- Require enum members for actions and integer coordinates for starting tiles.
- Reject inconsistent terminal states and observations while preserving early forfeits.
- Handle bot import exits and failures in bot-defined type checks and formatting.
- Validate replay notes and forfeit sides. Report oversized JSON integers as input
  errors and continue batch verification.
- Hash nested event payloads consistently with Python mapping equality.

- Isolate bot helper imports and support dataclasses with postponed annotations.
- Start new and refreshed helmets after pickup-turn fire. Reject overlapping gift schedules.
- Reject explicit null shields, missing replay headers and missing or extra null state fields.
- Compare freshly generated replay JSON across the CI matrix for 300 seeds and regenerate
  all golden cases in check mode. Compression differences are excluded.
- Edge cases at the API boundary:
  - Bot helper isolation now covers namespace packages and compiled extensions.
  - `parse_action` is total for hostile dict subclasses. `play_match` survives bots
    whose output or exceptions cannot be printed, and bots that call `sys.exit()`.
  - `new_match`, `step` and `forfeit` raise `TypeError` for wrongly typed input.
  - States are range-checked, so decoded replays and observations cannot hold
    off-board tiles, impossible HP or turns past the limit.
  - `verify_replay` rejects unknown keys, invalid rules, and turns or forfeits after
    the match ended. `load_replay` reports corrupt gzip and over-deep JSON.
  - `ReplayWriter` enforces its call order and hands out copies.
  - Events are immutable and hashable (`EventData`).
  - The CLI validates seeds, counts and rules files, `show` reports malformed
    replays, `verify` checks every file, and a bare `random`/`idle` that is also a
    folder is an error.

[Unreleased]: https://github.com/Manan1511/gladAItor/compare/engine-v1.0.0...HEAD
[1.0.0]: https://github.com/Manan1511/gladAItor/compare/engine-v0.2.0...engine-v1.0.0
[0.2.0]: https://github.com/Manan1511/gladAItor/compare/engine-v0.1.0...engine-v0.2.0
[0.1.0]: https://github.com/Manan1511/gladAItor/releases/tag/engine-v0.1.0
