# 04: ML methods, data, inference and evaluation layer for Sidereon's fitted models

Research date: 2026-12-06. Sources were fetched live (WebSearch / WebFetch); the list is at the end.
Tags follow 03-methodology.md: **[paper]** peer-reviewed or official working paper, **[preprint]** arXiv/SSRN not yet
peer-reviewed, **[docs]** vendor documentation or pricing page read today, **[3rd]** a secondary page summarising a
primary source I could not open, **[estimate]** our own back-of-envelope number, not measured.

Scope: this file is the shared layer (which model families, which data, how to run models in Rust/WASM, how to train
on Modal / Hugging Face credits, how to evaluate and ship). The models themselves are covered elsewhere:
prediction-market calibration and event impact (the other files in this folder), risk models such as GARCH, covariance and
regimes, and portfolio construction. Where I mention those models it is only to say which ML tool fits them.

---

## TL;DR

1. **Default model family: gradient-boosted trees (LightGBM 4.7) plus linear/logistic baselines.** Trees win or tie on
   mid-sized tabular data at a tiny cost, and a trained tree ensemble is just arrays of numbers that a ~150-line Rust
   function can evaluate in microseconds, in the server and in the browser (WASM). Small MLPs only if a tree model
   clearly loses on a held-out period.
2. **Honest intervals come from conformal prediction, not from a bigger model.** Wrap every point or quantile forecast
   (volatility, event impact, portfolio VaR) in adaptive conformal inference (ACI / FACI), which keeps coverage close to
   the target even through 2008-style shifts.
3. **Time-series foundation models (Chronos, TimesFM, Moirai, Toto, TTM): do not ship them for returns; treat them as
   offline challengers for volatility.** On daily/weekly financial series the 2026 evidence is that they roughly tie
   Log-HAR on volatility (the best one, the 1M-parameter TTM, wins "by a narrow margin") and show no reliable skill on
   returns. They win on GIFT-Eval, which is mostly non-financial data.
4. **Text: local small embeddings + a distilled reranker.** Use an LLM *offline* to label market-to-holding relevance
   and event categories, then train (a) a LightGBM ranker over cheap features and (b) optionally a small cross-encoder.
   That removes the LLM from the search hot path (today the rerank waits up to 1.5 s) and makes matching free and
   repeatable. Papers show classifiers trained on LLM labels land within ~0.04 F1 of human-label training.
5. **Data: Parquet files + DuckDB/Polars, stored in a private Hugging Face dataset repo, refreshed by a Modal cron.**
   Free sources cover everything: Yahoo chart (backend only), Binance bulk archive, CoinGecko, FRED/ALFRED (vintages for
   point-in-time macro), GDELT, FOMC/BLS calendars, Polymarket and Kalshi histories plus two large public Polymarket
   datasets on HF. Every row carries an `as_of` (when we could have known it) so backtests never peek.
6. **Evaluation decides everything.** One walk-forward harness, purged and embargoed folds, a fixed baseline per task
   (today's heuristic), proper scoring rules (Brier/log loss/ECE, CRPS/pinball/QLIKE, VaR coverage tests, NDCG), and a
   ship rule: a challenger ships only if it beats the champion out of sample with a paired test and is not worse in any
   major segment. Count every configuration you try (deflated-Sharpe logic).
7. **Compute is cheap at this scale.** A realistic first two months: about 40-70 USD of the 200 USD Modal credit
   (nightly jobs cost cents) and 20-40 USD of the 150 USD HF credit, leaving most credit as reserve [estimate].
   No GPU is needed except for embedding corpora, fine-tuning a reranker and the foundation-model bake-off.
8. **Ship order:** week 1 data lake + harness + Rust tree evaluator; week 2 distilled matching + market calibration;
   week 3 volatility forecasts with conformal intervals; week 4 event-impact regression; week 5 foundation-model
   bake-off, champion/challenger automation and monitoring.

---

## 0. Where fitted models plug into Sidereon (constraints that shape every choice)

What exists today (from the repo):
- **Matching** (`services/matching.py`, `market_index.py`): BM25 + a hand-made factor graph (`data/factors.yaml`) +
  API embeddings (OpenAI `text-embedding-3-small` or Voyage) fused by RRF, then an LLM rerank. Search waits at most
  300 ms for an embedding and finishes a slow (>1.5 s) rerank in the background (docs/ARCHITECTURE.md, Latency).
- **Event impact Delta** (`services/impact.py`): factor prior x polarity, a mechanical price-level formula, and an
  optional LLM estimate, blended precision-weighted, clamped to `3 * vol * sqrt(window)`.
- **Risk inputs** (`services/risk.py`): per-asset annual vol and a correlation matrix, shrunk, event variance removed.
- **Engine** (`engine/`, Rust 2024 edition, rustc 1.90): Monte Carlo with Cholesky, Student-t, rayon on the server via
  PyO3 0.30, a single-threaded `wasm32-unknown-unknown` build (wasm-bindgen 0.2.130) for in-browser what-ifs:
  ~9 ms at 20k paths, 204 KB `.wasm`, bit-identical to the server for the same seed (parity tests in
  `engine/tests/test_wasm_parity.py`). The engine deliberately avoids `getrandom`.

Constraints that follow:
1. **Most fitted models do not need to run in the browser.** Their outputs (vol, Delta, calibrated probability,
   correlation) are *inputs* to the simulation and already arrive in `GET /risk/model`. Only a model that must react
   to a user's slider needs a WASM evaluator (for example the calibration map when the user overrides a probability, or
   an impact model if the user changes the horizon). Keep that set tiny.
2. **Anything that does run in WASM must be pure Rust, no OS entropy, small (tens to low hundreds of KB) and
   deterministic.** That rules out ONNX Runtime in the browser for the core path and favours hand-written evaluators.
3. **Parity is already a house rule** (server == browser for the same seed). Extend it: Python training output ==
   Rust inference output, tested in CI.
4. **Horizons are days to months.** Daily bars are enough; no intraday data, no tick infrastructure.

---

## 1. Which model families are worth it

### 1.1 Gradient-boosted trees (LightGBM / XGBoost / CatBoost): the default

Evidence:
- Grinsztajn, Oyallon, Varoquaux (NeurIPS 2022 Datasets & Benchmarks): on 45 tabular datasets of ~10k rows, tree
  ensembles stayed state of the art even before counting their speed advantage [paper].
- TabArena (Erickson et al., NeurIPS 2025): with heavy tuning *and* ensembling, the best deep tabular models (TabM,
  RealMLP) now match or beat GBDTs, and tabular foundation models (TabPFN) dominate small datasets; "gradient-boosted
  trees have strong performance given their training cost" [paper]. Late-2026 leaderboard snapshots put TabPFN-3/3.5 on
  top and tuned LightGBM as the best tree model [3rd].
