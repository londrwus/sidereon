# 04: Quant models for Sidereon: what we build for the hackathon

Status: research, 2026-12-06. Hackathon ends 2026-12-08, 4pm ET, so the scope is **fit once, ship coefficients**:
every model is fitted one time by an offline script, the fitted numbers go into one small JSON file in the repo, and
at request time the backend only applies them, using the price data it already fetches. No nightly jobs, no data
lake, no model registry, no retraining.

Detail, formulas and sources are in the companion files (written for a longer horizon; read them for the maths, not
for the infrastructure parts):

| File | Topic |
|---|---|
| [quant/01-prediction-market-models.md](quant/01-prediction-market-models.md) | Calibrating market odds, how odds move, event correlation, event impact (Delta) |
| [quant/02-risk-models.md](quant/02-risk-models.md) | Volatility forecasts, covariance, fat tails, drawdowns, backtesting |
| [quant/03-portfolio-construction.md](quant/03-portfolio-construction.md) | Views on scenarios (Entropy Pooling), hedge sizing with cost, advice engine, Kelly |
| [quant/04-ml-data-infra.md](quant/04-ml-data-infra.md) | Model families, Rust/WASM inference, evaluation (its infra/phase plan is post-hackathon) |
| [quant/05-data-inventory.md](quant/05-data-inventory.md) | Measured data availability and quality per source, API keys |

Tags in the companion files: [paper] = read in the source, [estimate] = arithmetic, not measured, [unverified] /
[check] = second-hand.

---

## 0. Built so far (2026-12-06): Tier A + fitted event impact

- **Fit** (`backend/scripts/fit_models.py` -> `backend/data/model_pack.json`, 39 KB; report: quant/06-fit-report.md):
  19 Alpha Vantage weekly series (1999-2026), 8 Binance coins (2017-2026), VIX, Treasury/Fed H.10, 4,198 resolved
  Polymarket markets (2023-25) with daily prices.
- **Backtest, weekly 95% loss limit, 16 portfolios, 2015-2026** (target 5% breaches):
  - 1 week: heuristic 4.34% (Kupiec p 0.004, breaches cluster p < 0.001), fitted **4.76% (p 0.30)**.
  - 4 weeks: heuristic 4.06% (p 0.04), fitted **5.15% (p 0.75)**.
  - The heuristic averages out only by being too cautious in calm years (2016-19: 3.0%) and wrong in crises (2022:
    12.4% vs fitted 7.9%).
  - Weak spot: the fitted model is too cautious for crypto (2.8-3.2% breaches).
- **Event shocks significant in the data** (return if YES minus if NO), about half could be noise (18 of 180 cells,
  ~9 expected by chance):
  - Republican win: SPY +2.0%, QQQ +2.4%, SOL +6.3%.
  - Tariffs: BTC -1.9%, ETH -4.6%, SOL -4.7%.
  - Tighter Fed: TLT -1.4%. Hotter CPI: TLT -1.1%. Recession: TLT +1.9%, oil -10.8%. ETH ETF: ETH +5.6%.
  - Not measurable: recession -> stocks (+0.7% +- 1.9%). China-Taiwan and AI-bubble markets have too few resolved
    markets. For these the exposure map keeps the priors: the fitted route only moves a Delta when it is >= 2 SE
    from zero and never flips a prior's sign.
- **Live** (`backend/app/services/quant.py`): each holding's GARCH vol from its cached 1Y prices + VIX blend, betas
  on 12 factors shrunk to class priors (8 pseudo-weeks), covariance B F B' + D, fitted event route in `impact.py`,
  cost-aware hedge size and certainty-equivalent plan ranking (gamma = 4 for everyone), new engine outputs
  (`prob_drawdown_20`, `drawdown_p95`, `drawdown_median`, `prob_recover`, `certainty_equivalent`). Every piece
  falls back to today's heuristic; `SIDEREON_QUANT=0` switches all of it off. Frontend: Cover defaults to Auto;
  the browser what-if uses the per-horizon vols.
- **Demo portfolio, 90 days, heuristic -> fitted:** bad case (1 in 20) -$19.2k -> -$19.9k; chance of -10%
  14.0% -> 14.4%; chance of a 20% dip at some point 3.4% -> 3.9%; vols NVDA 50% -> 62%, BTC 52% -> 60%, SOL 85% ->
  67%, JUP 110% -> 98%.
