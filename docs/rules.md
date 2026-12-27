# GladAItor rules (v0)

> **Status: v0, proposed.** These are the recommended defaults from the Person 1 plan (§2), to
> be confirmed at the interface meeting. The decisions are recorded in
> [ADR 0001](adr/0001-rules-v1.md). Once confirmed, this file is the canonical rulebook: the
> engine implements it, and every rule here is pinned by tests named `test_rNN_*` in
> `tests/engine/rules/`. Every number lives in `gladaitor_engine.config.Rules`.

## 1. The arena

- A 13 × 13 grid. Tiles are `(x, y)`, with `(0, 0)` at the top left and `y` growing downward.
- Two gladiators, **A** (red) and **B** (blue). A starts on `(6, 2)` ("top"), B on `(6, 10)`.
  The board is a vertical mirror image, and the engine is tested for that symmetry.
- A match lasts at most **200 turns**. Both gladiators act **simultaneously** each turn.

## 2. Turns

Turns are numbered from 1. While turn **T** is being decided, the observation's `turn` is T.
Every cooldown and effect is stored as an **absolute turn number**, so nothing ever counts
down (R12):

- something with a `ready_turn` is usable on turn T if `T >= ready_turn`;
- an effect with an `until` turn is active on turn T if `T <= until`.

## 3. Loadouts (R23, R24)

| Weapon | Damage | Reach | Special | HP | Shield |
| --- | --- | --- | --- | --- | --- |
| Gladius | 14 | 1 | **Lunge** (cooldown 4) | 100 | parma or scutum |
| Spear | 8 | 1–2 in a straight line, pushes | **Brace** (6 damage, cooldown 5) | 100 | parma or scutum |
| Axe | 24, then 1 turn of recovery | 1 | none | 130 | none (two-handed) |

| Shield | Guard blocks | Extra |
| --- | --- | --- |
| Parma | 50% | Ripostes 6 to an adjacent attacker |
| Scutum | 80% | — |

Any other combination is rejected when the match is created. An axe loadout must omit
the `shield` key entirely. An explicit `null` is invalid.

## 4. Actions (R11)

Eight actions: `move` N/E/S/W, `attack`, `guard`, `special`, `wait`.

```json
{"type": "move", "dir": "N"}   {"type": "attack"}   {"type": "guard"}
{"type": "special"}            {"type": "wait"}
```

- **Malformed** bot output (anything not exactly one of these objects) becomes `wait`. The
  layer that runs the bot records this in the replay's notes.
- An action that is **not legal right now** becomes `wait`, and the engine emits an
  `illegal_action` event with a reason: `off_board`, `recovering`, `no_shield`,
  `guard_limit`, `no_special` or `cooldown`.
- Moving off the board is never legal. Moving into fire, or into the other gladiator's tile,
  is legal (see collisions).
- **Guard** needs a shield (R26) and can be used at most **2 turns in a row** (R13). Any
  other action resets the streak.
- **Special** is never legal for the axe.

## 5. Resolution order (R1)

Each turn resolves in these phases. Inside a phase both gladiators resolve from the same
snapshot, so neither has priority.

1. **Intent.** Replace not-legal-now actions with `wait`. Record guards, braces and lunges,
   and start cooldowns.
2. **Movement.** Moves and lunge steps resolve together (§6), then brace (§7.3).
3. **Combat.** Every attack and lunge strike is resolved against the target's
   **start-of-turn tile**, then all damage of the turn is applied at once.
4. **Push.** Spear hits push their target (§7.2).
5. **Gifts.** Pickup, then landing, then the next announcement (§9).
6. **Fire.** Burning tiles damage whoever stands on them (§10).
7. **End.** Effects whose last turn this was expire. Win rules are checked (§11).

Stepping away does not dodge a hit: attacks look at where the target **started** the turn.

## 6. Movement and collisions (R7)

Let each gladiator's destination be its target tile, or its start tile if it is not moving.

1. Both have the same destination: **both stay**.
2. They try to swap tiles: **both stay**.
3. One moves into the other's tile while the other stays put: the mover is **blocked**.
4. Otherwise both move. Entering a tile the other is leaving is allowed.

Lunge steps are ordinary moves here and get no priority.

## 7. Weapons

### 7.1 Attack and reach (R4, R5)

`attack` has no direction: there is only one enemy. It hits if the enemy's start tile is in
reach of the attacker's start tile, and otherwise misses (`attack_missed`). Reach is
orthogonal only: the gladius and axe hit an adjacent tile; the spear hits 1 or 2 tiles away
in a straight row or column, never diagonally.

### 7.2 Spear push (R8, R27)