- In finance specifically: Gu, Kelly, Xiu (RFS 2020) found trees and neural nets give the best monthly stock-return R²,
  but the whole range is only 0.33-0.40% per stock per month [paper]: real but tiny, which is why we must not promise
  return prediction. Christensen, Siggaard, Veliyev (J. Financial Econometrics 2023) found off-the-shelf ML (trees,
  nets, regularised regression) beats HAR for realized-variance forecasts on 29 Dow stocks, mostly by using extra
  predictors such as implied volatility and macro variables [paper].

Why trees fit Sidereon: data sizes are mid-sized (thousands of resolved markets, millions of asset-days), features are
mixed (prices, categories, liquidity, time to resolution), training takes seconds on CPU, and inference is a loop over
arrays that ports to Rust/WASM exactly (section 3). TabPFN-style models need the training set at inference time and a
transformer forward pass, so they do not fit the Rust/WASM goal; use them at most as an offline "are we leaving
accuracy on the table" benchmark.

Which library: **LightGBM 4.7.0** (2026-07-18; repo moved to `lightgbm-org/LightGBM`) as the default because its text
model format is simple to parse and it has native quantile, LambdaRank and monotone constraints. XGBoost 3.4.1 and
CatBoost 1.2.10 are fine alternatives; CatBoost tends to need less tuning on categorical data [3rd]. Pick one and
stay with it so the Rust evaluator stays small. Uses in Sidereon:

| Task | Model | Notes |
|---|---|---|
| Market calibration with features (time to resolution, spread, depth, volume, category) | logistic on logit(p) first; LightGBM binary as challenger | monotone constraint in p; see calibration file for the model itself |
| Event impact Delta (magnitude, sign) | LightGBM quantile (q = 0.1/0.5/0.9) on event-study labels | features: factor, category, asset beta to factor, vol, days to resolution |
| Market-to-holding relevance | LightGBM `lambdarank` over BM25, cosine, factor hits, liquidity | labels distilled from an LLM (1.5) |
| Volatility forecast residual | LightGBM on Log-HAR residual with extra predictors | champion stays Log-HAR/EWMA/GARCH until beaten |

### 1.2 Small MLPs

Use only where a tree model loses on held-out data, or where smoothness matters (a tree's output is a step function in
each input, which can look odd when a user drags a slider; monotone constraints and enough trees usually hide it).
A 2-layer MLP with 32-64 units has a few thousand weights (tens of KB as f32), is trained in seconds on CPU, and is
evaluated by a hand-written matrix-vector loop in Rust. No framework needed at inference. Train in PyTorch or
scikit-learn, export weights as arrays.

### 1.3 Distributional forecasts and honest intervals

Three tools, in order of usefulness:
1. **Quantile GBMs** (LightGBM `objective="quantile"`, one model per quantile). Simple, fast, port to Rust like any tree
   model. Weakness: quantiles can cross (sort them) and they give no full distribution, so no CRPS/NLL directly.
2. **NGBoost** (Duan et al. 2020) fits the parameters of a chosen distribution (Normal, Laplace, ...) with natural
   gradients [preprint, widely used]. In applied comparisons it is roughly tied with LightGBM-based distributional
   models on CRPS, sometimes better, sometimes under-covering [paper, mixed domains]. It is slower to train and its
   trees still export (one ensemble per distribution parameter). Use as a challenger, not the default.
3. **Conformal prediction** on top of whatever produced the forecast. Adaptive Conformal Inference (Gibbs & Candès,
   NeurIPS 2021) adjusts the interval quantile online; in their volatility example a GARCH forecast plus ACI kept
   coverage through 2008 where plain split conformal failed [paper]. FACI (JMLR 2024) also tunes the step size [paper].
   Fantazzini (2024) tested ACI variants for VaR on ~4,000 crypto assets and recommends FACI and SF-OGD [paper].
   Libraries: **MAPIE 1.x** (`mapie.regression.TimeSeriesRegressor`, methods `enbpi` and `aci`), and the conformal
   update itself is ~20 lines, easy to port to Rust for the server.

Recommendation: every distributional output shown to a user (vol band, Delta range, portfolio VaR) gets an ACI layer,
and the UI shows its realised coverage ("this 90% band contained the outcome 88% of the time over the last 12 months").

### 1.4 Time-series foundation models: do they beat simple baselines here?

Short answer: **not for daily returns, and only by a hair for volatility.**

- General benchmark: GIFT-Eval (97 tasks from 55 datasets, normalised by seasonal naive). Chronos-2 led the 2025 group
  (win rate 79.8 on WQL vs TimesFM-2.5 70.0, Toto 60.9, Moirai-2.0 56.0) [preprint]; late-2026 papers report
  TimesFM-3 and Toto 2.0 slightly ahead of Chronos-2 [preprint]. GIFT-Eval is mostly energy, traffic, weather, sales:
  series with seasonality and real signal. Some entries self-declare test-data leakage (TimesFM v1, Lag-Llama) [3rd].
- **Volatility (most relevant):** Brini (arXiv 2607.05291, v2 Nov 2026) compares nine zero-shot TSFMs (Chronos-Bolt,
  Moirai 2.0, Moirai-MoE, Lag-Llama, TimesFM 2.5, Toto, Sundial, TTM) with eight econometric models on 50 assets at 1,
  5 and 22 days ahead. TSFMs as a class do not beat the econometric models; only TTM has lower average QLIKE than
  Log-HAR at every horizon, "by a narrow margin", worth "a few basis points a year" to a vol-targeting investor; an
  equal-weight TTM + Log-HAR average matches the best single model [preprint]. Goel et al. (arXiv 2505.11163) found
  TimesFM needs incremental fine-tuning to beat HAR [preprint].
- **Returns:** Noguer i Alonso & Franklin (arXiv 2606.27100) tested TimeGPT, TimesFM-2.5, Moirai-2.0, Chronos, Chronos-2
  on five large US stocks against a random walk: some consistent rankings, gains small and not universal [preprint].
  Upadhyay (arXiv 2611.12141), a pre-registered test on index futures: 0 of 160 blind cells beat a no-change
  forecast, Hansen SPA p = 1.000; one model beat HAR on volatility but not the EWMA already contained in its own
  input [preprint]. That is intraday, but it is the cleanest negative result and the mechanism (low signal) is the
  same at daily horizons.
- Finance-specific Kronos (arXiv 2508.02739) reports 9% lower volatility MAE than generic TSFMs and baselines, by its own
  authors [preprint].

