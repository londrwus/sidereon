# Quant 01: Models fitted on resolved prediction markets

Research date: 2026-12-06. Builds on `docs/research/03-methodology.md` (sections 1 and 3) and does not repeat it.
Same tags as doc 03: **[paper]** peer-reviewed or official working paper, **[preprint]** arXiv/SSRN, **[blog]** public
analysis with methods (GitHub repos included), **[unverified]** secondary page not checked against the primary source,
**[estimate]** our own number.

What this doc covers: where to get resolved prediction-market histories, and which models to fit on them so that four
hand-set parts of the current code become fitted, tested parts:

| Today (code) | Hand-set rule | Fitted replacement (this doc) |
|---|---|---|
| `backend/app/providers/markets/base.py` `horizon_beta`, `adjust_probability` | `logit q = b(h)·logit p`, b = 1.00 to 1.25 by horizon, +0.05 politics | feature-dependent logit-linear recalibration with hierarchical shrinkage (section 2) |
| `base.py` `kappa`, `confidence` | κ from volume, spread and horizon heuristics | κ split into (a) calibration-parameter uncertainty and (b) a fitted price-path model (sections 2.8, 3) |
| `backend/app/services/risk.py:626`, `engine/src/whatif.rs` | late events: `d = D·sqrt(T/τ)` | fitted information-arrival curve per category, with a separate hazard model for "by date" markets (section 3) |
| `risk.py:64` `EVENT_CORR = 0.25`, `engine/src/sim.rs` one-factor copula | one scalar for all event pairs | block/factor correlation fitted on normalised probability co-moves (section 3.6) |
| `backend/app/services/impact.py` prior + LLM blend | factor priors, price-level formula, LLM | empirical-Bayes Delta: per-event prediction-market event study, pooled by event category x factor (section 4) |

---

## TL;DR

1. **Licences decide what we can fit on, before statistics does.** Kalshi's Data Terms of Use allow personal,
   non-commercial use only and expressly forbid machine-learning use; its Developer Agreement limits API use to the
   member's own trading. Polymarket's Terms of Use (eff. 2026-08-11, §4.2) forbid scraping and redistribution "unless
   otherwise agreed to in writing". Manifold's free dumps are non-commercial; Metaculus restricts resolutions and forbids
   AI/ML use without permission. **Get written permission (or legal sign-off on using public Polygon chain data) before
   training production models.** Until then, use published coefficients as priors (section 2.1) and fit only for
   internal research. [unverified: clause summaries from GitHub issues and third-party guides; read the originals]
2. **Biggest free datasets:** Jon Becker's `prediction-market-analysis` dump (36 GiB zstd Parquet; Kalshi 7.68M markets
   and 72.1M trades Jun 2021-Nov 2025, 87.9% of Kalshi markets never traded; Polymarket markets + trades + blocks), the
   SII Polymarket dataset on Hugging Face (about 107 GB, 1.1B trade records, 268k+ markets, pre-2026), Polymarket's
   `prices-history` (1-minute history still served for 2024 markets if you query bounded windows) and Kalshi's
   `/historical/*` endpoints (settled markets back to 2021, unauthenticated for public data).
3. **Calibration:** fit `logit q = a(x) + b(x)·logit p` with b and a driven by horizon, category, venue, prior-week
   volume, spread and multi-outcome features, random effects by category x horizon, all shrunk toward identity (a = 0,
   b = 1). The best large study (Le 2026, 429k contracts) finds the universal horizon slope rising from 0.99 (under 1 h)
   to 1.32 (over 1 month), politics at 1.5-1.8 beyond 6 h, and weather/entertainment *below* 1 at short horizons. But
   out of sample the Brier gain of a single global slope was about zero (Korolevalab), so **only ship cells whose
   out-of-sample log-loss gain has an event-clustered CI below zero.** Use CORP's miscalibration term (MCB) on the test
   set as the ceiling on what any recalibration can gain.
4. **Second-order uncertainty (κ) cannot be learned from outcomes**: drawing `P ~ Beta(qκ, (1-q)κ)` then `X ~ Bern(P)`
   gives `X ~ Bern(q)` for any κ. So κ should be (a) the parameter uncertainty of the fitted recalibration and (b) the
   fitted distribution of the *future price* at the user's horizon, which is identifiable from price paths.
5. **Probability dynamics:** the best large test (Xi, Moallemi, Pai & Wang 2026, 41,348 Kalshi contracts, hourly)
   finds the conditional variance `Var(dp) ≈ c·[p(1-p)/τ + K·sqrt(V)·s²/4]·dt` (a Wright-Fisher "deadline resolution"
   term plus a Glosten-Milgrom spread term), beating Archak-Ipeirotis and GARCH. The `p(1-p)/τ` term is exactly the
   linear-information-arrival assumption already in the code. **Fit one exponent per category** (information-arrival
   curve `F(T) = 1-(1-T/τ)^c`) and model **"by date" markets with a hazard**, not a diffusion.
6. **Event correlation:** normalise each market's probability changes by its model volatility, correlate the
   innovations (Archak & Ipeirotis), shrink to a block structure by factor, and feed the result to the Gaussian copula.
   Under a latent-Gaussian model the innovation correlation *is* the copula ρ.
7. **Event impact:** regress asset returns on **dp in probability units** (since `dE[R]/dp = Delta` exactly), with a
   lead and a lag, an instrument from the twin venue to undo attenuation, and a Roll-type noise correction. Add the
   resolution-jump regression `r = Delta·(X - p_pre)` for scheduled events (FOMC, CPI). Pool across events with a
   random-effects model in **factor space** (event category -> SPY, 2y/TLT, DXY, oil, gold, BTC, HYG moves), then map
   to holdings through shrunk betas. The 2016 election (predicted S&P -11% on a Trump win, realised +1.1% the next day)
   is the standing warning: keep wide intervals.
8. **Venues:** pool in log-odds with fitted weights; the fitted weight sum is the extremizing factor and should be close
   to the recalibration slope. Polymarket leads Kalshi hourly (coefficient 0.24 vs 0.02); same-day gaps average 2.4c with
   a 4.6-day half-life [blog]. Do **not** extremize for "many forecasters" reasons: market prices already aggregate.
   Never let an adjustment exceed what the order book would let someone profit from; hedge cost always uses executable
   prices.

---

## 1. Data: resolved markets with price paths

### 1.1 Sources

