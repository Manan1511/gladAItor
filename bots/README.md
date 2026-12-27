# GladAItor bots

Each playable folder contains a self-contained `main.py`. Both examples use
Gladius + Parma and only the Python standard library.

- [random_bot](random_bot/main.py) picks uniformly from the legal moves. Its private
  generator resets to seed 0 on turn 1. The engine's match seed controls the arena
  and is absent from the observation. Load a separate instance for each player.
- [simple](simple/main.py) moves out of fire, attacks adjacent enemies, lunges from
  two orthogonal steps away when the landing is safe, then tries to approach.
  It breaks ties in legal move order and waits if no suitable move exists.

[careful/evaluation.py](careful/evaluation.py) is a lookahead helper for the default
engine rules. It requires `gladaitor_engine` and has no playable entry point yet.
`payoff_matrix(observation)` simulates one turn for each legal action pair. Each row
is our move, each column is the opponent's reply, and the score is our remaining
HP minus theirs. Newly announced gifts use dummy randomness in simulations.

## Write a bot

Create a folder such as `bots/my_bot/` with this `main.py`:

```python
LOADOUT = {"weapon": "gladius", "shield": "parma"}


def act(observation):
    return observation["legal_moves"][0]
```

Choose gladius or spear with parma or scutum, or use `{"weapon": "axe"}` alone.
Import any sibling helpers at the top of the file. Each turn, return one dictionary
from `legal_moves`. The engine parses it with `parse_action` and resolves both
players' actions together in `step`.

- Movement uses `{"type": "move", "dir": "N"}`. Directions are `N`, `E`, `S`, `W`.
- Other actions use `{"type": "attack"}`, `{"type": "guard"}`,
  `{"type": "special"}` or `{"type": "wait"}`.

| Observation fields | Meaning |
| --- | --- |
| `you`, `enemy` | Side, position, HP, equipment, cooldowns, guard streak, damage dealt, effects and last action |
| `board` | Size, burning rings and inclusive safe bounds on both axes |
| `turn`, `max_turns` | Current decision turn (starting at 1) and match limit |
| `gift` | Floor and incoming gifts |
| `legal_moves` | Currently available action dictionaries |
| `schema_version`, `rules_hash` | Format and rules identifiers |

Positions are `[x, y]` for both players. East increases x and south increases y.
Legal moves can enter fire or collide with an opponent. See the authoritative
[engine API](../docs/api.md), [rules](../docs/rules.md) and [JSON schemas](../schemas/).

## Local matches and replays

From the repository root, use a fresh output filename for each replay you want to keep.

```bash
uv run gladaitor play bots/random_bot bots/simple --seed 42 --out simple-42.json.gz
uv run gladaitor show simple-42.json.gz --turn 10 --board
uv run gladaitor verify simple-42.json.gz
uv run gladaitor play bots/simple random:axe --seed 10
uv run pytest tests/bots
```