Verdict for Sidereon: champion = Log-HAR / EWMA / GARCH from the risk-model work; run a one-off bake-off (section 4.3)
with TTM (tiny, CPU-friendly), Chronos-Bolt-small, TimesFM-2.5 and Toto 2.0-small as challengers and as an ensemble
member with Log-HAR. Ship a foundation model only if it wins under the ship rule (5.5). If TTM wins, it is small enough
to export to ONNX and run server-side; it would not go into the browser. Never use them for return forecasts.

### 1.5 Text models: embeddings, rerankers, classifiers, LLM distillation

Tasks: (a) retrieve markets relevant to a holding, (b) rank them, (c) classify a market's event category (Fed, CPI,
election, tariff, crypto regulation, earnings, ...) and polarity.

- **Embeddings (retrieval):** replace the API embedder with a local small model so search never waits on a network
  call. `BAAI/bge-small-en-v1.5` (33M params, 384 dims) is the default in fastembed (Python and Rust); all-MiniLM-L6-v2
  (22M) is smaller and weaker (MTEB ~56) [3rd]; EmbeddingGemma-300M and Qwen3-Embedding-0.6B lead the <1B class
  (MTEB eng v2 ~69.7 and ~70.5) [paper/3rd] but are ~10-20x bigger. Start with bge-small; try EmbeddingGemma-300M as a
  challenger measured by NDCG on our own labelled set, not by MTEB.
- **Reranking:** a cross-encoder reads (holding description, market question) together. Off the shelf:
  `BAAI/bge-reranker-base`, `jina-reranker-v1-turbo-en`, MiniLM-L6 MS MARCO cross-encoders; fastembed-rs 7.5.0 ships
  several plus Qwen3-Reranker-0.6B [docs]. Fine-tuning recipe: sentence-transformers `CrossEncoder` with mined hard
  negatives mixed with random negatives, early stopping on a reranking evaluator because cross-encoders overfit fast
  [docs]. Cheaper first step: a **LightGBM LambdaRank** model over features we already compute (BM25 score, cosine,
  factor-graph hit and weight, ticker mention, category match, market liquidity, days to resolution). It runs in
  microseconds and in Rust.
- **Category / polarity classification:** SetFit (Tunstall et al. 2022) fine-tunes a sentence encoder contrastively and
  fits a small head: with 8 labelled examples per class it was competitive with RoBERTa-Large trained on 3k
  examples on one dataset, and beat GPT-3 on 7 of 11 RAFT tasks [paper]. Even simpler: logistic regression on frozen
  bge-small embeddings. Inference = one embedding + a dot product.
