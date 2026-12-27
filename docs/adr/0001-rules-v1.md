# ADR 0001: Rules v1 and engine foundations

- **Status:** Proposed. To be confirmed or amended at the interface meeting (Persons 1, 2, 3).
- **Context:** The track proposal fixes the numbers but leaves the turn order and many edge
  cases open. The engine cannot be written without answering them, and every answer changes
  balance, so the answers must be explicit, testable and recorded.

## Decisions

1. **Rules R1–R30** take the recommended defaults in the Person 1 plan, §2. They are
   written out in [`docs/rules.md`](../rules.md), and each one is pinned by tests in
   `tests/engine/rules/`. Anything the meeting changes is edited here and in `rules.md` in
   the same PR.
2. **Resolution order** is the 7-phase order in `rules.md` §5 (the plan's phase 0 is just
   the "match is over" guard). Phases read from a start-of-turn snapshot, and damage goes
   through one pending ledger, so neither side ever has priority.
3. **Absolute turns** for every cooldown and effect. Nothing counts down.
4. **Integer damage** with one half-up rounding:
   `(2·base·laurel·(100−block) + 10000) // 20000`.
   *Correction:* the plan's v2 text said `+ 20000`, which rounds 14.0 up to 15. The
   implementation and `rules.md` use `+ 10000`, which is the correct half-up form. The
   worked example (22.5 → 23) gives the same answer under both.
5. **PRNG:** PCG32 (XSH-RR), seeded by SplitMix64 from the match seed. It is tested against
   the reference vectors. Its state is serialised as hex strings, because 64-bit integers
   are not exact in every JSON reader.
6. **PRNG draw order (contract):** the only consumer is the gift announcement during the
   resolution of turn L − 4. It draws the kind first (`below(3)` over bread, helmet,
   laurel), then the tile (`below(n)` over the candidate tiles in row-major order). New
   consumers must be appended after these draws and recorded here.
7. **Replay** = one JSON document holding seed, rules and loadouts, plus the normalised
   moves, events and state for every turn. `meta` and `notes` are informational. Files are
   byte-reproducible (compact JSON, gzip `mtime=0`).

## Implementation choices that refine the plan

These changes were made during implementation. None of them changes a rule.

| Plan said | Implemented | Why |
| --- | --- | --- |
| One frozen dataclass per event kind | One `Event(kind, turn, side, data)` with a `kind` enum | Flat JSON, one decoder for replay, CLI and viewer, much less boilerplate. The kinds and fields are documented in `docs/api.md`. |
| `guarding` / `bracing` stored on `Gladiator` | Kept in the per-turn context only | They are always `False` between turns. Storing them would put dead fields in every state and replay. |
| `forfeit(state, sides, reason)`, with `reason` not stored | Kept as `MatchResult.detail` | A verified replay must reproduce the full result, including why it ended. |
| Observation without `damage_dealt` | `damage_dealt` included for both gladiators | The optional tiebreak depends on it, so look-ahead (R25) would be inexact without it. It is visible information (a score). |
| Event positions as `from` / `to` | `origin` / `dest` | `from` is a Python keyword. The names are equally clear in JSON. |
| `verify` in M2 | Shipped in M1 | It is small, and the determinism tests need it. |

## Consequences

- Balance changes after the rules lock go through the plan's §12 process. `rules_hash`
  changes automatically, so old replays fail `verify` under new rules on purpose.
- The fire values (R20) were placeholders until the balance run; ADR 0002 sets the ring
  interval to 10 and keeps the damage at 5.
