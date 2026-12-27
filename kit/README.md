# gladaitor-kit

The GladAItor starter kit: everything a team gets at kickoff apart from the engine itself.
New to the kit? Follow the [45-minute walkthrough](../docs/kit-walkthrough.md).

```sh
pip install gladaitor_engine-*.whl gladaitor_kit-*.whl        # offline, from the kit desk
pip install "gladaitor_kit-*.whl[gym]"                         # plus Gymnasium, for RL training
```

The core kit depends on the engine only, because the match sandbox ships nothing else.
Gymnasium and numpy come with the `gym` extra.

## What is inside

| Module | What it is |
| --- | --- |
| `gladaitor_kit.house` | The house bot league: 23 scripted styles over all five loadouts, including the trick bots and the practice-arena `champion` |
| `gladaitor_kit.careful` | The careful bot: one-turn look-ahead over every pair of legal moves with the engine's `step`, plus regret matching. About 3 ms a turn |
| `gladaitor_kit.oppmodel` | The opponent-move predictor: a one-hidden-layer network in pure Python (19 KB of weights) |
| `gladaitor_kit.baseline` | The hybrid baseline: careful look-ahead that replies to what the predictor and the match's habits say the enemy will do |
| `gladaitor_kit.dataset` | Recording league games and turning replays into training samples |
| `gladaitor_kit.balance` | The balance checks from the design doc, run on the real engine |
| `gladaitor_kit.env` | A Gymnasium environment (`GladaitorEnv`) with action masks |
| `gladaitor_kit.board` | Observation types and board geometry for writing your own bots |

## The `gladaitor-kit` command

```sh
gladaitor-kit new my_bot --template scripted   # or careful, or hybrid (copies model.json in)
gladaitor-kit list                             # the house styles
gladaitor-kit house house_bots                 # write every house style as a bot folder
gladaitor-kit record games --games 300         # play league games and save their replays
gladaitor-kit train games --out model.json     # train an opponent model from replays
gladaitor-kit train my_replays --from model.json --out model.json   # fine-tune on your games
gladaitor-kit balance --games 10 --markdown balance.md --check      # after any rules change
gladaitor-kit balance --set fire_ring_interval=12                    # try a change first
gladaitor-kit balance --rules my_rules.json --set brace_damage=8     # a file, then overrides
```

Exit codes: 0 success, 1 a balance target missed under `--check`, 2 a usage or input error.

`--rules` takes a rules JSON object; missing keys keep their defaults. Each `--set NAME=VALUE`
then overrides one field, with the value written as JSON (`10`, `"damage_dealt"`). The bots
play under the same rules, and the report names the rules hash and every changed field.

The balance tool checks the trick bots against the hybrid baseline. Their scores against the
careful bot are still reported beside the design doc's numbers, but not checked: a spear that
holds two tiles away pins the careful bot's one-turn look-ahead against the wall, while the
hybrid and a plain scripted lunger beat that spear easily. A trick only breaks the game if a
sound bot cannot beat it.

## Measured against the design doc

These are the hybrid bot and the careful bot against each opponent under the current rules
(balance pass 1), over 50 games: every pair of the five loadouts, from both sides. Each
number is the share of points won (a tie counts as half). Expect about ±7 points of noise.

| Opponent | Hybrid | Careful |
| --- | --- | --- |
| careful | 60% | 42% |
| plain scripted | 93% | 75% |
| champion | 94% | 35% |
| kiter (spear) | 82% | 31% |
| berserker (axe) | 93% | 62% |

The opponent model predicts the enemy's next move with 80% held-out accuracy. Always
guessing the most common move would score 24%. The shipped model was trained on 81,000
samples from 700 league games under the current rules
(`gladaitor-kit record games --games 700` then `gladaitor-kit train games --out model.json`).
Retrain it whenever the rules change. The current balance report is in
[`docs/balance/`](../docs/balance/).
