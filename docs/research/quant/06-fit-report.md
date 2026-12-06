# 06: Fit report: what the one-off fit produced, and does it beat today's model?

Fitted 2026-12-06 (UTC) by `backend/scripts/fit_models.py` (helpers in `backend/scripts/quant_fit/`). Output:
`backend/data/model_pack.json` (39 KB, coefficients only). Full diagnostics: `data_probe/raw/fit/fit_details.json`
(gitignored, with the raw caches). Re-run: `cd backend && uv run --no-sync python scripts/fit_models.py` (~3 min with
a warm cache; every download is cached and never requested twice; results are deterministic).

The design goal: the pack holds **general** numbers (per asset class, per factor, per event category). No ticker
tables. A holding's own numbers are estimated live from its 1-year history and shrunk toward these class numbers.

---

## 1. Data used

| Source | What | Range | Count | Licence |
|---|---|---|---|---|
| Alpha Vantage `TIME_SERIES_WEEKLY_ADJUSTED` | adjusted close, weekly | 1999-11 to 2026-12-04 | 19 symbols: SPY QQQ IWM EFA TLT IEF HYG GLD UUP USO (factor proxies), NVDA TSLA AAPL MSFT AMZN JPM XOM META KO (single stocks); 758-1,412 weeks each | free key, personal non-commercial. 18 of the day's 25 requests used |
| Binance archive `data.binance.vision` | daily klines, Friday UTC close used for weekly | 2017-08 to 2026-12-04 | BTC ETH SOL DOGE XRP ADA AVAX LINK (USDT pairs); 318-480 weeks each | CC BY-NC-SA 4.0 (the published coefficients inherit it) |
| Cboe `VIX_History.csv` | VIX close | 1990 to 2026-12-04 | 9,331 days | Cboe public download |
| US Treasury daily par yield curve | 20-year yield (for daily TLT moves) | 2022 to 2026-12-03 | 1,229 days | public domain |
| Fed H.10 | nominal broad dollar index (for daily UUP moves) | 2020 to 2026-11-27 | 1,726 days | public domain |
| Polymarket gamma + clob `prices-history` | resolved markets created 2023-2025, volume >= $10k, daily YES price | closes to 2026 | 4,331 markets categorised, 4,198 with a price history | non-commercial ML use allowed (informal OK) |

Not used: FRED, Kalshi, Metaculus, Yahoo (licences). Weekly equity data only (Alpha Vantage's free daily history is
capped), so every equity-side number is on **weekly log returns**, and the pack says so (`params_frequency: weekly`).

Survivorship: the stock list is today's winners (NVDA, TSLA, META...). The single-stock class numbers lean toward
large, liquid, tech-heavy names. Unknown small caps are probably riskier than the class prior says.

---

## 2. Fitted numbers and what they mean

### 2.1 Volatility: GJR-GARCH(1,1) with variance targeting (weekly)

Pooled Gaussian QMLE per class (each member demeaned and targeted to its own sample variance), one fit per factor.
The live code re-targets omega to each holding's own long-run variance: `omega = lrv * (1 - alpha - gamma/2 - beta)`.

| Class | members | alpha | gamma | beta | persistence | shock half-life | long-run vol |
|---|---|---|---|---|---|---|---|
| equity_single | 9 stocks | 0.046 | 0.071 | 0.897 | 0.978 | 32 weeks | 37% |
| etf_equity | SPY QQQ IWM EFA | 0.026 | 0.320 | 0.736 | 0.922 | 8.5 weeks | 21% |
| bond | TLT IEF HYG | 0.106 | 0.043 | 0.857 | 0.984 | 43 weeks | 11% |
| commodity | GLD USO | 0.111 | 0 | 0.844 | 0.955 | 15 weeks | 28% |
| fx | UUP | 0.099 | 0 | 0.868 | 0.967 | 20 weeks | 7.6% |
| crypto_major | BTC ETH | 0.024 | 0 | 0.974 | 0.998 | 278 weeks | 76% |
| crypto_alt | SOL DOGE XRP ADA AVAX LINK | 0.113 | 0 | 0.827 | 0.939 | 11 weeks | 104% |

- **gamma** is the "bad news raises vol more" effect: strong for equity indices (0.32: a down week adds ~13x more
  variance than an up week of the same size), absent for crypto, gold, oil and the dollar.
- **crypto_major persistence 0.998** means "almost no mean reversion": BTC/ETH vol fell steadily from 2017-18 to
  today, which GARCH reads as one very long cycle. The live code should cap the effective half-life (or rely on the
  long-run shrinkage below) for BTC/ETH.
