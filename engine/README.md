# sidereon_engine

Rust Monte Carlo engine for Sidereon: jump-diffusion simulation of a portfolio's terminal value, with
prediction-market events as correlated binary jumps. A PyO3 (abi3, Python >= 3.12) extension built with
maturin, called in-process from the FastAPI backend (`backend/app/simulation.py` falls back to NumPy if
the extension is missing).

## Build

```bash
cd backend
uv run maturin develop --release -m ../engine/Cargo.toml   # installs into backend/.venv
uv run python -c "import sidereon_engine as s; print(s.version())"
```

Tests:

```bash
cd engine && cargo test                    # Rust unit tests
cd backend && uv run pytest ../engine/tests  # Python tests vs a NumPy reference (engine/tests/numpy_ref.py)
cd backend && uv run python ../engine/benches/bench.py
```

Wheel for deployment: `cd backend && uv run maturin build --release -m ../engine/Cargo.toml` (one abi3
wheel covers CPython 3.12+). Toolchain: Rust 1.90 (edition 2024), pyo3 0.30, rayon, rand 0.10,
rand_distr 0.6, rand_xoshiro 0.8. Release profile uses `lto = "fat"`, `codegen-units = 1`.

## WebAssembly (browser what-ifs)

The same crate builds for `wasm32-unknown-unknown` behind the `wasm` feature (wasm-bindgen; no rayon, no PyO3): one
thread, the same per-chunk Xoshiro streams, so a given seed gives the native numbers (parity below). The PyO3 build
is unchanged (`python` = default feature, enables `parallel` = rayon).

```bash
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.130 --locked   # must equal the wasm-bindgen crate pinned in Cargo.toml
cd engine && ./build_wasm.sh                                # -> frontend/src/wasm/sidereon_engine/
# = cargo build --target wasm32-unknown-unknown --profile wasm-release --no-default-features --features wasm
#   wasm-bindgen target/wasm32-unknown-unknown/wasm-release/sidereon_engine.wasm --target web \
#     --out-dir ../frontend/src/wasm/sidereon_engine --out-name sidereon_engine   (+ wasm-opt -O3 if on PATH)
```

Output (`--target web`, ES module, ~200 KB wasm): `sidereon_engine.js` (glue), `sidereon_engine_bg.wasm`,
`sidereon_engine.d.ts` (typed API), `package.json`. `wasm-release` = release with `panic = "abort"`. Rebuild after any
change to `src/`; the package is generated, never edited.

Frontend (Vite resolves the `.wasm` URL from `import.meta.url`):

```ts
import init, { simulate, simulateModel, buildInputs, type RiskModel, type Simulation }
  from "@/wasm/sidereon_engine/sidereon_engine.js";

await init();                                              // once; fetches the .wasm
const model: RiskModel = await (await fetch("/api/risk/model", { headers })).json();
const base: Simulation = simulate(model.inputs);           // same numbers as POST /api/risk/simulate (90 d)
const whatIf = simulateModel(model, { horizon_days: 30, prob_overrides: { "polymarket:123": 0.9 } });
```

