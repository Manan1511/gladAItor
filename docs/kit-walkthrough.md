# Your first GladAItor bot in 45 minutes

This walkthrough takes a team from an empty laptop to a submitted bot that beats the
plain house bot. Each step lists roughly how long it should take.

## 1. Install the kit (5 minutes)

You need Python 3.11 or newer. Get the two wheel files from the kit desk or the shared
drive. Nothing needs the internet.

```sh
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install gladaitor_engine-*.whl gladaitor_kit-*.whl
gladaitor play random random:axe --seed 1
```

The last command plays two built-in random bots and prints the result.

## 2. Make a bot folder (5 minutes)

```sh
gladaitor-kit new my_bot
gladaitor play my_bot random --seed 1
```

`my_bot/main.py` is the whole bot:

```python
LOADOUT = {"weapon": "gladius", "shield": "parma"}


def act(observation):
    ...
    return {"type": "wait"}
```

- **`LOADOUT`** picks your gear. The choices are gladius or spear, each with a parma or a
  scutum, or the axe alone (`{"weapon": "axe"}`).
- **`act`** runs once per turn. It gets the observation and returns one action:
  `{"type": "move", "dir": "N"}` (or `E`, `S`, `W`), `{"type": "attack"}`,
  `{"type": "guard"}`, `{"type": "special"}` or `{"type": "wait"}`.

Anything malformed or illegal counts as `wait`, so a bug costs you a turn, not the match.
You have 100 ms per turn plus a 10-second bank for the whole match.

## 3. Read the observation (10 minutes)

Print one observation and look at it:

```python
def act(observation):
    print(observation)
    return {"type": "wait"}
```

| Field | Meaning |
| --- | --- |
| `you`, `enemy` | `pos` `[x, y]` (east is +x, south is +y), `hp`, `max_hp`, `weapon`, `shield`, `special_ready_in`, `attack_ready_in`, `guard_streak`, `effects`, `last_action` |
| `board` | `size` (13), and the safe zone `safe_min`..`safe_max` on both axes once the fire starts (turn 80) |
| `gift` | the `floor` gift and the `incoming` one (shown 3 turns before it lands) |
| `legal_moves` | every action that is legal right now. Pick from this list and you never waste a turn |
| `turn`, `max_turns` | the current turn (from 1) and the limit (200) |

The full contract is in [`docs/api.md`](api.md) and the rules are in [`rules.md`](rules.md).
`gladaitor_kit.board` has typed helpers for the geometry: `distance`, `in_reach`,
`fire_distance` and `moves_by_target`.

## 4. Beat the house bots (15 minutes)

Write the house league out as bot folders and play against it:

```sh
gladaitor-kit house house
gladaitor play my_bot house/plain --seed 1 --out game.json
gladaitor show game.json --turn 20 --board
```

`gladaitor show` prints the board, HP and events for any turn, so you can see why you
lost. Ideas that work:

- **Stay out of the fire.** From turn 80 the outer ring burns, and every 15 turns another
  ring catches fire. Standing on a burning tile costs 5 HP a turn.
- **Use your reach.** A spear hits from 2 tiles in a straight line and pushes the target
  back. The gladius lunge steps in and strikes in the same turn.
- **Guard when you are about to be hit and cannot hit back.** You can guard at most
  2 turns in a row.
- **Count the gifts.** Bread heals 15, the helmet absorbs 12 and the laurel adds 25%
  damage for 4 turns.

Measure, do not guess. Play 20 seeds from both sides:

```python
import gladaitor_engine as ge

mine, theirs = ge.load_bot("my_bot"), ge.load_bot("house/champion")
wins = sum(
    (ge.play_match(mine, theirs, s).winner is ge.Side.A)
    + (ge.play_match(theirs, mine, s).winner is ge.Side.B)
    for s in range(20)
)
print(wins, "of 40")
```

## 5. Start from something strong instead (5 minutes)

The kit ships two strong bots you can build on:

```sh
gladaitor-kit new careful_bot --template careful   # one-turn look-ahead + regret matching
gladaitor-kit new hybrid_bot --template hybrid     # careful + an opponent-move predictor
```

- The **careful bot** tries all 64 pairs of moves one turn ahead with the engine's own
  `step`, then mixes its choice so it cannot be read. Tune its `Weights`.
- The **hybrid bot** adds a small trained network (`model.json`) that predicts the
  enemy's next move. It punishes predictable opponents.

Retrain the hybrid's model on your own games:

```sh
gladaitor-kit record games --games 300
gladaitor-kit train games my_replays --from hybrid_bot/model.json --out hybrid_bot/model.json
```

For reinforcement learning, install the `gym` extra and use `gladaitor_kit.env.GladaitorEnv`.
It follows the standard Gymnasium `reset`/`step` interface and reports legal actions in
`info["action_mask"]`.

## 6. Submit (5 minutes)

Zip the **contents** of your bot folder, so `main.py` sits at the top of the archive. List
every file the bot needs (helper modules, `model.json`), and leave out `__pycache__`:

```sh
cd hybrid_bot && python -m zipfile -c ../hybrid_bot.zip main.py model.json && cd ..
```

The limits are 5 MB unzipped, code and weights together. Bots run with no network, 1 CPU
core, 512 MB of RAM and read-only files. The engine, the kit and the approved libraries
are already installed and do not count toward the cap. Hand the ZIP in at the submission
desk. It plays the house bots and the other teams straight away, and the replays show up
on the track screens.