- Factor-level fits (`factor_garch`) agree: SPY gamma 0.42, half-life 9 weeks; TLT/GLD/UUP symmetric; BTC/SOL
  persistence at the 0.998 bound.

**Long-run variance shrinkage, `long_run_var_prior_weeks = 52`.** A holding's long-run variance =
`(n * own variance + 52 * class long-run variance) / (n + 52)`, n = weeks of own history. Chosen by out-of-sample
QLIKE of the next-4-week variance (2010-2026, all 27 series): 0 weeks (own data only) 0.576, 26: 0.530, **52: 0.526**,
104: 0.529, 520: 0.539. With 1 year of history, own data and the class prior get equal weight.

### 2.2 Factor model

- **Factors**: SPY QQQ IWM EFA TLT HYG GLD UUP USO BTC ETH SOL (crypto proxies BTC-USD, ETH-USD, SOL-USD).
- **`factor_cov_annual`**: vols from each factor's full history (SPY 17.9%, QQQ 24.5%, TLT 13.4%, GLD 17.5%,
  USO 37.8%, BTC 66%, ETH 85%, SOL 108%), correlation from the common window 2020-08 to 2026-12 (all 12 trading).
  Selected correlations: SPY-QQQ 0.94, SPY-HYG 0.73, SPY-UUP -0.39, **SPY-BTC 0.27**, BTC-ETH 0.82, BTC-SOL 0.60,
  SPY-TLT 0.06 (the 2022 stock-bond co-movement pulled this from negative toward zero). Positive definite by
  construction (D R D).
- **`ewma_halflife_weeks = 39`**: out-of-sample Gaussian log-likelihood of next-week factor returns, 220 test weeks
  (2022-08 to 2026-10): 8 weeks 37.6, 26: 40.15, **39: 40.21**, 52: 40.15, 104: 39.87, expanding sample 39.72. So
  correlations should move, but slowly (~9 months half-life).