- **LLM only offline, as a labeller.** Distillation studies: classifiers fine-tuned on GPT-4 labels were a median 0.039
  F1 below the same classifiers trained on human labels, at under 15 USD per 1,000 labelled texts (2024 prices)
  [preprint]; fine-tuned small encoders beat zero-shot LLMs on specialised classification, saturating near ~200 labels
  [preprint]. Recipe: sample 20-50k (holding, market) pairs from today's retrieval candidates, have the LLM grade
  relevance 0-3 and give category + polarity with a rationale (use the provider's batch API to cut cost), hand-audit
  300-500 of them to measure LLM label accuracy, train the student, evaluate on a human-audited test set only.
  The student never beats its teacher's errors, so the audit set is what keeps us honest.

### 1.6 Lopez de Prado's warnings (apply to every model above)

- **Backtest overfitting.** If you try N configurations, the best one's score is biased upward. Bailey & López de Prado's
  *Deflated Sharpe Ratio* (J. Portfolio Management 2014) raises the significance bar with the number of trials and
  the skew/kurtosis of returns; the *Probability of Backtest Overfitting* via combinatorially symmetric cross-validation
  (Bailey, Borwein, López de Prado, Zhu, J. Computational Finance 2017) estimates how often the in-sample winner is
  below median out of sample [paper]. Practical rule: log every configuration tried (the harness does it
  automatically) and report the trial count next to every result.
- **Leakage through overlapping labels.** A 30-day-ahead label on day t overlaps the labels of days t+1..t+29. Use
  **purged** folds (drop training rows whose label window overlaps the test window) and an **embargo** (drop a gap
  after each test block), as in *Advances in Financial Machine Learning* (2018), ch. 7 [book].
- **Low signal-to-noise.** Expect tiny R² for returns (Gu-Kelly-Xiu: <0.5%/month per stock). Our models target
  quantities that *are* forecastable (volatility, calibration of probabilities, relevance), not returns.
- **Do not fit on the same period you report.** Final numbers come from a locked last block that no tuning has seen.

### 1.7 What not to build

Deep sequence models for returns, reinforcement learning for hedging, LLM calls in any latency-sensitive path,
per-ticker hand-tuned models, TabPFN/TSFMs in the browser.

---

## 2. Data plan

### 2.1 Sources (free tier, what each is for)

| Domain | Source | Access and limits | Use |
|---|---|---|---|
| US/intl equities, ETFs, daily | Yahoo chart v8 (`query1.finance.yahoo.com/v8/finance/chart`) | unofficial, needs browser User-Agent, no SLA, backend only (verified 2026-12-04 in 02-data-and-integrations.md) | main daily bar source; cache everything |
| Equities, daily, backup | Tiingo Starter | 50 req/h, 1,000/day, 500 unique symbols/month, 30+ years EOD; **free plan is internal-use only (no display to users)** [3rd] | cross-check Yahoo; training only |
| Equities | Stooq CSV | **broken** (JS bot challenge / 404, verified 2026-12-04) | do not use |
| Crypto, daily | Binance public archive `data.binance.vision` | bulk zip files per symbol per day/month, all intervals incl. `1d`, CHECKSUM files; spot timestamps are microseconds from 2025-01-01 [docs] | crypto OHLCV, years of history in minutes |
| Crypto, long tail | CoinGecko | demo key 100 calls/min (from 02-data); history depth on the free key is limited [unverified] | prices for tokens not on Binance |
| Macro | FRED / ALFRED API | 120 req/min per key; `realtime_start/realtime_end` return values as known at a past date; `output_type=4` = first release [3rd] | rates, CPI, unemployment, spreads, VIX |
| News / events | GDELT 2.0 | events + mentions every 15 min since 2015, raw files or BigQuery (1 TB/month free scan); DOC 2.0 API keyless, 250 articles/query, archive to 2017 [3rd] | event-date and attention features |
| Scheduled events | Fed FOMC calendar, BLS release calendar, earnings dates (Phoenix `metadata.earningsDates`, already used) | public pages | event windows for impact labels |
| Index membership | `fja05680/sp500` (GitHub, MIT) | point-in-time S&P 500 lists since 1996, updated 2026-09-07 [3rd] | survivorship-free equity universe |
| Prediction markets | Polymarket CLOB `prices-history`, Data API v2; Kalshi `/historical/markets`, `/historical/markets/{ticker}/candlesticks` (1 min / 1 h / 1 day), `/historical/cutoff` [docs] | public, keyless reads | price paths and resolutions |
| Prediction markets, bulk | HF datasets `SII-WANGZJ/Polymarket_data` (279 GB, 6.6B records, 4.0M markets, 2022-11-21 to 2026-10-04) and `TimeSeventeen/Polymarket-v1` (to 2026-04-28, with resolutions) [3rd] | parquet; pull only `markets.parquet` + daily aggregates, not raw trades | calibration and impact training sets |

Prediction-market depth (spreads, order books, resolution quirks) belongs to the calibration file; here they are only
listed as inputs to the lake.

### 2.2 Volumes [estimate]

- Equities/ETFs: ~5,000 symbols x 25 years x 252 days ≈ 32M rows of OHLCV+adjustment ≈ under 1 GB as zstd Parquet.
  Start with the universe our users hold plus S&P 500 history plus ~300 ETFs: ~1,500 symbols, ~200 MB.
- Crypto: ~500 Binance pairs x ~8 years daily ≈ 1.5M rows, tens of MB.
- FRED: ~200 series with vintages, tens of MB.
- Prediction markets: resolved-market table (~1-4M rows) + daily price per market (filtered to markets with real
  volume, maybe 100-300k markets x avg 60 days) ≈ 10-20M rows, 1-3 GB.
- Embeddings: 500k market texts x 384 dims x f16 ≈ 0.4 GB.
Total working set: **2-5 GB**. Fits on a laptop, in DuckDB, in a Modal Volume and in one HF dataset repo.

### 2.3 Storage format and layout

- **Parquet (zstd) + DuckDB 1.5.x/2.0 for SQL + Polars 2.x for feature pipelines.** DuckDB 2.0 (LTS) came out
  2026-10-21; Polars 2.0 (2026-10-06) streams `collect()` by default [3rd]. Pin versions in `pyproject.toml`.
- Layout (append-only, partitioned by ingestion date so a re-download never overwrites history):
  ```
  lake/raw/{source}/{dataset}/ingest_date=YYYY-MM-DD/part-*.parquet   # exactly what the API returned
  lake/clean/{table}/...                                               # typed, deduped, with as_of
  lake/features/{feature_set}@{version}/...                            # model inputs, keyed (entity, date, as_of)
  lake/labels/{task}@{version}/...
  ```
- Every clean row has `event_time` (what the value is about) and `as_of` (first moment we could have known it). Feature
  joins are **as-of joins** (`ASOF JOIN` in DuckDB, `join_asof` in Polars): for a decision at time t only rows with
  `as_of <= t` are visible.
- Source of truth: a **private HF dataset repo** (versioned by git commit, `huggingface_hub` / `datasets` load
  Parquet directly). Working copy: a Modal Volume for jobs, local files for development. Storage cost is negligible
  (private storage lists at 18 USD/TB/month, so 5 GB ≈ 0.09 USD/month) [docs].

### 2.4 Refresh cadence

| Data | Cadence | Where |
|---|---|---|
| Daily bars (Yahoo, Binance archive), FRED | nightly after US close (e.g. 22:30 UTC) and once at 01:00 UTC for Binance's previous day | Modal cron |
| Prediction-market resolutions + daily prices | nightly; live prices stay in the app's Redis path (15-60 s TTL) | Modal cron |
| GDELT counts per factor | daily aggregate (no need for 15-min updates at our horizons) | Modal cron |
| Feature recompute + model scoring (vol, calibration params, impact priors) | nightly | Modal cron, outputs pushed to the backend as small JSON/binary artifacts |
| Retraining | weekly (calibration, vol residual), monthly (impact, matching) or when monitoring fires | Modal, on demand |

### 2.5 Point-in-time correctness and survivorship bias (checklist)

1. **Adjusted prices change retroactively** (splits, dividends). Store raw close plus adjustment factors with
   `as_of`; compute returns from raw + factors known at t.
2. **Macro revisions:** use ALFRED vintages (`realtime_start = realtime_end = t`) or `output_type=4` (first release);
   never today's revised CPI for a 2022 decision.
3. **Delisted stocks:** build the equity universe from point-in-time S&P 500 membership (fja05680), keep delisted
   tickers (suffix like `AAMRQ-201312`), and accept that free sources may lack their prices: record coverage gaps,
   do not silently drop them.
4. **Dead coins:** the crypto universe at date t = coins that traded at t; keep pairs Binance later delisted.
5. **Prediction-market survivorship:** markets that were voided, merged or deleted disappear from listings; the
   on-chain datasets keep them. Kalshi moves settled markets into `/historical/*` after a moving cutoff (~2 months), so
   ingest both endpoints [docs/3rd].
6. **Resolution leakage:** fields like `closed`, `outcome_prices`, final volume and "resolved_at" are future information.
   Features for a market at t use only its price/volume/spread history up to t.
7. **Event dates:** use the scheduled date known in advance (FOMC calendar), not the date a news article was written.
8. **LLM labels leak too:** an LLM labelling "will X happen by June 2025?" may know the answer. Ask it only about
   relevance/category/polarity (not outcomes), and strip resolution text before labelling.

---

## 3. Inference in Rust and WASM

### 3.1 Options compared

| Option | What it is | Server (PyO3) | Browser (wasm32-unknown-unknown) | Verdict |
|---|---|---|---|---|
| **Hand-written tree evaluator** in `engine/` | parse a LightGBM model once (in Python) into flat arrays, ~150 lines of Rust to evaluate | yes | yes, no new deps | **recommended for all tree models** |
| `bosk` 0.1 | pure-Rust LightGBM text-model inference, zero deps [3rd] | yes | probably (pure Rust), untested | young; a reference implementation to compare against |
| `xgboost-ars` | pure-Rust XGBoost JSON inference + TreeSHAP; binary:logistic only, no categorical [3rd] | yes | probably | only if we pick XGBoost |
| `gbdt` (MesaTEE gbdt-rs) | Rust GBDT, loads XGBoost 0.81/0.82 models [3rd] | yes | yes | stale |
| `lightgbm3` | FFI bindings to C++ LightGBM [3rd] | yes | no | defeats the purpose |
| `lleaves` 1.4 | compiles a LightGBM model to native code via LLVM; ≥10x faster than LightGBM predict, 9.6 µs single-row vs 52 µs (LightGBM) and 28 µs (Treelite) [docs] | Python-side speed-up only | no | only if a model stays in Python |
| Treelite 4.7 / TL2cgen 1.0 | model -> C source -> compiled library [paper/docs] | yes (via C) | only with a C-to-WASM toolchain | adds a C build step, not worth it |
| `ort` 2.0.0-rc.14 (ONNX Runtime 1.24+) | full ONNX Runtime bindings; WASM only through experimental "alternative backends" (`ort-web`, `ort-tract`, `ort-candle`) [docs] | yes, good for transformers | not for us | **use on the server for cross-encoder/embeddings** (or use fastembed, which wraps it) |
| `tract` 0.23.x (sonos) | pure-Rust ONNX/NNEF inference, WASM in CI, implements ONNX-ML TreeEnsembleClassifier/Regressor (the older ops; the opset-5 `TreeEnsemble` op is unconfirmed) [docs/3rd] | yes | yes | fallback if we need a small ONNX net in the browser; adds binary size |
| `candle` 0.11.0 (HF) | Rust tensor framework, BERT examples, WASM demos [docs] | yes | yes | only if we ever want embeddings in the browser (we do not) |
| `fastembed` 7.5.0 (Rust) | embeddings + rerankers (bge-small default, bge-reranker-base, Qwen3-Reranker) on top of `ort` [docs] | yes | no | **server-side embeddings + rerank in Rust** |
| `linfa` 0.8.1, `smartcore` | Rust training libraries (scikit-learn-like) [docs] | yes | yes | not needed: we train in Python |

### 3.2 Recommended design: a "model pack" module in the engine

- Training (Python, LightGBM) writes an artifact `{name}@{version}.json` (or a compact binary) with:
  `feature_names`, `feature_schema_hash`, `objective`, `base_score`, and per tree the arrays `split_feature: [u16]`,
  `threshold: [f64]`, `default_left: [bool]`, `left_child: [i32]`, `right_child: [i32]`, `leaf_value: [f64]`
  (LightGBM convention: a negative child index `~k` points to leaf k), plus the conformal state and the training
  metadata (data range, metrics, git commit). Keep categorical features integer-encoded as numeric so the evaluator
  needs no category-set logic.
- Rust (`engine/src/models.rs`, no new dependencies, `serde` already present behind the `wasm` feature):
  ```rust
  pub struct Tree { feat: Vec<u16>, thr: Vec<f64>, dleft: Vec<bool>, left: Vec<i32>, right: Vec<i32>, leaf: Vec<f64> }
  impl Tree {
      fn eval(&self, x: &[f64]) -> f64 {
          let mut n = 0i32;
          loop {
              let i = n as usize;
              let v = x[self.feat[i] as usize];
              let go_left = if v.is_nan() { self.dleft[i] } else { v <= self.thr[i] };
              n = if go_left { self.left[i] } else { self.right[i] };
              if n < 0 { return self.leaf[(!n) as usize]; }
          }
      }
  }
  // raw = base + sum(tree.eval(x)); then link (identity / sigmoid) and the conformal offset
  ```
  (Check LightGBM's exact missing-value semantics: `missing_type` None/Zero/NaN per split is encoded in
  `decision_type`; the exporter must translate it, and the parity test catches mistakes.)
- Expose one PyO3 function and one wasm-bindgen function (`predict(model_id, rows)`), and ship model packs to the
  browser inside or next to `GET /risk/model` only for the few models a what-if needs.
- Sizes and speed [estimate]: 300 trees x 31 leaves ≈ 9k internal nodes + 9.3k leaves ≈ 150-250 KB as JSON, ~100 KB
  binary, 20-40 KB after gzip with f32 leaves. One prediction walks ~300 x 5-8 nodes ≈ 2k comparisons: a few
  microseconds natively, perhaps 2-3x that in WASM. Negligible next to the 9 ms simulation. The evaluator code adds a
  few KB to the 204 KB `.wasm`.
- Simple models (logistic calibration, Log-HAR coefficients, isotonic maps as lookup tables, ACI state) are a handful of
  numbers: ship them as JSON fields, evaluate inline. Many "models" in this project will be this simple.
- Text models (bge-small, cross-encoder) run **server-side only**: either keep Python (`fastembed` Python or
  sentence-transformers + ONNX) or move to Rust with `fastembed` 7.5 / `ort`. Expected cost on CPU: one bge-small
  query embedding in a few ms; scoring 50 candidates with a MiniLM-size cross-encoder in tens of ms [estimate];
  measure before promising.

### 3.3 Parity tests (Python training == Rust inference)

- `engine/tests/test_model_parity.py`: load the artifact, score 10k rows (real feature rows from the lake plus edge
  cases: NaN, values exactly on thresholds, out-of-range) with `booster.predict(X, raw_score=True)` and with the Rust
  function (PyO3) and the WASM build (via the existing `wasm_run.mjs` harness). Require `|diff| <= 1e-12` on raw
  scores (both sides use f64 thresholds; LightGBM's text model stores thresholds as doubles).
- If XGBoost is ever used: it compares features as **float32**; cast inputs to f32 before comparing or parity breaks
  on values near thresholds.
- Add a **feature-schema hash** to every artifact; the Rust loader refuses a model whose hash differs from the feature
  builder's, so a renamed or reordered feature can never silently shift predictions.
- Golden files: keep 100 rows + expected outputs per model in the repo, so CI catches drift without training.

---

## 4. Training and compute plan (Modal + Hugging Face credits)

### 4.1 Current prices (read today)

Modal [docs, modal.com/pricing, fetched 2026-12-06]: CPU 0.0000131 USD per physical core-second (= 2 vCPU) ≈
**0.047 USD/core-hour**; memory 0.00000222 USD per GiB-second ≈ **0.008 USD/GiB-hour**; GPUs per hour: **T4 0.54,
L4 0.74, A10 0.99, L40S 1.99, A100-40GB 2.19, A100-80GB 2.69, H100 4.29**. Non-preemptible execution costs 3x; picking
a region costs 1.15-1.75x. Starter plan includes 30 USD/month of free compute (Team 100 USD), on top of the user's
credit. Schedules: `@app.function(schedule=modal.Cron("30 22 * * 1-5", timezone="UTC"))`; `modal.Period` resets on
redeploy, `Cron` does not; schedules cannot be paused, only removed by redeploying [docs].

Hugging Face [docs, huggingface.co/pricing, fetched 2026-12-06]: PRO 9 USD/month; storage 12 USD/TB/month public, 18
private; Spaces/Jobs hardware per hour: cpu-basic free, **t4-small 0.40, l4 0.80, a10g-small 1.00, a100-large 2.50**;
Inference Endpoints from 0.03/h CPU, T4 0.50/h, L4 0.80/h, billed while running (a 24/7 T4 is ~365 USD/month: do not
use endpoints, we serve in Rust). Jobs: `hf jobs uv run --flavor l4 script.py`, scheduled with
`hf jobs scheduled uv run @daily ...`; billed per second; the requirement is a positive credit balance (older material
said PRO-only) [docs].

### 4.2 What needs a GPU

| Job | Hardware | Size | Cost per run [estimate] |
|---|---|---|---|
| Nightly ingest (bars, FRED, markets, GDELT counts) | 1 core, 2 GiB, ~15 min | network-bound | ~0.02 USD, ~0.5 USD/month |
| Nightly features + scoring (vol for ~2k assets, calibration params, impact priors) | 4 cores, 8 GiB, ~20 min | CPU | ~0.08 USD, ~2.5 USD/month |
| Walk-forward backtest of one model family (20 folds x 50 configs, LightGBM on ≤1M rows) | 16 cores, 32 GiB, ~5 container-hours, fanned out over 20 containers (~15 min wall) | CPU | **3-6 USD** |
| Weekly retrain of shipped tree models | 8 cores, 16 GiB, ~10 min | CPU | ~0.1 USD |
| Embed 500k market texts with bge-small | T4 or L4, ~10-20 min | GPU (CPU also works overnight) | **0.2-0.5 USD** |
| Fine-tune a MiniLM / bge-reranker-base cross-encoder on 30-100k labelled pairs, 2-3 epochs | L4 or A10, 1-3 h | GPU | **1-3 USD** |
| SetFit / logistic category classifier | T4 minutes, or CPU | either | <0.5 USD |
| Foundation-model bake-off (TTM, Chronos-Bolt-small, TimesFM-2.5, Toto 2.0-small, Moirai-2.0; ~500 series x 250 rolling origins x 3 horizons) | L4/A10, ~3-6 h per model, TTM on CPU | GPU | **15-30 USD total** |
| LLM labelling (20-50k pairs) | provider API, not Modal | batch API | check current provider pricing; batch mode is discounted |

### 4.3 Budget split

- **Modal (200 USD credit + 30 USD/month free on Starter):** all scheduled pipelines and CPU backtests. Realistic first
  two months: 2-3 USD/month of nightly jobs, ~20-40 USD of backtests/searches, ~5 USD of embeddings/reranker,
  ~15-30 USD for the bake-off => **~40-70 USD**, leaving ~130+ USD reserve.
- **HF (150 USD credit):** private dataset repo for the lake snapshots and private model repos for artifacts (pennies
  of storage), optional PRO (9 USD/month) for higher quotas and ZeroGPU, HF Jobs as an alternative GPU (T4 0.40/h is
  slightly cheaper than Modal's 0.54/h) for the bake-off or reranker fine-tune, a Space for an internal model
  dashboard. Expected spend **20-40 USD**.
- Guardrails: every Modal function sets `cpu=` and `memory=` explicitly, a `timeout`, and runs preemptible; one budget
  check script reads the live bill before big jobs.

### 4.4 HF Hub as the registry

- `sidereon/lake` (private dataset): Parquet snapshots, tagged per week (`git tag lake-2026w50`).
- `sidereon/models-{task}` (private model repos): `model.json` (Rust pack), `model.txt` (LightGBM native), `metrics.json`,
  `MODEL_CARD.md`, `feature_schema.json`, conformal state. A release = a git tag; the backend pins a tag.
- Deploy path: nightly job trains/scores -> pushes to HF -> backend pulls the pinned tag at startup (or on a webhook)
  -> engine loads the pack. Rollback = repin the previous tag.

---

## 5. Evaluation and MLOps

### 5.1 One walk-forward harness for all models

- Expanding (or rolling) training window, test block of one month, step one month, from ~2019 (prediction markets:
  from 2022-11) to the latest month; the **last 6 months are a locked holdout** used once per release.
- Purge training rows whose label window overlaps the test block; embargo = the label horizon (e.g. 30 trading days
  for a 30-day vol label) [AFML ch. 7].
- Cross-sectional tasks (calibration across markets, matching) also split **by event group**, so two markets about
  the same FOMC meeting never sit on both sides of a split.
- The harness records for each run: data snapshot tag, feature schema hash, config, seed, metrics per fold and segment,
  and the running count of configurations tried for that task.
- Baselines are built in and always reported: today's heuristic (the champion), plus the trivial one (market price
  as probability; EWMA vol; BM25-only ranking; factor-prior Delta).

### 5.2 Metrics per model type

| Model output | Primary metric | Diagnostics |
|---|---|---|
| Probabilities (calibrated market prob., relevance yes/no, category) | **Brier score** and **log loss** | ECE with equal-mass bins + reliability diagram, Murphy decomposition (reliability/resolution), per time-to-resolution bucket |
| Variance / vol forecasts | **QLIKE** (robust to noisy vol proxies, Patton 2011) | MSE on log vol, Mincer-Zarnowitz regression |
| Quantiles / intervals (Delta range, vol band) | **pinball loss** per quantile, **interval coverage and width** | coverage by segment and over time (rolling 60 days) |
| Full distributions (simulated portfolio P&L) | **CRPS** (`scoringrules`: `crps_ensemble` on the simulated paths, closed forms for t/normal) | PIT histogram |
| VaR / ES | **Kupiec POF** (unconditional coverage) + **Christoffersen** independence test | hit sequence plots; ES backtest |
| Ranking (market matching) | **NDCG@10** on human-audited labels | Recall@50 of the retrieval stage, MRR, "obviously wrong link in top 3" rate |
| Event impact Delta | Spearman rank correlation with realised event-window returns, sign accuracy, pinball on magnitude | calibration of the stated range |

Comparing two models: paired per-forecast loss differences with a **Diebold-Mariano** test using HAC errors (or a
block bootstrap, block = label horizon); for several challengers at once, a **Model Confidence Set** or Hansen's SPA
test (both are what the TSFM papers above use).

### 5.3 Model cards

One `MODEL_CARD.md` per artifact: purpose and where it shows in the UI; training data range and snapshot tag; features;
metrics vs champion and vs trivial baseline per segment (asset class, horizon, market category) with confidence
intervals; number of configurations tried; known failure modes; conformal coverage achieved; owner and retrain
schedule. Short, generated mostly by the harness.

### 5.4 Champion / challenger and monitoring

- The live model is the **champion**; every new model runs as a **challenger in shadow** (scored nightly, logged, not
  shown) for at least 2-4 weeks before promotion, in addition to its backtest.
- Nightly monitoring job writes a small report:
  - input drift: population stability index / KS per feature vs the training window (flag PSI > 0.2);
  - output drift: distribution of predictions (e.g. share of markets moved > 5 points by calibration);
  - realised performance as labels arrive (resolved markets, realised vol): rolling Brier/QLIKE/coverage for champion
    and challengers side by side;
  - conformal coverage alarms (rolling 90% band coverage outside 85-95%).
- Fallback: every model has a "kill switch" config value that reverts to the heuristic it replaced, with no deploy.

### 5.5 Ship rule (when a fitted model replaces a heuristic)

A model ships only if, on the walk-forward folds **and** the locked holdout:
1. its primary metric beats the current champion with a paired test (one-sided p < 0.05 or a DM statistic of the
   right sign beyond 2), and
2. it is not significantly worse in any major segment (equity vs crypto, short vs long horizon, market category), and
3. its intervals keep nominal coverage (after conformal), and
4. parity tests pass and the artifact has a model card.
Report the number of configurations tried next to the result. If a model is "better" only after many tries, rerun it
on the next month of fresh data before shipping.

---

## 6. Phased build plan

Order chosen for the biggest user-visible gain per week: matching quality is the most visible failure (a wrong link
looks silly and today costs an LLM call), calibration and vol bands change numbers on every screen, impact is harder
and comes after the infrastructure is proven.

**Week 1: foundations (no user-visible change yet)**
- Lake: ingest Yahoo daily for holdings universe + S&P 500 point-in-time + ~300 ETFs, Binance archive top ~200 pairs,
  FRED/ALFRED ~50 series, Polymarket/Kalshi resolved markets (from the HF datasets + Kalshi `/historical`), FOMC/BLS
  calendars. Parquet + DuckDB, `as_of` everywhere, pushed to a private HF dataset. Modal cron for nightly refresh.
- Harness: walk-forward splitter with purge/embargo, metric library (`scoringrules`, sklearn), baseline scoreboard for
  today's heuristics (this alone tells us where we are weakest).
- Engine: `models.rs` tree evaluator + PyO3/wasm bindings + parity test on a toy LightGBM model.
- Cost: ~5 USD.

**Week 2: matching distillation + market calibration (first ship)**
- LLM-label 20-50k (holding, market) pairs offline; audit 300-500 by hand; train LightGBM LambdaRank over existing
  features + local bge-small cosine (fastembed). Ship when NDCG@10 beats the current RRF+LLM pipeline on the audited
  set; the LLM rerank becomes optional. Category classifier (logistic on bge-small embeddings or SetFit) from the
  same labels.
- Calibration: logistic on logit(price) + time to resolution + liquidity, LightGBM as challenger, evaluated by Brier/ECE
  per time bucket on resolved markets (method details: calibration file). Ship as a few coefficients evaluated in Rust
  and WASM.
- Cost: ~5-10 USD compute + LLM labelling.

**Week 3: volatility forecasts with honest bands**
- Champion from the risk-model work (Log-HAR / EWMA / GARCH); challenger = LightGBM on the Log-HAR residual with extra
  predictors (VIX/implied vol where free, macro, market-implied event probabilities). ACI/FACI conformal bands on vol and
  on portfolio VaR; UI shows realised coverage. Kupiec/Christoffersen tests in the scoreboard.
- Cost: ~5-10 USD.

**Week 4: event-impact regression**
- Labels: asset returns in windows around resolutions and around large probability jumps of resolved markets (event
  study; design in the impact file). Quantile LightGBM for Delta magnitude, conditioned on factor, category, asset
  factor beta, vol, days to resolution; shrink toward the factor prior; conformal range. Optional: fine-tuned
  cross-encoder for matching as a challenger to the week-2 ranker.
- Cost: ~10 USD.

**Week 5: foundation-model bake-off and MLOps**
- One-off TSFM bake-off on vol (TTM, Chronos-Bolt-small, TimesFM-2.5, Toto 2.0-small; plus TTM+Log-HAR average) under
  the ship rule; most likely outcome per the literature: no ship or a small ensemble gain.
- Champion/challenger shadow scoring, drift report, model cards, kill switches, HF tag pinning.
- Cost: ~20-30 USD.

**Week 6+: harden and iterate**
- Retrain cadence, more assets, MLP challengers where trees lose, EmbeddingGemma challenger for retrieval, Rust-side
  embeddings via fastembed-rs if Python serving becomes a bottleneck.

---

## Sources

Model families and evidence
- Grinsztajn, Oyallon, Varoquaux, "Why do tree-based models still outperform deep learning on typical tabular data?", NeurIPS 2022 D&B: https://proceedings.neurips.cc/paper_files/paper/2022/file/0378c7692da36807bdec87ab043cdadc-Paper-Datasets_and_Benchmarks.pdf
- Erickson et al., "TabArena: A Living Benchmark for Machine Learning on Tabular Data", NeurIPS 2025: https://arxiv.org/html/2506.16791.pdf , https://papers.neurips.cc/paper_files/paper/2025/file/1697e3fb412da11dc9488249f9e7bbc9-Paper-Datasets_and_Benchmarks_Track.pdf
- TabArena 2026 leaderboard summary (secondary): https://www.codesota.com/tasks/tabular-ml
- TabPFN-2.5: https://arxiv.org/pdf/2511.08667
- Gu, Kelly, Xiu, "Empirical Asset Pricing via Machine Learning", RFS 2020: https://dachxiu.chicagobooth.edu/download/ML.pdf
- Christensen, Siggaard, Veliyev, "A machine learning approach to volatility forecasting", J. Financial Econometrics 2023: https://pure.au.dk/ws/files/208284743/rp21_03.pdf , https://arxiv.org/pdf/2601.13014
- Duan et al., "NGBoost: Natural Gradient Boosting for Probabilistic Prediction": https://arxiv.org/pdf/1910.03225
- Distributional GBDT comparison (insurance): https://arxiv.org/html/2412.14916v1
- NGBoost vs LightGBM quantile (clinical): https://pmc.ncbi.nlm.nih.gov/articles/PMC13699731/
- Gibbs & Candès, "Adaptive Conformal Inference Under Distribution Shift", NeurIPS 2021: https://proceedings.neurips.cc/paper/2021/file/0d441de75945e5acbc865406fc9a2559-Paper.pdf
- Gibbs & Candès, FACI, "Conformal Inference for Online Prediction with Arbitrary Distribution Shifts": https://arxiv.org/pdf/2208.08401
- Fantazzini, "Adaptive Conformal Inference for Computing Market Risk Measures: 4,000 crypto-assets": https://mpra.ub.uni-muenchen.de/121214/1/MPRA_paper_121214.pdf
- Conformal portfolio VaR: https://arxiv.org/pdf/2602.03903
- MAPIE time series (ACI, EnbPI): https://mapie.readthedocs.io/en/stable/api/regression/ , https://mapie.readthedocs.io/en/stable/generated/regression/3-scientific-articles/plot_zaffran2022_comparison/
- scoringrules (CRPS etc.): https://scoringrules.readthedocs.io/en/latest/

Time-series foundation models
- Chronos-2: https://arxiv.org/pdf/2510.15821
- Moirai 2.0: https://arxiv.org/html/2511.11698v3
- Toto 2.0: https://arxiv.org/pdf/2605.20119
- Morpheus-2.0 (GIFT-Eval table incl. TimesFM-3): https://arxiv.org/pdf/2610.24321
- Horizon-split GIFT-Eval analysis: https://arxiv.org/pdf/2610.26251
- Leaderboard notes (GitHub issue): https://github.com/microprediction/skaters/issues/329
- Brini, "Forecasting Realized Volatility with Time Series Foundation Models": https://arxiv.org/abs/2607.05291
- Goel et al., "Foundation Time-Series AI Model for Realized Volatility Forecasting": https://arxiv.org/abs/2505.11163
- Noguer i Alonso & Franklin, "Pretrained Time-Series Foundation Models for Financial Return Forecasting": https://arxiv.org/html/2606.27100
- Upadhyay, "Do Time-Series Foundation Models Forecast Index-Futures Returns?": https://arxiv.org/abs/2611.12141
- Kronos: https://arxiv.org/pdf/2508.02739
- Rahimikia, "Re(Visiting) Time Series Foundation Models in Finance": http://wp.lancs.ac.uk/fofi2026/files/2026/03/FoFI-2026-020-Eghbal-Rahimikia.pdf

Text models and distillation
- fastembed (Rust) docs: https://docs.rs/fastembed , https://lib.rs/crates/fastembed , https://codeberg.org/anush/fastembed-rs
- EmbeddingGemma: https://arxiv.org/pdf/2509.20354
- Small embedding model overview (secondary): https://www.premai.io/blog/best-embedding-models-for-rag-2026-ranked-by-mteb-score-cost-and-self-hosting/
- Training rerankers with Sentence Transformers: https://huggingface.co/blog/train-reranker , https://github.com/huggingface/sentence-transformers/blob/main/docs/cross_encoder/training_overview.md
- SetFit (Tunstall et al.): https://github.com/huggingface/setfit , https://www.alphaxiv.org/abs/2209.11055
- Knowledge distillation in automated annotation: https://arxiv.org/pdf/2406.17633
- Bucher & Martini, fine-tuned small models vs zero-shot LLMs: https://arxiv.org/abs/2406.08660
- Weak labelling with LLMs: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5901673
- Candle BERT/WASM: https://github.com/huggingface/candle

Backtest overfitting
- Bailey & López de Prado, "The Deflated Sharpe Ratio": https://www.researchgate.net/publication/324663771_The_Deflated_Sharpe_Ratio_Correcting_for_Selection_Bias_Backtest_Overfitting_and_Non-Normality
- Bailey, Borwein, López de Prado, Zhu, "The Probability of Backtest Overfitting": https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf
- López de Prado, *Advances in Financial Machine Learning* (Wiley, 2018), ch. 7 (purged k-fold, embargo): book, not fetched.
- Patton (2011) QLIKE, Kupiec (1995), Christoffersen (1998), Diebold-Mariano (1995), Hansen SPA (2005): standard references, not re-fetched today.

Data
- Repo research on price endpoints (Yahoo, Stooq broken, CoinGecko): docs/research/02-data-and-integrations.md, section 7
- Tiingo limits (secondary): https://algodataindex.com/vendors/tiingo/ , https://tradingtoolsdirectory.com/tools/tiingo/
- Binance public data: https://github.com/binance/binance-public-data
- FRED/ALFRED point-in-time: https://open-familyoffice.com/research/literature/fred-api-point-in-time.html , https://hyperresearch.ai/guides/fred-api-python
- GDELT: https://gdeltproject.org/data.html , https://blog.gdeltproject.org/gdelt-2-0-our-global-world-in-realtime/
- Kalshi historical data: https://docs.kalshi.com/getting_started/historical_data , https://blog.predictefy.com/kalshi-historical-data
- Polymarket datasets on HF: https://huggingface.co/datasets/SII-WANGZJ/Polymarket_data , https://arxiv.org/html/2606.04217v1
- Point-in-time S&P 500 membership: https://github.com/fja05680/sp500 , https://github.com/endthestart/pitconstituents
- DuckDB 1.5 / 2.0: https://duckdb.org/2026/03/09/announcing-duckdb-150 , https://endoflife.date/duckdb
- Polars 2.0 / DuckDB benchmark (secondary): https://www.danilchenko.dev/posts/duckdb-vs-polars/

Inference
- lleaves: https://github.com/siboehm/lleaves , https://siboehm.com/articles/21/lleaves
- TreeWalker benchmark (lleaves 1.4.1, treelite 4.7.2, tl2cgen 1.0.0): https://arxiv.org/pdf/2610.03939
- tract: https://github.com/sonos/tract , https://github.com/sonos/tract/blob/main/CHANGELOG.md , ONNX-ML ops: https://github.com/tracel-ai/burn-onnx/issues/162
- ort: https://ort.pyke.io/ , https://ort.pyke.io/backends , https://github.com/pykeio/ort
- Pure-Rust GBDT crates: https://crates.io/keywords/lightgbm , https://codeberg.org/atomdrift/xgboost-ars , https://lib.rs/crates/gbdt
- candle-core 0.11.0: https://docs.rs/crate/candle-core/latest ; linfa 0.8.1: https://github.com/rust-ml/linfa/releases
- LightGBM 4.7 / XGBoost 3.4.1 / CatBoost 1.2.10 versions (secondary): https://pythondatabench.com/article/gradient-boosting-python-xgboost-lightgbm-catboost-2026

Compute
- Modal pricing (fetched 2026-12-06): https://modal.com/pricing ; schedules: https://modal.com/docs/guide/cron
- Hugging Face pricing (fetched 2026-12-06): https://huggingface.co/pricing
- HF Jobs and scheduled Jobs: https://huggingface.co/docs/huggingface_hub/en/guides/jobs , https://huggingface.co/docs/hub/jobs-schedule
