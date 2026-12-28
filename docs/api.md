# gladaitor-engine API (v1.0)

The engine is a pure-Python 3.11+ library with **no runtime dependencies**. Everything below
is importable from `gladaitor_engine`. Anything not in `gladaitor_engine.__all__` is internal.
The game rules are in [rules.md](rules.md), and the JSON contracts are in [`schemas/`](../schemas).

The API is frozen from 1.0.0: a breaking change to anything here needs a new major version.

```python
import gladaitor_engine as ge
from gladaitor_engine.builtin_bots import RandomBot

bot_a, bot_b = RandomBot(seed=1), RandomBot(seed=2)
state = ge.new_match(
    ge.parse_loadout({"weapon": "spear", "shield": "scutum"}),
    ge.parse_loadout({"weapon": "axe"}),
    seed=42,
)
while ge.result(state) is None:
    obs_a, obs_b = ge.observation(state, ge.Side.A), ge.observation(state, ge.Side.B)
    move_a = ge.parse_action(bot_a.act(obs_a)) or ge.ALL_ACTIONS[-1]  # None -> wait
    move_b = ge.parse_action(bot_b.act(obs_b)) or ge.ALL_ACTIONS[-1]
    state, events = ge.step(state, move_a, move_b)
print(ge.result(state).to_json())
```

## Core functions

| Function | Contract |
| --- | --- |
| `new_match(loadout_a, loadout_b, seed, *, rules=DEFAULT_RULES) -> MatchState` | Turn-0 state. `seed` must be an int in `[0, 2**63)`: `TypeError` for other types (`bool` included), `ValueError` out of range. Loadouts must be `Loadout` objects (`parse_loadout` for JSON) and `rules` a `Rules`, or `TypeError`. |
| `legal_moves(state, side) -> tuple[Action, ...]` | Legal actions for the next turn in canonical order. Empty once the match is over. `side` must be a `Side` (`TypeError` for a plain int). |
| `step(state, move_a, move_b) -> StepResult` | Resolves turn `state.turn + 1`. **Pure**: never modifies `state`. Not-legal-now actions become `wait` with an `illegal_action` event. Raises `MatchOverError` on a finished match, `TypeError` if a move is not an `Action` (decode bot JSON with `parse_action`), and `InvalidStateError` if `state` was changed in place into an invalid state. `StepResult` is a named tuple `(state, events)`. |
| `observation(state, side) -> dict` | The bot's view (see the schema). Fresh objects every call. `side` must be a `Side`. |
| `state_from_observation(obs, *, rules=DEFAULT_RULES) -> MatchState` | For look-ahead bots (R25). Uses a dummy PRNG, so stepping the result is exact **except** the tile and kind of a gift newly announced during the stepped turn. Raises `RulesMismatchError` if `obs` came from other rules, and `InvalidStateError` if it describes an impossible state. |
| `result(state) -> MatchResult \| None` | `None` while running. |
| `forfeit(state, sides, reason) -> MatchState` | Ends the match. One side: the other wins (`forfeit`). Both: no winner (`double_forfeit`). `reason` is kept as `MatchResult.detail`. `sides` must be `Side` members (`TypeError` otherwise). |
| `parse_action(raw) -> Action \| None` | **Total**: never raises, even for dict subclasses or keys with hostile `__eq__`. `None` means malformed; the caller decides (normally `wait`). |
| `parse_loadout(raw) -> Loadout` | Raises `InvalidLoadoutError`. |
| `play_match(bot_a, bot_b, seed, *, rules=..., replay=None) -> MatchResult` | In-process loop for **trusted** bots (tests, local play). Malformed output → `wait` + `invalid` note; an exception or `sys.exit()` → `wait` + `crash` note. Bot-defined `__repr__`/`__str__` that raise are survived. `KeyboardInterrupt` still stops the match. |

`Bot` is a protocol: a `loadout` mapping (loadout JSON) and `act(observation) -> object`.
Built-in bots for testing are `RandomBot(seed, loadout=...)` (uniform over legal moves,
side-symmetric) and `IdleBot(loadout=...)`, both in `gladaitor_engine.builtin_bots`.

### Bot folders

`load_bot(path) -> FolderBot` loads a bot folder (or its `main.py`) for local play. The
folder's `main.py` defines a module-level `LOADOUT` dict and an `act(observation)` function
(R30):

