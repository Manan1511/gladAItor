# Person 1 plan: engine and rules (v2)

**Owner:** Person 1 (Manan Shah)
**Status:** v3 (scope only, ordered by dependency). **In progress:** M0 and M1 are done and on `main`. From M2, `loader.py`, the golden replays, the offline wheel check and the speed baseline are done (see `CHANGELOG.md`). The interface meeting (M0 step 2) is still to happen; ADR 0001 is *Proposed* until then. Implementation refinements are listed in ADR 0001.
**Written:** Dec 24, 2026. **Revised:** Dec 24, 2026, after three independent reviews (Appendix A lists what was accepted, adjusted or rejected, and why).
**Sources:** "Glad-AI-tor - Devspace" Google Doc, tabs *Track Proposal* and *Build split (3 people)*. Where this plan and the doc disagree, the doc wins until the interface meeting settles it. After that, `docs/rules.md` wins.

---

## 0. TL;DR

Person 1 builds the **game engine**: a pure-Python, dependency-free, deterministic library that plays one GladAItor match. It is the single source of truth for every rule and every number. Everyone else builds on top of it:

- Person 2 uses it for bots, balance runs, the Gymnasium wrapper and the kit.
- Person 3 uses it inside the match runner.
- The later frontend reads only the replay file the engine writes.

Work is ordered by **dependency, not by date**. Each milestone starts when the previous one's exit criteria are met. No calendar is assumed.

| Milestone | Exit criteria |
| --- | --- |
| **M0. Contracts and stub** | Interface contracts agreed and written down. Stub engine shipped so Persons 2 and 3 are never blocked. Repo and CI scaffolded. Tag `engine-v0.0.1-stub`. |
| **M1. Rules lock** | `legal_moves()`, `step()` and the match loop work. One test per rule passes. Replay format published with a working writer and the `show` command. **Rules lock.** Tag `engine-v0.1.0`. |
| **M2. API freeze candidate** | Bot loading, `verify`, golden replays, full property suite. Persons 2 and 3 run on the real engine. Tag `engine-v0.2.0`. After this, breaking changes need all three people to agree. |
| **M3. Balance and speed** | First real-engine balance run triaged, side-bias test passes, §9 speed targets met, docs complete, kit installs the engine offline. |
| **M4. API frozen** | `engine-v1.0.0`. 10,000 random matches with no crash. Same seed always gives the same replay. §13 definition of done. |

---

## 1. Scope

### 1.1 Person 1 owns

1. **The rules spec**, `docs/rules.md`: the readable, canonical rulebook, kept in sync with the code.
2. **`config.py`**: every number in the game, in one immutable `Rules` object.
3. **Game state**: typed, easy to copy, round-trips to and from JSON.
4. **`legal_moves()`, `step()`, `observation()`, `result()`, `new_match()`, `forfeit()`**, plus `state_from_observation()` for bots that look ahead (see §6.6).
5. **Match loop**: plays two in-process bots to the end and handles every win rule.
6. **Seeded randomness**, gifts and fire.
7. **Replay writer and reader**, plus three commands: `play`, `show` (text printout) and `verify` (re-run a replay and diff it).
8. **The stub engine** (M0, the first deliverable), so Persons 2 and 3 can start straight away.
9. **Rule tests**, property tests, golden replays, fuzzing and benchmarks.
10. **Gatekeeping rule changes.** No number or rule changes without Person 1, and every change carries Person 2's balance run.

### 1.2 Person 1 does not own

- Bots, balance tooling, the Gymnasium wrapper, kit packaging and the walkthrough (Person 2).
- The bot process protocol, clock, time bank, Docker sandbox, size check, scheduler and ratings (Person 3). The engine never measures time and never sandboxes untrusted code. The `play` command loads bots in-process and is for trusted local use only.
- The frontend: submission page, leaderboard, TV viewer and pixel art.

### 1.3 Design principles (non-negotiable)

1. **Zero runtime dependencies.** Standard library only. The engine goes into the kit, the sandbox and every laptop, so it must install everywhere and behave the same everywhere.
2. **Deterministic by construction.** No floats in game state, no wall-clock time, no `random` module, no iteration over sets or unordered collections in rule logic, and no `hash()`-dependent behaviour.
3. **Pure functional API.** `step(state, a, b)` never changes `state`. It returns a new state plus events. Bots can call it 64 times per turn without side effects.
4. **Two layers of bad input.** The engine's `parse_action(raw)` returns an `Action`, or `None` if `raw` is malformed. It never raises. The *caller* (`play_match` or Person 3's runner) turns `None` into `wait` and records it in the replay's per-turn `notes` (§7). `step()` only ever receives well-formed `Action` objects. If one of those isn't legal right now (special on cooldown, guard for the third time), `step()` treats it as `wait` and emits an `illegal_action` event. Exceptions are only for programmer errors, such as calling `step` on a finished match.
5. **One source of truth per fact.** Numbers live in `Rules`. Rules live in `docs/rules.md` and the code, linked test by test. The JSON shapes live in `schemas/*.json`. Internal constants (for example the hundredths scale in the damage formula) are named at module top, never inline.
6. **Versioned contracts.** Every observation carries `schema_version` and `rules_hash`. Every replay carries those plus `engine_version`.
7. **Small, boring, typed code.** `mypy --strict`, `ruff`, short modules, one rule phase per function.
8. **Simple first, measure, then optimise.** The first implementation is the readable one. Optimisation happens only where a benchmark shows a cost (§9).

---

## 2. Rules decisions to settle at the interface meeting (M0)

The doc fixes the numbers but leaves many edge cases open, and the engine cannot be written without them. Each item comes with a **recommended default**. Person 1 brings this list to the 2-hour meeting, the three people decide, and the outcome goes into `docs/rules.md` and an ADR (`docs/adr/0001-rules-v1.md`).

**Turn numbering used everywhere below.** Turns are 1-indexed. `state.turn` is the number of turns already resolved (0 at the start). The turn being decided right now is **T = state.turn + 1**, and `observation["turn"]` is T. Every cooldown, effect and gift schedule is stored as an **absolute turn number**, never as a counter that ticks down (see R12). That removes the whole class of "does it tick on the turn it was granted" bugs.

