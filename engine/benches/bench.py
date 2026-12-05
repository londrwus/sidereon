"""Rust engine vs NumPy reference, 10 assets / 8 events, Student-t df=5, 90 days.

Run from backend/:  uv run python ../engine/benches/bench.py
"""

import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))

import sidereon_engine as se  # noqa: E402
from numpy_ref import simulate_ref, synthetic  # noqa: E402


def _median_ms(fn, reps):
    fn()
    times = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1e3)
    return statistics.median(times)


def main():
    print(f"sidereon_engine {se.version()}, {os.cpu_count()} logical CPUs")
    print(f"{'paths':>8} {'rust ms':>9} {'numpy ms':>9} {'speedup':>8}")
    for paths in (20_000, 100_000, 1_000_000):
        kw = synthetic(paths)
        args = [kw[k] for k in ("values", "mu", "cov", "event_probs", "event_deltas", "event_corr",
                                "horizon_days", "paths", "seed", "student_t_df")]
        reps = 3 if paths >= 1_000_000 else 15
        rust = _median_ms(lambda: se.simulate(*args), reps)
        ref = _median_ms(lambda: simulate_ref(**kw), max(3, reps // 3))
        print(f"{paths:>8} {rust:>9.2f} {ref:>9.2f} {ref / rust:>7.1f}x")


if __name__ == "__main__":
    main()