```python
LOADOUT = {"weapon": "spear", "shield": "scutum"}


def act(observation):
    return observation["legal_moves"][0]
```

- Import sibling Python modules and packages at the **top** of `main.py`. Each folder
  gets fresh helper imports during loading. That covers `.py` files, packages with or
  without `__init__.py`, and compiled extensions, even when two bots use the same
  helper names or a helper shadows a standard-library module. The loader restores the process import path
  and module cache afterwards, so lazy sibling imports inside `act` are unsupported.
  Load bots before starting unrelated threads that import modules.
- It raises `BotLoadError` if:
  - there is no `main.py`
  - `main.py` fails to import
  - `LOADOUT` is missing or invalid
  - `act` is missing or not callable
- **It executes the bot's code in this process with no sandbox.** Only use it with bots you
  trust. Submitted bots go through Person 3's runner.

## Values

- `Side.A` / `Side.B` (an `IntEnum`, 0 and 1, so `Side.A` is falsy: compare with `is None`),
  with `.other()`. Functions that take a side refuse plain `0`/`1` with `TypeError`.
- `Dir.N/E/S/W`, `Pos(x, y)`, `Weapon`, `Shield`, `GiftKind`, `Loadout(weapon, shield)`.
- `Action(type, dir)` requires an `ActionType` and, for moves, a `Dir`. Raw strings raise
  `TypeError`. Use `parse_action` for JSON or the constants in `ALL_ACTIONS`. `action.to_json()` gives the
  agreed JSON.
- `Rules`: a frozen dataclass with every number, validated on construction. Change numbers
  with `dataclasses.replace(DEFAULT_RULES, axe_damage=22)`. `rules_hash(rules)` is the
  16-hex fingerprint that every observation and replay carries. Values are capped:
  `board_size` at `MAX_BOARD_SIZE` (99), `max_turns` at `MAX_TURNS_LIMIT` (10,000),
  and every other integer at `MAX_RULE_VALUE` (1,000,000), so a mistyped rules file
  cannot stall or hang a match.
- `MatchState` is a mutable dataclass, so the phases can update it cheaply. Don't
  change one in place: use `dataclasses.replace`, which checks the result at once.
  `state.validate()` runs the same checks, and `step` runs them on its input, so a
  broken state is refused rather than played.
- `MatchResult(winner, reason, turn, hp, detail)`, where `reason` is one of `knockout`,
  `double_knockout`, `timeout_hp`, `tiebreak_damage`, `tie`, `forfeit`, `double_forfeit`. The
  enum is `ResultReason`.
- `Gladiator` is one fighter in `MatchState.gladiators`: `side`, `loadout`, `pos`, `hp`,
  `max_hp`, cooldown and effect turns, `damage_dealt` and `last_action`. `state.glad(side)`
  returns it. `Gift(kind, pos)` is `MatchState.floor_gift` and `IncomingGift(kind, pos,
  lands_on)` is `MatchState.incoming_gift`; each is `None` when there is none.
- `JSONValue` and `JSONObject` are the type aliases for plain JSON data.
- `ENGINE_VERSION` is this package's SemVer string. `SCHEMA_VERSION` is the version of the
  JSON contracts, carried by observations and replays.

## Events

`step` returns `Event(kind, turn, side, data)` objects in resolution order. `kind` is an
`EventKind`, a string enum with the values below. Their JSON form
is flat: `{"kind", "turn", "side"?, ...data}`. Events are immutable and hashable:
`data` is a read-only `EventData` mapping that compares equal to a plain `dict` and
returns a copy of each value, so changing what you read never changes the event.

| Kind | Side | Data |
| --- | --- | --- |
| `illegal_action` | actor | `action`, `reason` |
| `moved`, `lunged`, `move_blocked` | mover | `origin`, `dest` (for `move_blocked`, `dest` is the tile it tried to reach) |
| `braced_hit` | bracer | `target`, `damage` |
| `attack_hit` | attacker | `strike` (`attack`/`lunge`), `target`, `damage` (before helmet) |
| `attack_missed` | attacker | `strike` |
| `blocked` | defender | `block_pct` |
| `riposte` | defender | `damage` |
| `helmet_absorbed` | wearer | `absorbed`, `remaining` |
| `pushed` / `push_blocked` | target | `direction`, (`origin`, `dest`) |
| `gift_announced` | — | `gift`, `pos`, `lands_on` |
| `gift_landed` | — | `gift`, `pos`, `replaced` |
| `gift_picked` | collector | `gift` |
| `gift_burned` | — | `gift`, `pos` |
| `effect_expired` | wearer | `effect` (`helmet`/`laurel`), `cause` (`time`/`depleted`) |
| `fire_spread` | — | `rings` |
| `fire_damage` | victim | `damage` (HP removed) |
| `knocked_out` | loser | — |
| `match_over` | — | `winner`, `reason`, `hp` |