A spear hit pushes the target **1 tile in the attack direction** (from the attacker's start
tile toward the target's start tile), starting from wherever the target is after movement.
A blocked (guarded) hit still pushes. A push off the board or into the other gladiator is
cancelled (`push_blocked`). Pushes do no extra damage.

### 7.3 Spear brace (R9)

Brace replaces the attack for one turn. An enemy that **moves** this turn and ends
orthogonally adjacent to the bracing spear takes **6** damage and its move is cancelled
(it goes back to its start tile). This also cancels a **lunge completely**: no step, no
strike. Brace gets no laurel bonus. Cooldown 5: used on turn t, usable again on turn t + 5.

### 7.4 Gladius lunge (R2, R3, R28)

The lunge steps one tile toward the enemy, along the axis with the larger gap (vertical on a
tie), then strikes for 14 if the enemy's **start tile** is adjacent to the lunger's **new**
tile. If the step is blocked by a collision, the lunge still strikes from where the lunger
stands. Cooldown 4: used on turn t, usable again on turn t + 4.

### 7.5 Axe recovery (R10)

After an axe attack (hit or miss) on turn t, `attack` is not legal on turn t + 1. Moving and
waiting stay legal.

## 8. Damage (R14, R15)

All damage is integer arithmetic with **one** rounding, half up:

```text
dmg = (2 × base × laurel_pct × (100 − block_pct) + 10000) // 20000
```

- `laurel_pct` is 125 while the attacker's laurel is active, otherwise 100.
- `block_pct` is 0 unless the target guarded: 50 (parma) or 80 (scutum). An **axe ignores
  half of any block** (integer halving: parma 25, scutum 40).
- Example: axe with laurel against a parma guard: `(2×24×125×75 + 10000) // 20000 = 23`.

On a hit, damage goes through **block, then the helmet, then HP**. HP never drops below 0.
The helmet absorbs damage from every source.

**Parma riposte.** When a parma guard blocks an attack from an orthogonally adjacent tile
(measured after any lunge step), the attacker takes **6**. The riposte cannot be blocked and
gets no laurel bonus. It triggers even if the helmet absorbed the whole blocked hit.

## 9. Gifts (R17–R19)

- Custom rules require `gift_interval >= gift_warning_turns + 1`. A gift can land on
  the same turn that the next gift is announced.
- A gift **lands** while turn L = 10, 30, 50, … resolves (at most turn 200).
- It is drawn from the match seed while turn **L − 4** resolves, so bots see it on turns
  L − 3, L − 2 and L − 1. The kind is drawn first (uniform over bread, helmet, laurel), then
  the tile: uniform over tiles within 2 king-moves of the centre that **will not be burning
  on turn L**, listed row by row.
- A **living** gladiator (HP above 0 after combat) standing on the floor gift at the end of
  movement and push collects it. A gladiator knocked out in combat cannot collect.
- When a gift lands on a living gladiator's tile, that gladiator collects it at once.
- An uncollected gift stays on the floor until it is collected, burned, or replaced by the
  next landing. So there can be one gift on the floor and one announced at the same time.

| Gift | Effect |
| --- | --- |
| Bread | +15 HP, capped at max HP |
| Helmet | Absorbs the next 12 damage, for 10 turns |
| Laurel | +25% damage (`laurel_pct` 125) for 4 turns |

Effects collected on turn t are active from turn t + 1. Fire on the pickup turn uses
only the remaining protection of a previously active helmet. The new helmet starts with
its full absorption on the next turn. Picking up a gift you already have
**refreshes** it and never stacks. Helmet and laurel are independent.

## 10. Fire (R20)

The doc gives the start turn only. The ring interval (10) and damage (5) were set by the
Dec 28 balance runs ([ADR 0002](adr/0002-balance-pass-1.md)): 90% of matches end by turn 135,
close to the doc's 132.

Ring k (0 = the outer edge) burns from turn `80 + 10 × k`, so only the centre is safe from
turn 130. The centre tile never burns. A
living gladiator standing on a burning tile at the end of a turn takes **5** damage (through
the helmet, ignoring blocks). A floor gift on a burning tile is destroyed.

## 11. Winning (R21, R22)

- **Knockout:** a gladiator at 0 HP loses.
- **Double knockout:** the higher HP at the **start** of that turn wins; equal is a tie.
- **Turn 200** with both standing: higher HP wins; equal is a tie.
- **Optional tiebreak** (`secondary_tiebreak = "damage_dealt"`, off by default): before
  declaring a tie, more total damage dealt wins. Damage dealt counts HP actually removed from
  the opponent by attacks, lunges, brace and riposte, after blocks and helmet. Fire does not
  count.
- The engine reports a **tie**; the runner replays it with a new seed.
- **Forfeit:** the runner may end a match because a side forfeited (for example after 3
  crashes). The other side wins; if both forfeit at once there is no winner.

## 12. What bots see (R25, R29)

Bots receive the observation defined by `schemas/observation.schema.json`: both
gladiators in full (loadout, HP, cooldowns as "turns until ready", effects, damage dealt and
**last action**), the board's fire state, the floor and incoming gifts, and the legal moves.
The only hidden information is a gift that has not been announced yet.
