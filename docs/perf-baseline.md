# Engine performance baseline

Plan §9: CI never gates on speed, because shared runners are too noisy. Instead, compare
against this file by hand on the **same machine** at each tag. Record each optimisation and
its measured gain in its PR.

Reproduce with:

```sh
uv run pytest -m bench -s
uv run gladaitor bench --matches 500
```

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
