# Weapon balance and strategy cross-play — 30 December 2026

## Result

The current rules passed the broad balance check. In representative cross-play, spear
scores ranged from 0% to 100% as bot policy and kit changed. That is the strategy-sensitive
result the organisers want to preserve; it is not evidence that one weapon always wins.
No weapon rules were changed.

Rules hash: `75ec00f2caa70330`.

## Broad balance run

Run with:

§§§sh
gladaitor-kit balance --games 100 --seed 20261230 --workers 4 --check
§§§

The full schedule played 4,500 matches. Every configured check passed:

- Aggregate weapon scores: gladius 51.8%, spear 50.0%, axe 46.5%.
- Aggregate loadout scores: gladius + parma 50.1%, gladius + scutum 53.4%,
  spear + parma 50.0%, spear + scutum 50.0%, axe 46.5%.
- No dominant loadout. Side A scored 48.8%.
- Match length: median 100 turns, 90th percentile 135 turns. Ties: 16.5%.
- Every trick bot stayed below the hybrid safety threshold.

The careful-bot loadout matrix still shows a local spear advantage over the careful axe:
the spear with parma scored 67% and with scutum 70% in those pairings. That result is
not the aggregate loadout win rate; it is one particular policy matchup.

## Representative spear–axe cross-play

The cross-play script ran 20 seeded games with the spear on side A and 20 with the axe
on side A for each pairing. A tie is half a point. Scores below are the spear's share of
points; each row has 40 matches. Rules hash: `75ec00f2caa70330`.

| Spear policy and kit | Axe policy and kit | Spear score | Median turns |
| --- | --- | ---: | ---: |
| Careful, parma | Careful, axe | 62.5% | 133.0 |
| Careful, scutum | Careful, axe | 67.5% | 133.5 |
| Hybrid, parma | Hybrid, axe | 95.0% | 108.5 |
| Hybrid, scutum | Hybrid, axe | 95.0% | 117.0 |
| House pikeman | House berserker, axe | 100.0% | 20.0 |
| House hoplite | House berserker, axe | 100.0% | 20.0 |
| House kiter | Tactical pressure, axe | 0.0% | 26.0 |
| Careful, parma | Tactical pressure, axe | 50.0% | 115.5 |
| Careful, scutum | Tactical pressure, axe | 75.0% | 123.5 |
| Hybrid, scutum | Tactical pressure, axe | 85.0% | 116.5 |
| Tactical spacing | Tactical pressure, axe | 0.0% | 28.0 |

This is representative bot cross-play, not a guarantee about every participant policy.
The 40-match samples are useful for direction, but individual rows have more sampling
noise than the 4,500-game broad run. In particular, the extreme results identify
strategy matchups, not a universal weapon ranking.

To repeat the representative set:

```sh
python scripts/spear_axe_crossplay.py --games-per-side 20 --seed 20261230 --out spear-axe.json
```