`bot_error`, `timeout` and similar are **not** engine events. They belong to the layer that
runs bots and go in the replay's per-turn `notes`.

## Replays

```python
writer = ge.ReplayWriter({"bot_a": "mine", "bot_b": "yours"})  # free-form meta
ge.play_match(bot_a, bot_b, seed, replay=writer)
writer.save("match.json.gz")
ge.verify_replay(ge.load_replay("match.json.gz"))  # raises ReplayMismatchError on any drift
```

**Example replays.** The golden replays in `tests/engine/golden/*.json.gz` are real matches
for every weapon pairing. Two of them also contain illegal actions, crash and invalid
notes, and a forfeit. Read them with `gladaitor show tests/engine/golden/axe-v-spear.json.gz`,
or with `gzip` and any JSON reader. They are the reference input for the replay viewer.

`ge.save_replay(doc, path)` writes a replay document atomically (gzip if the path ends in
`.gz`). `writer.save` uses it.

A runner drives the writer itself:

1. `start(state)`
2. `record_turn(moves, step_result, notes)` after every step
3. `record_forfeit(state, sides, reason)`, if it ends the match that way
4. `finish(state)`

Calls out of this order raise `RuntimeError`: nothing can be recorded before `start`,
no turn after a forfeit, and nothing after `finish`. `to_json()` returns a copy.
`meta` and `notes` are checked when they are passed in, so a value JSON cannot hold
unchanged (a tuple, a `Path`, a non-string key, `nan`) or a note `verify_replay` would
reject fails at once instead of at save time.

`moves` are the normalised actions actually fed to `step`. `verify_replay` checks the shape
of `meta` and `notes` without comparing them to simulated events. Each note needs a valid
status. Optional `raw` and `error` fields must be strings. Runner-specific fields inside
each note are allowed. The verifier raises
`InvalidStateError` for a malformed document, invalid embedded rules, or turns or a
forfeit recorded after the match ended. `load_replay` raises `InvalidStateError` for
files that are not valid gzip or JSON. Saved files are byte-reproducible, including `.gz`.
Saving is atomic: an interrupted save leaves the previous file (or none), never a
truncated replay.

A decoded state needs an outcome at zero HP or the turn limit. An early forfeit is
valid while both gladiators are alive. A snapshot lacks the HP from the start of a
double knockout turn, so use full replay verification to establish who led then.

## Command line

```text
gladaitor play  BOT_A BOT_B [--seed N] [--out replay.json[.gz]] [--rules rules.json] [--quiet]
gladaitor show  REPLAY [--turn N] [--from N --to N] [--board]
gladaitor verify REPLAY [REPLAY ...]
gladaitor bench [--matches N] [--seed N]
```

A bot argument is either a bot folder path, or `random` or `idle` optionally followed by
`:weapon[+shield]` (e.g. `random:spear+scutum`). A bot folder that is itself named
`random` or `idle` must be written as a path (`./random`); the bare name is then an
error rather than a guess. **`play` runs bot code in-process with no
sandbox**, so only use it with bots you trust.

Exit codes: 0 ok, 1 verify mismatch, 2 usage error or unreadable input, 3 bot load
error. Bad arguments, rules files and replays get a one-line error, never a traceback.
`verify` checks every file it is given and exits with the worst status seen. `play`
checks that the `--out` folder exists before it plays.

## Stub engine

`from gladaitor_engine import stub as engine` provides the same functions with a fake
`step`: moves are applied, HP drops randomly, and matches end on turn 120. Its observations
and replays are schema-valid. Its replays do **not** verify against the real engine.

## Errors

`GladaitorError` is the base of `InvalidLoadoutError`, `InvalidRulesError`,
`MatchOverError`, `InvalidStateError`, `ReplayMismatchError` (with `.turn` and `.path`) and
`RulesMismatchError`. None of them is ever raised because of a bot's action.
