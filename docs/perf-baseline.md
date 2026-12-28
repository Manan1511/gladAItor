# Engine performance baseline

Plan §9: CI never gates on speed, because shared runners are too noisy. Instead, compare
against this file by hand on the **same machine** at each tag. Record each optimisation and
its measured gain in its PR.

Reproduce with:

```sh
uv run pytest -m bench -s
uv run gladaitor bench --matches 500
```

## engine-v0.2.0 (balance pass 1, no speed work)

Machine: the same laptop, Windows 11, CPython 3.11.9, one core. Medians of three runs.

| Metric | Target | Measured | Status |
| --- | --- | --- | --- |
| `step()` per call | ≤ 50 µs | 15.9 µs | met |
| `observation()` per call | ≤ 30 µs | 23.1 µs | met |
| `legal_moves()` per call | ≤ 5 µs | 4.1 µs | met, close to the limit |
| Full random match throughput | ≥ 5,000 turns/s | 14,966 turns/s | met (includes two observations and bot time per turn) |

No regression from 0.1.0. Checked out side by side on the same machine on the same day,
engine-v0.1.0 measured 16.5 µs per `step()`, 21.4 µs per `observation()`, 4.3 µs per
`legal_moves()` and about 15,000 turns/s. The 0.1.0 numbers below came from a quieter run.
Gaps of this size (about 2 µs) are run-to-run noise on this laptop. Random matches are a
little shorter under the new fire rules, so a 500-match run plays fewer turns.

Still open: Person 3's in-container timings (M3), including the careful and hybrid bots
under the 100 ms clock.

## engine-v0.1.0 (unoptimised, readable first version)

Machine: AMD Family 25 Model 116 laptop, Windows 11, CPython 3.11.9, one core.

| Metric | Target | Measured | Status |
| --- | --- | --- | --- |
| `step()` per call | ≤ 50 µs | 13.9 µs | met |
| `observation()` per call | ≤ 30 µs | 22.1 µs | met |
| `legal_moves()` per call | ≤ 5 µs | 4.5 µs | met, close to the limit |
| Full random match throughput | ≥ 5,000 turns/s | 15,946 turns/s | met (includes two observations and bot time per turn) |

Next check: Person 3's in-container timings (M3). Optimise only if those numbers miss a target,
and then only what a profile shows (plan §9, step 3).
