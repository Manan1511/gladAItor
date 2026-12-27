# ADR 0002: Balance pass 1 (brace 6, fire ring every 10 turns)

- **Status:** Proposed. Needs Persons 1, 2 and 3 to agree (plan §12.5), then a minor version
  bump of `gladaitor-engine`.
- **Context:** After the integration, the first balance runs on the real engine missed the
  doc's targets. The axe won 42% overall, but only 17% against a spear with a parma and 18%
  against a spear with a scutum. Matches also ran long: 90% ended by turn 158, against the
  doc's 132. The fire numbers had been placeholders since ADR 0001.

## Decisions

1. **`brace_damage` 12 → 6.** A brace stops the axe's approach, and at 12 it decided most axe
   against spear games. At 6 it still cancels the move, but it no longer wins the trade.
2. **`fire_ring_interval` 15 → 10.** Only the centre tile stays safe from turn 130, not 155.
   That brings 90% of matches to an end by turn 135, close to the doc's 132, and it also
   lifts the axe a little.
3. **`fire_damage` stays 5**, and **`secondary_tiebreak` stays `"none"`**: see the rejected
   options below.
4. **The balance tool checks the trick bots against the hybrid baseline**, not the careful
   bot. A spear that holds two tiles away (the kiter) pins the careful bot's one-turn
   look-ahead against the wall and wins about 60%. The hybrid holds it to 20%, and a plain
   scripted lunger wins every game against it, so the trick is countered by the game. The
   careful numbers are still reported beside the design doc's.

## Evidence

Each column is the mean of three `gladaitor-kit balance --games 40` runs (seeds 0, 100000
and 200000), each 1,400 to 1,800 games. Ties count as half a win.

| Check | Target | Before (brace 12, ring 15) | Brace 6 | Brace 6, ring 10 |
| --- | --- | --- | --- | --- |
| Gladius | 40–60 | 49.8 | 50.4 | 50.8 |
| Spear | 40–60 | 54.2 | 50.8 | 50.1 |
| Axe | 40–60 | 42.0 | 47.5 | 48.1 |
| Weapon and shield pairs | 40–60 | | 47.5–52.1 | 48.1–52.8 |
| Worst single matchup | (doc: 27) | 17 | 27.1 | 31.2 |
| Gift gain, largest | < 10 points | about 5 | 6.7 (helmet) | 7.7 (helmet) |
| Side A | 45–55 | 49–51 | 49.7 | 50.7 |
| Trick bots against the hybrid, worst | < 50 | | 19.8 (kiter) | 19.8 (kiter) |
| Match length, 90th percentile | (doc: 132) | 158 | 158 | 135 |
| Ties | | 14 | 16.5 | 16.5 |

The report for the final defaults is in
[`docs/balance/balance-pass-1.md`](../balance/balance-pass-1.md).

## Rejected options

- **`secondary_tiebreak = "damage_dealt"`** cut ties from 16% to 12.5%, but it rewards chip
  damage. The axe fell to 42.7%, the gladius rose to 54.3%, and the helmet's gain went over
  10 points on one seed. The runner replays an exact tie with a new seed, which is fairer.
- **`fire_damage` 8 with a ring every 12 turns** pushed the spear down to 40%.
- **`axe_damage` 26** made the axe win 95% against the gladius, and **`axe_hp` 135 or 140**
  made it win about 60% overall. Both cross a breakpoint, where one hit fewer is needed to
  knock out.
- **Changing the careful bot** to beat the kiter (a pull toward the centre all match, or a
  penalty for standing on the edge). The first made the spear dominant (57%) and halved the
  match length. The second made the kiter stronger. The careful bot measures every other
  number, so it stays as it is.

## Consequences

- `rules_hash` changes, so replays recorded under the old defaults fail `verify` on purpose.
  The golden replays are regenerated.
- The hybrid's opponent model is retrained on league games played under the new rules.
- Try any later change with `gladaitor-kit balance --set NAME=VALUE` before editing
  `config.py`, and attach the report to the PR.
