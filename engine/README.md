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
| `simulate(input: SimInput)` | `Simulation`: the backend's `Simulation` model (`horizon_days, paths, start_value_usd, percentiles{p1..p99}, histogram[{lo,hi,count}], expected_usd, var95_usd, cvar95_usd, prob_loss_10pct, prob_gain, event_contributions[{market_id,question,cvar_share}] (sorted), engine: "wasm", elapsed_ms`), same rounding, plus the path-risk keys `certainty_equivalent` (USD, 2 dp), `prob_drawdown_20, drawdown_p95, drawdown_median, prob_recover` (4 dp); null when undefined |
| `simulateRaw(input: SimInput)` | unrounded engine output, keys of the PyO3 dict plus `start_value`, `engine` |
| `simulateTyped(values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed, student_t_df, gamma?)` | raw output; `Float64Array`s, `cov` N*N and `event_deltas` K*N row-major, no clamping |
| `buildInputs(model: RiskModel, whatIf: WhatIf \| null)` | `SimInput` for a horizon / probability overrides (`src/whatif.rs` = `RiskServiceImpl.sim_inputs`) |
| `simulateModel(model: RiskModel, whatIf: WhatIf \| null)` | `Simulation` for that what-if |
| `version()`, `benchmark(paths)` | version string; ms for one synthetic 10 x 8 run |

`SimInput = {values, mu, cov: number[][], event_probs?, event_deltas?, event_corr? = 0.25, event_corr_vec?, horizon_days? = 90,
paths? = 20000, seed? = 7, student_t_df? = 5, gamma? = 0, exit_ratio?, market_ids?, questions?}` with the backend's `SimulationEngine.run`
clamps (paths 100..2,000,000, horizon 1..3650, event_corr 0..0.999, probabilities 0..1). `WhatIf = {horizon_days?,
paths?, seed?, gamma?, prob_overrides?: {market_id: P(YES)}}`. `RiskModel` = GET /api/risk/model (docs/ARCHITECTURE.md),
optionally with `gamma` (the what-if's `gamma` wins). Its events may carry `info_c` (information-arrival exponent:
late events scale by `sqrt(1 - (1 - T/tau)^c)`, default 1 = `sqrt(T/tau)`) and `corr_loading` (when every event has
one, `event_corr_vec` = the loadings; fitted in model_pack.json by backend/scripts/fit_tier_b.py). Optional
`exit_ratio` (N, 0 = none) passes through to the inputs; optional `bets: [{event, value_usd, shares, side}]` (held
prediction-market shares) become zero-vol columns after `values` that end at `shares` or 0 on their event.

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
                         horizon_days, paths, seed, student_t_df, gamma=0.0, event_corr_vec=None,
                         exit_ratio=None) -> dict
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
| `event_corr_vec: list[float] \| None` (K) | optional per-event loadings rho_k in [0, 1]: latent_k = sqrt(rho_k) M + sqrt(1 - rho_k) eps_k, so corr(k, l) = sqrt(rho_k rho_l); None = `event_corr` for every event (bit-identical to the scalar path) |
| `exit_ratio: list[float] \| None` (N) | optional exit price ratios r_i >= 0 (0 = none), e.g. a perp's stop-loss or liquidation / today's price: end value = max(end_i, V_i r_i), so a long's price ratio is floored and a short's capped at r_i (terminal bound, path-dependence ignored); None = bit-identical to before |
| `horizon_days: int` | 1..3650, T = horizon_days / 365 |
| `paths: int` | 100..5,000,000 |
| `seed: int` | 0..2**64-1 |
| `student_t_df: float` | > 2: multivariate Student-t diffusion; <= 2 or inf: Gaussian |
| `gamma: float = 0.0` | CRRA risk aversion for `certainty_equivalent` (0 = skip); finite |

Model (per path):

- `z = sqrt(T) * L n`, `n ~ N(0, I)`, `L L' = cov`; `g_i = exp((mu_i - cov_ii / 2) * T + z_i)`.
- If `df > 2` (one chi-square per path, `u = sqrt((df - 2) / chi2_df)`): `z_i *= k_i min(u, c_i)` with
  `c_i = clamp(2 / s_i, 1, 3)`, `s_i = sqrt(cov_ii T)`, `k_i = E[min(u, c_i)^2]^(-1/2)` (so `Var(z_i) = cov_ii T`),
  and `g_i = exp(mu_i T - ln M_i + z_i)`, `M_i = E[exp(z_i)]` by quadrature (`t_mixing_terms`), so
  `E[g_i] = exp(mu_i T)`. Uncapped, `exp` of a t-scaled normal has an infinite mean and `expected` rode on
  single paths (a 1Y what-if read far above its own p95).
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
| `certainty_equivalent` | CRRA certainty equivalent in USD, x = max(W, 1e-9 S) / S: gamma = 1: `S exp(mean ln x)`, else `S (mean x^(1-gamma))^(1/(1-gamma))` (log-sum-exp). Decreasing in gamma, -> `expected` as gamma -> 0+. `None` when gamma = 0 or S <= 0 |
| `prob_drawdown_20` | P(max drawdown within the horizon >= 20%), Brownian-bridge model below. `None` when S <= 0 (same for the next two) |
| `drawdown_p95` | 95th percentile of the max drawdown, a fraction of S (the 1-in-20 worst dip) |
| `drawdown_median` | median max drawdown |
| `prob_recover` | P(W >= S): the path ends at or above the start, whatever the dip. `prob_gain` is the strict P(W > S); they differ only on paths ending exactly at S (zero-vol portfolios) |
| `elapsed_ms` | engine wall time (validation + simulation + statistics) |

Drawdown (the model stays terminal-only): ln(V_t / S) is a Brownian bridge from 0 to c = ln x with total variance
`s^2 = (v' cov v / S^2) T` (v = start values incl. hedge legs), times the path's Student-t scale^2 when df > 2. Its
minimum is sampled exactly, `m = (c - sqrt(c^2 - 2 s^2 ln U)) / 2`, and drawdown = `1 - exp(min(m, c, 0))`; a zero-vol
portfolio gives exactly `max(0, 1 - x)`. U comes from a separate stream (each chunk's Xoshiro state after `long_jump`),
so every terminal output is bit-identical to the engine without these metrics. Approximations: the portfolio's log
value is treated as one Brownian motion (a sum of GBMs is not GBM), and event jumps are folded into the bridge endpoint
as if they resolve at the horizon (a jump that lands mid-horizon and then recovers is not seen as a dip). Checked
against the closed-form GBM running minimum and a 1000-step brute-force simulation (tests).

Invalid input raises `ValueError` with a message naming the bad argument (lengths, finiteness, symmetry,
negative variance, probabilities, correlation, ranges, seed).

## Implementation notes

- Cholesky is PSD-aware: zero-variance directions get exact zero columns (zero vol gives exactly the start
  value). If the matrix is not numerically PSD, diagonal jitter of 1e-10 .. 1 x mean variance is added in
  10x steps; if that still fails, `ValueError`.
- Paths run in chunks of 2048 on rayon; chunk c uses `Xoshiro256PlusPlus` seeded from a SplitMix64 mix of
  `(seed, c)`. Results are identical for a given seed regardless of thread count, and the same seed gives
  common random numbers across runs with the same N and K (useful for with/without-hedge comparisons).
- Memory: W per path plus K per-event tail accumulators per path (8 * paths * (K + 3) bytes incl. the drawdown buffer; 100k paths x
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