- **Tier B (M4, M5), held out on events closing after 2025-11-05** (25,843 resolved Polymarket markets, 8,710
  events; full report `quant/07-tier-b-report.md`):
  - M4 calibration: log loss 0.1939 -> 0.1904 vs the raw price (-0.0035 [-0.0043, -0.0027]); also beats the old
    hand-set table at every horizon. Ships 18 of 28 category x horizon cells; the rest stay the raw price.
  - M5a info arrival: pooled curve is worse than linear, so only crypto ships (c = 3.66, SE 0.81).
  - M5b event correlation: per-category loadings (politics 0.11, tech 0.12, economy/crypto/geopolitics ~0,
    culture/other ~0.25) beat the flat 0.25 (-0.0010 [-0.0017, -0.0003]). Used everywhere the engine runs:
    forecast, what-if (browser too), plan, allocation and coverage.

---

## 1. The answer in one page

**What is wrong today.** The Rust engine (correlated paths, Cholesky, Student-t tails, event jumps) is good plumbing,
but every number fed into it is set by hand: one fixed volatility per asset class, hand-set factor loadings, a hand-set
odds correction table, a fixed event correlation of 0.25. Nothing is fitted on history and nothing is backtested, so
we cannot say whether "1 in 20 chance of losing $9,800" is true.

**What we build in 2 days.** Small fitted models, each replacing one hand-set number, plus two pieces of pure maths
that fix the advice. Not deep models, not trading signals, no return forecasts.

| # | Model | Replaces | Fitted once on | At request time |
|---|---|---|---|---|
| M1 | **Volatility now**: GARCH(1,1)/GJR parameters per asset (or per class for unknown tickers), blended with VIX | fixed vol per class | ~10 years daily prices | run the GARCH recursion over the 1Y daily series we already cache: microseconds |
| M2 | **Fitted correlations**: betas to ~8-12 factor ETFs/coins, shrunk toward today's hand-set loadings | hand-set loadings + fixed shrink | same price pull | assemble `B Sigma_F B' + D`: microseconds |
| M3 | **Drawdown numbers** + t tails that depend on the horizon | t with 5 dof at every horizon; no drawdown | nothing (maths) | from existing paths |
| M7 | **What-if by reweighting** (Entropy Pooling, single-view closed form) | change the probability and re-simulate | nothing (maths) | ~1 ms [estimate] |
| M8 | **Cost-aware hedge size + one risk setting** (certainty-equivalent ranking) | "bad case improves >= $50", fixed 50% coverage | nothing (maths) | microseconds per candidate |
| M4 | **Odds calibration** per category x horizon, shrunk to "trust the market" (if time) | hand-set slope table | resolved Polymarket markets | microseconds |
| M5 | **Event correlation blocks** + info-arrival curve per category (if time) | EVENT_CORR = 0.25, sqrt(T/tau) | Polymarket price paths | microseconds |

Plus one **backtest run** that gives the demo its proof line ("our 95% weekly loss limit held in X% of weeks,
2015-2026"; target ~95%) and a calibration plot for the odds.

**Why this order:** the volatility level is the largest single error (when VIX is 35, one-month equity vol is about
twice its long-run level; today the app shows the same fan either way). Second is advice: today the plan can
recommend protection that costs more than it is worth. Odds calibration matters less than it sounds: one study found a
single global correction gave about zero out-of-sample gain, so M4 ships only where our test shows it helps.

**Not in the hackathon** (section 7): event impact fitted from data (M6), the matching ranker distilled from LLM
labels (M9), filtered historical simulation, regimes, conformal bands, foundation models, anything nightly.

---

## 2. Today vs proposed

| Component | Today (code) | Problem | Fix |
|---|---|---|---|
| Asset vol | class default in `matching.py` (unknown crypto 0.95) | ignores current market stress | M1 |
| Correlation | `risk.py` factor loadings x prior vols, `(1-d)S + d diag(S)` | not estimated; crypto-equity link changes over time (IMF: 0.01 in 2017-19, 0.36 in 2020-21) | M2 |
| Tails | Student-t nu=5 for any horizon | too fat at 1 year | M3 |
| What-if / belief | shift the mean, re-simulate | correlated events don't move together; ~8 engine runs per plan | M7 |
| Plan ranking | bad-case dollars | always favours buying protection, whatever the price | M8 |
| Hedge size | `h = V*|Delta|`, coverage 0.5 | hedges small events not worth insuring | M8 |
| Odds | `adjust_probability` slope table 1.00-1.25 by horizon | not fitted; category matters more (politics 1.5-1.8, weather < 1, Le 2026) | M4 |
| Event-event correlation | one latent factor, 0.25 | Fed / recession / CPI odds move together far more than "hack" odds | M5 |
| Delta | factor prior, price-level formula, LLM | never checked against what assets did | after hackathon (M6) |

---

## 3. The models

### M1 Volatility now
**Fit once:** GJR-GARCH(1,1) with variance targeting on ~10 years of daily returns for the demo tickers, the factor
ETFs/coins and one representative per asset class (fallback for unknown tickers). Library: Python `arch`. Output per
asset: `omega, alpha, gamma, beta`, long-run vol.
**At request time:** run the recursion over the 1Y daily series `portfolio_history.py` already caches to get today's
variance, then the term structure to the horizon (today's vol decays to the long-run level: at 2x normal vol today,
the average is 1.86x over 1 month, 1.65x over 3 months, 1.26x over 1 year). Blend with VIX (equities) via a weight
fitted in the same script, with a bias correction since implied vol runs above realised. BTC/ETH DVOL from Deribit is a
stretch goal.
**Evidence:** GJR "most often the best forecaster", rankings stable from 1 day to 1 month (Brownlees, Engle & Kelly
2011); implied vol beat GARCH in 17 of 18 studies at about one month (Poon & Granger 2003).
**Where:** Python in `risk.py`/`matching.py` (the vols feed the existing model spec, so the WASM what-if gets them
for free). Detail: quant/02 section 1.

### M2 Fitted correlations
**Fit once:** factor returns for ~8-12 liquid proxies (SPY, QQQ, IWM, EFA, TLT, HYG, GLD, UUP, USO, BTC, ETH, SOL);
factor covariance from EWMA (weekly returns for crypto-vs-equity pairs, which trade at different hours); asset betas
by regression, shrunk toward today's hand-set loadings in proportion to sample size (short-history tokens stay close
to the prior). Output: factor covariance + betas + residual vols in the JSON.
**At request time:** `Sigma = B Sigma_F B' + D`, scaled by M1's vols. Always positive definite. Detail: quant/02
section 2.