| Source | What you get | How | Size | Rate limits | Licence / terms |
|---|---|---|---|---|---|
| **Polymarket Gamma API** `https://gamma-api.polymarket.com/markets?closed=true&limit=500&offset=…` and `/events?closed=true` | market metadata: question, description, `outcomes`, final `outcomePrices`, `endDate`, `closedTime`, volume, tags, `negRisk`, CLOB token ids | REST, no key. `closed=false` is the default, so old markets look missing until you pass `closed=true` | about 2.37M markets through Sep 2026 counting all types [preprint: Fan et al. 2026]; a large share are automated crypto up/down markets | `/markets` 300 per 10 s, `/events` 500 per 10 s, global 15,000 per 10 s per IP [docs] | ToU §4.2: no robots, crawlers or scraping; no redistribution unless agreed in writing [unverified summary] |
| **Polymarket CLOB `prices-history`** `GET https://clob.polymarket.com/prices-history?market=<TOKEN_ID>&startTs=&endTs=&fidelity=<min>` | mid/last price path per outcome token | `market` must be the **CLOB token id** (a condition id silently returns `[]`). For resolved markets, `interval=max` with fidelity < 720 min returns empty; bounded `startTs/endTs` windows return 1-minute data even for 2024 markets (14-day windows accepted, 20-day rejected in one test). Batch: `POST /batch-prices-history` (max 20 token ids, snake_case params). Data API: `GET /v2/prices-history?token_id=&start=&end=&bucket_seconds=60` | one path per token; no sub-minute history | `/prices-history` 1,000 per 10 s; `/v2/prices-history` 200 per 10 s | as above |
| **Polymarket on-chain** (Polygon CTF Exchange `OrderFilled` events) | every fill: maker, taker, asset ids, amounts, fee, timestamp | Goldsky public subgraphs, e.g. `https://api.goldsky.com/api/public/project_cl6mb8i9h0003e201j6li0diw/subgraphs/orderbook-subgraph/0.0.1/gn` (also positions, activity, open-interest, pnl subgraphs); or your own Polygon RPC; or Dune SQL | 1.24B on-chain trades through Sep 2026 [preprint: Fan et al.] | public subgraphs return 429 under load [blog]; paid Goldsky Mirror (`polymarket.order_filled`) or Dune for bulk | public chain data; whether the ToU covers chain reads is a legal question |
| **Kalshi live + historical API** base `https://external-api.kalshi.com/trade-api/v2` | `GET /historical/cutoff` (boundary timestamps), `/historical/markets`, `/historical/markets/{ticker}`, `/historical/markets/{ticker}/candlesticks?start_ts=&end_ts=&period_interval=1|60|1440`, `/historical/trades`; newer markets via `/markets`, `/series/{s}/markets/{t}/candlesticks` | settled markets older than the cutoff are **only** in `/historical/*`; merge both tiers. Market objects carry `result`, `close_time`, `settlement` fields; candles carry OHLC of bid/ask/price and volume | archive back to the 2021 launch; 7.68M markets, 1.2M events, 72.1M trades Jun 2021-Nov 2025 (Becker count); **87.9% of markets never traded** [blog] | Basic tier 200 read tokens/s, most calls cost 10 -> about 20 reads/s; public unauthenticated calls have separate unpublished limits [blog] | Data ToU: personal non-commercial only, no scraping, **no ML/AI use**; Developer Agreement v1.1 §3.1: no caching/aggregating except for own trading; commercial data via licensed distributors (Stork, DoubleZero) [unverified summaries] |
| **Becker `prediction-market-analysis`** `https://github.com/jon-becker/prediction-market-analysis`, data `https://s3.jbecker.dev/data.tar.zst` | Parquet: `kalshi/markets`, `kalshi/trades`, `polymarket/markets`, `polymarket/trades`, `polymarket/blocks`; indexers to extend it (`make index`) | one download | **36 GiB compressed**; Kalshi Jun 2021-Nov 2025; Polymarket market snapshot about 408,863 records (Feb 2026) [preprint 2606.17503] | n/a | code MIT; the data inherits venue terms |
| **SII Polymarket dataset** `hf download SII-WANGZJ/Polymarket_data --repo-type dataset` (GitHub `SII-WANGZJ/Polymarket_data`) | trade-level, cleaned, "unified token perspective", user-level views | Hugging Face | about **107 GB, 1.1B records, 268k+ markets**, all history before 2026 | n/a | check card; a reported timestamp bug in `orderfilled.parquet` for fills after Apr 2026 [unverified] |
| **Kaggle** `ismetsemedov/polymarket-prediction-markets` | deduplicated events and markets (43,840 events, 100,795 markets, Jul 2022-Dec 2025, $8B volume) and a linked "Polymarket Historical Prices, 8.9M points" set | download | small | n/a | check card |
| Kaggle `sandeepkumarfromin/full-market-data-from-polymarket` | 3,385 markets with book, holders, 4-hourly price, trades | download | small | n/a | check card |
| **Hugging Face topic sets** | `sach0312/nhl-polymarket-trading` (2,191 closed NHL markets, 1-min paths); crypto up/down sets (`BrockMisner/polymarket-crypto-5m-15m`, `whodisidk/*`; one audit corrected 318 wrong winner fields) | download | small | n/a | MIT on some; verify outcomes |
| **Manifold** `https://docs.manifold.markets/data`; API `https://api.manifold.markets/v0` | play-money markets, bets, comments since Dec 2021 | free dumps: bets 967 MB, markets 87 MB, comments 127 MB, **last updated 2024-07-06** | small | n/a | free dumps **personal/non-commercial only**; ML training needs a paid licence |
| **Metaculus** `https://www.metaculus.com/api/` | forecasting-platform questions (not a market) | token required; since Mar 2026 default "Restricted" tokens get `null` for `resolution`, `resolution_criteria` and all aggregation history; Bot Benchmarking tier about 250 open + 250 resolved; full access by agreement | n/a | quotas | API terms forbid AI/ML use without written permission; commercial use needs agreement [unverified summary] |
| **PredictIt** `https://www.predictit.org/api/marketdata/all/` | current prices only; per-contract historical CSV downloads on the website; academic data by request (one research group got data about 6 weeks after request) | manual | US politics 2014+ | n/a | non-commercial |
| `k5cents/predelect` (GitHub) | saved hourly PredictIt election prices 2018-2022, some 2016 | download | small | n/a | check repo |

**Asset-price side** (for section 4): FRED (DGS2, DGS10, DTWEXBGS, DCOILWTICO; free), Binance public bulk klines
(`data.binance.vision`, minute bars), Stooq daily CSVs, yfinance (unofficial; Yahoo terms apply). For intraday US equity
data a free brokerage feed (Alpaca IEX) is enough for hourly windows.

### 1.2 Licence plan (needs a human decision)

- **Research now, production later.** Fitting a dozen calibration coefficients is "machine-learning use" under Kalshi's
  terms as summarised. Options: (1) written permission or a data licence (Kalshi distributes via partners; Polymarket
  "unless otherwise agreed in writing"); (2) legal opinion on using public Polygon chain data for Polymarket; (3) ship
  **published** coefficients from peer-reviewed/preprint tables as priors (section 2.1) and use the venue data only to
  *evaluate* in an internal research setting.
- Whatever we do, never redistribute raw data or per-market history to users; show only our model outputs.

### 1.3 Building the training table (where most mistakes happen)

**Snapshot design.** For each resolved binary market m (and each outcome of a categorical event), take the as-of state at
fixed horizons `h ∈ {1, 3, 7, 14, 30, 60, 90, 180, 365}` days **before the scheduled end date known at that time**,
skipping horizons before the market opened. Row = (m, h): features computed only from data at or before `t = end - h`,
label `Y ∈ {0,1}`.

**Leakage traps specific to prediction markets.**
1. **Early resolution.** "Will X happen by D?" markets close early when X happens. Measuring the horizon to the *actual*
   close (as several blog studies do, "one week before close") selects on the outcome: YES markets are seen "one week
   before" a date nobody knew in advance. Always measure τ to the scheduled deadline.
2. **Volume trap.** Total or lifetime volume floods in after the outcome is obvious (doc 03 §1.1). Use only volume and
   depth observed before t.
3. **Voids, 50-50 and disputed resolutions** (Polymarket UMA disputes, Kalshi "settled at fair value"): drop, or keep
   as a separate flag. Do not encode 0.5 as a label.
4. **Ladder and range explosion.** Kalshi lists many strikes per event (BTC ranges, CPI brackets, weather temperatures);
   Polymarket up/down markets run every 5-60 minutes. These dominate raw counts (most of the 7.68M Kalshi markets never
   traded). Weight rows so every **event** counts once: `w = 1 / (#markets in event × #snapshots of that market)`, and
   keep "automated crypto up/down" and "single-game sports" as separate categories or drop them, since we do not use
   them in portfolios. Cardozo & Rivero-Wildemauwe show the size and even sign of the favourite-longshot bias flips
   with the grouping (doc 03 §1.1), so the weighting choice must be fixed in advance.
5. **Timestamps.** Polymarket price paths derived from on-chain data in Le (2026) carried about 3 h of timestamp noise,
   so the two shortest horizon bins were dropped; Kalshi daily candles are stamped differently from Polymarket, and
   naive daily alignment creates a false lead-lag [blog: sjmagill01]. Align on UTC hour marks.
6. **Survivorship in the venue's own listing.** Live endpoints stop at the historical cutoff (Kalshi); Gamma hides closed
   markets by default. Merge both tiers and dedupe by id.
7. **Price at t.** Use the book mid (or last trade if the book is empty) at t; for histories without books, use the
   last trade before t and record `staleness = t - last_trade_ts` as a feature.

**Rough usable sizes** [estimate]: after removing never-traded, up/down and single-game sports markets, and requiring
≥ $1k prior-week volume, expect on the order of 10^5 resolved binary markets across both venues since 2021, i.e. about
0.5-1.5M (market, horizon) rows, but only a few tens of thousands of independent **events**. Le (2026) worked with
210,608 Kalshi and about 218,000 Polymarket contracts that had trades [preprint]; Walker (2026) used 188,509 resolved
Polymarket binary markets with 1.88M daily observations [thesis]. A logistic model on 1M rows trains in seconds on a
laptop.

**Crawl budget.** Polymarket: one bounded `prices-history` call per token at fidelity 60-720, about 400k tokens, at a
polite 10 req/s ≈ 11 h. Kalshi: one daily-candle call per traded market, about 200k markets at 20 req/s ≈ 3 h. Or skip
crawling and start from the Becker dump (trades -> hourly VWAP and last-price paths).

---

## 2. Calibration models fitted on resolved markets

### 2.1 What the evidence adds beyond doc 03

**Le (2026), "Decomposing Crowd Wisdom"** [preprint, arXiv 2602.19520]: Kalshi 64.7M trades on 210,608 binary
contracts (from Jul 2021) and Polymarket 288.7M trades on about 218k resolved contracts (from Mar 2023), cutoff
2025-12-31. Model `logit P(y=1) = a + b·logit(p)`, prices restricted to 5-95c, L2-regularised, fitted per cell of
6 domains x 9 horizon bins x 4 trade-size bins (216 cells). Pooled slopes b:

| Domain | 0-1h | 1-3h | 3-6h | 6-12h | 12-24h | 24-48h | 2d-1w | 1w-1mo | 1mo+ |
|---|---|---|---|---|---|---|---|---|---|
| Politics | 1.34 | 0.93 | 1.32 | 1.55 | 1.48 | 1.52 | 1.83 | 1.83 | 1.73 |
| Sports | 1.10 | 0.96 | 0.90 | 1.01 | 1.05 | 1.08 | 1.04 | 1.24 | 1.74 |
| Crypto | 0.99 | 1.01 | 1.07 | 1.01 | 1.01 | 1.21 | 1.12 | 1.09 | 1.36 |
| Finance | 0.96 | 1.07 | 1.03 | 0.97 | 0.98 | 0.82 | 1.07 | 1.42 | 1.20 |
| Weather | 0.69 | 0.84 | 0.73 | 0.87 | 0.91 | 0.97 | 1.20 | 1.20 | 1.37 |
| Entertainment | 0.81 | 1.02 | 1.00 | 0.92 | 0.89 | 0.84 | 1.07 | 1.11 | 0.96 |

Other findings that matter for model design:
- A decomposition `θ(d,τ,s) = μ(τ) + α_d + κ(s) + β_d(τ) + γ_d(s)` explains the grid well in-sample (R² 0.87; 10-fold CV
  0.70), but **leave-one-domain-out fails**: it describes the grid, it does not extrapolate to new categories. So a new
  category must fall back to the universal horizon curve, not borrow from a neighbour.
