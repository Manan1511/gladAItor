# Gladiator sprite sheets

Use **12 frames per second (FPS)** for all animations until individual timings are tuned.

## Animation rows

Count rows from the top, starting at 1. Read frames from left to right.
The same layout applies to both teams and all three directions (`down`, `sideways`, and `up`).

| Row | Axe | Gladius | Spear |
| --- | --- | --- | --- |
| 1 | Idle | Idle | Idle |
| 2 | Attack | Attack | Attack |
| 3 | Walk | Walk | Walk |
| 4 | Hurt | Hurt | Hurt |
| 5 | Knocked back by a spear | Knocked back by a spear | Knocked back by a spear |
| 6 | — | Lunge | Brace |
| 7 | — | Block | Block |

Axe sheets end at row 5. Gladius and spear sheets use row 7 for blocking with either shield (Parma or Scutum).