- **`class_beta_prior`** (mean of member OLS betas on the class's factor set; the nonzero keys are the factor set):

| Class | prior betas | residual vol prior |
|---|---|---|
| equity_single | SPY 0.19, QQQ 0.80, IWM 0.03, TLT -0.06, USO 0.03 (about 1.0x the market in total, tilted to Nasdaq) | 22% |
| etf_equity | SPY 1.06 | 10% |
| bond | TLT 0.51, SPY 0.16 | 5.1% |
| commodity | GLD 0.5, USO 0.5 (the two members; weak prior) | 27% |
| fx | UUP 1.0 | 7.6% |
| crypto_major | BTC 0.96, SPY 0.36 | 55% |
| crypto_alt | BTC 0.39, ETH 0.62, SPY 0.15 | 76% |

- **`beta_prior_weeks = 8`**: a holding's betas are `b = (X'X + 8 S)^-1 (X'y + 8 S b_prior)`, `S = diag(factor
  variances)`, so the class prior counts like 8 weeks of data. Chosen by the residual MSE in each following year
  (2016-2026, 199 asset-years, class prior estimated leaving the asset out and using only earlier data), pooled over
  own-history lengths of 8, 13, 26 and 52 weeks. By length: 8 and 13 weeks of history -> best k = 8; 26 weeks -> 2;
  52 weeks -> 0. In plain words: after a year of data, trust the holding's own betas; for a new token, the prior
  matters a lot (8 weeks of own data with no prior: 2.3x the error of k = 8).

### 2.3 VIX blend (equity-like assets)

`log var_h = w * log(var_GARCH,h) + (1 - w) * (log((VIX/100 * s)^2 * h/52) - 2 * bias)`, s = the asset's trailing
52-week RMS weekly return divided by SPY's. Pooled over the 4 equity ETFs and 9 stocks, target = realised variance of
the next 4 weeks, QLIKE loss.

- **Pack values (full sample): weight 0.29, bias 0.146** (implied vol runs ~16% above the realised vol that follows).
- **Out of sample** (fit on 2000-2014, test 2015-2026, 8,047 asset-weeks): GARCH alone 0.509, VIX alone 0.513,
  **blend 0.465** (-8.6% loss vs GARCH alone). For the equity ETFs alone the best weight is ~0 (VIX alone wins:
  0.474 vs 0.513); for single stocks the blend wins (0.466 vs 0.507 GARCH, 0.546 VIX). Both are in `vix_blend.by_class`.

### 2.4 Student-t degrees of freedom by horizon

Non-overlapping 1/4/13/52-week returns, standardised by the GJR term-structure forecast made at the start of the
block, pooled over all 27 series. **Result: `[[7, 5.92], [30, 5.92], [90, 5.92], [365, 5.92]]`.**

| Horizon | n | t MLE df | excess kurtosis (SE) | kurtosis-implied df |
|---|---|---|---|---|
| 7 d | 25,690 | 5.92 | 3.3 (0.4) | 5.8 |
| 30 d | 6,408 | 5.55 | 18.5 (9.0) | 4.3 |
| 90 d | 1,963 | 4.98 | 5.7 (1.3) | 5.1 |
| 365 d | 485 | 5.12 | 2.2 (0.8) | 6.7 |

The expected "tails thin out toward normal" **did not show up**: once returns are scaled by a vol *forecast*, the
error in that forecast (vol-of-vol, March 2020 coming out of a calm year, crypto crashes) keeps multi-week tails fat.
The kurtosis estimate at 30 days is dominated by a few blocks (SE 9), so the table uses the t MLE (more robust),
forced non-decreasing. Today's t5 is close; the fitted value is ~6 at every horizon.

---

## 3. Event impact: how prediction-market events moved the factors

**Method.** 4,331 resolved Polymarket markets (2023-2025, volume >= $10k, sports and crypto price ladders removed)
categorised with the app's own `FactorGraph.detect_text` (top hit; company and price-level factors excluded because
price-level markets are mechanical; markets with no polarity dropped). Each market's daily YES price is signed by the
factors.yaml polarity (so +1 always means "the factor's up reading got more likely"), and the resolution (jump to 0
or 1 at `closedTime`) is appended. Markets of the same event are combined (neg-risk groups: half the signed sum, which
is the probability of the "up" side; others: the mean), then all events of a factor id are stacked and factor
returns are regressed on the signed probability change, with **two-way clustered SEs (event and date)**:

- daily for BTC/ETH/SOL (Binance), TLT (Treasury 20y yield change x 16.6, the duration fitted on weekly TLT) and UUP
  (H.10 broad dollar x 1.25, fitted on weekly UUP), with lags -1, 0, +1 summed;
- weekly for SPY QQQ IWM EFA HYG GLD USO (no daily licence-clean data), price observed at the first daily Polymarket
  point after the Friday close; a Roll-type correction for noisy prices on the weekly estimates (factor 0.63-1.0, i.e. up to +58%; the summed daily lags need none);
- returns winsorised at 5 SD; ids kept only with >= 15 markets and >= 20 independent events (fewer clusters make
  clustered SEs unreliable: this dropped china_taiwan, crypto_regulation, strategic_btc_reserve and 2 tiny ids);
- empirical-Bayes shrinkage toward the factors.yaml prior (`FactorGraph.sensitivity` for each factor proxy), with
  prior SD = max(DerSimonian-Laird between-category spread, 50% of |prior|). The spread is wide (SPY 3.5%, BTC 6%), so
  precise estimates barely move and noisy ones move toward the prior.

`shock` = return if YES minus return if NO, in % of the factor's price (posterior). **Bold** = raw estimate
significant at 5% (|t| >= 1.96).

| id | markets | events | SPY | QQQ | IWM | EFA | TLT | HYG | GLD | UUP | USO | BTC | ETH | SOL |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ai_boom | 655 | 210 | +0.6 | **+1.1** | +0.1 | +0.2 | **+0.6** | -0.0 | -0.6 | +0.1 | -0.5 | -0.5 | -0.2 | -0.1 |
| cpi_inflation (hotter) | 191 | 72 | -0.8 | -0.8 | -1.2 | -0.9 | **-1.1** | -0.4 | +0.3 | +0.3 | +1.1 | -2.6 | -2.4 | -4.6 |
| crypto_etf (approved) | 36 | 26 | +0.6 | +0.8 | +0.6 | -0.2 | +0.9 | +0.2 | **-1.8** | -0.1 | -0.5 | +0.8 | **+5.6** | +2.2 |
| exchange_hack | 51 | 42 | +1.0 | +1.3 | +0.5 | -0.1 | -0.2 | +0.5 | -0.2 | +0.3 | +1.2 | -0.1 | -1.9 | -0.1 |
| fed_rates (tighter) | 538 | 152 | -1.2 | -1.7 | -1.5 | -1.6 | **-1.4** | -0.2 | -1.5 | +0.4 | **+2.9** | +0.2 | +0.9 | +1.4 |
| gov_shutdown | 67 | 32 | -0.4 | -1.1 | -0.6 | +0.1 | -0.0 | +0.0 | +0.1 | -0.3 | +0.4 | +0.3 | -0.4 | -2.3 |
| middle_east_conflict | 786 | 409 | -0.0 | -0.0 | +0.1 | -0.3 | +0.2 | +0.0 | +0.1 | +0.0 | +3.0 | -0.1 | -1.4 | +0.3 |
| oil_opec | 73 | 35 | +0.5 | +0.5 | -0.5 | +1.0 | +0.3 | +0.2 | +0.8 | **-0.6** | +3.7 | -1.7 | -1.8 | -4.1 |
| recession | 110 | 37 | +0.6 | +0.5 | +0.6 | +0.1 | **+1.9** | -0.1 | +0.6 | +0.2 | **-10.8** | +1.1 | -1.2 | -0.8 |
| russia_ukraine | 311 | 186 | -0.2 | +0.3 | -0.2 | +0.2 | +0.4 | -0.0 | +1.0 | -0.2 | +1.3 | +1.5 | +1.7 | +1.8 |
| solana_ecosystem | 83 | 49 | +0.4 | +0.6 | -0.0 | -0.2 | -0.5 | -0.1 | -1.0 | -0.1 | +0.4 | +1.9 | +3.8 | +5.6 |
| stablecoin_law | 24 | 24 | -0.9 | -1.5 | +0.1 | +0.5 | +0.4 | +0.4 | +0.5 | **-0.9** | +0.5 | +1.5 | +3.9 | +3.1 |
| tariffs_trade (more) | 315 | 155 | -0.9 | -1.2 | -1.2 | -0.5 | -0.1 | -0.2 | +0.4 | +0.2 | -1.4 | **-1.9** | **-4.6** | **-4.7** |
| us_10y_yield (higher) | 56 | 23 | -0.4 | -0.7 | +0.5 | -0.8 | **-2.5** | -0.2 | -1.4 | -0.2 | +0.7 | +0.9 | +1.2 | +2.8 |
| us_politics_gop (R wins) | 983 | 352 | **+2.0** | **+2.4** | +2.2 | +0.6 | -0.6 | +0.3 | +0.1 | +0.3 | -0.6 | +3.5 | +5.3 | **+6.3** |

What holds up (sign matches economics, significant, and consistent across related factors):
- **Rates**: a tighter Fed (-1.4%), hotter CPI (-1.1%) and higher-yield markets (-2.5%) all push TLT down; recession
  odds push it up (+1.9%). Equities move the expected way for Fed/CPI but are not individually significant (weekly data).
- **US politics**: Republican/Trump odds up -> SPY +2.0%, QQQ +2.4%, SOL +6.3% (BTC +3.5%, ETH +5.3% just below
  significance): the 2024 "Trump trade".
- **Tariffs**: more tariffs -> crypto down (BTC -1.9%, ETH -4.6%, SOL -4.7%), equities -1% (not significant).
- **Recession -> oil -10.8%** (USO), and **crypto ETF approval -> ETH +5.6%**.

Treat with suspicion: fed_rates -> USO +2.9%, crypto_etf -> GLD -1.8%, stablecoin_law -> UUP -0.9%, oil_opec ->
UUP -0.6%. **18 of 180 cells are significant at 5% where ~9 would be by chance**, so about half the bold cells could be
noise. The pack gives `se`, `raw`, `raw_se` and `prior` so the live code can show the uncertainty or fall back.

---

## 4. Backtest: today's heuristic vs the fitted model

**Setup.** 16 synthetic retail portfolios (S&P only, 60/40, retiree income, equity-heavy, tech-concentrated, index +
megacaps, 50% TSLA, dividend/value, global diversified, commodity tilt, bonds only, index + 20% BTC, multi-asset with
crypto, crypto-heavy, crypto alts, "yolo"), fixed weights rebalanced weekly. Every Friday 2015-01 to 2026-11
(crypto portfolios from 2019-2021, when a year of history and a class fit exist), forecast the next week's
(and, non-overlapping, the next 4 weeks') 95% VaR and 97.5% ES using only data before that Friday.

- **Heuristic** = today's model exactly: `CovarianceModel.parts` (factors.yaml ticker/class vols and 4-factor
  loadings) with 10% diagonal shrink, multivariate t with 5 df. (Re-implemented from the prior path because
  `risk.py` is being changed to read this pack.)
- **Fitted** = the live recipe: each holding's vol from its own trailing 52 weeks (GJR with its class's parameters,
  long-run variance shrunk 52 weeks toward the class level), VIX blend for equity-like assets, correlation from the
  factor model (EWMA 39-week factor covariance, ridge betas toward the class prior, residual vol shrunk toward the
  class prior), t with the fitted df. GARCH parameters and class priors **refit every January on data before that
  year**; the VIX weights used are the ones fitted on 2000-2014 (w 0.46, bias 0.28).

| 95% VaR, pooled over portfolios | weeks | breach rate (target 5%) | Kupiec p | Christoffersen p | ES Z2 (2.5%) | bias stat (target 1) | portfolios passing Kupiec |
|---|---|---|---|---|---|---|---|
| **1 week, heuristic** | 8,510 | 4.34% | 0.004 | < 0.001 | -0.04 | 1.03 | 15/16 |
| **1 week, fitted** | 8,510 | **4.76%** | **0.30** | 0.017 | -0.07 | 1.02 | 15/16 |
| 4 weeks, heuristic | 2,117 | 4.06% | 0.041 | 0.91 | +0.07 | 1.12 | 15/16 |
| 4 weeks, fitted | 2,117 | **5.15%** | **0.75** | 0.10 | -0.17 | 1.16 | 16/16 |

The average hides the main difference. **By period (1 week):**

| Period | heuristic breach | fitted breach | heuristic ES Z2 | fitted ES Z2 |
|---|---|---|---|---|
| calm 2016-2019 | 3.0% (too cautious) | **5.0%** | +0.42 | -0.14 |
| COVID 2020 | 9.0% | **6.4%** | -3.39 (fails) | -1.51 |
| 2022 | 12.4% | **7.9%** | -1.67 (fails) | -0.22 |
| 2023-2026 | 2.5% (too cautious) | **3.6%** | +0.50 | +0.29 |

The heuristic is right on average only because it is too cautious in calm years and badly wrong in crises (breaches
cluster: Christoffersen p < 0.001). The fitted model tracks the regime. **By portfolio (1 week)** the fitted model is
closer to 5% for every equity/bond portfolio (e.g. 50% TSLA: 3.1% -> 6.3%; tech-concentrated 3.5% -> 4.5%), but it is
**too cautious for crypto** (crypto-heavy 2.8%, crypto alts 3.2%, index + BTC 2.9%; heuristic 3.9-4.2%): the class
long-run vol for crypto is learned from the 2017-2021 years and crypto vol has fallen since.

A sharper score (the quantile "tick" loss of the VaR, lower is better): 1 week 32.4 vs 33.8 bp (fitted better,
paired t -1.5, not significant); 4 weeks 72.6 vs 72.0 (tie). So the gain is in calibration across regimes, not in a
large average-loss improvement.

---

## 5. Honest caveats

- **Look-ahead in scalar settings.** k = 8, n0 = 52, half-life 39 and the t df were chosen on the full sample (each
  is one number chosen by an out-of-sample criterion); GARCH parameters, class priors and VIX weights in the backtest
  are point-in-time. The p-values pool 16 correlated portfolios, which overstates the effective sample.
- **Weekly data only** for equities. Daily GARCH parameters cannot be read off these; the live code should run the
  recursion on weekly returns built from its daily cache (Friday closes) or convert persistence (`p_daily ~ p_weekly^(1/5)`).
- **Crypto vol prior is too high for today** (see backtest). Consider a shorter window for the crypto class long-run
  vol in a later refit.
- **Single-stock class is today's large caps** (survivorship). The class prior is tilted to Nasdaq (QQQ 0.8).
- **Commodity and fx priors rest on 1-2 members** (GLD/USO, UUP): weak.
- **Event shocks**: (1) "by date X" markets decay toward NO as time passes with no news, which can correlate with
  any trend in returns over the same months; (2) the market price is a noisy measure of the true probability
  (attenuation, partly corrected); (3) pre-event Deltas are "the world as priced then" (2016: futures fell on
  election night, the S&P closed +1.1% the next day); (4) categorisation is the app's keyword taxonomy, so some
  markets are miscategorised (e.g. "Trump says 'tariff' at a rally" counts as tariffs_trade); (5) about half the
  significant cells may be chance. Keep a model-error band of at least 50% of |shock| on top of `se`.
- **Not done**: DVOL for crypto, HAR, FHS, regime mixtures, odds calibration (M4) and event-event correlation (M5).

## 6. Pack keys (for the integrating code)

`factors`, `factor_proxy`, `factor_vol_annual`, `factor_cov_annual`, `factor_corr`, `ewma_halflife_weeks`,
`factor_garch`, `class_garch` (+ `class_members`), `class_beta_prior`, `class_resid_vol`, `beta_prior_weeks`,
`long_run_var_prior_weeks`, `vix_blend` (`weight`, `bias`, `formula`, `by_class`), `t_df_by_horizon_days`,
`event_factor_shocks` (`shock`, `se`, `n_markets`, `n_events`, `raw`, `raw_se`, `prior`; units in
`event_factor_shocks_units`), `backtest`, `sources`, `params_frequency` = weekly, `version`, `fitted_at`.