- Universal horizon component μ(τ): **0.99 (0-1 h) rising to 1.32 (over 1 month)**.
- Large trades in politics are *more* compressed (slope 1.74 for > 100 contracts vs 1.19 for single contracts), so
  "big money is smarter" does not hold there; trade size is a feature, not a quality weight.
- **Event-clustered standard errors are about 50x the naive Fisher errors.** Only 45.6% of cross-cell slope variance is
  structural; the rest is noise. Any per-cell table must be shrunk.
- Polymarket mean slopes: politics 1.45, sports 1.06, crypto 1.06. Isotonic map at a raw 0.75: politics 0.886, weather
  0.691. Politics ECE 0.117 vs ≤ 0.022 elsewhere.

**Out-of-sample value of recalibration is contested.** Korolevalab: a slope fitted early (1.12 at one week, 1.18 at one
month) and applied to 13,618 later markets changes Brier by -0.0001 [-0.0009, +0.0008] [blog]. Vultax (Zenodo, 6,776
markets, Jul-Sep 2026) reports a held-out Brier improvement from 0.0352 to 0.0319 (about 9.6%) [unverified: the record
did not load]. Walker (2026 senior thesis, 188,509 markets) reports Brier skill 0.398 [thesis]. Reading: a single global
slope adds almost nothing; the gain, if any, is in specific cells (politics, long horizons) and in the tails.

**Classic results to carry into priors.**
- Page & Clemen (2013, *Economic Journal* 123(568): 491-513): Intrade prices are well calibrated near expiry, and
  long-dated contracts show the favourite-longshot pattern [paper]. Matches μ(τ).
- Snowberg & Wolfers (2010, *JPE* 118(4): 723-746), "Explaining the favorite-long shot bias: is it risk-love or
  misperceptions?": racetrack evidence fits probability misperception (Prelec-type weighting) better than risk-love
  [paper]. This motivates a **logit-linear** (or Prelec `exp(-(-ln p)^α)`) form rather than an additive one.
- Rothschild (2009, *Public Opinion Quarterly* 73(5): 895-916) "debiases" Intrade prices with a probit-type
  transformation from Leigh, Wolfers & Zitzewitz and finds the debiased market beats debiased polls early in the cycle
  [paper]. The commonly quoted form `q = Φ(1.64·Φ⁻¹(p))` [unverified] is a probit-scale slope of 1.64, close to Le's
  politics slopes (a probit slope s corresponds to a logit slope of about s).
- Bürgi, Deng & Whelan (Kalshi, 300k+ contracts): bias present in every volume quintile and weakening in 2025 (doc 03).
  So **time** (calendar year) must be a feature or the fit must be re-estimated on a rolling window.

