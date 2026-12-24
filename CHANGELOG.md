# Changelog

All notable changes to `gladaitor-engine` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow SemVer, with
tags named `engine-vX.Y.Z`.

## [Unreleased]

### Fixed

- Isolate bot helper imports and support dataclasses with postponed annotations.
- Start new and refreshed helmets after pickup-turn fire. Reject overlapping gift schedules.
- Reject explicit null shields, missing replay headers and missing or extra null state fields.
- Compare freshly generated replay JSON across the CI matrix for 300 seeds and regenerate
  all golden cases in check mode. Compression differences are excluded.

### Added

- `loader.py`: `load_bot(path)` loads bot folders (`main.py` with `LOADOUT` and `act`), with
  helper-module imports. `gladaitor play` accepts bot folders. Adds a new `BotLoadError`.
- Golden replays (`tests/engine/golden/`, 11 matches: every weapon pairing, plus hostile bots
  and a forfeit), `scripts/regen_golden.py` and tests that verify them on Linux and Windows.
- CI:
  - an offline `pip install` check of the engine wheel on Windows, macOS and Linux
  - actions bumped to their Node 24 releases
- `docs/perf-baseline.md`: the speed baseline for v0.1.0. All §9 targets are met without
  optimisation.

## [0.1.0] - rules lock candidate (M1)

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