### M3 Drawdowns and horizon-aware tails
From the paths the engine already simulates: P(a drop of 20% or more at any point within the horizon), the 1-in-20
worst dip, P(back to today's value by the end). Make the t degree of freedom rise with the horizon (returns get
closer to normal as they aggregate) using values fitted in the M1 script. Detail: quant/02 sections 3, 5.

### M7 What-if by reweighting (Entropy Pooling, Meucci 2008)
Simulate once, then reweight the paths so the moved event has the new probability with the smallest change to
everything else. For a single yes/no view this has a closed form: paths where the event happened get weight
`q_new / q_old`, the others `(1 - q_new) / (1 - q_old)`, where q_old is the share of simulated paths in which
the event happened (not the nominal probability), so the weights sum to 1 exactly. Moving q far from q_old leaves few
effective paths; re-simulate when the effective sample size drops below ~20%. Because the weights act on whole paths,
correlated events and assets move with it, which today's override-and-rerun cannot do. Several views at once (stress
tests, price ladders) need a small Newton solve: after the hackathon. Needs the engine to return per-path event
outcomes. Detail: quant/03 section 1.

### M8 Cost-aware hedges and one risk setting
The user picks Cautious / Balanced / Bold (risk aversion gamma = 8 / 4 / 2). Every plan step is scored by how much it
raises the certainty equivalent of the simulated outcomes; it shows only if the gain beats twice the simulation noise,
and "do nothing" is always shown. Hedge size with cost:
`theta* = 1 - W (c' - q) / (gamma q (1-q) V |Delta|)`, clipped to [0, 1]
(W = total wealth, V|Delta| = the dollar move, c' = price paid incl. markup, q = calibrated probability). In plain
words: hedge only events that move total wealth by about 3-4% or more at a 2-cent markup; small single-stock events
are not worth insuring. Perps only for short windows (funding about 7-13% a year on Solana venues, Oct-Nov 2026).
Copy: options and what-ifs, never "you should". Where: `plan.py`, `hedge.py`. Detail: quant/03 sections 4, 8.

### M4 Odds calibration (if time)
**Fit once:** on a few thousand resolved Polymarket markets, sampled at fixed times before close (1 day, 1 week,
1 month, 3 months), fit `logit q = a + b * logit p` per category x horizon bucket, shrunk toward identity (a = 0,
b = 1). First a ceiling test (how miscalibrated are raw prices at all?); if the gain is negligible, keep identity and
say so in the demo, which is a good story too ("markets are well calibrated; we checked on N resolved markets").
Split by time (train older, test newer), one row per event to avoid counting the same event twice. A cell changes
only if test log loss improves. Never move a probability outside the bid/ask band. Output: a small table of `a, b`.
Evidence: Le (2026, 429k contracts): slope 0.99 under 1 hour to 1.32 beyond a month, politics 1.5-1.8. Detail:
quant/01 section 2.

### M5 Event correlation and how odds move (if time)
**Fit once:** from the daily price paths of the same markets, correlate volatility-normalised probability changes
between markets in the same factor group (Fed, inflation, recession, elections, crypto regulation, hacks), shrink to
one correlation per block pair, and fit one information-arrival exponent per category (`F(T) = 1 - (1 - T/tau)^c`;
c = 1 is today's rule). Output: a block correlation table + `c` per category, used by the existing Gaussian copula and
by `whatif.rs`. Detail: quant/01 sections 3, 6.3, 6.4.

---

## 4. Data (one-off pull)

Measured today with keyless requests (probe scripts in `data_probe/scripts/`, samples in `data_probe/raw/`,
gitignored). Full numbers: quant/05-data-inventory.md. **Licences, not access, decide what we can train on.**

| Source | What we get (measured) | Training allowed? | Use |
|---|---|---|---|
| **Polymarket** | 274,065 closed markets created before 2026 walked. Price history is empty for 2020-22 markets (1 of 91 returned data), so the usable set starts in 2023: **34,979 resolved markets 2023-25** with volume >= $10k (sports and crypto price ladders excluded), plus **~78k from 2026** (estimate +-13%). 75 of 75 long-lived markets returned complete daily history. Hourly only in 14-day windows and forward-filled (flat for days). 99.7% clean resolution labels. | Yes, non-commercial (Polymarket dev on Discord, 2026-12-06; keep a screenshot) | M4, M5: main set |
| **Manifold** (play money) | 60,065 resolved yes/no markets with >= 10 traders; sparse (trades on 23% of days in a typical market) | Yes, non-commercial | M4 second check only (play money calibrates differently) |
| **Kalshi** | ~5.4M settled markets, candles back to 2021 | **No** without written consent | live odds only |
| **Metaculus** | ~11.7k resolved questions; outcomes empty without an upgraded token | No without permission | not used |
| **Yahoo** daily prices | US history back to 1962-1993, 0 missing trading days since 2000. Traps: `range=max` silently returns monthly bars; delisted/reused tickers 404 or return another company | Unclear, leans no (terms ban automated access) | see decision 1 |
| **Alpha Vantage** (free key) | daily equity/ETF history, 25 requests/day | Personal non-commercial, no ML clause | cleaner equity source |
| **Binance public archive** | crypto daily/hourly from 2017 (`data.binance.vision`; `api.binance.com` is blocked from US servers) | Yes, CC BY-NC-SA: the published coefficients inherit that licence (credit, non-commercial, share-alike) | crypto for M1, M2 |
| **Fed / BLS / Treasury** | macro series, release values | Public domain | macro, event dates |
| FRED, CoinGecko, Tiingo, Coinbase | | No (FRED bans ML use; others unclear or banned) | not used |

- **Size of the pull:** ~50 equity/ETF tickers x ~10 years daily (a few MB), ~12 crypto pairs from Binance, and
  daily paths for a few thousand Polymarket markets sampled from the 35k (tens of MB). Minutes to an hour on a laptop;
  Alpha Vantage's 25 requests/day caps us at ~25 tickers per day if we use it.
- **VIX:** take it from Cboe's own history CSV, not FRED [licence to check].
- **Rules:** we never publish venues' raw data, only the fit scripts and the fitted coefficients. Raw downloads stay
  gitignored. Timestamps UTC. The backtest uses only data available before each test date.

---

## 5. Engineering for 2 days

- **Fit scripts:** `backend/scripts/fit_models.py` (one script, or one per model): download, fit, write
  `backend/data/model_pack.json` (coefficients only, tens of KB) with the fit date and data range. Runs on a laptop in
  minutes. Modal is optional (only if the Polymarket pull is slow); no Hugging Face needed.
- **Use:** the backend loads the JSON at startup. M1/M2 change the vols and correlations passed to the engine, so
  the server simulation and the WASM what-if both pick them up without engine changes. M3/M7 need small engine
  additions (drawdown stats; per-path event outcomes for reweighting). M8 lives in `plan.py`/`hedge.py`.
- **Safety:** a flag per model to fall back to today's heuristic if anything looks off in the demo.
- **Tests:** existing engine tests stay green; a unit test per formula (theta* edge cases, reweighting keeps
  probabilities summing to 1, GARCH recursion matches `arch` on a fixed series).

---

## 6. How we show it works (for the demo)

- **Backtest (one run):** weekly 95% loss limit for 10-20 sample retail portfolios, 2015-2026, using only data before
  each week: share of weeks where the loss was worse than the limit (target about 5%; Kupiec test), today's hand-set
  model vs the fitted one. Non-overlapping weeks. This is the line for the judges: "we checked our risk numbers against
  11 years of history".
- **Odds:** a reliability plot of resolved Polymarket markets (predicted vs actual), raw vs calibrated, with log loss.
- **Honest limits:** a one-year loss limit cannot be meaningfully backtested on ~10 years of data; we test at 1 week to
  1 month and label longer horizons as model output.

---

## 7. After the hackathon (only if the project continues)

In order of value: event impact fitted from data (M6: asset returns regressed on probability changes, pooled by event
type; quant/01 section 4); matching ranker distilled from LLM labels (M9; removes the LLM from search; quant/04
section 1.5); full Entropy Pooling with several views and stress tests; filtered historical simulation for crash
realism; Kelly sizing with uncertainty for belief bets; then nightly refits, a proper evaluation harness and model
versioning (quant/04 sections 2-6). Rough compute for all of that: tens of USD of the Modal credit [estimate].

---

## 8. Review: weak spots and open decisions

**Weak spots:**
- The run-time figures are estimates, not benchmarks; all are small enough that this shouldn't matter.
- Some risk evidence is second-hand (Kuester 2006, Laurent 2012 read via citing papers).
- Kalshi licence status comes from third-party summaries; Polymarket permission is an informal Discord message.
- Odds calibration may give nothing measurable. That is fine and still a demo point, but don't promise a gain.
- Fitting GARCH per ticker on demo holdings is reliable; unknown or brand-new tokens use the class fallback.
- Polymarket-fitted calibration may not transfer to Kalshi markets; apply M4 to Polymarket prices only unless the test
  says otherwise.

**Decisions for you:**
1. Equity price data for fitting: Yahoo (best data, keyless, but its terms ban automated access) or an Alpha Vantage
   free key (cleaner terms, 25 tickers/day)? No other key is needed for the hackathon.
2. Scope: Tier A (M1, M2, M3, M7, M8 + backtest) in ~1 day, Tier B (M4, M5) only if time remains. Agree?
3. Risk setting: three presets (Cautious / Balanced / Bold), asked once at onboarding with Balanced as default?
4. Is a "How we know" panel (backtest line + calibration plot) worth the UI time for the judges?

---

## 9. Reading list (books behind this plan)

- McNeil, Frey & Embrechts, *Quantitative Risk Management* (2015): GARCH, EVT, copulas, backtesting.
- Christoffersen, *Elements of Financial Risk Management* (2012): GARCH on daily data, DCC, FHS, backtesting.
- Jorion, *Value at Risk* (2007): backtesting, stress testing.
- Tsay, *Analysis of Financial Time Series* (2010): volatility models, factor models, VaR.
- Meucci, *Risk and Asset Allocation* (2005) and "Fully Flexible Views" (2008): projection to horizon, Entropy Pooling.
- Grinold & Kahn, *Active Portfolio Management* (2000): factor risk models.
- Paleologo, *Advanced Portfolio Management* (2021) and *The Elements of Quantitative Investing* (2025): factor
  models, risk-model evaluation.
- Lopez de Prado, *Advances in Financial Machine Learning* (2018) and *Machine Learning for Asset Managers* (2020):
  denoising, purged CV, backtest overfitting.
- Ang, *Asset Management* (2014): regimes, lifecycle.
- Roncalli, *Introduction to Risk Parity and Budgeting* (2013): risk budgets.
- MacLean, Thorp & Ziemba, *The Kelly Capital Growth Investment Criterion* (2011): fractional Kelly.
- Carver, *Systematic Trading* (2015) and *Smart Portfolios* (2017): retail-sized risk rules.
- RiskMetrics Technical Document (1996): EWMA.

Key papers: Brownlees, Engle & Kelly (2011); Poon & Granger (2003); Kuester, Mittnik & Paolella (2006); Ledoit &
Wolf (2004); Acerbi & Szekely (2014); Le (2026); Xi, Moallemi, Pai & Wang (2026); Snowberg, Wolfers & Zitzewitz (2007,
2011); Meucci (2008); DeMiguel, Garlappi & Uppal (2009). Full citations in the companion files.