**Phase-0 prior table (no data licence needed)** [estimate]: replace the hand-set `horizon_beta` with a shrunk version of
Le's table: `b_prior(d, τ) = 1 + 0.5·(b_Le(d, τ) - 1)` for domains we map (politics, crypto, finance -> our macro and
company categories), `b = 1 + 0.5·(μ(τ) - 1)` for unmapped categories, and `b = 1` below 1 day. Example: politics 1 week
to 1 month -> 1.42 (today's code gives 1.13). Weather-like short-horizon cells with b < 1 move prices *toward* 50%; keep
them only if we ever show such markets.

### 2.2 Model family (simplest first)

All models output `q = P(Y=1 | x)`. `z = logit(clip(p, ε, 1-ε))`, ε = 0.005.

| Id | Form | Params | Notes |
|---|---|---|---|
| M0 | `q = p` | 0 | baseline; must be beaten |
| M1 | `logit q = a + b·z` (Platt scaling on the logit; "linear in log odds") | 2 | Platt (1999); Le's model per cell |
| M2 | `logit q = a(x) + b(x)·z`, `b(x) = exp(β₀ + β·x_b + u_{c,h})`, `a(x) = α·x_a + v_c` | 15-40 | **recommended**; slope varies smoothly with horizon, category, liquidity; `exp` keeps b > 0 |
| M3 | beta calibration: `logit q = c + α·ln p - β·ln(1-p)` (α, β ≥ 0) | 3 per cell | Kull, Silva Filho & Flach (2017, AISTATS); allows asymmetric correction of longshots vs favourites; M1 is the case α = β |
| M4 | isotonic regression (PAV) | non-parametric | Zadrozny & Elkan (2002); **diagnostic only** (CORP, section 2.7), steps are unstable in the tails |
| M5 | gradient-boosted trees on (z, x) with a monotone-increasing constraint in z, logistic loss | 100-300 trees, depth 3-4 | LightGBM/XGBoost; challenger only |

**Why M2 over M5.** The signal is weak (Le: half the cross-cell variation is noise; Korolevalab: global slope gains
≈ 0), the effective sample is the number of events, not rows, and trees fit event-level idiosyncrasies easily even with
grouped CV. M2 encodes the one structural fact we trust (misperception acts as a slope in log-odds), stays monotone in p
by construction, extrapolates sensibly, and is about 30 multiply-adds at inference. Use M5 to *find* missing
interactions (feature importance on M2's residuals), then add them to M2 as named terms.

**Intercept.** Keep `a(x)` small and only from features with a reason to be directional: Le finds a credible positive
domain effect for politics (+0.107) and negative ones for weather/entertainment; Polymarket sports has a known YES-side
skew in some studies. Default prior a = 0.

### 2.3 Feature list (all "as of t")

| Feature | Definition | Enters | Why |
|---|---|---|---|
| `z` | logit of mid (or microprice) | slope | the input |
| `g(τ)` | `log(1 + τ_days)` plus a spline with knots at 1, 7, 30, 90 d | b | μ(τ) rises with horizon (Page-Clemen, Le) |
| `cat` | our factor-taxonomy group (Rates, Inflation, Growth, Politics, Trade, Regulation, Geopolitics, Crypto-event, Crypto-price, Company, Sports, Other) | b (random effect), a | domain effects (Le) |
| `cat × g(τ)` | interaction, random effect | b | domain x horizon is 26% of slope variance in Le |
| `venue` | PM / Kalshi / other | b, a | Kalshi fees `0.07·p(1-p)` and different trader mix |
| `log1p(vol_7d_prior)` | prior-week notional | b | thin markets more biased (Bürgi et al.) |
| `spread` | best ask - best bid | b | spread widens the band where mispricing cannot be arbitraged |
| `depth_1c` | log notional within 1c of mid | b | |
| `n_outcomes`, `overround` | number of outcomes in the event; `Σ mids - 1` | b, a | multi-outcome longshots carry the overround |
| `rank_in_event` | 1 = favourite | a | favourite-longshot asymmetry inside categorical events |
| `mom_7d` | `z_t - z_{t-7d}` | a | under-reaction (drift continuation) vs over-reaction (Goldstein, Li & Wang find partial next-day reversals of uninformed flow) |
| `rv_7d` | realised std of daily Δz over 7 d, divided by the section-3 model vol | b | excess movement = noise |
| `age_frac` | time since open / total life | b | |
| `deadline_flag` | "by date" market (hazard type, section 3.4) | b, a | different dynamics and early-close bias |
| `ladder_consistency` | violation size if the market is in a deadline or strike ladder and prices are not monotone | a | flags stale contracts |
| `res_source` | official statistic / exchange / court / UMA-discretion | b | ambiguous resolution adds noise |
| `twin_gap` | `z - z_twin` on the other venue when a matched twin exists | a | section 5 |
| `year` | calendar year (or fit on a rolling 18-month window) | b | the bias is drifting (Bürgi et al.) |
| `trade_size_mix` | share of volume from trades > 100 contracts | b | Le: big trades more compressed in politics |

Standardise continuous features on the training set. Keep each feature only if it survives the grouped-CV test in 2.6.

### 2.4 Hierarchical shrinkage

Write the slope as `log b = β₀ + β·x + u_c + u_{c,h}` with `u_c ~ N(0, σ_c²)`, `u_{c,h} ~ N(0, σ_{ch}²)` (h = horizon
bucket), and the same for the intercept. Two ways to fit:

1. **Full Bayes** (NumPyro/PyMC, NUTS, minutes on a laptop with weights per event): priors `β₀ ~ N(0, 0.2)` (b near 1),
   `σ_c, σ_ch ~ HalfNormal(0.15)`. Le used the same approach (HMC in NumPyro) and found residual structural SD of
   0.006 once measurement error was modelled, i.e. strong pooling.
2. **Penalised MLE** (statsmodels/sklearn logistic with a custom design and a ridge penalty only on the `u` columns),
   choose the penalty by grouped CV. Equivalent to empirical Bayes with fixed σ. Fast, no sampler.

Either way, a category with few events gets almost the global curve; a category with thousands of independent events
can earn its own slope. **New category -> global curve** (Le's leave-one-domain-out failure).

### 2.5 Multi-outcome events (fit the normalisation too)

Doc 03 normalises proportionally. With resolved categorical events we can choose by log loss among:

- proportional: `q_i = p_i / Σ p_j`;
- **power** method: `q_i = p_i^k` with k solving `Σ p_i^k = 1` (Clarke, Kovalchik & Ingram 2017, *Am. J. Sports
  Science*) [paper; citation details unverified];
- **Shin** (1993, *Economic Journal* 103: 1141-1153): `q_i = (sqrt(z² + 4(1-z)·p_i²/S) - z) / (2(1-z))`, S = Σp, z
  solved so Σq = 1; Štrumbelj (2014, *IJF* 30(4): 934-943) finds Shin beats proportional on bookmaker odds [paper];
- **logit shift**: `q_i = σ(z_i + δ)` with δ solving Σ q = 1, then the slope model M2 applied jointly.

Then apply M2 to the normalised q_i and renormalise once. Polymarket `negRisk` events whose listed outcomes do not cover
all cases (no "other") have Σ p < 1: do not normalise up; add an implicit "other" outcome.

### 2.6 Overfitting control

- **Temporal split**: train on markets whose scheduled end is before T₀, validate on (T₀, T₁], test on after T₁ (e.g.
  T₀ = 2025-06-30, T₁ = 2025-12-31). Refit on a rolling window and test forward monthly (expanding-window evaluation,
  as Xi et al. do for volatility).
- **Group by event and series**: all outcomes of an event, all snapshots of a market, and all markets of the same Kalshi
  series (`KXFED`, `KXCPI`, ...) or Polymarket event slug go in the same fold. Purge any training market whose life
  overlaps the test window and shares a series.
- **Uncertainty**: event-clustered bootstrap (resample events, not rows) for every metric and every coefficient. Le's
  50x inflation of clustered vs naive SEs is the warning.
- **Pre-register** the feature set, horizon grid and weighting before looking at test results; no per-market
  parameters; no tuning on the test period.
- **Monotonicity**: M2 is monotone in p by construction (b > 0); require the same of any challenger.

### 2.7 Evaluation

- **Log loss** `-(1/W)·Σ w·[y·ln q + (1-y)·ln(1-q)]` (primary; proper and sensitive in the tails where our risk events
  live). Report also on the tail subset (p < 0.10 or p > 0.90) and per category.
- **Brier** with Murphy's (1973, *J. Appl. Meteor.*) decomposition `BS = REL - RES + UNC` over K bins:
  `REL = Σ_k (n_k/N)(q̄_k - ȳ_k)²`, `RES = Σ_k (n_k/N)(ȳ_k - ȳ)²`, `UNC = ȳ(1-ȳ)`.
- **CORP reliability diagrams** (Dimitriadis, Gneiting & Jordan 2021, *PNAS* 118(8) e2016191118): bin-free reliability
  curve by isotonic (PAV) regression of y on q, and the exact decomposition `S = MCB - DSC + UNC` with
  `MCB = S(q) - S(q_PAV)`, `DSC = S(ȳ) - S(q_PAV)`. **On the test set, MCB of the raw prices is the most any monotone
  recalibration could gain.** If raw MCB is 0.0005 in log loss, stop: there is nothing to fit.
- **ECE** with 15 equal-mass bins (Naeini, Cooper & Hauskrecht 2015, AAAI), reported for comparability with blog
  studies, never optimised (binned ECE is biased; Kumar, Liang & Ma 2019, NeurIPS).
- **Calibration slope** of the model on the test set (refit `logit y ~ a + b·logit q`): target b ∈ [0.9, 1.1].

**Acceptance rule** (per category x horizon bucket and pooled): ship the fitted model where the out-of-sample log-loss
change vs M0 has an event-clustered 95% CI entirely below 0; elsewhere fall back to identity (or the Phase-0 prior if we
are not allowed to fit). No category may get significantly worse.

### 2.8 What κ should mean, and how to fit it

`P ~ Beta(qκ, (1-q)κ)`, `X ~ Bernoulli(P)` implies `P(X=1) = E[P] = q` for **every** κ, so outcomes alone cannot
identify κ, and per-path Beta draws do not change any single event's loss distribution in the simulator. κ matters in
three places only: the confidence badge, the copula (random thresholds dilute dependence) and events that resolve after
the horizon (the price path). Define it from things we can measure:

1. **Calibration uncertainty**: the posterior (or bootstrap) SD of `logit q` at x, `s_cal(x)`, from the M2 fit.
   Delta-method: `s_cal² = ∇ᵀ Σ_θ ∇` with ∇ the gradient of `a(x) + b(x)·z` in the parameters.
2. **Horizon price uncertainty**: the section-3 forecast of `p_T` at the user's horizon (fitted, testable by coverage).
3. **Venue disagreement**: `|z_PM - z_K|` when both exist.

Badge: width of the 80% interval of q from (1) and (3) combined in log-odds, mapped back to probability.
Test: coverage of the q interval against the *next-day cross-venue consensus* and of the p_T interval against realised
prices (section 3.5).

---

## 3. Probability dynamics fitted on price paths

### 3.1 Constraints any model must satisfy

- **Martingale.** A traded probability is (up to fees and carry) a martingale: `E[p_{t+h} | F_t] = p_t`, and it ends at
  0 or 1. Everything else (volatility, jumps, timing of information) is what we fit.
- **Variance budget.** For a martingale ending in {0,1}: `E[Σ_t (p_{t+1} - p_t)²] = p_0(1-p_0)`. More generally,
  movement `m_t = (p_{t+1}-p_t)²` and uncertainty reduction `r_t = p_t(1-p_t) - p_{t+1}(1-p_{t+1})` have equal
  expectations (Augenblick & Rabin 2021, *QJE* 136(2): 933-985) [paper]. They found no significant excess movement in
  large sports-betting markets and about 20% excess in expert forecasts. On Polymarket and Kalshi daily paths the
  realised budget is 1.19x and 1.43x `p_0(1-p_0)` (a 2c additive noise simulation gives 1.21x) [blog: sjmagill01, 3,382
  Polymarket and 27,465 Kalshi resolved markets]. So observed paths carry microstructure noise that a model must not
  read as information.

### 3.2 Candidate models

| Model | Instantaneous variance of dp | Source | Notes |
|---|---|---|---|
| Wright-Fisher / Jacobi with deadline clock ("DR") | `c·p(1-p)/τ` | Xi, Moallemi, Pai & Wang (2026) [preprint, arXiv 2607.08199] | for c = 1, `E[p_t(1-p_t)] = p_0(1-p_0)·τ_t/τ_0`: linear information arrival, the variance our `sqrt(T/τ)` rule already assumes |
| DR + Glosten-Milgrom order-flow ("DR-AS") | `[p(1-p)/τ + K·ν(V)·s²/4]·Δt`, ν(V) = √V (hourly volume), s = spread | same | spread term is the noise/adverse-selection part |
| GARCH x DR-AS | `c·B_i·g_i`, `g_i = (1-α-β) + α·z²_{i-1} + β·g_{i-1}` | same | best overall; GARCH multiplier fixes clustering of violations |
| Probit-Brownian | `φ(Φ⁻¹(p))²/τ` | Archak & Ipeirotis (2009, EC '09: 275-284) [paper] | p = Φ(X_t / (σ√τ)) for a latent Brownian X; exact simulation (below) |
| Power family | `c·[p(1-p)]^γ / τ^α` | sjmagill01 [blog] | fitted γ = 1.51 (PM), 1.03 (Kalshi); **α ≈ 0.5** on daily data |
| Logit jump-diffusion, risk-neutral drift | `dx = μ dt + σ_b dW + jumps`, x = logit p, μ pinned by the martingale condition `μ = -[½S''σ_b² + ∫(S(x+z) - S(x) - S'(x)χ(z))ν(dz)]/S'(x)` | Dalen (2025/26) [preprint, arXiv 2510.15205] | separates diffusion from jumps by EM; correlation and co-jumps across events |
| Hazard ("by date") | jump to 1 with intensity λ; between jumps p decays deterministically | section 3.4 | the right model for deadline markets |

**Out-of-sample evidence** (Xi et al., 41,348 Kalshi contracts Aug 2021-Apr 2026, hourly mids, 56 monthly
expanding-window test months, volume-weighted 95% interval score, lower is better): GARCH x DR-AS **0.591**; DR-AS
0.623; DR only 0.646; Archak-Ipeirotis 0.680; HAR-RV 0.687; plain GARCH(1,1) 0.736. GARCH x DR-AS covers 95.1% at the
nominal 95%. **Re-estimating within each category did not help** (0.577 -> 0.594 overall), except in economics and
crypto. Economics contracts follow smooth deadline-resolution paths; single-game sports are jump-like (4.1% of hours
carry 47.8% of sports volume) [preprint].

The two empirical sources disagree on the clock (1/τ vs about τ^-0.5) and the shape in p. Both agree that volatility
peaks near p = 0.5 and rises toward resolution, and that the end-of-life resolution jump is a large share of lifetime
variance on Polymarket (39%, vs 4% on Kalshi in sjmagill01). We are not modelling hourly risk; we need **the
distribution of p at the user's horizon T (weeks to months)**, so the decision reduces to one fitted object: the
information-arrival curve.

### 3.3 The one object to fit: the information-arrival curve F

Define `F(T; τ₀) = Var(p_T) / [p_0(1-p_0)]`, the share of the event's total uncertainty resolved by horizon T when the
market resolves at τ₀ (F = 1 for T ≥ τ₀). Under the Wright-Fisher family `dp = sqrt(c·p(1-p)/τ) dW`:

```
E[p_t(1 - p_t)] = p_0(1 - p_0) · (τ_t / τ_0)^c        =>      F(T; τ₀) = 1 - (1 - T/τ₀)^c
```

- c = 1: linear arrival (today's code: `frac = T/τ`).
- c > 1: front-loaded (news arrives early, e.g. elections after the conventions).
- c < 1: back-loaded, with the rest resolved by a jump at the end (scheduled data releases: CPI, FOMC).

Worked example, τ₀ = 180 d, T = 90 d: c = 1 -> F = 0.50; c = 0.6 -> 0.34; c = 1.5 -> 0.65.

**Simulation, given F.** Terminal-only engine (as in `sim.rs`), for an event that resolves after the horizon:

```
k   = 1/F - 1                                  # Beta concentration matching Var(p_T) = F·p0(1-p0)
p_T ~ Beta(p0·k, (1-p0)·k)                     # E[p_T] = p0 (martingale), Var = F·p0(1-p0)
holding term = Delta · (p_T - p0)
```

This replaces the current two-point shortcut (`d = D·sqrt(frac)` with a Bernoulli outcome), which has the right
variance but puts all mass at two points and so overstates the event's tail at the horizon.

Alternative exact sampler under the probit-Brownian model (no Beta approximation, martingale exactly):

```
a = Φ⁻¹(p0);  ε ~ N(0,1);  p_T = Φ( (a·sqrt(τ₀) + sqrt(T)·ε) / sqrt(τ₀ - T) )
check: E[p_T] = P(a·sqrt(τ₀) + sqrt(T)ε + sqrt(τ₀-T)ε' > 0) = Φ(a) = p0
Var(p_T) = Φ₂(a, a; ρ = T/τ₀) - p0²       (at p0 = 0.5: arcsin(T/τ₀)/(2π))
```

At p0 = 0.5 and T/τ₀ = 0.5 this gives Var = 0.083 vs 0.125 for linear arrival: the probit-Brownian model is
back-loaded. Its advantage is that the same latent normal drives the copula (section 3.6). With a fitted c we can
instead use a time-changed version: replace T/τ₀ by F(T; τ₀) in the ρ argument.

**Fitting c.** For each resolved, scheduled-type market with a daily path, every pair (t, t+h) gives a squared move and
the model's expected variance. Estimate c per category by maximum likelihood on normalised moves, with a
noise term:

```
E[(p_{t+h} - p_t)² | p_t] = p_t(1-p_t)·[1 - (1 - h/τ_t)^c] + 2·σ_u²         # σ_u: price-noise SD (half-spread scale)
σ_u² estimated from the first-order autocovariance of daily changes: σ_u² ≈ -Cov(Δp_t, Δp_{t-1})   (Roll 1984)
```

Use h ∈ {7, 30, 90} days to match product horizons; weight events equally; hierarchical prior `log c_cat ~ N(log c̄, 0.3²)`.
Report c̄ and per-category c with clustered CIs.

### 3.4 Deadline ("by date") markets: hazard model

"Will the SEC approve a SOL ETF by 31 March?", "Exchange hack > $100M in 2027?", "Ceasefire by June?" are not diffusions:
the price decays as the deadline approaches without the event and jumps to 1 when it happens. With a constant hazard λ
and `p_0 = 1 - exp(-λτ₀)`:

```
λ        = -ln(1 - p0) / τ₀
P(event in [0, T]) = 1 - (1 - p0)^(T/τ₀)
if no event by T:  p_T = 1 - (1 - p0)^((τ₀ - T)/τ₀)
martingale check:  P_hit·1 + (1 - P_hit)·p_T = p0
```

Example: p0 = 0.30, τ₀ = 180 d, T = 90 d: the event happens inside the horizon with probability 0.163; otherwise
p_T = 0.163 (it fades). Today's code would treat this as a diffusion around 0.30.

Refinements fitted on data:
- **Non-constant hazard from ladders.** When a venue lists the same event at several deadlines D₁ < D₂ < ...
  (Polymarket "by March / June / December"), the piecewise hazard is `λ_k = -ln[(1-p_k)/(1-p_{k-1})] / (D_k - D_{k-1})`.
  Fan, Sun & Zhao (2026) [preprint, arXiv 2610.36639] read 1,551 contracts as 338 deadline ladders and find about
  one-eighth of the information in prices concerns timing, and that near-term warnings read from the whole ladder are
  more often right than single contracts. Use ladders when they exist; enforce monotonicity (isotonic over deadlines).
- **Hazard uncertainty.** Let `log λ` follow a random walk with SD `σ_λ·sqrt(t)`; fit σ_λ per category from the
  non-event segments of resolved deadline markets (the residual of `log(-ln(1-p_t)/τ_t)` changes).
- **Recalibration interacts with this**: early-close bias (section 1.3) means deadline markets need their own slope in M2.

Classify each market once: `scheduled` (resolves at a known time on a known variable: FOMC, CPI, election, earnings) vs
`deadline` (happens-by-date). A text rule ("by", "before", "in 2027", "at any time") plus the venue's structure (Kalshi
"Before" series, Polymarket deadline ladders) covers most cases; an LLM tag for the rest.

### 3.5 Evaluating the dynamics model

On held-out resolved markets: for each (t, h) predict the distribution of `p_{t+h}`; score with **CRPS** and with
**coverage** of the 50% and 90% intervals (PIT histogram should be flat). Also the Augenblick-Rabin normalised excess
movement per category (target 1.0 after the noise term). Target: 90% interval coverage within 87-93% at h = 30 d and
h = 90 d per category.

### 3.6 Cross-event correlation from co-movement

Today one scalar `EVENT_CORR = 0.25` couples every pair of events in the one-factor copula
(`YES iff Φ(√ρ·M + √(1-ρ)·ε_k) < p_k`). Archak & Ipeirotis, "Modeling Dependency in Prediction Markets" (NYU working
paper, about 2010) [preprint] give a recipe: difference the prices, divide by the model volatility, filter, and fit a
copula on the innovations. In their 51 Intrade state-level contracts (2008), copula models beat price and return
regressions at forecasting one contract's path from another's.

Recipe for us:

```
1. For each market i with a daily path, normalised innovation:  e_{i,t} = Δp_{i,t} / σ_i(t),
   σ_i(t) = sqrt(c_cat·p(1-p)/τ) (or φ(Φ⁻¹(p))/sqrt(τ) under the probit model). Drop days with no trade on either side.
2. Pairwise correlation ρ_ij of e_i, e_j over overlapping days (≥ 30 common days); for thin pairs use 2-3 day
   changes or the Hayashi-Yoshida estimator (asynchronous trades) to avoid the Epps effect (correlation biased to 0).
3. Pool into a block model by factor group: ρ_ij ≈ ρ_within(g) if i, j share a factor group and polarity,
   ρ_between(g, g') otherwise; fit the block values by weighted average of pair estimates (Fisher z, weights n-3).
4. Shrink toward the block model (Ledoit-Wolf style), project to the nearest PSD matrix, then Cholesky.
```

Why this is the copula ρ: in the probit-Brownian model, event i happens iff a latent normal ends above 0 and the price
is a monotone function of that latent's current value; the correlation of normalised price innovations equals the
correlation of the latent increments, and the joint outcome probability is the bivariate normal
`P(A∧B) = Φ₂(Φ⁻¹(p_A), Φ⁻¹(p_B); ρ)`: exactly a Gaussian copula with that ρ. (This assumes the remaining news has the
same correlation as past news.)

Not via the copula: **mutually exclusive outcomes** (categorical draw), **nested deadlines** (ladder/hazard), and
**logical implications** ("cut in March" implies "at least one cut by June"). Those are hard constraints, handled
structurally.

Validation: on resolved pairs inside the same factor group (Kalshi FOMC across meetings, state-level election pairs,
paired crypto ETF approvals), compare the joint log loss of {independent, ρ = 0.25, fitted block ρ}. Ship the fitted
blocks only if they beat ρ = 0.25 on held-out pairs.

---

## 4. Event impact (Delta) estimated from data

### 4.1 The regression, in the right units

From doc 03 §3.1: `E[R] = p·R_Y + (1-p)·R_N`, so **`∂E[R]/∂p = Delta` exactly**. Regress asset returns on changes in
probability **in probability units**, not log-odds:

```
r_{a,t} = α + β·r_{m,t} + Δ_{-1}·dp_{t-1} + Δ_0·dp_t + Δ_{+1}·dp_{t+1} + ε_t
Delta_hat = Δ_{-1} + Δ_0 + Δ_{+1}                  # total effect, robust to who moves first
```

Log-odds changes are the right scale for the *dynamics* and the *correlation* (section 3), not for the payoff-linear
impact. For a probability-level asset (TLT on "Fed cuts"), r_m is a broad index; for SPY itself, drop the market term
and add the factor controls (2y yield change, DXY, oil) only if they are not on the causal path.

**Timing.** Align on the asset's close (16:00 ET for US equities; 16:00 ET snapshot of the 24/7 crypto and prediction
markets). For scheduled events use intraday windows (e.g. 30 min around FOMC/CPI), as in Snowberg, Wolfers &
Zitzewitz (2007) on election night.

**Lead-lag is real and two-way.** Goldstein, Li & Wang (2026, "Learning from Prediction Markets", working paper):
during the 2024 election a 1 pp rise in Polymarket's Trump probability predicted **13 bp next-day** return of a basket
of "Trump trades" (a long-short strategy earned an annualised Sharpe of 1.95 from Apr 2024), followed by partial
reversal; the uninformed part of the flow reverses, the informed part persists. Implied basket Delta ≈ +13% per unit
probability, but only the persistent part is a true impact [paper: working paper]. A Finance Research Letters study
(2025) finds DJT took 3-5 days to absorb shocks to Trump's odds [paper]. So include lags up to 3-5 trading days for
single-name, retail-heavy assets and sum them.

### 4.2 Fixing the known biases

1. **Attenuation (errors in variables).** Observed `dp = dp* + u_t - u_{t-1}` (bid-ask bounce, stale prints), so OLS
   shrinks Delta by `λ = Var(dp*)/Var(dp)`. Two fixes:
   - **Roll-type correction**: `σ_u² ≈ -Cov(dp_t, dp_{t-1})`, `λ̂ = 1 - 2σ_u²/Var(dp)`, `Delta_corr = Delta_OLS/λ̂`
     (Roll 1984, *J. Finance* 39(4)).
   - **Twin-venue instrument**: when the event trades on both Polymarket and Kalshi, regress on the Kalshi dp with the
     Polymarket dp as instrument (or vice versa): `Delta_IV = Cov(r, dp_PM) / Cov(dp_K, dp_PM)`. Valid if the venues'
     noise is independent; same-day windows absorb the Polymarket-leads-Kalshi lag.
   - Also usable: only days with `|dp|` above 2-3 noise SDs (signal dominates).
2. **Reverse causality.** Markets on asset levels ("BTC > $100k by...") are mechanical; use the price-level formula,
   not regressions.
3. **Confounding news.** Drop days with the asset's own earnings or index-wide macro releases unrelated to the event,
   or add those days as dummies.
4. **Fat tails.** Huber regression or winsorise returns at 5 SD.
5. **Too little variation.** Require `Σ|dp| ≥ 0.3` and ≥ 20 informative days (doc 03); below that, the per-event
   estimate gets a huge SE and the pooled prior dominates automatically (section 4.4).
6. **The "standard error" of event studies.** Wolfers & Zitzewitz (2016, Brookings) estimated from four pre-election
   windows that a Trump win would cut the S&P 500 by 10-15% (peso -25%, oil -$4); on election night futures fell
   sharply, but the S&P closed **+1.11%** the next day (Wolfers & Zitzewitz 2018, *AEA P&P*, "The 'standard error' of
   event studies") [paper]. Pre-event Deltas are conditional on the world as priced then; the response to the realised
   outcome can differ. Carry a model-error variance on top of the regression SE (we suggest an SD of at least 50% of
   |Delta| for political events [estimate]).

### 4.3 Second estimator: the resolution jump

For scheduled events the resolution itself is a natural experiment: on resolution day,
`r_{a,τ} = α + β·r_{m,τ} + Delta·(X - p_pre) + ε` with p_pre the last price before the release (doc 03's identity).
For a categorical event (FOMC: hold / -25 / -50 / +25), `r = Σ_j Delta_j·(X_j - p_j,pre) + ε` with one reference
outcome. Each event gives one observation per asset, so pool across meetings (Kalshi FOMC since 2022 gives roughly 30+
meetings [estimate]; monthly CPI about 50 releases). This is the classic monetary-surprise design: Kuttner (2001, *JME*)
and Bernanke & Kuttner (2005, *J. Finance*: an unexpected 25 bp cut is associated with about a 1% rise in broad stock
indexes) [paper], with the prediction market replacing fed funds futures as the surprise measure. Diercks, Katz &
Wright (2026, FEDS 2026-010 / NBER w34702) show the Kalshi FOMC median/mode was right on the day before every meeting
since 2022 [paper], so `X - p_pre` is small for FOMC and most identification comes from CPI-type releases and from the
pre-event dp regression.

Combine 4.1 and 4.3 per event by inverse-variance weights.

### 4.4 Pooling across events: empirical-Bayes prior for new markets

Do the pooling in **factor space**, not per stock. For each resolved event e and each factor proxy k (SPY, QQQ, IWM,
TLT or 2y yield change, DXY/UUP, USO, GLD, BTC, HYG-IEF), estimate `y_ek = Delta_ek / σ_k` (impact in units of the
factor's daily vol) with SE `s_ek`. Group events into **classes** from our taxonomy, oriented by polarity: FOMC cut vs
hold, CPI above vs below consensus strike, US presidential party, Congress control, tariff imposed, export controls,
shutdown, spot crypto ETF approved, stablecoin/market-structure law, exchange hack, war/ceasefire.

Random-effects model per (class g, factor k):

```
y_ek ~ N(θ_gk, s_ek² + ω_gk²)            # ω_gk: true heterogeneity across events in the class
θ_gk ~ N(m_k(g), τ_k²)                   # optional third level: classes sharing a parent group (Rates, Politics...)
```

- Estimate θ̂_gk and ω̂²_gk by REML or the DerSimonian-Laird closed form
  `ω² = max(0, (Q - (n-1)) / (Σw - Σw²/Σw))`, `Q = Σ w(y - ȳ_w)²`, `w = 1/s²` (DerSimonian & Laird 1986).
- **New market in class g (no history)**: prior `Delta_k ~ N(σ_k·θ̂_gk, σ_k²·(ω̂²_gk + SE(θ̂_gk)²))`.
- **Market with its own history**: posterior precision-weighted between that prior and its own event-study estimate
  (Efron & Morris 1975 shrinkage; Gelman et al., *Bayesian Data Analysis*, 3rd ed. 2013, ch. 5).
- **Holding-level Delta**: `Delta_i = Σ_k β_ik·Delta_k` with shrunk betas (doc 03 §3.3); plus a single-name term for
  company-named events (earnings, antitrust, product), pooled over a "company event" class by sector.
- Fit in Stan/NumPyro if you want the full three-level model; the closed form runs in milliseconds and is enough.

**Data per class** (what to pull, resolved markets + asset prices): Kalshi `KXFED`/`KXFEDDECISION` and Polymarket Fed
markets with 2y yield, TLT, SPY, QQQ, XLF, BTC; Kalshi CPI brackets (`KXCPI`, an implied expected CPI from the bracket
prices, so dp of "CPI ≥ x" maps to a surprise in percentage points); Polymarket/Kalshi/PredictIt presidential, Senate
and House markets 2016-2024 with SPY, sector ETFs, DXY, MXN, BTC; Polymarket SOL/XRP/ETH-ETF approval and stablecoin-bill
markets with the coin's return relative to BTC; tariff and shutdown markets of 2025 with SPY, importers and T-bills.
Exchange hacks rarely have pre-event markets; use resolved "hack > $X in period" markets only for the probability side
and the doc 03 event library for impact.

**Validate the impact model like a forecast.** On each resolution, record predicted `(1-p)·Delta` (YES) or `-p·Delta`
(NO) per factor and the realised abnormal return; track the z-score `(realised - predicted)/predicted_sd`. Targets:
mean z near 0, SD of z near 1, 50% intervals covering about 50%.

---

## 5. Aggregating venues, and when not to deviate

### 5.1 Pooling rule, fitted

Linear averages of probabilities are under-confident even when each input is calibrated (Ranjan & Gneiting 2010,
*JRSS-B* 72(1): 71-91) [paper]; pool in log-odds. Fit on matched resolved pairs (same event, both venues):

```
logit q = a + w_PM·logit p_PM + w_K·logit p_K        (+ the M2 features)
```

`w_PM + w_K` is the extremizing factor. In the forecaster-aggregation literature the optimal factor is well above 1,
because independent forecasters hold different information (Satopää et al. 2014, *IJF* 30(2): 344-356; Baron et al.
2014, *Decision Analysis* 11(2): 133-145) [paper]; but the more the inputs share information, the less extremizing is
needed, and superforecaster team averages need little or none (Satopää, Pemantle & Ungar, arXiv 1406.2148) [preprint].
Two venues watching each other share almost all their information, so **expect w_PM + w_K ≈ the recalibration slope b
from section 2, not more**; treat any fitted factor much above b as overfitting.

Facts for the weights:
- **Polymarket leads Kalshi.** Ng, Peng, Tao & Zhou (SSRN 5331995) find Polymarket leads in price discovery, most in
  high-liquidity periods [preprint]. Hourly, lagged Polymarket changes predict Kalshi with coefficient 0.24 (t = 58),
  reverse 0.02; mean same-day gap 2.4c (median 1.1c), half-life about 4.6 days; on identical events Kalshi spends 1.46x
  Polymarket's variance (more noise) [blog: sjmagill01, 82 matched pairs].
- **Gaps are often different bets.** Gebele & Matthes (arXiv 2601.01706) attribute persistent law-of-one-price
  violations to different resolution sources, cut-off times and trigger definitions [preprint]. Before pooling, check
  resolution text equivalence (LLM + rule check); if not equivalent, show both, pool nothing.
- **After fees a 1c cross is a loss** (-$0.81 per 100 contracts in one test) [blog], so gaps below about 2c are noise
  for our purposes.

Practical default until fitted: weights proportional to precision, with Kalshi down-weighted by its excess variance
(`w_K/w_PM ≈ 1/1.46`) and the doc 03 cap on combined precision.

### 5.2 When NOT to deviate from the market

1. **Short horizon, liquid, scheduled resolution** (< 7 days, tight spread): Le's slopes are about 1.0; Kalshi FOMC was
   right on every day-before since 2022. Show the raw mid.
2. **Any cell where the fitted model has not passed the acceptance rule** (section 2.7): identity.
3. **Never move outside the executable band.** If `q_adj` is above the best ask (or below the best bid), we are claiming
   a profitable trade exists. Cap: `q_adj ∈ [bid - m, ask + m]` with a small margin m for fees (Kalshi fee
   `0.07·p(1-p)`), unless the cell's fitted correction is large and significant (politics, > 1 month).
4. **Hedge sizing and costs always use executable prices**, never `q_adj`; the adjusted probability is for risk display
   and the simulation only.
5. **Markets about prices of assets the user holds**: no recalibration of the market-implied distribution beyond what
   the option market says (the asset's own implied vol is the better source).
6. **Fresh shocks**: within a few hours of a large move (|Δz| > 1), prices are still discovering; widen κ instead of
   shifting q.
7. Always offer the "raw market" toggle (doc 03).

---

## 6. Recommended model for Sidereon

### 6.1 Probability recalibration (replaces `horizon_beta` / `adjust_probability` in `backend/app/providers/markets/base.py`)

- **Inputs**: mid p, scheduled end date, category (our taxonomy), venue, prior-7-day volume, spread, depth within 1c,
  number of outcomes and overround, rank in event, 7-day logit momentum, 7-day realised vol ratio, deadline flag,
  resolution-source type, twin-venue gap.
- **Model form**: `logit q = a(x) + b(x)·logit(p)`, `log b(x) = β₀ + β·x_b + u_cat + u_cat×hbucket`,
  `a(x) = α·x_a + v_cat`; random effects shrunk to b = 1, a = 0. Multi-outcome: choose proportional vs power vs Shin by
  log loss, then apply the slope and renormalise.
- **Phase 0 (no data licence)**: the shrunk Le-table prior `b = 1 + 0.5·(b_Le(d, τ) - 1)`, universal μ(τ) for unmapped
  categories, b = 1 under 1 day.
- **Training data**: resolved binary and categorical markets, Polymarket (Gamma + bounded `prices-history`, or Becker /
  SII dumps) and Kalshi (`/historical/*`, Becker dump) since 2021, excluding never-traded, automated up/down and
  single-game sports; snapshots at 1, 3, 7, 14, 30, 60, 90, 180, 365 days before scheduled end; event-level weights.
- **Training recipe**: penalised logistic regression (or NumPyro HMC) on 0.5-1.5M rows; penalty chosen by grouped CV
  (folds by event and series); temporal train/validate/test split; rolling 18-month refit monthly; event-clustered
  bootstrap for CIs. LightGBM with monotone constraint as challenger only.
- **Metric and target**: out-of-sample log loss vs raw mid, per category x horizon bucket and pooled, event-clustered
  95% CI below 0 to ship a cell; no cell significantly worse; test calibration slope in [0.9, 1.1]; CORP MCB of the
  recalibrated model below that of raw prices. Expect small pooled gains (Korolevalab: ≈ 0 for a global slope) and
  material gains only in long-horizon politics-type cells.
- **Inference cost**: about 20 features, one dot product, two `exp`, one sigmoid: under 100 ns in Rust, about 1-2 µs
  in scalar Python. Ship coefficients as a small JSON (versioned) read by both Python and the WASM engine.

### 6.2 Confidence κ (replaces `kappa` / `confidence` in `base.py`)

- **Inputs**: M2 parameter covariance, features x, twin-venue gap, the section-3 F for the user's horizon.
- **Form**: `s_logit² = s_cal(x)² + (gap/2)²`; badge from the 80% interval width of q. Separately, the horizon price
  distribution `p_T ~ Beta(p·k, (1-p)·k)`, `k = 1/F - 1`.
- **Target**: coverage of q intervals vs next-day consensus; coverage of p_T intervals (section 3.5).
- **Cost**: microseconds.

### 6.3 Price paths for events resolving after the horizon (replaces `frac = T/τ; d = D·sqrt(frac)` in `backend/app/services/risk.py:626` and `engine/src/whatif.rs`)

- **Inputs**: p0, τ₀ (scheduled), user horizon T, category, market type (scheduled vs deadline), ladder prices if any.
- **Form**: scheduled -> `F = 1 - (1 - T/τ₀)^{c_cat}`, `p_T ~ Beta(p0·k, (1-p0)·k)`, `k = 1/F - 1`, holding term
  `Delta·(p_T - p0)`. Deadline -> hazard: event inside horizon with probability `1 - (1-p0)^{T/τ₀}` (or ladder
  hazards), else `p_T = 1 - (1-p0)^{(τ₀-T)/τ₀}`, with lognormal hazard noise σ_λ.
- **Training data**: daily paths of resolved markets (same pull as 6.1).
- **Recipe**: MLE of c_cat with Roll noise term, hierarchical prior on log c; σ_λ from non-event segments of deadline
  markets; expanding-window test.
- **Metric and target**: 90% interval coverage of p_{t+h} in [87%, 93%] at h = 30 and 90 days, flat PIT, CRPS better
  than c = 1 (today's rule) with clustered CI.
- **Cost**: one Beta (or one normal) draw per event per path; no extra cost vs today.

### 6.4 Event correlation (replaces `EVENT_CORR = 0.25` and the one-factor latent in `engine/src/sim.rs`)

- **Inputs**: daily paths of live markets plus history; factor group and polarity from the factor graph.
- **Form**: block correlation matrix (within-group ρ_g, between-group ρ_gg') estimated from normalised innovations,
  shrunk to the block model, PSD-projected; Gaussian copula with Cholesky factor. Categorical, nested and implied
  events handled structurally.
- **Target**: held-out joint log loss on resolved same-group pairs better than ρ = 0.25.
- **Cost**: one Cholesky of an M x M matrix (M ≤ 25) per request; per path one M-vector multiply.

### 6.5 Event impact (replaces the factor-prior / price-level / LLM blend in `backend/app/services/impact.py` as the main estimator; the LLM stays for sign and mechanism)

- **Inputs**: event class (taxonomy x polarity), factor proxies' daily returns, the market's own dp history if any, twin
  venue dp, holding betas.
- **Form**: per event `Delta = Σ_l Δ_l` from the lead/lag regression on dp (probability units), attenuation-corrected
  (Roll or twin-venue IV), combined with the resolution-jump estimate; pooled by random-effects meta-analysis per
  (class, factor) in vol units; holding Delta = betas x factor Deltas (+ single-name term); posterior = precision
  blend of class prior and own-event estimate, plus model-error variance (≥ 50% of |Delta| for political events).
- **Training data**: resolved FOMC, CPI, election, tariff, shutdown, crypto ETF/law markets 2016-2026 with FRED,
  Binance and daily equity data.
- **Target**: on new resolutions, z-score mean ≈ 0, SD ≈ 1, 50% interval coverage ≈ 50%; sign accuracy reported
  separately.
- **Cost**: lookups and a dot product at inference; the meta-analysis refits nightly in milliseconds.

### 6.6 Venue pooling (refines doc 03 §1.2 step 5)

Log-odds pool with fitted weights (default Kalshi weight about 1/1.46 of Polymarket's), only when resolution texts are
equivalent; weight sum constrained near the recalibration slope; executable-band cap (section 5.2).

### 6.7 Build order

1. Licence decision (section 1.2). In parallel: Phase-0 prior table (half a day).
2. Data pull into Parquet (Becker dump + incremental API), training-table builder with the leakage rules (2-3 days).
3. Raw-price evaluation: log loss, Brier decomposition, CORP MCB by category x horizon. **If MCB is negligible
   everywhere, stop the calibration work** and keep identity + κ.
4. M1/M2 fit and acceptance test; ship passing cells (2 days).
5. Information-arrival c per category and the hazard model; swap into `risk.py` and `whatif.rs` (2 days).
6. Correlation blocks (1-2 days).
7. Impact meta-analysis for the five largest classes (FOMC, CPI, US elections, crypto ETF/law, tariffs) (3-5 days).

---

## Sources

**Data and APIs**
- Polymarket docs, rate limits: https://docs.polymarket.com/api-reference/rate-limits ; prices history:
  https://docs.polymarket.com/api-reference/markets/get-prices-history
- py-clob-client issue #216 (empty `prices-history` for resolved markets below 12 h fidelity):
  https://github.com/Polymarket/py-clob-client/issues/216 ; workaround write-up:
  https://papaproxy.net/blog/polymarket-historical-data.php [blog]
- Goldsky Polymarket indexing: https://docs.goldsky.com/chains/polymarket ; subgraph URLs listed in
  https://pkg.go.dev/github.com/QuantProcessing/polymarket-go/clients/subgraph ; https://github.com/warproxxx/poly_data
- Kalshi historical data: https://docs.kalshi.com/getting_started/historical_data ;
  https://docs.kalshi.com/api-reference/historical/get-historical-cutoff-timestamps ;
  https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks ; rate limits (third-party):
  https://blog.predictefy.com/kalshi-api-rate-limits ; data terms PDF:
  https://kalshi-public-docs.s3.amazonaws.com/kalshi-data-terms-of-service.pdf ; ToS audit summary:
  https://github.com/Daatan/retro/issues/937 [unverified summaries]
- Becker, J. prediction-market-analysis: https://github.com/jon-becker/prediction-market-analysis ;
  https://www.jbecker.dev/research/prediction-market-microstructure ; counts:
  https://dev.to/pmusecases/kalshi-by-the-numbers-77m-markets-72m-trades-becker-dataset-27ok [blog]
- SII Polymarket dataset: https://github.com/SII-WANGZJ/Polymarket_data
- Kaggle: https://www.kaggle.com/datasets/ismetsemedov/polymarket-prediction-markets ;
  https://www.kaggle.com/datasets/sandeepkumarfromin/full-market-data-from-polymarket
- Hugging Face: https://huggingface.co/datasets/sach0312/nhl-polymarket-trading ;
  https://huggingface.co/datasets/BrockMisner/polymarket-crypto-5m-15m
- Manifold data: https://docs.manifold.markets/data
- Metaculus API tiers: https://github.com/pmxt-dev/pmxt/issues/2542 ; https://github.com/davidreber/forecast-cruxes-data
  [unverified summaries]
- PredictIt: https://danielkovtun.github.io/rpredictit/ ; https://github.com/k5cents/predelect

**Calibration**
- Le (2026), "Decomposing Crowd Wisdom: Domain-Specific Calibration Dynamics in Prediction Markets", arXiv 2602.19520,
  https://arxiv.org/html/2602.19520 [preprint]
- Korolevalab (2026), "How accurate is Polymarket? Calibration, longshot bias and a volume trap",
  https://blog.korolevalab.com/blog/2026/polymarket-accuracy/ [blog]
- carol-747/polymarket-calibration: https://github.com/carol-747/polymarket-calibration ; PDiTO/pm-calibration:
  https://github.com/PDiTO/pm-calibration [blog]
- Vultax (2026), "Calibration of Polymarket prices against 6,776 resolved markets", Zenodo
  https://zenodo.org/records/23693581 [unverified]
- Walker, A. (2026), "The Price is (Almost) Right: A Calibration Analysis of Polymarket Pricing Data", senior thesis,
  https://drigobon.com/senior-thesis-advisees/2026_Aidan_Walker.pdf
- Page, L. & Clemen, R. T. (2013). Do prediction markets produce well-calibrated probability forecasts? *Economic
  Journal* 123(568): 491-513.
- Snowberg, E. & Wolfers, J. (2010). Explaining the favorite-long shot bias: is it risk-love or misperceptions?
  *Journal of Political Economy* 118(4): 723-746.
- Rothschild, D. (2009). Forecasting elections: comparing prediction markets, polls, and their biases. *Public Opinion
  Quarterly* 73(5): 895-916. https://researchdmr.com/files/ForecastingElectionMarketsPolls.pdf
- Bürgi, Deng & Whelan, Kalshi favourite-longshot study, CEPR DP20631 (see doc 03).
- Platt, J. (1999). Probabilistic outputs for support vector machines. In *Advances in Large Margin Classifiers*, MIT
  Press.
- Zadrozny, B. & Elkan, C. (2002). Transforming classifier scores into accurate multiclass probability estimates. KDD.
- Kull, M., Silva Filho, T. & Flach, P. (2017). Beta calibration. AISTATS, PMLR 54: 623-631.
- Shin, H. S. (1993). Measuring the incidence of insider trading in a market for state-contingent claims. *Economic
  Journal* 103: 1141-1153.
- Štrumbelj, E. (2014). On determining probability forecasts from betting odds. *International Journal of Forecasting*
  30(4): 934-943.
- Clarke, S., Kovalchik, S. & Ingram, M. (2017). Adjusting bookmaker's odds to allow for overround. *American Journal of
  Sports Science* 5(6): 45-49.
- Murphy, A. H. (1973). A new vector partition of the probability score. *Journal of Applied Meteorology* 12: 595-600.
- Dimitriadis, T., Gneiting, T. & Jordan, A. I. (2021). Stable reliability diagrams for probabilistic classifiers.
  *PNAS* 118(8): e2016191118.
- Naeini, M. P., Cooper, G. & Hauskrecht, M. (2015). Obtaining well calibrated probabilities using Bayesian binning.
  AAAI.
- Kumar, A., Liang, P. & Ma, T. (2019). Verified uncertainty calibration. NeurIPS.
- Gneiting, T. & Raftery, A. E. (2007). Strictly proper scoring rules, prediction, and estimation. *JASA* 102(477):
  359-378.
- Gelman, A. et al. (2013). *Bayesian Data Analysis*, 3rd ed., CRC Press, ch. 5 (hierarchical models).

**Dynamics and dependence**
- Xi, W., Moallemi, C. C., Pai, M. & Wang, S. (2026). Volatility in prediction markets: a structural approach. arXiv
  2607.08199, https://arxiv.org/html/2607.08199 [preprint]
- Archak, N. & Ipeirotis, P. G. (2009). Modeling volatility in prediction markets. Proc. ACM EC '09: 275-284.
  https://archive.nyu.edu/jspui/bitstream/2451/27716/4/CeDER-08-07.pdf
- Archak, N. & Ipeirotis, P. G. Modeling dependency in prediction markets. NYU Stern working paper (SSRN 1718942),
  https://ipeirotis.org/wp-content/uploads/2012/01/ConditionalPredictionMarkets.pdf
- Dalen, S. (2025/2026). Toward Black-Scholes for prediction markets: a unified kernel and market-maker's handbook. arXiv
  2510.15205 [preprint]
- Augenblick, N. & Rabin, M. (2021). Belief movement, uncertainty reduction, and rational updating. *QJE* 136(2):
  933-985.
- sjmagill01/prediction-market-vol: https://github.com/sjmagill01/prediction-market-vol [blog]
- Fan, S., Sun, Y. & Zhao, R. (2026). Whether is not when: separating occurrence from timing in Polymarket prices. arXiv
  2610.36639 [preprint]
- Roll, R. (1984). A simple implicit measure of the effective bid-ask spread in an efficient market. *Journal of
  Finance* 39(4): 1127-1139.
- Hayashi, T. & Yoshida, N. (2005). On covariance estimation of non-synchronously observed diffusion processes.
  *Bernoulli* 11(2): 359-379.

**Event impact**
- Snowberg, E., Wolfers, J. & Zitzewitz, E. (2007). Partisan impacts on the economy: evidence from prediction markets and
  close elections. *QJE* 122(2): 807-829. https://www.nber.org/papers/w12073
- Snowberg, E., Wolfers, J. & Zitzewitz, E. (2011). How prediction markets can save event studies. NBER w16949; in
  L. Vaughan Williams (ed.), *Prediction Markets*, Routledge. https://www.nber.org/system/files/working_papers/w16949/w16949.pdf
- Leigh, A., Wolfers, J. & Zitzewitz, E. (2003). What do financial markets think of war with Iraq? NBER w9587.
- Wolfers, J. & Zitzewitz, E. (2016). What do financial markets think of the 2016 election? Brookings,
  https://www.brookings.edu/wp-content/uploads/2016/10/what-do-financial-markets-think-of-the-2016-election_102016_wolferszitzewitz.pdf
- Wolfers, J. & Zitzewitz, E. (2018). The "standard error" of event studies: lessons from the 2016 election. *AEA Papers
  and Proceedings* 108: 584-589.
- Wagner, A., Zeckhauser, R. & Ziegler, A. (2017). Company stock reactions to the 2016 election shock. NBER w23152.
- Goldstein, I., Li, Y. & Wang, C. (2026). Learning from prediction markets: the transmission of information and noise
  to traditional assets. Working paper, https://chenwang.one/files/predictionmkt.pdf
- How do financial markets price political uncertainty? Evidence from the 2024 US presidential election (DJT). *Finance
  Research Letters* (2025), https://www.sciencedirect.com/science/article/abs/pii/S1544612325001448
- Diercks, A. M., Katz, J. D. & Wright, J. H. (2026). Kalshi and the rise of macro markets. FEDS 2026-010 / NBER w34702.
  https://www.federalreserve.gov/econres/feds/files/2026010pap.pdf
- Kuttner, K. N. (2001). Monetary policy surprises and interest rates. *Journal of Monetary Economics* 47(3): 523-544.
- Bernanke, B. S. & Kuttner, K. N. (2005). What explains the stock market's reaction to Federal Reserve policy?
  *Journal of Finance* 60(3): 1221-1257.
- DerSimonian, R. & Laird, N. (1986). Meta-analysis in clinical trials. *Controlled Clinical Trials* 7(3): 177-188.
- Efron, B. & Morris, C. (1975). Data analysis using Stein's estimator and its generalizations. *JASA* 70(350): 311-319.
- MacKinlay, A. C. (1997). Event studies in economics and finance. *Journal of Economic Literature* 35(1): 13-39.

**Aggregation and venues**
- Satopää, V. A., Baron, J., Foster, D. P., Mellers, B. A., Tetlock, P. E. & Ungar, L. H. (2014). Combining multiple
  probability predictions using a simple logit model. *IJF* 30(2): 344-356.
- Baron, J., Mellers, B. A., Tetlock, P. E., Stone, E. & Ungar, L. H. (2014). Two reasons to make aggregated probability
  forecasts more extreme. *Decision Analysis* 11(2): 133-145.
- Satopää, V. A., Pemantle, R. & Ungar, L. H. Modeling probability forecasts via information diversity. arXiv 1406.2148
  (JASA 2016).
- Ranjan, R. & Gneiting, T. (2010). Combining probability forecasts. *JRSS-B* 72(1): 71-91.
- Atanasov, P. et al. (2017). Distilling the wisdom of crowds: prediction markets vs. prediction polls. *Management
  Science* 63(3): 691-706.
- Ng, Peng, Tao & Zhou. Price discovery and trading in prediction markets. SSRN 5331995 [preprint]
- Gebele & Matthes (2026). Semantic non-fungibility and violations of the law of one price in prediction markets. arXiv
  2601.01706 [preprint]
- MobinHariri/kalshi-polymarket-microstructure: https://github.com/MobinHariri/kalshi-polymarket-microstructure [blog]