| # | Question | Recommended default | Why |
| --- | --- | --- | --- |
| R1 | **Turn resolution order** (the doc says "the turn order from the main tab", but the main tab never spells it out) | See §5, the 8-phase order | It has to be explicit, testable and simultaneous. |
| R2 | **Lunge direction** | Auto-step toward the enemy (doc option 1). Step along the axis with the larger gap. On a tie, step vertically. If that tile is off the board, try the other axis. If both are impossible, don't move. | Keeps 8 actions and a fixed observation and policy size. |
| R3 | **Lunge strike** | After the step, hit for gladius damage (14) if the enemy's **start-of-turn** tile is within reach 1 of the lunger's **new** tile. | "Steps first, then strikes", and "checked against start positions". |
| R4 | **"Attack" targeting** | No direction. It hits the enemy if the enemy's start-of-turn tile is within reach of the attacker's start-of-turn tile, and otherwise whiffs (`attack_missed` event). | There is only one enemy, so a direction adds nothing. |
| R5 | **Reach geometry** | Orthogonal only. Gladius and axe reach 1 (Manhattan distance 1). Spear reach 1 or 2 in a straight row or column, no diagonals. | 4-direction movement. The doc says "2 tiles, straight line". |
| R6 | **"Next tile" (parma riposte, brace)** | Orthogonally adjacent (Manhattan distance 1). | Same grid metric everywhere. |
| R7 | **Movement collisions** (lunge steps are moves, resolved together with normal moves) | Resolve once against start positions, in closed form. Let `dA`, `dB` be the intended destinations (the start tile if not moving). (1) `dA == dB`: both stay. (2) `dA == startB` and `dB == startA` (a swap): both stay. (3) A's destination is B's start tile and B is not moving: A is blocked. (4) Otherwise each moves. A gladiator may enter a tile the other is leaving. Moving off the board is not in `legal_moves`. Moving into fire is legal. A lunger blocked here doesn't move but may still strike (R28). | Symmetric, no iteration, no hidden priority for the lunger. |
| R8 | **Spear push** | The push direction is the **attack direction**: the cardinal direction from the attacker's start tile to the target's start tile (always cardinal, because the spear's reach is a straight line). The target is pushed 1 tile in that direction from its **current** tile (after movement). Off the board or into the attacker's tile: no push and a `push_blocked` event. No extra damage. | A target that sidesteps stays pushable in a well-defined direction. |
| R9 | **Brace** | Lasts the turn it is used and replaces attack. An enemy whose **movement** this turn would end orthogonally adjacent to the bracing spear takes `brace_damage` (6, fixed: no laurel bonus, but blocks and helmet apply as in R14) and its move is cancelled (it stays on its start tile). This also cancels a lunge completely: the lunger neither steps nor strikes. Cooldown 5. | "Takes 12 and stops", and brace is the spear's answer to the gladius lunge. |
| R10 | **Axe recovery** | After an axe attack (hit or whiff) on turn t, `attack` is illegal on turn t+1. Moving, guarding and waiting stay legal. Stored as `attack_ready_turn = t + 1 + axe_recovery_turns`. | "24, then 1 turn to recover", about 12 per turn. |
| R11 | **Action not legal right now** | `step()` replaces it with `wait` and emits `illegal_action{side, action, reason}`. The axe has no special, so `special` is never legal for it. | One path for every not-legal-now action (malformed JSON is handled before `step`, see §1.3 #4). |
| R12 | **Cooldown and effect convention** | Everything is an absolute turn. A special used on turn t is next legal on turn **t + cooldown** (so "every 4 turns" means used on 10, blocked on 11, 12, 13, legal again on 14). `legal` iff `T >= ready_turn`. An effect gained on turn t (gifts are collected after combat) is active on turns **t+1 through t+duration**: laurel `laurel_until = t + 4`, helmet `helmet_until = t + 10`, active iff `T <= until`. Nothing ticks, so nothing is ever decremented on the turn it was granted. | One convention, pinned by boundary tests. |
| R13 | **Guard limit** | At most 2 guards in a row, so guard is illegal on a 3rd straight turn. Any non-guard action resets the streak. | Doc. |
| R14 | **Damage maths (integers, one rounding)** | `dmg = (2 * base * laurel_pct * (100 - block_pct) + 10000) // 20000`, which is `base * laurel_pct/100 * (100 - block_pct)/100` rounded **half up** once at the end. `laurel_pct` is 125 when laurel is active, otherwise 100. `block_pct` is 0 unless the target guarded, 50 (parma) or 80 (scutum), halved (integer division) when the attacker has an axe. Python's `round()` is never used (it rounds half to even). Order of effects on a hit: **block, then helmet absorption, then HP.** The helmet absorbs damage from **every source** (attack, brace, riposte, fire). Riposte and fire are fixed amounts that ignore blocks and laurel. Example: axe 24 with laurel against a parma guard: `(2*24*125*75 + 10000)//20000 = 23`. | No floats. The same result on every machine. One formula, no special cases. |
| R15 | **Parma riposte** | 6 damage to an attacker that strikes the guarding parma-holder from an orthogonally adjacent tile (measured from the attacker's tile **after** any lunge step). It cannot be blocked and gets no laurel bonus. It triggers whenever the attack was blocked by the guard, even if the target's helmet then absorbs all the damage. | "Hits back for 6 … a lunging sword included." |
| R16 | **Starting positions** | A (red, "top") on (6, 2). B (blue, "bottom") on (6, 10). Coordinates are `(x, y)` with y growing downward. | Symmetric under a vertical mirror. The doc says the top won 55% in the rough sim, so the engine must test symmetry (§8.4). |
| R17 | **Gift schedule** | A gift **lands** during the resolution of turn L = 10, 30, 50, … (≤ 200). The tile and type are drawn from the match PRNG while resolving turn **L − 4**, so the gift is visible in the observations for turns L−3, L−2 and L−1 ("shown 3 turns before it lands"). Type: uniform over the three gifts. Tile: uniform over tiles within Chebyshev radius 2 of the centre that **will not be burning on turn L**. The centre never burns, so at least one tile always qualifies. | "Near the centre", "shows 3 turns before", "order comes from the match seed". |
| R18 | **Pickup and landing** | Gifts are collected in phase 5, from the gladiator's final position that turn (so a push or a move onto a gift tile counts). A gladiator with HP ≤ 0 after combat **cannot** collect a gift. If a living gladiator stands on the tile when a gift lands, it collects it at once. An uncollected gift stays on the floor until collected, burned, or replaced when the next gift lands. Two gifts can therefore exist at once: one on the floor and one announced. | Stops a gladiator healing out of a knockout. Needs two gift slots in the state. |
| R19 | **Gift stacking** | Picking up a gift you already have refreshes it (helmet: 12 absorb and a new `helmet_until`, laurel: a new `laurel_until`). It never doubles. Helmet and laurel are independent, so both can be active. Bread heals 15, capped at the gladiator's own max HP. | "Never stacks with itself". |
| R20 | **Fire** | Ring k (0 = outermost, 6 = the centre tile) burns from turn `80 + k * fire_ring_interval` (default **10**, a placeholder 15 before the Dec 28 balance runs: ring 1 on 90, ring 2 on 100, … ring 5 on 130). The centre tile never burns. A gladiator standing on a burning tile at the end of a turn takes `fire_damage` (default **5**, goes through the helmet, ignores blocks). A gift on a burning tile is destroyed. | The doc gives the start turn but not the rate or damage. The Dec 28 balance runs set the interval to 10 and kept the damage at 5 (ADR 0002). The doc's data (half of matches end by turn 108, 90% by 132) suggests early rings must hurt. |
| R21 | **Win rules** | Knockout: HP ≤ 0. Both at ≤ 0 on the same turn: higher HP at the **start** of that turn wins, else a tie. Turn 200 with both alive: higher HP wins, else a tie. If `rules.secondary_tiebreak = "damage_dealt"` (off by default, per the doc's playtest note), more total damage dealt wins before declaring a tie. `damage_dealt` counts HP actually removed from the opponent by attacks, brace and riposte: after block and helmet, capped at the opponent's remaining HP, not counting fire. The engine reports `tie`. The **runner** replays it with a new seed. The engine never re-seeds itself. | Doc, plus a definition for the optional tiebreak. |
| R22 | **Forfeit** | `forfeit(state, sides, reason)` ends the match. One side forfeiting: the other wins with reason `forfeit`. Both at once: no winner, reason `double_forfeit`, and the runner adjudicates. The runner decides **when** (3 crashes). | Keeps clock and crash policy in Person 3's layer. |
| R23 | **Loadout validation** | Weapon ∈ {gladius, spear, axe}. Shield ∈ {parma, scutum} for one-handed weapons and absent for the axe. Anything else is rejected at `new_match` with `InvalidLoadoutError`. The runner turns a bad bot loadout into a forfeit or a default. | Contract error, caught at the edge. |
| R24 | **Max HP** | 100. Axe 130. | Doc. |
| R25 | **Look-ahead without hidden information** | Bots see the observation, not the state. `state_from_observation(obs)` rebuilds a full state whose PRNG is replaced by a fixed dummy seed. A stepped turn is therefore **exact** except for one thing: when the stepped turn is L−4, the gift tile and type drawn for the *newly announced* gift are wrong. Gifts already announced in the observation, landings, combat, movement, fire and win checks are all exact. This is documented in `docs/api.md` for Person 2's careful bot. | Without this, a bot holding a real state could read the PRNG to predict future gifts. |
| R26 | **Guard needs a shield** | `guard` is legal only for a gladiator holding a shield. The axe cannot guard. | The axe already has no special, so it never had all 8 actions. A guard with 0% block would be a second `wait`. |
| R27 | **Guarded spear hit** | A spear hit that is blocked still connects, so it still pushes (R8). | Push is the spear's whole trade for low damage. |
| R28 | **Blocked lunge** | A lunge whose step is blocked by a collision (R7) still strikes if the enemy's start tile is within reach of the lunger's current tile. A lunge cancelled by brace (R9) does not strike. | "Steps first, then strikes", with brace as the counter. |
| R29 | **Enemy's last action is visible** | Each gladiator carries `last_action` (its normalized action on the previous turn, `null` on turn 1), and it appears in the observation for both gladiators. | The hybrid bot's opponent-move predictor needs it, and both moves are visible on screen anyway. |
| R30 | **Bot folder shape** (pin at the meeting, it's one of the doc's "agree these first" items) | `main.py` defines a module-level `LOADOUT = {"weapon": ..., "shield": ...}` and `act(observation) -> action_json`. The engine's in-process loader wraps the module into the `Bot` protocol (§6.8). | The doc says "main.py with act(observation) and a loadout pick". The plan's earlier class-style protocol contradicted that. |

Anything left unsettled after the meeting gets the recommended default and an ADR note saying so.

---

## 3. Tech stack and tooling

| Concern | Choice | Notes |
| --- | --- | --- |
| Language | **Python 3.11** (doc requirement); CI also runs 3.12 | No 3.12-only syntax. |
| Packaging | `pyproject.toml`, **hatchling** build backend, **uv** workspace at the repo root | One workspace with members `engine/`, `bots/`, `kit/`, `runner/`. Person 1 sets up the root and `engine/`. The engine wheel must also install with plain `pip` and no network (student laptops). |
| Runtime deps | **None** | Enforced by a CI check that `engine/pyproject.toml` has `dependencies = []`. |
| Dev deps | `pytest`, `pytest-cov`, `hypothesis`, `mypy`, `ruff`, `jsonschema` (tests only), `pre-commit` | Pinned in `uv.lock`. Profiling tools are added only when §9 needs them. |
| Lint and format | `ruff check` (rules `E,F,W,I,B,UP,SIM,RUF,N`, plus `PL` and `D` (Google docstrings) on `src/` only, ignored under `tests/`) and `ruff format` | Line length 100. |
| Types | `mypy --strict` on `engine/` | Ship `py.typed`. Exhaustive `match` statements end with `assert_never`. |
| Tests | `pytest` with `--strict-markers`, `-W error` | Markers: `slow`, `bench`, `fuzz`. |
| Coverage | ≥ 95% **branch** coverage overall for `gladaitor_engine`. `assert_never` and similar unreachable guards are excluded explicitly. No per-module 100% rule. | CI fails below the threshold. |
| CI | GitHub Actions on pushes and PRs | Jobs: lint, typecheck, test (3.11, 3.12 and 3.13, Linux and Windows), fuzz-smoke (1,000 matches), schema check. Benchmarks run as an **informational** job that prints numbers and uploads them. They don't fail the build, because shared runners are too noisy (§9). |
| Commits and PRs | Conventional Commits (`feat(engine): …`); every PR reviewed by one other person; CODEOWNERS makes Person 1 the required reviewer for `engine/`, `schemas/`, `docs/rules.md` | From the build-split doc. |
| Versioning | SemVer per package, tags `engine-vX.Y.Z`; `CHANGELOG.md` in Keep a Changelog format | API changes are always called out. |
| Decisions | ADRs in `docs/adr/NNNN-title.md` | Rules v1, state representation, PRNG, replay format. |

---

## 4. Repository layout

This matches the build-split doc's `engine/ bots/ kit/ runner/ tests/` and adds what the engine needs. Person 1 creates only what's marked **P1**.

```text
GladAItor/
├── pyproject.toml              # P1: uv workspace root, ruff/mypy/pytest config
├── uv.lock
├── .pre-commit-config.yaml     # P1
├── .github/
│   ├── workflows/ci.yml        # P1 (others add jobs)
│   ├── CODEOWNERS              # P1
│   └── pull_request_template.md
├── docs/
│   ├── rules.md                # P1: canonical rulebook
│   ├── api.md                  # P1: engine API reference for P2/P3
│   ├── adr/                    # P1: decision records
│   └── plans/                  # this file
├── schemas/                    # P1: JSON Schema (draft 2020-12), the contracts
│   ├── action.schema.json
│   ├── observation.schema.json
│   ├── loadout.schema.json
│   └── replay.schema.json
├── engine/                     # P1
│   ├── pyproject.toml          # name = "gladaitor-engine", dependencies = []
│   └── src/gladaitor_engine/
│       ├── __init__.py         # public API re-exports + __all__
│       ├── py.typed
│       ├── version.py          # ENGINE_VERSION, SCHEMA_VERSION
│       ├── config.py           # Rules dataclass, DEFAULT_RULES, rules_hash()
│       ├── types.py            # enums + small value types (Side, Dir, Pos, Weapon, ...)
│       ├── actions.py          # Action, parse_action() (total), action_to_json()
│       ├── state.py            # Gladiator, Gift, IncomingGift, MatchState, copy + JSON codec
│       ├── rng.py              # PCG32 PRNG, state is a plain int pair
│       ├── geometry.py         # distance, reach checks, rings
│       ├── legal.py            # legal_moves()
│       ├── phases/             # one module per resolution phase (§5)
│       │   ├── __init__.py
│       │   ├── intent.py
│       │   ├── movement.py
│       │   ├── combat.py
│       │   ├── push.py
│       │   ├── gifts.py
│       │   ├── fire.py
│       │   └── end.py
│       ├── step.py             # step(): runs the phases in order
│       ├── events.py           # typed event dataclasses + JSON codec
│       ├── observation.py      # observation(), state_from_observation()
│       ├── result.py           # result(), MatchResult, forfeit()
│       ├── match.py            # new_match(), play_match() loop with Bot protocol
│       ├── loader.py           # load_bot(path): wraps a bot folder's main.py (trusted, in-process)
│       ├── replay.py           # ReplayWriter, load_replay(), verify_replay()
│       ├── errors.py           # GladaitorError hierarchy
│       ├── stub.py             # stub engine (M0), same API, random legal states
│       └── cli.py              # `gladaitor play | show | verify | bench`
├── tests/
│   └── engine/                 # P1
│       ├── conftest.py         # fixtures + state builders
│       ├── builders.py         # make_state(a=..., b=...), concise scenario DSL
│       ├── rules/              # one file per rule area, every test cites a rules.md §
│       ├── test_properties.py  # Hypothesis invariants
│       ├── test_pair_matrix.py # all 64 action pairs at representative positions
│       ├── test_determinism.py
│       ├── test_symmetry.py
│       ├── test_schemas.py
│       ├── test_replay.py
│       ├── test_cli.py
│       ├── golden/             # golden replays (.json) + regeneration script
│       ├── fuzz/test_fuzz.py   # marker: fuzz
│       └── bench/bench_step.py # marker: bench
├── bots/  kit/  runner/        # P2 / P3
```

---

## 5. Turn resolution order (proposed canonical spec, R1)

`step(state, move_a, move_b)` resolves turn **T = state.turn + 1** in these phases, **in order**. Inside a phase, both sides resolve **simultaneously**: read from a snapshot taken at the top of the phase, write to the new state, and never let A's result change B's resolution in the same phase. Each phase is its own pure function in `phases/` with its own tests.

| # | Phase | What happens |
| --- | --- | --- |
| 0 | **Guard** | If the match is already over, raise `MatchOverError`. Set `turn = T`. |
| 1 | **Intent** | Check each `Action` against `legal_moves(state, side)`. Not legal now: replace with `wait` and emit `illegal_action` (R11). Snapshot the start positions `startA` and `startB` and the start HP (for the double-knockout rule). Update guard streaks, set the `guarding` and `bracing` flags, and set special cooldowns (`special_ready_turn`, R12). |
| 2 | **Movement** | Moves and lunge steps are resolved together by the closed-form rule R7. Then brace (R9): a mover whose end tile is orthogonally adjacent to a bracing enemy takes the brace damage (queued) and goes back to its start tile, and a lunger cancelled this way loses its strike. Emit `moved`, `lunged`, `move_blocked`, `braced_hit`. |
| 3 | **Combat** | Every `attack`, and every surviving lunge strike, is resolved against the **target's start tile**. A normal attack measures reach from the attacker's start tile. A lunge strike measures reach from the lunger's new tile (R3). Damage uses the integer formula (R14), with the guard's block, the axe halving blocks, and the parma riposte (R15) queued. All damage from phases 2 and 3 sits in one **pending ledger** and is applied at once: helmet absorbs first, then HP. Set axe recovery (R10) and `damage_dealt`. Emit `attack_hit`, `attack_missed`, `blocked`, `riposte`, `helmet_absorbed`. |
| 4 | **Push** | For each connected spear hit, including blocked ones (R27), push the target 1 tile in the attack direction (R8) from its current tile. Emit `pushed` or `push_blocked`. |
| 5 | **Gifts** | (a) Pickup: a **living** gladiator (HP > 0 after phase 3) standing on the floor gift collects it, using the final position after movement and push (R18). (b) Landing: if T is a landing turn L, the announced gift replaces any gift still on the floor, and is collected at once if a living gladiator is standing there. (c) Announcement: if T + 4 is a landing turn, draw the tile and type from the PRNG (R17) and store it as the incoming gift. Collected effects become active from turn T + 1 (R12). |
| 6 | **Fire** | Compute the burning rings for T (R20). Living gladiators on burning tiles take `fire_damage` (through the helmet). A floor gift on a burning tile is destroyed. Emit `fire_spread`, `fire_damage`, `gift_burned`. |
| 7 | **End** | Expire effects whose `until` is T and emit `effect_expired`. Clear `guarding` and `bracing`. Record `last_action` (the normalized actions, R29). Apply the win rules (R21) and set `state.outcome` if the match is over. Emit `knocked_out` and `match_over`. |

**Why this order:** attacks are checked against start positions, which the doc requires ("stepping away does not dodge a hit"). The lunge is the one deliberate exception, and because it is resolved as a move it can't jump ahead of the other gladiator's move. Push comes after combat so it acts on where the target really is, along a direction fixed by the attack. Gifts are collected from final positions, so a push onto a gift tile counts, but a gladiator knocked out in combat can't heal. Fire is last, so standing in fire always costs you that turn. Collected effects start the turn after, so nothing decrements on the turn it is granted.

The **pending damage ledger** is what keeps simultaneous resolution correct: no HP changes until every attack, brace hit and riposte of the turn has been computed from the same start-of-turn picture.

---

## 6. Engine API (the contract, frozen at M4)

All public names are exported from `gladaitor_engine/__init__.py` with `__all__`. Everything else is private (leading underscore or submodule-only).

```python
def new_match(
    loadout_a: Loadout, loadout_b: Loadout, seed: int, *, rules: Rules = DEFAULT_RULES
) -> MatchState: ...
def legal_moves(state: MatchState, side: Side) -> tuple[Action, ...]: ...
def step(state: MatchState, move_a: Action, move_b: Action) -> StepResult: ...
#   StepResult = NamedTuple(state: MatchState, events: tuple[Event, ...])
def observation(state: MatchState, side: Side) -> dict[str, JSONValue]: ...
def state_from_observation(
    obs: Mapping[str, JSONValue], *, rules: Rules = DEFAULT_RULES
) -> MatchState: ...
def result(state: MatchState) -> MatchResult | None: ...  # None while running
def forfeit(state: MatchState, sides: Collection[Side], reason: str) -> MatchState: ...
def parse_action(raw: object) -> Action | None: ...  # total; None means malformed
def parse_loadout(raw: object) -> Loadout: ...  # raises InvalidLoadoutError
def play_match(
    bot_a: Bot,
    bot_b: Bot,
    seed: int,
    *,
    rules: Rules = DEFAULT_RULES,
    replay: ReplayWriter | None = None,
) -> MatchResult: ...
```

### 6.1 `Rules` (config.py)

A `@dataclass(frozen=True, slots=True)` holding every number: board size 13, max turns 200, HP 100 and axe 130, weapon tables, shield block percentages, riposte 6, brace 6 (12 in the doc), cooldowns (lunge 4, brace 5), guard streak limit 2, axe recovery 1, gift turns (first landing 10, interval 20, warning 3, radius 2), gift values (bread 15, helmet 12 absorb and 10 turns, laurel 125% for 4 turns), fire (start 80, ring interval 10, damage 5), start positions, and the secondary tiebreak flag.

- `rules_hash(rules) -> str`: sha256 of canonical JSON (sorted keys, no whitespace), first 16 hex characters. It goes into every replay and observation, so a mismatch between the kit and the arena is caught at once.
- `Rules.validate()` runs in `__post_init__` and rejects nonsense values (negative damage, block ≥ 100, board < 5, …).
- Person 2's balance tool passes modified `Rules` objects. **No monkeypatching of module globals, ever.**

### 6.2 Value types (types.py, actions.py)

- `Side(IntEnum)`: `A = 0` (red, top) and `B = 1` (blue, bottom). An `other()` helper.
- `Dir(Enum)`: N, E, S, W with `(dx, dy)`.
- `Pos`: `NamedTuple(x: int, y: int)`. Packing into an int is a later optimisation, only if §9 says so.
- `Weapon` and `Shield` as `StrEnum`. `Loadout` as a frozen dataclass whose `__post_init__` validates it (R23).
- `ActionType(StrEnum)`: move, attack, guard, special, wait. `Action` is a frozen dataclass `(type, dir | None)`.
- **Action JSON** (agreed in the doc): `{"type":"move","dir":"N"}`, `{"type":"attack"}`, `{"type":"guard"}`, `{"type":"special"}`, `{"type":"wait"}`.

### 6.3 State (state.py)

- `Gladiator` (`@dataclass(slots=True)`): side, loadout, pos, hp, max_hp, guard_streak, `special_ready_turn`, `attack_ready_turn`, `helmet_absorb`, `helmet_until`, `laurel_until`, `damage_dealt`, `guarding`, `bracing`, `last_action`.
- `Gift`: kind, pos. `IncomingGift`: kind, pos, `lands_on`.
- `MatchState` (`@dataclass(slots=True)`): rules, seed, turn, gladiators `(a, b)`, `floor_gift: Gift | None`, `incoming_gift: IncomingGift | None`, rng state, outcome `MatchResult | None`. The burning rings are computed from `turn`, not stored.
- **Copying:** `step` copies the state once at the top and mutates the copy, so it is pure from the caller's side. Start with a plain `copy()` method per class. Replace it with something faster only if the benchmark asks (§9).
- **JSON codec:** `to_json()` and `from_json()` with exact round-trip, tested by Hypothesis.
- **No floats anywhere** in state. A test walks every field and asserts this.

### 6.4 Randomness (rng.py)

- **PCG32** (O'Neill), about 20 lines, state is two Python ints, so it serialises into JSON exactly and behaves identically on every Python version and platform. The doc's 300 identical replays depend on this.
- The seed is an int in `[0, 2**63)`, mixed with SplitMix64 to get the PCG state.
- `next_u32()` and `below(n)` (unbiased, by rejection sampling).
- Unit test against published PCG32 reference vectors.
- The only consumers are the gift announcement draws (R17). New consumers must be added at the **end** of a turn's draw order, and the ADR records the draw order.

### 6.5 Events (events.py)

Typed frozen dataclasses with a `kind` literal. They're used for the replay, the text printout, the later frontend and debugging. Kinds: `illegal_action, moved, move_blocked, lunged, attack_hit, attack_missed, blocked, riposte, helmet_absorbed, braced_hit, pushed, push_blocked, gift_announced, gift_landed, gift_picked, gift_burned, effect_expired, fire_spread, fire_damage, knocked_out, match_over`. Every event carries `turn` and the fields needed to render it without re-simulating.

`bot_error`, `timeout`, `invalid_action` and `forfeited` are **not** engine events. They come from the layer that runs bots (`play_match` or the runner) and live in the replay's per-turn `notes` (§7).

### 6.6 Observation (observation.py)

From the doc: "JSON with you, the enemy, the board, the turn, the gift, cooldowns and the list of legal moves". The shape, pinned by `schemas/observation.schema.json`:

```json
{
  "schema_version": 1,
  "rules_hash": "3f9a…",
  "turn": 48,
  "max_turns": 200,
  "board": {"size": 13, "burning_rings": 0, "safe_min": 0, "safe_max": 12},
  "you":   {"side": "A", "pos": [6, 4], "hp": 86, "max_hp": 100,
            "weapon": "spear", "shield": "scutum",
            "special_ready_in": 0, "guard_streak": 1, "attack_ready_in": 0,
            "effects": {"helmet": {"absorb": 0, "turns_left": 0}, "laurel": {"turns_left": 0}},
            "last_action": {"type": "move", "dir": "N"}},
  "enemy": { "…same fields as 'you'…" },
  "gift":  {"floor": {"kind": "bread", "pos": [6, 6]},
            "incoming": {"kind": "bread", "pos": [6, 5], "lands_on": 50}},
  "legal_moves": [{"type":"move","dir":"N"}, {"type":"attack"}, {"type":"wait"}]
}
```

- `turn` is T, the turn the bot is deciding. In the example a gift landing on turn 50 is visible on turns 47, 48 and 49. `floor` and `incoming` are each `null` when absent.
- The `*_in` and `turns_left` values are derived from the absolute turns in the state: `special_ready_in = max(0, special_ready_turn - T)`, `turns_left = max(0, until - T + 1)`.
- Both players are fully visible, because the doc says the "glow on screen shows who carries what" and loadouts are revealed at match start. The only hidden thing is an unannounced gift (R25).
- The observation is identical in shape for both sides, so bots never special-case A and B. **Coordinates are not flipped.** "Top" is part of the information. Person 2 can add a mirroring helper in the kit if needed.
- `observation()` builds fresh dicts and lists on every call, so a bot that mutates what it receives can't touch engine data. (An earlier draft's JSON round-trip is unnecessary.)
- `state_from_observation` rebuilds a `MatchState` that `step` accepts, with a dummy PRNG, and carries R25's exactness caveat. It's tested by checking that `observation(state_from_observation(observation(s, side)), side) == observation(s, side)` for random `s`, and that stepping both gives the same result on every field except a newly announced gift.
- The time bank is **not** in the engine observation. Person 3's runner may add its own `clock` key. The schema reserves that one extra key.

### 6.7 Result (result.py)

`MatchResult(winner: Side | None, reason: Literal["knockout","double_knockout","timeout_hp","tiebreak_damage","tie","forfeit","double_forfeit"], turn: int, hp: tuple[int, int])`, plus JSON. `None` while the match is running.

### 6.8 Bot protocol for the in-process loop (match.py, loader.py)

A bot folder's `main.py` defines a module-level `LOADOUT` dict and `act(observation)` (R30). `load_bot(path)` wraps the module into this protocol:

```python
class Bot(Protocol):
    loadout: Mapping[str, str]

    def act(self, observation: Mapping[str, JSONValue]) -> object: ...
```

`play_match` passes the bot's return value through `parse_action`. `None` (malformed) becomes `wait` plus an `invalid_action` note. An exception raised by the bot becomes `wait` plus a `crash` note. This loop is for local use and tests only. Person 3's runner uses `new_match`, `step` and `observation` directly with its own process and timing layer.

### 6.9 Errors (errors.py)

`GladaitorError` → `InvalidLoadoutError`, `MatchOverError`, `InvalidStateError` (bad JSON passed to `from_json`), `ReplayMismatchError`, `RulesMismatchError`. These are never raised because of a bot's action.

---

## 7. Replay format (replay.py)

The doc asks for the seed, the loadouts, and for every turn both moves, the events and the state after. It's pinned by `schemas/replay.schema.json` and written as **one UTF-8 JSON document** (optionally `.json.gz`):

```json
{
  "schema_version": 1,
  "engine_version": "0.1.0",
  "rules_hash": "3f9a…",
  "rules": { "…full Rules object…" },
  "seed": 123456789,
  "loadouts": {"A": {"weapon":"gladius","shield":"parma"}, "B": {"weapon":"axe"}},
  "meta": {"bot_a": "random", "bot_b": "simple", "created_at": "2026-12-27T10:00:00Z"},
  "initial_state": { … },
  "turns": [
    {"turn": 1,
     "moves": {"A": {"type":"move","dir":"S"}, "B": {"type":"wait"}},
     "notes": {"B": {"status": "invalid", "raw": "banana"}},
     "events": [ … ], "state": { … }}
  ],
  "forfeit": {"sides": ["B"], "after_turn": 57, "reason": "3_crashes"},
  "result": {"winner": "A", "reason": "forfeit", "turn": 57, "hp": [34, 61]}
}
```

- `moves` are the **normalized** actions that were actually fed to `step`. That is all the engine needs to reproduce a match.
- `notes` is optional and records what the layer that ran the bot decided: `status` is `ok`, `timeout`, `crash` or `invalid`, with the raw output when it was invalid. It exists for appeals and debugging. `verify` ignores it.
- `forfeit` is optional. It is applied after the last turn in `turns`, so a forfeit is reproducible too.
- `meta` and `notes` are the only non-deterministic fields and are excluded from `verify` comparisons.
- `verify_replay(path)` replays the moves from `seed` and `rules`, applies `forfeit` if present, and compares every state, event and the result. It raises `ReplayMismatchError` with the first differing turn and a field path. Appeals and the "same seed, same replay" test both use this.
- Size budget: about 200 turns × about 1.2 KB ≈ 250 KB raw, about 30 KB gzipped. If that's too big for the frontend, a later schema version can store state deltas. Not before M4.

### 7.1 CLI (cli.py, `gladaitor` entry point, argparse, stdlib only)

```text
gladaitor play  BOT_A BOT_B [--seed N] [--out replay.json] [--rules rules.json] [--quiet]
gladaitor show  REPLAY [--turn N] [--from N --to N] [--board]    # text printout
gladaitor verify REPLAY [REPLAY ...]                             # exit 1 on mismatch
gladaitor bench [--matches 1000] [--seed N]                      # turns/s + step µs
```

- `BOT_A`/`BOT_B` is a bot folder path (loads `main.py`) or a built-in name (`random`, `idle`). Person 2's bots plug in by folder.
- **`play` runs bot code in the same process, with no sandbox.** It prints that warning, it's for bots you trust, and nobody runs submitted zips through it. Person 3's runner is the only safe path for untrusted code.
- The `show` output has one block per turn: turn number, both positions, HP, cooldowns, effects, the gifts, the fire ring, and the events in plain English. `--board` adds a 13×13 ASCII grid (`A`, `B`, `*` gift, `#` fire, `.` sand). This is the debugging tool until the viewer exists.
- Exit codes: 0 ok, 1 verify mismatch, 2 usage error, 3 bot load error.

---

## 8. Testing strategy

### 8.1 Rule tests (one per rule, more than the doc's "about 15")

Every test is named after the `docs/rules.md` section it pins (`test_r9_brace_stops_and_damages_adjacent_mover`). The test builders let each test set up exactly the board it needs in a line or two:

```python
s = make_state(a=glad("gladius+parma", at=(6, 6)), b=glad("axe", at=(6, 7)), turn=12)
```

The minimum list (each is one or more test functions):

1. Moves in 4 directions, and edges excluded from legal moves.
2. Movement collisions (R7): same destination, swap, moving into a tile that stays held, moving into a tile the other is leaving.
3. Lunge versus lunge into one tile, lunge versus a normal move into the same tile, lunge step blocked but still striking (R28).
4. Attack hits from the start position even if the target steps away. Attack whiffs when out of reach at turn start.
5. Spear reach 1 and 2 in a straight line, no diagonal hit.
6. Spear push: along the attack direction even when the target sidestepped, into the edge, into the enemy, on a guarded hit (R27).
7. Gladius lunge auto-step, lunge strike against the start tile, lunge cooldown boundary (illegal on t+3, legal on t+4).
8. Brace: damage plus a cancelled move, cancels a lunge including the strike, cooldown boundary, no attack while bracing.
9. Axe: 24 damage, attack illegal exactly on the next turn and legal the turn after, ignores half of a block, cannot guard (R26).
10. Parma: 50% block and riposte 6 adjacent only, riposte on a lunge, riposte when the helmet absorbs the hit, no riposte at distance 2.
11. Scutum: 80% block at any distance.
12. Guard limit of 2 in a row and the streak reset.
13. Integer damage formula (R14): a table-driven test over every weapon × shield × laurel × axe combination, checked against hand-computed values in `tests/engine/rules/damage_table.csv`, including the half-up cases (the 22.5 → 23 example).
14. Simultaneous trades: both hit, both take damage.
15. Bread heal capped at max, helmet absorbing every damage source in order, helmet expiry on the exact turn, laurel lasting exactly 4 turns of combat (the turn after pickup through the 4th), refresh-not-stack, independent helmet and laurel.
16. Gifts: landing turns, announced exactly 3 turns before landing, a tile within radius 2 and not burning at landing, landing on an occupied tile, the next landing replacing a floor gift, a gift destroyed by fire, floor and incoming gifts existing together, a gift picked up by being pushed onto it.
17. A gladiator knocked out in combat cannot collect bread on the same turn (R18).
18. Fire: start turn, ring progression, damage, the centre never burning, damage through the helmet.
19. Win rules: knockout, double knockout decided by start HP, double knockout tie, turn-200 HP win, turn-200 tie, secondary tiebreak flag (including what `damage_dealt` counts), forfeit and double forfeit.
20. Not-legal-now actions become `wait` plus `illegal_action`, and `parse_action` returns `None` for malformed input and never raises.
21. `step` on a finished match raises `MatchOverError`.
22. The look-ahead caveat (R25): stepping a rebuilt state is exact except for the newly announced gift on turn L−4.

### 8.2 All 64 action pairs

`test_pair_matrix.py` takes a fixed set of representative states (every weapon pairing at distances 1 to 3, edge and corner positions, gift on the floor, burning edge, effects active) and plays **all 64 action pairs** from each. For every result it checks the invariants of §8.3 and the mirror property of §8.4. This is cheap and catches the interactions that single-rule tests miss.

### 8.3 Property tests (Hypothesis)

Strategies generate a random valid `MatchState` and random actions, including not-legal-now ones. The invariants after any `step`:

- `0 ≤ hp ≤ max_hp` until death, and the outcome is set once HP ≤ 0.
- Both positions are on the board and never equal.
- `step` does not change its input (deep equality of `to_json` before and after).
- `from_json(to_json(s)) == s` for state, events, replays and observations.
- `parse_action` never raises for any JSON-like value (`st.recursive` over dicts, lists, strs, ints, floats, None, and very large and nested inputs).
- Every action in `legal_moves` is accepted without an `illegal_action` event.
- `turn` increases by exactly 1, and nothing happens after `outcome`.

### 8.4 Determinism and symmetry

- **Determinism.** Same seed, same moves → byte-identical replay JSON (excluding `meta` and `notes`), over 300+ seeds (the doc's check), in CI on **Linux and Windows**. Ten golden replays covering every weapon pair are committed, and `verify` must pass on each. They're regenerated only through `scripts/regen_golden.py` with a PR note explaining why, and a changed golden is the signal that a rule changed. A no-float test walks state, observation and replay. The suite runs twice under different `PYTHONHASHSEED` values in CI.
- **Mirror test (exact).** For states and action pairs, mirror the board vertically (`y → 12 − y`) and swap A and B. `step` on the mirrored input must equal the mirrored output. The mirrored state includes its gifts, so the test needs no PRNG draws. Steps on which a new gift is announced (turn L−4) are excluded, because the PRNG draw isn't mirrored. The announcement draw is covered separately: over a fixed set of 10,000 seeds, the drawn tile's distribution is symmetric around the centre line within a stated tolerance. A fixed seed set makes this deterministic, so it can't flake.
- **Side bias (statistical, a gate at 4σ).** The doc's rough sim showed the top gladiator winning 55%. In the real engine, 10,000 random-bot matches with identical loadouts on both sides (a bot that is symmetric by construction) are played, ties excluded. The test fails only if A's win share is more than 4 standard errors from 50% (about ±2 points at that sample size). Anything that fails is a rules bug for Person 1, not a balance knob. The scripted `simple` bot is **not** used for this check, because any directional preference in it would look like engine bias. This runs nightly (`slow`).

### 8.5 Fuzzing

`tests/engine/fuzz/`: 10,000 full matches with random loadouts, seeds and bots (random legal, random **not-legal-now**, always-guard, always-special, run-away). No exceptions, every match ends by turn 200, and each one round-trips through `verify`. CI runs 1,000 on each PR. The full 10,000 runs nightly and before each tag.

### 8.6 Replay and schema tests

- Every observation, action, loadout and replay produced in the tests is validated against `schemas/*.json` with `jsonschema`, so the contract Persons 2 and 3 build against can't drift from the code, and the stub is held to the same schemas.
- `verify` is tested on replays that contain an invalid action note, a crash note and a forfeit.

### 8.7 Coverage

At least 95% branch coverage overall, enforced in CI. Unreachable guards (`assert_never`) are excluded explicitly. Covering a line is never a reason to contort the code.

---

## 9. Performance plan

**Targets** (reference: one core of a mid-range laptop, CPython 3.11):

| Metric | Target | Why |
| --- | --- | --- |
| `step()` median | ≤ 50 µs | The careful bot calls `step` 64 times per turn and must stay well under 100 ms with room for its own logic. |
| Full random match | ≥ 5,000 turns/s | The doc says "several thousand turns a second" for training. |
| `observation()` | ≤ 30 µs | Called every turn by the runner and the Gym wrapper. |
| `legal_moves()` | ≤ 5 µs | Called inside the look-ahead. |

**How:**

1. **Write the simple, readable version first.** No caches, no interning tricks, no packed coordinates.
2. **Measure.** `gladaitor bench` and `pytest -m bench` produce the numbers, and a baseline file is kept in the repo.
3. **Optimise only what the profile shows.** Candidates, in the order they are likely to matter: precomputed tables in `geometry.py` (neighbours, ring index, spear lines), a faster `copy()` than the plain one, skipping event construction (a keyword-only `record_events: bool = True` on `step`, which is backward compatible so it can be added without breaking anyone, and which would come with a test that the resulting states are identical), interned `Action` constants, packed positions. Last resort, with no API change: mypyc. **Never** C extensions before M4. A `legal_moves` cache is not on the list: the legal set is cheap to compute directly, and a cache needs every legality-dependent field in its key, which is a bug magnet.
4. **CI doesn't gate on speed.** Shared runners are too noisy. The benchmark job prints and uploads numbers. Regressions are checked by hand against the baseline at each tag, on the same machine.
5. Record each optimisation and its measured gain in the PR.

---

## 10. Stub engine (M0 deliverable)

The build-split doc says "until Person 1's engine works, Persons 2 and 3 build against a stub engine that returns random legal states, so nobody waits." The stub:

- lives in `gladaitor_engine/stub.py`, selected with `from gladaitor_engine import stub as engine`;
- exposes **exactly** the public API signatures from §6, typed, so the code written against it works unchanged against the real engine;
- produces schema-valid observations (including the `floor` and `incoming` gift slots and `last_action`), plausible random states (random walk, random HP loss, a fixed 120-turn end) and schema-valid replays;
- is covered by `test_schemas.py`, so it can't drift from the contracts;
- is deleted at M4 or kept as `engine.testing` if Person 3 wants it for runner tests (decide at M2).

---

## 11. Build order

No dates. Each milestone is a list of tasks in dependency order; a later task may start early only if everything it imports is done. The doc requires, at the **rules lock**: `legal_moves()`, `step()` and the match loop working with the rule tests passing, and the replay format handed over. The writer, `show`, `verify`, bot loading from folders, golden replays and fuzzing are not on that list, so they sit after the lock where they can slip safely.

### M0. Contracts and scaffolding
1. Draft `docs/rules.md` v0 from the Google Doc plus §2 defaults, draft `schemas/action|observation|loadout|replay.schema.json`, and draft the §6 signatures in `docs/api.md`.
2. Interface meeting, all three, timeboxed to about 2h: walk through R1–R30 and the six "agree these first" items in the doc. Record the decisions in `docs/adr/0001-rules-v1.md`.
3. Scaffold the uv workspace, `engine/` package, ruff, mypy, pytest, pre-commit, CI, CODEOWNERS and the PR template. Write `version.py`, `errors.py`, `types.py`, `actions.py` (with `parse_action` and Hypothesis tests) and **`stub.py`**. Tag `engine-v0.0.1-stub` and tell Persons 2 and 3.

### M1. Foundations, turn pipeline, match loop, rules lock
1. **Foundations.** `config.py` (`Rules` + `validate` + `rules_hash`), `rng.py` (PCG32, reference-vector tests), `state.py` (dataclasses, `copy`, JSON codec), `builders.py` for tests, round-trip and no-float tests.
2. **Legality and view.** `geometry.py`, `legal.py` (rule tests for legality, cooldown boundaries, guard limit) and `observation.py` with its schema test.
3. **Pipeline, first half.** `step.py` skeleton, the pending damage ledger, `events.py`; `phases/intent.py`, `movement.py`, `combat.py`, `push.py`, with rule tests 1–14. The mirror test goes in here, because ordering bias is cheapest to catch early.
4. **Pipeline, second half.** `phases/gifts.py`, `fire.py`, `end.py`, `result.py`, with rule tests 15–21.
5. **Match loop and replay.** `match.py` (`play_match` with built-in `random` and `idle` bots), `replay.py` writer, `show`, and the replay schema.
6. **Hand-off:** tag `engine-v0.1.0`, publish `docs/api.md` and an example replay, post in the team channel. **Rules lock**: from now on, any number change goes through a PR with Person 2's balance run (§12).

**If the rules lock is running late, cut in this order:** the `--board` ASCII view, the fuzz smoke job, the example replay's polish. Never cut rule tests, the replay format, or `docs/api.md`. Anything cut moves to M2.

### M2 to M4

| Milestone | Person 1 focus | Exit criteria |
| --- | --- | --- |
| **M2. API freeze candidate** | `loader.py` and `gladaitor play` on bot folders, `state_from_observation`, the `verify` command, golden replays, the full property suite and pair matrix, schema tests in CI, Windows CI. Fix whatever breaks for Persons 2 and 3 porting onto the real engine. | `engine-v0.2.0`. Person 2's careful bot runs on the real `step`. Person 3's runner uses the real engine. |
| **M3. Balance and speed** | Support the first balance run on the real engine. If `gladaitor-sim` is available, compare its latest balance numbers with the real engine's and explain any gap. If not, agree a **new** balance baseline with Person 2 and treat the doc's percentages as a target, not a regression test. Triage rule bugs vs. balance changes. Run the side-bias test. Profile-driven optimisation using Person 3's in-container timings until the §9 targets are hit. Secondary tiebreak behind a flag, so the playtest can try it. Finish `docs/rules.md` and `docs/api.md` (with examples), since the kit walkthrough depends on them. Help Person 2 package the engine into the kit and check it installs with plain `pip`, offline. | Balance numbers within the doc's targets or ADRs filed for changes. Side-bias test passes. Benchmarks meet the targets on a reference laptop. Kit installs the engine on Windows, macOS and Linux. |
| **M4. API frozen** | Full dry-run support (zip to saved replay). The nightly checks (10,000-match fuzz, side bias) green once on the release commit. Bug bash. Nothing new. **Go or no-go.** | 0 open engine bugs labelled `blocker`. Tag `engine-v1.0.0`. §13 definition of done. |

Persons 2 and 3 have a **15-minute check-in twice a week** (from the doc). Person 1 brings: what changed in the engine, what's planned, and any contract question.

---

## 12. Change control for rules and numbers

1. Anyone may **propose** a change through an issue labelled `rules`.
2. Person 1 writes the PR. It changes `config.py` and/or the phase code, `docs/rules.md`, the golden replays (regenerated) and `CHANGELOG.md`.
3. **The PR must attach Person 2's balance run** (the doc's hand-off "Person 2 → Person 1"), as a before/after table against the rough sim's latest balance numbers, or against the new baseline if `gladaitor-sim` isn't available.
4. `rules_hash` changes automatically, so old replays fail `verify` against the new rules on purpose. That's the safety net.
5. After M4, a change also needs all three people to agree and a minor version bump. Breaking API changes after M4 need a major bump and are expected to be zero.

---

## 13. Definition of done

**M1, rules lock (`engine-v0.1.0`):**
- [ ] `new_match`, `legal_moves`, `step`, `observation`, `result` and `play_match` work end to end.
- [ ] Rule tests 1–22 of §8.1 pass, CI is green on 3.11, 3.12 and 3.13.
- [ ] A replay can be written by `play_match`, validates against `replay.schema.json`, and `gladaitor show` prints it.
- [ ] Rules decisions recorded in ADR 0001, `docs/rules.md` v1 and `docs/api.md` published.

**M4, API frozen (`engine-v1.0.0`):**
- [x] API matches `docs/api.md`. No public signature has changed since `v0.2.0` without an ADR.
- [x] 10,000 random matches, including not-legal-now-move bots, with no crash, and the side-bias test passes, both on the release commit. (Changed on Dec 28 from "nightly green 3 nights in a row": the nightly seeds are fixed, so more nights on the same code play the same games.)
- [x] Same seed gives the same replay: 300+ seeds byte-identical on Linux and Windows, and the golden replays verify.
- [x] §9 speed targets met and recorded in the baseline file.
- [x] Mirror test passes, and the side-bias test passes.
- [x] ≥ 95% branch coverage, `mypy --strict` and `ruff` clean, zero runtime dependencies.
- [x] The engine wheel installs with plain `pip`, offline.
- [x] Persons 2 and 3 have signed off that their code runs on the real engine.

---

## 14. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Edge cases (§2) argued for days and blocking code | High | High | Recommended defaults in hand, a 2h timebox, and anything unsettled gets the default plus an ADR. |
| The rough sim (`gladaitor-sim`) isn't available, so the real engine's balance can't be compared with the doc's percentages | Medium | High | Ask for it now (§15 Q1). Otherwise Person 2 sets a new baseline in M3, and the doc's numbers become targets. |
| Hidden A-before-B ordering bias (the rough sim's 55% top-side result) | Medium | High | Snapshot-then-apply phases, the exact mirror test, the pair matrix, the 4σ side-bias test. |
| Pure Python too slow for the careful bot's 64-step look-ahead | Medium | High | Benchmark from M1, profile-driven optimisation, mypyc as a reserve. |
| Non-determinism across machines (floats, hash order, `random` changes) | Low | Critical | Integer maths, own PRNG, absolute-turn state, no-float test, `PYTHONHASHSEED` test, cross-OS CI. |
| Contract drift between engine, bots and runner | Medium | High | JSON Schemas as source of truth, schema tests on the engine and the stub, versions and `rules_hash` in every message. |
| Bots predicting gifts by cloning state | Medium | Medium | Bots never get a real state, and `state_from_observation` uses a dummy PRNG (R25). |
| Balance changes after the rules lock causing churn | High | Medium | All numbers in `Rules`, the §12 change process, golden replays flag every behaviour change. |
| Fire defaults (R20) are guesses and change match length | High | Medium | Mark them as placeholders in `docs/rules.md`, and have Person 2's first balance run test them. **Closed:** set by ADR 0002. |
| Person 1 as the only person who knows the engine | Medium | High | `docs/rules.md`, `docs/api.md`, ADRs, small modules, every PR reviewed by Person 2 or 3. |
| Rules-lock overload | Medium | High | M1 split into dependency-ordered steps (§11), with a cut list that never cuts rule tests or the replay format. |
| The doc lists "API frozen" at two points | Certain | Low | Read as freeze **candidate** (M2) and **hard** freeze (M4) (§11). Confirm at the interface meeting. |

---

## 15. Open questions for Manan

1. **The `gladaitor-sim` repo** (`bots.py`, `solver.py`, `oppmodel.py`, the Dec 17 and 22 balance runs) isn't in this workspace. Its exact turn order and edge-case handling should seed §2 and §5 so the real engine reproduces the balance numbers. Can you share it, or add it under `reference/`?
   - **Resolved (Dec 28): not needed.** The sim was never shared, so plan §11 M3's fallback applies. The first real-engine balance run is the new baseline, and the doc's percentages are targets ([ADR 0002](../adr/0002-balance-pass-1.md), [`docs/balance/balance-pass-1.md`](../balance/balance-pass-1.md)).
2. **The "GladAItor build plan"** the build-split tab points to for step-by-step build order isn't in the Google Doc. Is there one, or does this file replace it?
   - **Resolved (Dec 28): there is no separate plan.** This file is Person 1's build order.
3. Is the **repo host** GitHub (for Actions, CODEOWNERS and branch protection on `main`)? Is the uv workspace layout fine for Persons 2 and 3?
4. Fire defaults (R20: ring every 15 turns, 5 damage) are placeholders, because the doc gives neither. Do you have numbers from the rough sim?
   - **Resolved (Dec 28):** the balance runs set the ring interval to **10** and kept the damage at **5**. 90% of matches end by turn 135, against the doc's 132 ([ADR 0002](../adr/0002-balance-pass-1.md)).
5. R29 puts each gladiator's last action in the observation, so the hybrid bot's opponent predictor has something to learn from. Is that visible information in your mind, or should it stay hidden?
   - **Resolved (Dec 28): yes, it stays visible.** R29 is unchanged: the hybrid bot's opponent predictor relies on it.
6. Should the engine's `play` command load bots in-process (proposed), or should it already speak Person 3's JSON-lines protocol so local runs match the arena more closely? Proposed: in-process now, with a `--subprocess` flag added after Person 3's protocol is final (M3).
   - **Resolved (Dec 28): no `--subprocess` flag.** Person 3's runner already plays local matches over the real JSON-lines protocol: `python -m gladaitor_runner match BOT BOT` (`--backend local`, or `--backend docker` for the sandbox, with `--competition` for the arena clock). `gladaitor play` stays in-process for quick development runs. A second protocol client in the engine would duplicate the runner and could drift from it.

---

## 16. First actions when Manan says go

1. Confirm or answer §15 Q1–Q3.
2. Commit this plan, then create `docs/rules.md` v0 and the four JSON Schemas (before the meeting).
3. Run the interface meeting with §2 as the agenda.
4. Scaffold the repo and ship the stub (§10, §11 M0).

---

## Appendix A. Review log (v1 → v2)

> v3 note: the calendar was later removed at Manan's request. Dates in this log refer to the v2 schedule; the same items now map to milestones M0–M4 (§11).

Three independent reviews of v1 were weighed against the actual text and against the doc. Each point was checked rather than taken at face value. "Accepted" means it was a real defect or gap and the plan changed. "Adjusted" means the concern was real but the proposed fix wasn't. "Rejected" means it did not hold up or cost more than it was worth.

### A.1 Accepted (real defects, fixed in v2)

| Finding | Why it was real | Where fixed |
| --- | --- | --- |
| Two lunges (or a lunge and a normal move) into one tile | v1 stepped lunges in their own phase before movement, so a lunger silently won the tile. | Lunge steps are moves, resolved together by the closed-form R7. Phase 2 and 3 merged. |
| One `GiftState` can't hold a floor gift and an announced gift | Gifts land every 20 turns and stay until collected, so an announced gift can coexist with an uncollected one. | `floor_gift` and `incoming_gift` (§6.3), R18. |
| Laurel and recovery lose a turn on the turn they are granted | Phase 8 decremented counters on the same turn they were set. Axe recovery as a boolean cleared in that phase would never block anything. | R12: absolute turn numbers, no ticking. The effects-tick phase is gone. |
| A knocked-out gladiator could collect bread | Gifts were collected before the end-of-turn knockout check. | R18: HP ≤ 0 after combat can't collect. |
| Spear push direction undefined when the target sidesteps | v1 measured from the attacker's start to the target's end position. | R8: push along the attack direction. |
| Replay can't reproduce crashes, timeouts, invalid input or forfeits | `forfeit()` was a state change outside `step`, and `moves` hid why a `wait` happened. | §7: normalized `moves`, optional `notes`, and a top-level `forfeit` that `verify` applies. |
| Mirror test ignores random gift draws | The PRNG draw isn't mirrored. | §8.4: exact mirror test excludes announcement steps, which get a separate symmetry check. |
| Look-ahead is not "always exact" | On turn L−4 the dummy PRNG gives a wrong new announcement. | R25 states exactly what is and isn't exact. |
| `parse_action` contract contradicted itself | §1.3 said "valid action or wait", §6 said `Action \| None`. | §1.3 #4 and R11 now describe two layers. |
| Bot interface mismatch with the doc | The doc says `main.py` defines `act(observation)` plus a loadout pick, and v1 defined a class protocol. | R30 and §6.8. |
| Observation example contradictions | Turn 41 showed a gift landing on 50 (visible from 47), and `last_events` wasn't in the state. | Example fixed (turn 48). `last_events` removed and replaced by `last_action` (R29). |
| `bot_error` and `forfeited` events had no home | Emitted by the bot-running layer, not the engine. | §6.5 and §7 `notes`. |
| Rounding formula unspecified | "Round half up" is ambiguous in Python (`round()` is banker's rounding). | R14: one exact integer formula with a worked example. |
| Ambiguous "goes through the helmet" | It could mean absorbed or ignored. | R14: the helmet absorbs every source. Simplest, no special cases. |
| Gaps in the rules list | Axe guard, guarded spear push, blocked lunge, brace versus lunge, gift landing on burning ground, `damage_dealt`, double forfeit. | R9, R17, R21, R22, R26, R27, R28. |
| Gift could land on a tile that is burning | With the default schedule, ring 4 burns from turn 140 and gifts land within radius 2. | R17: only tiles that won't be burning at landing. |
| Dec 27 overloaded | Gifts, fire, end rules, match loop, replay, CLI, fuzz and benchmark were all on the last day. | §11 rebalanced, with a cut list. |
| Coverage, lint and benchmark gates would cause friction | 100% per-module coverage, `D`/`PL` in tests, and a speed gate on shared runners. | §3 and §9. |
| `play` has no sandbox | Easy to misuse at the venue. | Warning in §7.1. |
| Look-ahead needs the opponent's last action | The doc's hybrid bot predicts opponent moves. | R29. |
| More tests worth having | All 64 pairs at representative positions, boundary tests for cooldowns, gifts and effects. | §8.1, §8.2. |

### A.2 Adjusted (concern real, a different fix)

| Finding | What was proposed | What v2 does instead |
| --- | --- | --- |
| Cooldown and recovery tick inconsistently | Add a "recovery counter" and a same-turn tick invariant. | Absolute turn numbers (R12) remove ticking entirely, so there is no invariant to maintain. |
| Side-bias gate of 50% ± 3% is flaky or under-powered | Turn it into a warning, or use paired seeds. | The result with a fixed seed set is deterministic, so it can't flake by chance. The real problem is an asymmetric `simple` bot and ties. v2 keeps a gate, but uses a symmetric bot, excludes ties, and sets it at 4 standard errors (§8.4). |
| Optimisations are premature | Defer them. | The performance targets stay. The first version is plain, optimisation is profile-driven, and `record_events` becomes an optional, backward-compatible keyword (§9). |
| `legal_moves` cache key is missing the weapon | Add the weapon to the key. | Drop the cache. Computing 8 legal actions is cheap, and a cache adds a bug surface. |
| Observation needs `engine_version` | Add it. | Bots shouldn't depend on the engine version. The observation carries `schema_version` and `rules_hash`, the replay carries all three (§1.3 #6). |
| Observation should be a "deep-frozen copy" | Round-trip through JSON. | `observation()` already builds fresh objects, so the round-trip is unnecessary (§6.6). |
| `last_events` is in the observation but not in the state | Store events in state. | Removed instead. Nothing in the doc asks for it, and `last_action` covers the real need. |
| Axe recovery needs an integer counter | Rename the field. | Replaced with `attack_ready_turn` (R10, R12). |
| Fire bypasses the helmet (R34) | Yes. | The helmet absorbs everything (R14). That is one rule instead of an exception list. |
| The timeline proposes shifting everything one day earlier | A full redistribution. | v2 moves `observation`, `legal` and the foundations to Dec 25, and defers non-essential items past the lock instead of cramming the pipeline into one day. |

### A.3 Rejected

| Finding | Why not |
| --- | --- |
| "Spear push triggers gift collection" (R30 in review 1) as a rule | It isn't a rule. Gifts are collected from final positions after the push, so it follows from §5's order. It's now a test in §8.1 item 16. |
| "Two different gift effects can coexist" as a rule | It follows from separate `helmet_until` and `laurel_until` fields. It is mentioned in R19 and tested, but isn't a separate decision. |
| "Laurel increases riposte and brace damage" as a new rule | Already covered by R9 and R15, now stated explicitly. |
| "Symmetry test fails 1% of nightly runs even without bias" | Wrong for a fixed seed set, because the outcome is deterministic. The valid part is kept (§A.2). |
| Add `# pragma: no cover` as a general tool | Only for `assert_never`. Using it more widely would hide untested code. |
| Treat "No Magic Numbers" as a reason to add many constants | v2 names the internal constants that carry meaning (hundredths scale, hash length), and every rule number stays in `Rules`, which already satisfied the intent. |