JS API (all synchronous after `init()`; errors throw `Error` with the engine's validation message):

| Function | Returns |
|---|---|
| `simulate(input: SimInput)` | `Simulation`: the backend's `Simulation` model (`horizon_days, paths, start_value_usd, percentiles{p1..p99}, histogram[{lo,hi,count}], expected_usd, var95_usd, cvar95_usd, prob_loss_10pct, prob_gain, event_contributions[{market_id,question,cvar_share}] (sorted), engine: "wasm", elapsed_ms`), same rounding |
| `simulateRaw(input: SimInput)` | unrounded engine output, keys of the PyO3 dict plus `start_value`, `engine` |
| `simulateTyped(values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed, student_t_df)` | raw output; `Float64Array`s, `cov` N*N and `event_deltas` K*N row-major, no clamping |
| `buildInputs(model: RiskModel, whatIf: WhatIf \| null)` | `SimInput` for a horizon / probability overrides (`src/whatif.rs` = `RiskServiceImpl.sim_inputs`) |
| `simulateModel(model: RiskModel, whatIf: WhatIf \| null)` | `Simulation` for that what-if |
| `version()`, `benchmark(paths)` | version string; ms for one synthetic 10 x 8 run |

`SimInput = {values, mu, cov: number[][], event_probs?, event_deltas?, event_corr? = 0.25, horizon_days? = 90,
paths? = 20000, seed? = 7, student_t_df? = 5, market_ids?, questions?}` with the backend's `SimulationEngine.run`
clamps (paths 100..2,000,000, horizon 1..3650, event_corr 0..0.999, probabilities 0..1). `WhatIf = {horizon_days?,
paths?, seed?, prob_overrides?: {market_id: P(YES)}}`. `RiskModel` = GET /api/risk/model (docs/ARCHITECTURE.md).

Parity and speed (Node 24, Windows 11, synthetic 10 assets / 8 events, df 5, 90 days):

```bash
cd backend && uv run --no-sync pytest ../engine/tests/test_wasm_parity.py tests/test_overview_model.py
node ../engine/tests/wasm_run.mjs --bench
```

- Native (PyO3, rayon) vs WASM, same seed: max percentile difference 2.9e-11 USD on a ~$95k portfolio; mean, CVaR,
  histogram counts and probabilities identical; event shares within 6e-17 (only libm `exp`/`ln` rounding differs).
  `simulateModel(model)` reproduces POST /risk/simulate; `buildInputs` matches `sim_inputs` for other horizons and
  overrides (rtol 1e-6: `years_to_resolution` is read when the model is built).
- WASM `simulate`, single thread: 20k paths 8.6 ms median (7.7 ms min), 100k paths 40.5 ms (native 1 thread: 5.7 /
  28 ms).

## API

```python
sidereon_engine.simulate(values, mu, cov, event_probs, event_deltas, event_corr,
                         horizon_days, paths, seed, student_t_df) -> dict
sidereon_engine.version() -> str
sidereon_engine.benchmark(paths: int) -> float   # ms for one run, synthetic 10 assets / 8 events
```

| Argument | Meaning |
|---|---|
| `values: list[float]` (N) | start value of each holding in USD (negative = short) |
| `mu: list[float]` (N) | annual drift |
| `cov: list[list[float]]` (N x N) | annual covariance of log returns |
| `event_probs: list[float]` (K) | market probability of YES, in [0, 1] |
| `event_deltas: list[list[float]]` (K x N) | relative move of asset i if event k resolves YES vs NO |
| `event_corr: float` | Gaussian-copula common-factor correlation rho in [0, 1] |
| `horizon_days: int` | 1..3650, T = horizon_days / 365 |
| `paths: int` | 100..5,000,000 |
| `seed: int` | 0..2**64-1 |
| `student_t_df: float` | > 2: multivariate Student-t diffusion; <= 2 or inf: Gaussian |

Model (per path):

- `z = sqrt(T) * L n`, `n ~ N(0, I)`, `L L' = cov`. If `df > 2`, `z *= sqrt((df - 2) / chi2_df)` (one
  chi-square per path), so `Cov(z) = cov * T` in both cases.
- `g_i = exp((mu_i - cov_ii / 2) * T + z_i)`.
- Event k is YES iff `Phi(sqrt(rho) M + sqrt(1 - rho) eps_k) < p_k` (implemented as
  `latent < Phi^-1(p_k)`; p = 0 never, p = 1 always YES).
- `f_k = YES ? 1 - p_k : -p_k`, `J_i = sum_k f_k delta_ki` (mean zero), end value
  `V_i g_i max(1 + J_i, 0.01)`, portfolio `W = sum_i`.

Output dict:

| Key | Definition |
|---|---|
| `percentiles` | `{p1, p5, p10, p25, p50, p75, p90, p95, p99}` of W (NumPy "linear" interpolation) |
| `histogram` | 40 x `[lo, hi, count]`, equal bins between p0.5 and p99.5, outliers clipped into the edge bins; if p99.5 <= p0.5 (no randomness) the range is `[p0.5 - 0.5, p0.5 + 0.5]` |
| `expected` | mean W |
| `var95` | start - p5 (positive = loss), start = sum(values) |
| `cvar95` | start - mean(W given W <= p5) |
| `prob_loss_10pct` | P(W < 0.9 * start) |
| `prob_gain` | P(W > start) |
| `event_cvar_share` | length K. Over the tail paths (W <= p5), `loss_k = -mean(f_k * sum_i V_i g_i delta_ki)` (jump P&L before the 0.01 floor). `share_k = loss_k / sum(loss_j > 0)`, so the positive shares sum to 1 and an event that gains in the tail gets a negative share. All zeros when no event loses in the tail. |
| `elapsed_ms` | engine wall time (validation + simulation + statistics) |

Invalid input raises `ValueError` with a message naming the bad argument (lengths, finiteness, symmetry,
negative variance, probabilities, correlation, ranges, seed).

## Implementation notes

- Cholesky is PSD-aware: zero-variance directions get exact zero columns (zero vol gives exactly the start
  value). If the matrix is not numerically PSD, diagonal jitter of 1e-10 .. 1 x mean variance is added in
  10x steps; if that still fails, `ValueError`.
- Paths run in chunks of 2048 on rayon; chunk c uses `Xoshiro256PlusPlus` seeded from a SplitMix64 mix of
  `(seed, c)`. Results are identical for a given seed regardless of thread count, and the same seed gives
  common random numbers across runs with the same N and K (useful for with/without-hedge comparisons).
- Memory: W per path plus K per-event tail accumulators per path (8 * paths * (K + 2) bytes; 100k paths x
  8 events = 8 MB). No paths x assets arrays.
- The GIL is released during the computation (`Python::detach`), so FastAPI can call it from a threadpool.
- Without the `parallel` feature (the WASM build) the chunks run sequentially with the same seeds, so results do not
  depend on the build or the thread count.
- `Phi^-1` is Wichura's AS241 (PPND16), ~1e-16 accuracy.

## Benchmarks

Windows 11, 12 logical CPUs, synthetic 10 assets / 8 events, Student-t df = 5, 90 days; median wall ms
including Python call overhead. NumPy = the chunked vectorised reference in `tests/numpy_ref.py`.

| paths | Rust (all cores) | Rust (1 thread) | NumPy | speedup vs NumPy |
|---:|---:|---:|---:|---:|
| 20,000 | 1.7 ms | 5.7 ms | 16.3 ms | ~10x |
| 100,000 | 6.3 ms | 28 ms | 72 ms | ~11.6x |
| 1,000,000 | 63 ms | - | 641 ms | ~10x |

Rust single-thread figures use `RAYON_NUM_THREADS=1`.
