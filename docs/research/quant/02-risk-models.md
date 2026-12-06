# 02: Risk models for Sidereon: forecasting a retail portfolio's value distribution over 1 week to 1 year

Scope: how to forecast the distribution of a retail portfolio (stocks, ETFs, BTC/SOL/altcoins, stablecoins) over
1 week to 1 year, accurately enough to be honest about crashes and fast enough to run per request. This goes beyond
`docs/research/03-methodology.md` section 4 and replaces the prior-based covariance in
`backend/app/services/risk.py` (`CovarianceModel`).

Labels: **[paper]** peer-reviewed or working paper, **[book]** textbook, **[doc]** vendor or official
documentation, **[blog]** unreviewed, **[estimate]** our own arithmetic or judgement.

---

## TL;DR

1. **The biggest error today is the volatility level, not the correlation shape.** The code uses a fixed annual vol
   per asset class (`matching.py`: class default, unknown crypto 0.95) whatever the market is doing. Volatility
   clusters: when the VIX is at 35, one-month S&P vol is about twice its long-run level, and a fixed 16% prior misses
   that completely. A **GJR-GARCH(1,1) with variance targeting**, fitted nightly on daily returns and turned into a
   **term structure** (current vol decaying back to long-run vol over the horizon), fixes most of this. GJR/TARCH is
   "most often the best forecaster" across equity indices and FX, model rankings barely change with horizon, the
   longest estimation window is best, weekly re-estimation is enough, and a Gaussian likelihood is fine for the vol
   forecast (Brownlees, Engle & Kelly 2011) [paper].
2. **Blend in implied vol where it is free** (VIX family from Cboe/FRED, BTC/ETH DVOL from Deribit). At about a
   one-month horizon, implied vol beat GARCH in 17 of 18 studies in the Poon & Granger (2003) survey [paper], and a
   13-index study found implied vol best at 22 days while HAR was best at 1 day [paper]. Implied vol runs above
   realized on average (variance risk premium), so blend it with a fitted weight and a bias correction. Never use it raw.
3. **Covariance = an observable factor model with about 12 liquid factors** (US equity, Nasdaq/growth, small caps,
   ex-US, rates, credit, gold, USD, oil, BTC, ETH, SOL/alt basket). Factor correlations come from an EWMA/DCC estimate
   on daily (or weekly, for crypto-vs-equity pairs) returns. Asset betas are estimated from history and **shrunk toward
   today's hand-set loadings**, which become the Bayesian prior instead of being thrown away. Assets with short history
   (new tokens) fall back to the prior plus their own short sample, weighted by sample size. This is Grinold & Kahn /
   Paleologo practice and solves the short-history problem without per-asset hacks.
4. **Tails: filtered historical simulation (FHS)** for the full report. GARCH-filtered standardized residuals of the
   factors are bootstrapped as whole cross-sectional days (this keeps crash co-movement and fat tails without assuming a
   copula), and the GARCH recursion runs along each path. GARCH-skew-t, GARCH + EVT and FHS were the only consistently
   acceptable VaR methods in Kuester, Mittnik & Paolella (2006) [paper]. For the live slider, keep the existing one-step
   multivariate-t engine, but feed it the GARCH term-structure covariance and a **horizon-dependent t degree of
   freedom** (t5 at one year overstates kurtosis, since returns get closer to normal as you aggregate them).
5. **Regimes: later, and only if the backtest asks for them.** Markov-switching GARCH improves VaR/ES at 1-10 days,
   "especially for stock return data" (Ardia et al. 2018) [paper], and regime models reproduce the jump in correlation
   in bear markets (Ang & Bekaert 2002; Longin & Solnik 2001) [paper]. A cheaper honest version comes first: a 2-state
   HMM stress probability that mixes in a **stress correlation matrix**, plus historical stress replays (2008, Mar 2020,
   2022, FTX) shown to the user.
6. **Drawdown is the number retail users feel.** Show P(drawdown >= 20% within the horizon), the median and the
   1-in-20 max drawdown, and P(back to today's value by the horizon end). These need path simulation (weekly steps with
   a discrete-monitoring correction is enough).
7. **Prove calibration with a walk-forward harness**: weekly forecasts with point-in-time data on 20-30 synthetic
   retail portfolios, then Kupiec POF + Christoffersen independence on VaR95/99, Acerbi-Szekely Z2 on ES (fail below
   -0.70), PIT/Berkowitz for the whole distribution, QLIKE for vol, a bias statistic per asset, and **non-overlapping
   windows** for multi-week horizons. The baselines to beat are the current prior model, RiskMetrics EWMA and plain
   historical simulation.
8. **Cost is small.** GARCH fitting is about 1-5 ms per asset in Rust [estimate], so nightly refits of a few
   thousand tickers take seconds. At request time we only assemble `B Sigma_F B' + D` (N x N, microseconds) and run the
   existing engine. FHS paths with daily steps: 20k paths x 63 days x ~40 series is about 50M updates, roughly
   50-150 ms on rayon [estimate].

---

## 0. What the code does today (and what is wrong with it)

| Piece | Today | Problem |
|---|---|---|
| Vol per asset | `TickerProfile.vol` from YAML/class defaults (`matching.py` ~L221: class `vol`, unknown crypto 0.95) | Static. Ignores vol clustering, today's level, and the asset's own history. The largest source of error at 1w-3m. |
| Correlation | `corr = L L'` from hand-set loadings on 4 orthogonal factors (eq, crypto, rates, gold), `risk.py` `CovarianceModel.parts` | Unestimated. Cannot follow regime shifts (BTC-SPX correlation went from 0.01 in 2017-19 to 0.36 in 2020-21, IMF 2022 [paper/blog]). Only 4 factors, so tech vs energy vs small caps share one equity factor. |
| Shrinkage | `Sigma = 0.9 S + 0.1 diag(S)` (`SHRINK = 0.10`) | Ledoit-Wolf form with no sample, so the intensity cannot be estimated. With a factor model it is not needed. |
| Tails | One chi-square per path, so the multivariate t has nu = 5 at every horizon (`sim.rs` `run_chunk`, `STUDENT_T_DF`) | Same tail weight at 1 week and 1 year (wrong: aggregated returns get closer to normal, Cont 2001 [paper]). Same nu for BTC and a bond ETF. |
| Time structure | Single terminal step, `chol * sqrt(T)` | No vol mean reversion over the horizon and no drawdown. |
| Doc vs code | 03-methodology 4.1 says "Ledoit-Wolf of the sample covariance of weekly log returns (2-3 y)" | The code never fetches return history for risk (`portfolio_history.py` fetches prices only for the value chart). |
| Validation | None | We cannot say whether "VaR95 = -8%" is right. |

The event layer (Bernoulli jumps, Gaussian copula across events, the event-variance subtraction with a 0.5 floor) is
sound and stays. This document is about the **diffusion** part and its validation.

---

## 1. Volatility forecasting at 1 week to 1 year

### 1.1 Candidates

Notation: `r_t` is the daily log return, `sigma_t^2` the conditional variance, `h` the horizon in trading days.

**EWMA (RiskMetrics 1996)** [doc: RiskMetrics Technical Document, 4th ed., J.P. Morgan/Reuters 1996]

```
sigma_t^2 = lambda * sigma_{t-1}^2 + (1 - lambda) * r_{t-1}^2        lambda = 0.94 (daily), 0.97 (monthly use)
h-day variance = h * sigma_t^2                                        (square-root-of-time)
```

It has no parameters to fit and is robust, but it has **no mean reversion**: today's level is projected flat over the
whole horizon. After a spike it overstates 3-12 month risk; in calm periods it understates it. Zumbach's
RiskMetrics 2006 replaced it with a long-memory ARCH (a sum of EWMAs with logarithmically decaying weights,
tau1 = 4 days to tau0 = 1560 days, Student-t residuals with nu = 5), designed "to reach long risk horizons, up to one
year", with the same parameters for all series [doc: Zumbach 2006, RiskMetrics Group; SSRN 1420185].

**GARCH(1,1) and GJR-GARCH(1,1)** [paper: Bollerslev 1986; Glosten, Jagannathan & Runkle 1993, JF 48(5)]

```
sigma_t^2 = omega + (alpha + gamma * 1{r_{t-1} < 0}) * r_{t-1}^2 + beta * sigma_{t-1}^2
persistence  p = alpha + beta + gamma/2
long-run var  sigma_bar^2 = omega / (1 - p)
```

**Variance targeting** (Engle & Mezrich 1996): set `omega = sigma_bar^2 (1 - p)`, with `sigma_bar^2` taken from the
long sample (shrunk toward the class prior for short histories). Only `(alpha, beta, gamma)` are then optimized. This
is faster, more stable, and the long-run level becomes an explainable number.

**Term structure (the key formula for our horizons)**: the expected daily variance k days ahead is

```
E_t[sigma_{t+k}^2] = sigma_bar^2 + p^(k-1) * (sigma_{t+1}^2 - sigma_bar^2)
Var_t(R_{t,t+h})  = sum_{k=1..h} E_t[sigma_{t+k}^2]
                  = h*sigma_bar^2 + (sigma_{t+1}^2 - sigma_bar^2) * (1 - p^h)/(1 - p)
half-life of a vol shock = ln(0.5)/ln(p):   p = 0.97 -> 23 days, 0.98 -> 34, 0.99 -> 69, 0.995 -> 138
```

Worked example [estimate]: p = 0.98 and current vol twice the long-run vol. The horizon-average vol ratio is 1.97x
at 1 week, 1.86x at 1 month, 1.65x at 3 months, 1.45x at 6 months and 1.26x at 1 year. So **the regime matters a lot
for 1w-3m and fades toward 1y**, which is exactly the range Sidereon covers (`MODEL_HORIZONS = (30, 90, 365)`).

**HAR on daily data** [paper: Corsi 2009, J. Fin. Econometrics 7(2):174-196]

```
log RV_{t+1:t+h} = c + b_d log RV_t + b_w log RV_{t-4:t} + b_m log RV_{t-21:t} + e        (direct, one regression per h)
```

It is fitted by OLS. True realized variance needs intraday data, which we do not have for free. With daily **OHLC**
bars (Yahoo and Binance both provide them) use a **range-based** estimator per day: Parkinson, Garman-Klass or
Yang-Zhang. These are 5-8x more efficient than squared close-to-close returns [paper: Alizadeh, Brandt & Diebold 2002,
JF 57(3)]. Fit in **logs**: a levels HAR can forecast negative variance right after a crash [blog: mmerino90], and
level-HAR loses to log-HAR at every horizon [paper: arXiv 2607.05291].

**Implied volatility** [paper: Poon & Granger 2003, JEL 41(2); Busch, Christensen & Nielsen 2011, J. Econometrics
160(1)]: VIX (S&P 30-day), VXN (Nasdaq), VIX3M/VIX6M/VIX1Y (term structure), OVX (oil), GVZ (gold), MOVE (rates; not
free), and BTC/ETH **DVOL** (Deribit 30-day, free public API).

### 1.2 What wins out of sample

| Evidence | Finding |
|---|---|
| Poon & Granger 2003 survey (93 papers, 66 with pairwise comparisons) [paper] | Implied > GARCH in **17 of 18** comparisons; implied > historical in 76% of 34; historical vs GARCH is a draw (22 vs 17). Implied is "best but biased" (too high). |
| Hansen & Lunde 2005 (330 models, SPA test) [paper] | For FX nothing beats GARCH(1,1); for IBM stock GARCH(1,1) "is clearly inferior to models that can accommodate a leverage effect" (1-day horizon). |
| Brownlees, Engle & Kelly 2011, J. Risk 14(2) [paper] | Across equity indices, sector indices and FX, 1990-2008: **TARCH (= GJR) "is most often the best forecaster"**; "model rankings are insensitive to forecast horizon" (1 day to 1 month); "using the longest possible estimation window gives the best results"; re-estimate "at least once per week"; "no benefit to using the heavier-tailed Student t likelihood" for vol forecasting. At 1 month the asymmetric-vs-symmetric gap becomes insignificant. In fall 2008, one-month QL losses were about **2x** normal (squared-return proxy) and **4x** (RV proxy), but still within 99% intervals. TARCH vs GARCH cut vol forecast errors by 4.3-7.7%. |
| Christoffersen & Diebold 2000, REStat 82(1) [paper] | Model-free: "volatility forecastability decays quickly with horizon"; it matters for horizons up to about 10-20 days. Beyond that, the long-run level (sigma_bar) is most of the forecast, so **getting sigma_bar right matters as much as the dynamics**. |
| 13-index comparison, GJR vs HAR vs implied at 1/5/22 days [paper: Essex repository] | HAR best at 1 day, mixed at 1 week, **implied best at 22 days**. |
| Busch, Christensen & Nielsen 2011 [paper] | Implied vol carries incremental information beyond HAR-RV for S&P, FX and bonds, out of sample. |
| 27 assets, 2015-2026, 22-day horizon [blog: github mmerino90] | GARCH beats HAR on QLIKE in 24 of 27 assets (pooled ratio 0.93, p = 0.04); HAR beats on MSE. **Level calibration matters more than model choice** [blog: aryans1505]. |
| Crypto: DVOL [paper: MDPI Stats 2023 Realized-GARCH-MIDAS-X; arXiv 2010.07402] | DVOL was the best predictor for 10-day BTC/ETH vol in one study; another (2018-2020 ATM IV, pre-DVOL) found IV no better than ARCH. Mixed, so blend it, and let the backtest set the weight. |

**Reading for Sidereon**: at 1w-1m, GJR-GARCH with a good long-run anchor is the robust workhorse and implied vol adds
real information. At 3m-1y the forecast is mostly `sigma_bar`, so the estimation of the **long-run level** (long
window, shrinkage to class priors, crisis periods included) is where effort pays off. HAR adds little over GJR when we
only have daily data; consider it later as a combination member.

### 1.3 Recommended vol recipe

Per asset (or per factor, see section 2), nightly:

1. Daily log returns from adjusted closes, as long as available (up to 10-15 y for stocks/ETFs, since 2017 for major
   coins). Crypto uses 365 days/year; equities 252. Annualize consistently.
2. `sigma_bar^2` = long-sample variance, shrunk to the class prior: `sigma_bar^2 = (n s^2 + n0 prior^2)/(n + n0)`,
   n0 of about 250 days [estimate]. For n >> n0 the data dominate.
3. GJR-GARCH(1,1), variance targeted, Gaussian QMLE, constraints `alpha >= 0, gamma >= 0, p < 0.999`. If the fit fails
   or `p > 0.995`, fall back to RiskMetrics-2006-style long-memory weights (no fit needed).
4. Horizon variance from the term-structure formula for h = 5, 21, 63, 126, 252.
5. Where implied vol exists (SPY/QQQ/IWM/GLD/USO via Cboe indices, BTC/ETH via DVOL):
   `log sigma_h = w_h * log(sigma_h^GARCH) + (1 - w_h) * (log(IV_h) - VRP_h)`.
   Fit `w_h` and `VRP_h` (the average log gap between IV and subsequent realized vol) by QLIKE in the walk-forward
   harness, **per asset class, not per asset**. Expect w of about 0.4-0.6 at 1 month [estimate]. Use the VIX term
   structure (VIX9D, VIX, VIX3M, VIX6M, VIX1Y) to pick the matching tenor. Single stocks get the IV signal through
   their beta to the index factor.
6. Single names: vol = factor vol (with IV blend) + idiosyncratic GARCH (section 2). This also explains why NVDA is
   riskier than SPY in a way users understand.

**QLIKE** is the loss to use (robust to the noisy proxy, scale-free) [paper: Patton 2011, J. Econometrics 160(1)]:
`QLIKE = r^2/sigma^2 - log(r^2/sigma^2) - 1` (with r^2 replaced by the horizon realized variance).

---

## 2. Correlation and covariance

### 2.1 Options

| Method | What it is | Fit for us |
|---|---|---|
| Sample covariance | `S = R'R/T` | Unusable alone: N up to 50, crypto history short, and not positive-definite when assets have different histories. |
| Ledoit-Wolf linear shrinkage [paper: LW 2003 JEF 10(5); 2004 JMVA 88(2); 2004 JPM 30(4)] | `Sigma = d F + (1-d) S`, with d estimated in closed form | Good default for a **dense** matrix with a common history. The constant-correlation target fits poorly across asset classes; single-factor or identity targets are safer. "No one should use the sample covariance matrix for portfolio optimization" (LW 2004). |
| Nonlinear shrinkage [paper: LW 2017 RFS 30(12); 2020 AoS 48(5)] | Shrinks each eigenvalue separately; the 2020 analytical version is about 20 lines of code | Its gains show at N/T of about 0.1-1 (hundreds of stocks). With 10-15 factors and 1000+ days, N/T is about 0.01 and linear shrinkage is enough. |
| Marchenko-Pastur denoising [book: Lopez de Prado 2020, *Machine Learning for Asset Managers*, ch. 2; paper: Laloux et al. 1999 PRL 83] | Eigenvalues below `lambda_+ = sigma^2 (1 + sqrt(N/T))^2` are noise; replace them with their average (constant residual eigenvalue method), keep the trace | Same as above: valuable when N/T is large. For our factor covariance it is a no-op; useful if we ever estimate a dense stock-level matrix. |
| Statistical factors (PCA) [book: Paleologo 2025 *Elements of Quantitative Investing*, statistical-models chapters; Tsay ch. 9] | Factors = top eigenvectors of the returns | Accurate but **not explainable** ("PC3 exposure") and unstable in sign and order. Use only as a diagnostic: how much variance do our observable factors miss? |
| Fundamental / observable factor model [book: Grinold & Kahn 2000, ch. 3; Paleologo 2021 *Advanced Portfolio Management*, factor-model chapters] | `r_i = sum_k b_ik f_k + e_i`, factors = ETF/coin returns, b by time-series regression | **Best fit.** Explainable ("you are 1.3x Nasdaq and 0.4x BTC"), well-conditioned by construction, short histories handled through b priors. |
| DCC-GARCH [paper: Engle 2002 JBES 20(3)] | `Q_t = (1-a-b) Q_bar + a z_{t-1} z_{t-1}' + b Q_{t-1}`, `R_t = diag(Q_t)^-1/2 Q_t diag(Q_t)^-1/2` on GARCH-standardized residuals | Two parameters for the whole factor block, cheap at K of about 12. Laurent, Rombouts & Violante 2012 (JAE 27(6)) compared about 125 multivariate GARCH models: in calm periods many simple models tie; in turbulent periods DCC with leverage in the variances tends to do best [paper; summary from abstract-level sources]. |
| EWMA correlation | DCC with fixed a = 1 - lambda, b = lambda, no mean reversion | Fine for phase 1. Pick the half-life by QLIKE/likelihood on the walk-forward, not by eye. |

### 2.2 Recommended structure: observable factors + shrunk betas + idiosyncratic GARCH

```
r_i,t = alpha_i + sum_k b_ik f_k,t + e_i,t                         (daily; weekly for crypto-equity, see 2.4)
Sigma_h = B Sigma_F,h B' + D_h                                      Sigma_F,h: K x K factor covariance at horizon h
                                                                    D_h: diagonal idiosyncratic variances at horizon h
```

**Factor set** (about 12, all with long free daily history) [estimate]:

| Factor | Proxy | Notes |
|---|---|---|
| US equity | SPY (or VTI) | the market |
| Growth/tech | QQQ minus beta x SPY (orthogonalized) | separates NVDA from XOM |
| Small caps | IWM orthogonalized | |
| Ex-US | EFA, EEM | for ADRs and international ETFs |
| Rates | IEF or TLT (or FRED DGS10 changes x duration) | |
| Credit | HYG orthogonalized vs IEF | captures risk-off |
| Gold | GLD | |
| USD | UUP or FRED DTWEXBGS | |
| Oil | USO or FRED DCOILWTICO | energy names |
| BTC | BTC-USD | |
| ETH | ETH orthogonalized vs BTC | |
| Alt/SOL | SOL orthogonalized vs BTC, or an equal-weight top-20 alt basket | new tokens map here |

Optional second level: sector ETFs (XLK, XLF, XLE, XLV, ...) orthogonalized against the market, so that two
semiconductor stocks correlate more than a chip maker and a bank.

**Betas: shrink toward today's hand-set loadings.** The YAML loadings in `FactorGraph` become the prior mean:

```
b_i = (X'WX + Lambda_0)^-1 (X'W r_i + Lambda_0 b_i^prior)            ridge regression toward the prior
W = EWMA weights (half-life ~ 1-2 y for betas) [estimate];  Lambda_0 = n0 * diag(Var(f)) with n0 ~ 120 days
```

This is the Bayesian beta adjustment of Vasicek 1973 (JF 28(5)) in multivariate form, and it degrades gracefully:
an asset with 30 days of history gets mostly the prior; one with 10 years gets mostly the data.

**Idiosyncratic risk**: GJR-GARCH on `e_i` (or EWMA if the history is under about 500 days), with long-run
idiosyncratic variance shrunk toward a class prior (e.g. large-cap idio vol of about 20%, small-cap 40%, alt-coin
idio vs BTC of about 60-80%) [estimate, to be measured].

**Factor covariance at horizon h**: `Sigma_F,h = diag(sigma_F,h) R_F diag(sigma_F,h)`, with `sigma_F,h` from the
section 1 recipe (GARCH term structure + IV blend) and `R_F` from DCC (or EWMA in phase 1), mean-reverting toward the
long-run correlation `R_bar` over the horizon the same way vol does:
`R_h ~ R_bar + p_c^h/2 * (R_t - R_bar)` [estimate, approximate DCC term structure], then a Ledoit-Wolf-style blend
toward the identity with intensity estimated on the standardized residuals.

Because `B Sigma_F B' + D` is positive definite when D > 0, **no jitter, nearest-PSD repair or ad-hoc diagonal
shrinkage is needed** (`SHRINK = 0.10` and most of `cholesky_with_jitter` become safety nets only).

### 2.3 Short histories (new tokens, IPOs, new ETFs)

Three approaches, in order of preference:

1. **Factor proxy** (above): beta to BTC/ETH/alt basket from whatever history exists, shrunk to the class prior
   (new-token prior from the matching layer, e.g. crypto_beta 1.6 and vol 0.95 today).
2. **Stambaugh 1997 / Page 2013 backfill** [paper: Stambaugh 1997 JFE 45(3); Page 2013 FAJ 69(1)]: estimate on the
   overlapping window, then backfill the missing history from the long-history factors plus **resampled residuals**
   (Page's non-normal version). Needed only for FHS, which wants a full panel of residual days. The factor structure
   already does this implicitly: we bootstrap factor days and draw the idiosyncratic part separately.
3. **ETF look-through**: for ETFs with short history but known holdings, use the holdings' factor exposures (the
   existing `sectors` weighting in `CovarianceModel.loadings` does a simple version of this).

Be honest in the UI: "This token has 4 months of history; we assume it behaves like a typical alt-coin (1.6x BTC,
95% vol) until it has more."

### 2.4 Asynchronous prices and the crypto-equity correlation shift

- Crypto trades 24/7 (the CoinGecko/Binance daily close is 00:00 UTC); US equities close at 21:00/20:00 UTC; ex-US ETFs
  hold stale prices. Daily correlations between them are **biased toward zero** (the Epps effect). Fixes: estimate
  crypto-equity and international correlations on **weekly** (Wednesday-to-Wednesday) returns, or add one lead/lag term
  (Dimson 1979, JFE 7(2)). Align crypto weekends to the next equity close.
- **The crypto-equity correlation moved**: BTC-S&P daily correlation was 0.01 over 2017-2019 and 0.36 over
  2020-2021; spillovers rise in stress episodes (IMF blog, Adrian, Iyer & Qureshi 2022) [paper/blog]. A full-history
  constant correlation is therefore wrong. Use an EWMA/DCC correlation with a half-life of about 6 months for that
  block [estimate, set by walk-forward likelihood], mean-reverting toward a long-run value estimated from 2020 onward.

### 2.5 Stress correlation

- "Correlations go to 1 in crashes" is roughly right **for the left tail**: Longin & Solnik 2001 (JF 56(2), extreme
  value theory on 5 markets 1958-1996) reject normality in the negative tail but not the positive one: "it is a bear
  market, rather than volatility per se, that is the driving force in increasing international correlation" [paper].
  Ang & Bekaert 2002 (RFS 15(4)) find a high-vol regime with higher correlations and lower means [paper].
- Naive "conditional on high vol" correlations are biased upward even with no real change (Forbes & Rigobon 2002,
  JF 57(5)) [paper], so estimate stress correlation from **joint left-tail behaviour**, not from high-vol windows.
- Three tools, cheapest first:
  1. **t copula / multivariate t**, which has tail dependence (the Gaussian has none). For the bivariate t with nu and
     rho: `lambda_L = 2 t_{nu+1}( -sqrt((nu+1)(1-rho)/(1+rho)) )` [book: McNeil, Frey & Embrechts 2015, ch. 7].
     With nu = 5: rho 0.3 gives lambda = 0.12, 0.5 gives 0.21, 0.8 gives 0.45; with nu = 8 at rho 0.5 it is 0.12
     [estimate, computed]. Our engine's single chi-square per path already gives this.
  2. **FHS** on cross-sectional residual days (section 3): March 2020 is replayed as a joint day, so crash
     co-movement is empirical.
  3. **Stress-regime mixture** (section 4): mix in `R_stress`, estimated from the worst 5-10% of market weeks,
     shrunk toward `R_bar` and rescaled for the Forbes-Rigobon bias.

---

## 3. Fat tails and tail dependence

### 3.1 Options

| Method | Idea | Strength | Weakness |
|---|---|---|---|
| Normal VaR | `mu + z_a sigma sqrt(h)` | trivial | Badly underestimates daily and weekly tails; no tail dependence. |
| Student-t / skewed-t marginals [paper: Hansen 1994; Fernandez & Steel 1998 JASA 93] | GARCH with t or skew-t innovations | captures the excess kurtosis left after GARCH (Bollerslev 1987) and crash skew | A parametric shape. |
| Multivariate t (one chi-square per path, today) | common nu | tail dependence for free, cheap | One nu for all assets; does not shrink with horizon. |
| Meta-t / grouped t copula [book: MFE 2015 ch. 7; Christoffersen 2012 ch. 9] | t copula + separate marginals | per-asset tails + tail dependence | more parameters; fitting nu by ML takes a little work |
| Historical simulation (HS) | resample past returns | no model | ignores the current vol level; "hidden dangers" (Pritsker 2006, JBF 30(2)); slow to react |
| **Filtered HS (FHS)** [paper: Barone-Adesi, Giannopoulos & Vosper 1999 JFM 19(5); 2002 EFM 8] | GARCH-standardize, bootstrap the residual vectors, re-apply today's GARCH vol along the path | empirical tails and empirical cross-dependence, conditioned on today's vol | needs a full panel of residuals (solved by factor FHS); a backtest has little power to detect the remaining problems (Pritsker) |
| **Conditional EVT** [paper: McNeil & Frey 2000, JEF 7(3-4)] | GARCH filter, then a GPD fit to the residual tail beyond a threshold | best-founded 99%+ tail | an extra fit; small samples in the tail; mostly a 1-day tool |

Evidence: Kuester, Mittnik & Paolella 2006 (JFEC 4(1), 30+ years of daily NASDAQ, 1000-day rolling window): "most
approaches perform inadequately"; the acceptable ones were **GARCH-skew-t, GARCH-EVT (McNeil-Frey) and FHS (with
normal or skew-t filter)**, with the hybrid GARCH-EVT slightly ahead of FHS [paper, as summarised by citing papers].
A literature review counts EVT best in 83% of its comparisons and FHS in 63% [paper: review cited via search]. A later
expectile study did **not** find EVT improved on GARCH-skew-t [paper: Taylor, Oxford].

### 3.2 Which one for an honest retail tool

**FHS on factor residuals, with a skew-t (or t) GARCH filter, for the full report; parametric multivariate-t for live
sliders.** Reasons:

- FHS does not ask us to choose a copula or a tail index. Crash co-movement (BTC -40% the same week SPY -12% in
  March 2020) is in the data and comes back exactly. That is the honest answer to "what if 2020 happens again".
- It rescales history to today's vol, so it is not stuck in calm or crisis like plain HS.
- EVT matters at 99.5%+ daily quantiles. Retail horizons are weeks to months at 95%: sums of 5-250 daily residuals,
  where the GPD refinement of the daily tail is diluted. **Skip EVT** unless the backtest shows the 99% weekly tail
  is too thin. A cheap alternative: inflate the bootstrapped residual tails with a GPD-smoothed tail beyond the 2.5%
  quantile [estimate].

**Horizon-dependent tails in the fast mode.** If the live slider keeps the one-step engine, set nu by horizon from the
FHS output (match the kurtosis or the 1% quantile of the FHS h-day portfolio return), e.g. nu of about 4-5 at 1 week,
6-8 at 1 month and 10-20 at 1 year [estimate, to be calibrated]. Under GARCH, kurtosis at monthly horizons stays
above normal because of vol clustering and leverage, but falls toward 3 at a year. Better still: calibrate nu so the
parametric VaR/ES match the FHS ones for the user's portfolio, cached nightly per horizon.

**Skew**: crash risk is negative skew at 1w-3m (GJR leverage across days creates it automatically in FHS paths). The
one-step engine can add it with a skewed-t (Azzalini or Hansen 1994) or by using FHS quantiles directly.

### 3.3 Stablecoins and "zero vol" assets

Stablecoins are not zero risk. USDC traded at about $0.87 in March 2023 (the SVB weekend) and UST collapsed to near
zero in May 2022. Model each stablecoin as zero diffusion plus a **depeg event jump** (small annual probability, loss
severity distribution) through the existing event machinery, with the probability set per issuer class (fiat-backed
vs algorithmic) [estimate]. Show it: "USDC: small but real depeg risk."

---

## 4. Regimes

### 4.1 Model

2-3 state Hidden Markov model / Markov switching [paper: Hamilton 1989, Econometrica 57(2); book: Ang 2014,
*Asset Management* (regime-switching examples in the long-horizon and rebalancing chapters); paper: Ang & Timmermann
2012, Annual Review of Financial Economics 4]:

```
s_t in {calm, stressed, (crisis)},  P(s_t = j | s_{t-1} = i) = P_ij
x_t | s_t = j ~ N(mu_j, Sigma_j)          x_t = weekly (SPY, BTC, HYG-IEF spread return, d log VIX)
```

Fitted by Baum-Welch (EM). The filtered probability `pi_t = P(s_t | data to t)` comes from the forward recursion.
Over horizon H the state distribution is `pi_t' P^k`, which gives the probability of spending time in the stress
state before the horizon.

**Use in the simulation**: per path, draw the regime path from `pi_t` and `P` (weekly steps); in stressed weeks scale
factor vols by `m_stress` and use `R_stress` instead of `R_t`. Means stay at 0 (no return forecasting from regimes).

### 4.2 Evidence it helps

- **Ardia, Bluteau, Boudt & Catania 2018** (IJF 34(4)): MSGARCH gives "more accurate Value-at-Risk, expected
  shortfall, and left-tail distribution forecasts than their single-regime counterparts for daily, weekly, and ten-day
  equity log-returns"; the gains are "especially for stock return data" and largest when switching is added to a
  simple GARCH-Normal; for FX at 5-10 days the single regime was sometimes better (their Table 7). Bayesian
  parameter uncertainty also improves the left tail independently [paper].
- Ang & Bekaert 2002: regimes reproduce asymmetric (bear-market) correlations; the cost of ignoring regimes is small
  for all-equity portfolios [paper].
- Nystrup et al. (JPM 2015; Quant. Finance 18(1) 2018): adaptively estimated 2-state Gaussian HMM strategies beat
  static rebalancing out of sample after costs and reduce drawdowns [paper]. Statistical jump models give more
  persistent, less noisy regimes than HMMs (Shu, Yu & Mulvey 2024, arXiv 2402.05272) [paper].
- Caveat: **GARCH already captures most of the "current regime" through the vol level.** Regimes add (a) the
  correlation shift and (b) the chance of *switching into* stress during a long horizon, which matters at 3m-1y.

### 4.3 Recommendation

Phase 3, gated by the backtest: keep a regime layer only if it improves the Z2/PIT left-tail scores at 1m-3m over the
GARCH + DCC + FHS stack. Meanwhile show **historical stress replays** (2008-09, Mar 2020, 2022 rate shock, the
Nov 2022 FTX week) applied to the user's factor exposures: "If March 2020 repeated: about -31%." This is model-light,
explainable and standard practice [book: Jorion 2007, stress-testing chapter; Christoffersen 2012, ch. 13]. Crypto
has no 2008, so for pre-2017 replays use the alt-factor prior betas (the replay then says "estimated").

---

## 5. Drawdown and path metrics for retail

A terminal-only distribution misses what users feel: a -25% dip that recovers by month 3 still makes people sell.

| Metric | Definition | Show? |
|---|---|---|
| P(drawdown >= X) within horizon | `mean_paths( max_k (1 - V_k / max_{j<=k} V_j) >= X )`, X = 10/20/30% | **Yes**: "1 in 6 chance of a 20% dip at some point this year" |
| Max drawdown distribution | median and 95th percentile of MDD | **Yes**: "typical worst dip -9%, bad case -27%" |
| P(recovered by horizon end) | fraction of paths with `V_T >= V_0` given they dipped below `(1-X) V_0` | Yes, for reassurance or honesty |
| Expected time underwater | mean days with `V_k < max_{j<=k} V_j` | Optional |
| Time to recovery after a 20% loss | first-passage time back to the peak | Long and fat-tailed; show as "often more than a year", not as a number |

**Analytic sanity check** (Magdon-Ismail, Atiya, Pratap & Abu-Mostafa 2004, J. Appl. Prob. 41) [paper]: for zero
drift, `E[MDD] = sqrt(pi/2) * sigma * sqrt(T) ~ 1.25 sigma sqrt(T)`; with drift mu > 0 the expected MDD grows only
like `log T` for long T (series in their paper). Example: sigma = 20%, T = 1 y gives E[MDD] of about 25% at zero drift.
Use it as a unit test for the path engine.

**Discrete monitoring**: weekly steps underestimate the true (daily) drawdown. Correct the barrier with the
Broadie-Glasserman-Kou continuity correction, shifting the threshold by `exp(0.5826 sigma sqrt(dt))` [paper: BGK 1997,
Math. Finance 7(4)], or use daily steps for horizons up to 3 months.

Also present VaR/ES in plain words: "In a bad month (1 in 20), you could lose about $4,100 or more; when it is that
bad, the average loss is $6,000." Avoid the terms VaR and CVaR in the main UI.

---

## 6. Backtesting: proving the model is calibrated

### 6.1 Tests

**Kupiec POF (unconditional coverage)** [paper: Kupiec 1995, J. Derivatives 3(2)]: x exceedances out of T at level p:

```
LR_POF = -2 ln[ (1-p)^(T-x) p^x ] + 2 ln[ (1-x/T)^(T-x) (x/T)^x ]  ~ chi2(1)
```

The acceptance region at 5% significance for **VaR95** [estimate, computed]: T = 52 weeks gives 1-6 exceedances;
T = 130 gives 3-11; T = 250 gives 7-19; T = 520 gives 17-36. **Power is low on short samples**: pool across portfolios
and use the other tests.

**Christoffersen independence and conditional coverage** [paper: Christoffersen 1998, IER 39(4)]: with exceedance
indicators I_t and transition counts n_ij, `LR_ind` tests P(I_t = 1 | I_{t-1} = 1) = P(I_t = 1 | I_{t-1} = 0);
`LR_cc = LR_POF + LR_ind ~ chi2(2)`. Clustering of exceedances means the vol dynamics are too slow.

**Acerbi-Szekely Z2 for ES** [paper: Acerbi & Szekely 2014, MSCI Research Insight / Risk Nov 2014]:

```
Z2 = sum_t  X_t I_t / (T * alpha * ES_alpha,t)  + 1         X_t = realized return (negative = loss), alpha = 0.025 or 0.05
```

E[Z2] = 0 under the null; negative means ES is underestimated. Critical values are "remarkably stable" across
distributions: **-0.70 at 5% significance, -1.8 at 0.01%**. Only two numbers per period need storing (the exceedance
size and the predicted ES).

**Whole-distribution calibration**: PIT `u_t = F_t(r_t)` should be iid U(0,1). Berkowitz 2001 (JBES 19(4))
transforms to `Phi^-1(u_t)` and runs an LR test for N(0,1) with AR(1) [paper]. Also plot the PIT histogram (a U shape
means tails too thin; a hump means too fat). The Basel FRTB traffic light (250 days at 99%: green 0-4, yellow 5-9,
red 10+) is a familiar sanity scale [doc: Basel Committee].

**Ranking models** (not just pass/fail): QLIKE for vol; the Fissler-Ziegel FZ0 joint VaR-ES score [paper: Fissler &
Ziegel 2016, Ann. Stat. 44(4); Patton, Ziegel & Chen 2019, J. Econometrics 211(2)]; CRPS for the whole distribution;
Diebold-Mariano tests on the loss differences. ES alone is not elicitable (Gneiting 2011); the (VaR, ES) pair is.

**Bias statistic** [book: Grinold & Kahn 2000, ch. 3; Paleologo 2025, risk-model evaluation chapter]: `b = std(r_t /
sigma_t)` over non-overlapping periods should be about 1 (a 95% band of roughly 1 +- sqrt(2/T)). Easy to report per
asset and per portfolio: "our 1-month vol forecasts were 8% too low on average for crypto."

### 6.2 Multi-period horizons: avoid overlap

Rolling daily evaluation of h-day VaR creates (h-1)-dependence in the exceedance sequence, and Kupiec/Christoffersen
**over-reject correct models** [paper: Ladikov-Roiev, SSRN 7357838; practice: CCP margin backtests]. Do one of:

- evaluate **non-overlapping** windows: run h sub-backtests offset by 0..h-1 days and average their p-values; or
- test the **1-day/1-week calibration** with power, and check longer horizons with the bias statistic and PITs only.

A one-year VaR cannot be backtested with power on about 10 years of data (about 10 independent observations). Say so
in the methodology page and rely on the vol term structure being validated at 1w/1m/3m.

### 6.3 Walk-forward harness design

```
universe     : ~300 tickers retail holds (top ETFs, mega/large caps, meme/small caps, BTC/ETH/SOL, top-30 alts,
               stablecoins), INCLUDING delisted/dead names where we can get them (see 7.3)
portfolios   : ~25 fixed archetypes (60/40, all-SPY, tech-heavy, single-stock-concentrated, BTC 50%, alt-heavy,
               crypto+tech, income/bonds, ...) + ~200 random Dirichlet portfolios from the universe
dates        : every Friday 2016-01 .. today (weekly), point-in-time: data <= t only, refits on the nightly schedule
horizons     : 5, 21, 63 trading days (non-overlapping evaluation), 252 days (bias/PIT only)
models       : M0 current prior model (hand loadings + class vols, t5)       <- the number to beat
               M1 RiskMetrics EWMA 0.94 + sqrt-time + normal
               M2 historical simulation 2y window
               M3 factor model + GJR term structure + DCC + multivariate t(nu_h)   <- fast mode
               M4 M3 + IV blend
               M5 factor FHS (skew-t filter)                                    <- full report
               M6 M5 + regime mixture (phase 3)
outputs      : exceedance rates at 95/99, Kupiec/Christoffersen p (pooled + per archetype), Z2, Berkowitz p,
               QLIKE/FZ0/CRPS with DM tests vs M0, bias statistic per class, by period (calm / 2020 / 2022)
```

**Acceptance target for shipping** [estimate]: on the 1-week and 1-month non-overlapping samples, pooled VaR95
exceedance within the Kupiec region; Christoffersen p > 0.05 for at least 80% of archetypes; Z2 > -0.70 at
alpha = 2.5%; crypto and equity bias statistics within 0.9-1.1; QLIKE and FZ0 significantly better than M0 and no
worse than M1. Re-run the harness nightly on the latest week (a "live calibration" panel) and publish the result on a
methodology page. That is a strong trust signal for retail.

Implementation: the harness is Python (pandas/numpy, with the `arch` package as the reference GARCH), calling the
same Rust model code used in production through PyO3 so the tested code path is the shipped one.

---

## 7. Free data

### 7.1 Sources

| Data | Source | History | Limits / caveats |
|---|---|---|---|
| US stocks/ETFs daily OHLC + adj close | **Yahoo chart API** (already used in `portfolio_history.py`) | decades | Unofficial, no SLA, throttles; adjusted close handles splits/dividends. Cache aggressively. |
| | **Tiingo** free [doc/blog] | 30+ years | 50 req/h, 1,000/day, 500 unique symbols/month; individual plans are **internal use only** (display rights matter for a product) |
| | **Stooq** [blog: pandas-datareader #1012] | decades | Since about March 2026 needs an API key via a captcha; keyless requests return HTML with HTTP 200; daily quota unpublished; personal use. No longer a clean keyless source. |
| Macro / vol indices | **FRED** (free key): VIXCLS, DGS10, DGS2, DTWEXBGS, BAMLH0A0HYM2 (HY OAS), DCOILWTICO | decades | 120 req/min |
| | **Cboe** historical CSVs: VIX, VIX9D, VIX3M, VIX6M, VIX1Y, VXN, OVX, GVZ | VIX since 1990 | free download |
| Crypto majors daily OHLC | **Binance**: `data.binance.vision` bulk zips; REST via `data-api.binance.vision` | from listing (BTC/ETH since 2017) | `api.binance.com` returns HTTP 451 from US IPs; `data-api.binance.vision` serves public data from the US [blog: several GitHub reports]. Vision terms target personal/backtesting use. Coinbase/Kraken public candles as backup. |
| Crypto long tail | **CoinGecko** demo key | **365 days only** on the Demo API (paid Analyst plan for more; delisted coins paid only) [doc] | Enough for EWMA, too short for GARCH: use the factor proxy. |
| Crypto implied vol | **Deribit** `public/get_volatility_index_data` (BTC, ETH DVOL, resolution 1D, no key) [doc] | DVOL since 2021 | page through date windows |

### 7.2 Depth needed

- GARCH: at least about 1,000 daily observations for stable `(alpha, beta)` (Kuester et al. use 1,000-day windows;
  Brownlees et al. find "longest possible" is best). Below that: EWMA or the class-pooled GARCH parameters with the
  asset's own long-run level.
- Betas: 1-3 years of daily data or 2-5 years weekly, EWMA weighted.
- FHS bootstrap pool: the longest common factor history (2017+ for crypto factors; 2007+ for equity/rates to include
  2008), with older crypto days filled by the alt-factor prior (Page backfill).

### 7.3 Survivorship and other traps

- **Survivorship**: Yahoo and CoinGecko free omit delisted names. Class priors ("typical alt-coin vol and crash
  probability") estimated only from survivors are too optimistic, a big problem for altcoins where most 2018 coins
  died. Mitigate with a crash/delisting jump in the alt prior and by sourcing dead-coin history once (archived
  CoinGecko/CoinMarketCap snapshots, Binance delisted pairs still in `data.binance.vision`) [estimate].
- Use **adjusted** closes (total return). Check for stale prices (zero returns on thin names), bad ticks (>50% one-day
  moves that reverse) and FX for non-USD listings.
- Point-in-time: in the harness, never let a refit see data after t, including the class priors and the factor list.

---

## 8. Implementation and cost

### 8.1 Where each piece runs

| Step | When | Where | Cost [estimate] |
|---|---|---|---|
| Fetch daily bars, IV indices | nightly (after US close; crypto at 00:10 UTC) | Python fetchers -> parquet/SQLite cache | network-bound |
| Per-series GJR-GARCH fit (factors + all held tickers' residuals) | nightly; warm-start from yesterday's params | Rust (PyO3) or Python `arch` | 1-5 ms per series in Rust (T = 2,500, about 200 likelihood evaluations of 2.5k ops each); `arch` about 20-100 ms. 5,000 series: about 10 s Rust / 5 min Python |
| Betas (ridge to prior) | nightly | numpy | under 1 ms per asset |
| DCC / EWMA correlation for K of about 12 factors | nightly | numpy or Rust | milliseconds |
| HMM (phase 3) | nightly | Python (`hmmlearn`) or Rust | milliseconds |
| Store per ticker: `b_i`, idio GARCH state and params, `sigma_bar`; per factor: GARCH state, `R_t`, `R_bar`, residual panel | nightly | cache / DB | KBs |
| Ticker never seen before | request time | fetch history -> fit (Rust ~ms) or prior-only, refit in the background | adds one fetch |
| Assemble `Sigma_h = B Sigma_F,h B' + D_h` for h = 30/90/365 | request time | numpy | microseconds |
| Fast MC (existing `sim.rs`, one step, multivariate t(nu_h)) | request / slider | Rust + WASM | unchanged (20k paths ~ tens of ms) |
| Full FHS path MC | report request, cached 15-45 min per portfolio hash | Rust + rayon | 20k paths x 63 days x (12 factors + 30 idio) about 53M GARCH updates + bootstrap draws: about 50-150 ms on 8 cores; 1 y daily about 4x, or weekly steps after month 3 |

### 8.2 Rust crates

- Linear algebra: **faer** is fastest for n >= ~64 (Cholesky n = 128: 32 us vs nalgebra 74 us; n = 1024: 8 ms vs
  47 ms) [doc: faer README benchmarks, older versions]; at our sizes (N <= 50, K = 12) **nalgebra** with
  stack-allocated small matrices is equal or faster. The engine's hand-written Cholesky is fine at N <= 50.
- Optimization: **argmin** (L-BFGS / Nelder-Mead) for the 3-parameter GARCH likelihood; or a hand-rolled projected
  Newton with analytic gradients (the GJR log-likelihood gradient is a simple recursion).
- Distributions: **statrs** (t, chi-square, normal CDF/PPF for PIT tests); `rand_distr` (already used) for draws.
- Parallelism: **rayon** (already used); keep the per-chunk seeding for determinism.
- `ndarray` only if we want numpy-like slicing; not needed.
- No mature GARCH crate exists in Rust as far as we found; write the ~150 lines and test it against Python `arch`
  on the same data (parameters within ~1e-3, likelihood within 1e-6 relative).

### 8.3 Engine changes (sketch)

```rust
// fast mode (unchanged shape): cov = Sigma_h assembled in Python, student_t_df = nu_h (per horizon)
// new path mode:
pub struct PathInputs {
    values: Vec<f64>,           // N holdings
    b: Vec<f64>,                // N x K betas
    f_garch: Vec<GjrState>,     // K factor GARCH params + current sigma
    e_garch: Vec<GjrState>,     // N idio GARCH params + current sigma
    f_resid: Vec<f64>,          // D x K standardized factor residual days (bootstrap pool, whole rows)
    e_df: Vec<f64>,             // per-asset t df for idio draws (or idio residual pools)
    steps: usize, dt_days: usize,
    events: ...,                // unchanged event block, jumps at resolution steps
}
// per path: for each step, draw a residual day d ~ U{0..D}; z_F = f_resid[d]; f = sigma_F * z_F; update sigma_F (GJR);
//           e_i = sigma_e,i * t_draw; r_i = b_i . f + e_i; V_k; track running peak for drawdown
```

---

## 9. Recommended risk model for Sidereon

### 9.1 Model stack

```
Layer                    Phase 1 (ship first)                       Phase 2                     Phase 3 (if backtest asks)
-----------------------  -----------------------------------------  --------------------------  --------------------------
Vol per factor/asset     GJR-GARCH(1,1), variance targeted,          + implied-vol blend          + HAR(log, range RV) in a
                         long-run level shrunk to class prior,       (VIX term structure, DVOL)   forecast combination
                         term structure over h
Correlation              ~12 observable factors; EWMA corr           DCC(1,1) on factor            regime-conditional R_stress
                         (half-life fitted), weekly for crypto-      residuals                     (2-state HMM / jump model)
                         equity block; b shrunk to YAML prior;
                         idio GARCH/EWMA
Tails                    fast: multivariate t with nu_h per horizon  full report: factor FHS       GPD-smoothed residual tails
                                                                     (skew-t filter), daily paths
Stress                   historical replays on factor exposures      stress-corr mixture           regime mixture in paths
Stablecoins              depeg event jump                            -                            -
Path metrics             -                                           drawdown, recovery from      -
                                                                     FHS paths
Events                   unchanged (Bernoulli/Beta + copula, event-variance subtraction with floor)
```

### 9.2 Data

Yahoo daily OHLC for stocks/ETFs (Tiingo key as fallback, minding display terms), Cboe + FRED for VIX family and
macro factors, `data-api.binance.vision` / `data.binance.vision` for major coins since 2017, CoinGecko demo for the
long tail (365 d), Deribit DVOL. Store daily bars in a local parquet/SQLite store, updated nightly, one file per
ticker (big archives go to object storage).

### 9.3 Fitting recipe

**Nightly batch (00:30 UTC, after the crypto close; again after the US close):**
1. Update bars; clean (splits, bad ticks, stale).
2. Factor returns (orthogonalize growth/small/credit/ETH/alt against their parents).
3. Per factor: GJR-GARCH (variance targeted, Gaussian QMLE, warm start); store params, today's sigma, standardized
   residuals.
4. Factor correlation: EWMA (phase 1) / DCC (phase 2) on standardized residuals; weekly block for crypto-equity;
   `R_bar` long-run; estimate the Ledoit-Wolf intensity on the standardized residuals.
5. Per held ticker (plus the top ~2,000 popular ones prewarmed): ridge betas to the prior, idio GARCH/EWMA, long-run
   idio level shrunk to the class prior.
6. IV blend: compute `sigma_h` for h in {5, 21, 63, 126, 252} for each factor using the fitted class weights.
7. Calibrate `nu_h` per horizon (and per archetype class) so the fast parametric VaR/ES match FHS on the archetypes.
8. Run the walk-forward harness on the newest week; append to the calibration log.

**Request time:**
1. Look up cached per-ticker state; unseen ticker: prior-only now, background fit.
2. Assemble `Sigma_h = B Sigma_F,h B' + D_h`, subtract event variance (existing formula), call `sim.rs` with
   `student_t_df = nu_h`. This is what the WASM what-if gets too (`risk.py` `parts()` returns `(corr, vol)` from
   `Sigma_h` instead of the YAML loadings).
3. "Full report": FHS path engine (cached by portfolio hash + date), giving drawdown, recovery, stress replays and
   event attribution on the same paths.

### 9.4 Evaluation / backtest target

Section 6.3 harness. Ship phase 1 when, on 2016-today with non-overlapping 1-week and 1-month windows: pooled VaR95
exceedances inside the Kupiec region, Z2(2.5%) > -0.70, bias statistic 0.9-1.1 for both equity and crypto archetypes,
and QLIKE/FZ0 significantly better than the current prior model. Report calm, 2020 and 2022 subperiods separately (a
model that is calibrated on average but 2x too low in March 2020 fails the honesty goal). Publish the live calibration
panel.

### 9.5 Inference cost

Nightly: seconds of Rust for a few thousand series (minutes in pure Python, still fine). Request: microseconds to
assemble the covariance plus the existing engine (unchanged latency); full FHS report about 50-150 ms for a 3-month
daily path set, cached [estimate].

### 9.6 What it replaces in current code

| Current | Replaced by |
|---|---|
| `risk.py` `CovarianceModel.loadings/parts/build` (hand loadings x class vols, `SHRINK = 0.10`) | `FactorRiskModel.sigma(holdings, h)` returning `B Sigma_F,h B' + D_h` from nightly state; the YAML loadings stay as the beta **prior** |
| `matching.py` `vol` defaults (class `vol`, 0.95 unknown crypto) as the forecast | the same values become the **long-run prior** in the shrinkage of `sigma_bar` and the fallback for unseen tickers |
| `STUDENT_T_DF = 5.0` for every horizon | `nu_h` per horizon, calibrated nightly against FHS |
| `sim.rs` single terminal step only | kept as the fast mode; new path mode (FHS, daily/weekly steps) for the full report, drawdown and recovery |
| `cholesky_with_jitter` doing real work | safety net only (the factor covariance is PD by construction) |
| 03-methodology 4.1 "Ledoit-Wolf on 2-3 y weekly sample covariance" | factor model with LW only on the factor block (section 2.2) |
| no validation | walk-forward harness + live calibration panel |
| stablecoins/cash flat | stablecoins get depeg event jumps |

Possible extension: Meucci's **entropy pooling** [paper: Meucci 2008, "Fully Flexible Views", Risk 21(10)] tilts the
FHS scenario probabilities so they match prediction-market-implied probabilities (e.g. "P(recession) = 35%"), a
principled bridge between Sidereon's event layer and the diffusion scenarios without double counting.

---

## Sources

### Books
- McNeil, A., Frey, R., Embrechts, P. (2015). *Quantitative Risk Management*, revised ed., Princeton. Ch. 2 (risk
  measures), ch. 3 (stylized facts), ch. 4 (GARCH), ch. 5 (EVT), ch. 6 (multivariate normal mixtures, t), ch. 7
  (copulas, tail dependence), ch. 9 (market risk, backtesting).
- Christoffersen, P. (2012). *Elements of Financial Risk Management*, 2nd ed., Academic Press. Ch. 2 (HS, VaR, ES),
  ch. 4 (GARCH on daily data), ch. 6 (non-normal distributions), ch. 7 (covariance/DCC), ch. 8 (simulation, FHS),
  ch. 9 (copulas), ch. 13 (backtesting and stress testing).
- Jorion, P. (2007). *Value at Risk*, 3rd ed., McGraw-Hill. Backtesting (ch. 6), forecasting risk and correlations,
  Monte Carlo, stress testing chapters.
- Tsay, R. (2010). *Analysis of Financial Time Series*, 3rd ed., Wiley. Ch. 3 (conditional heteroscedastic models),
  ch. 7 (extreme values, quantiles, VaR), ch. 9 (PCA/factor models), ch. 10 (multivariate volatility).
- Meucci, A. (2005). *Risk and Asset Allocation*, Springer. Ch. 3 (market invariants, projection to the horizon),
  ch. 4 (estimation, shrinkage).
- Paleologo, G. (2021). *Advanced Portfolio Management*, Wiley; Paleologo, G. (2025). *The Elements of Quantitative
  Investing*, Wiley: factor models, statistical models, risk-model evaluation (bias statistics, QLIKE).
- Grinold, R., Kahn, R. (2000). *Active Portfolio Management*, 2nd ed., McGraw-Hill. Ch. 3 (risk, structural factor
  models, bias tests).
- Lopez de Prado, M. (2020). *Machine Learning for Asset Managers*, Cambridge Elements. Ch. 2 (denoising and detoning,
  Marchenko-Pastur).
- Ang, A. (2014). *Asset Management: A Systematic Approach to Factor Investing*, Oxford (regime-switching examples).
- J.P. Morgan/Reuters (1996). *RiskMetrics Technical Document*, 4th ed.

### Papers and documents
- Acerbi, C., Szekely, B. (2014). Backtesting expected shortfall. MSCI Research Insight / Risk.
  https://www.msci.com/resources/research/articles/2014/Research_Insight_Backtesting_Expected_Shortfall_December_2014.pdf
- Adrian, T., Iyer, T., Qureshi, M. (2022). Crypto prices move more in sync with stocks, posing new risks. IMF Blog.
  https://www.imf.org/en/blogs/articles/2022/01/11/crypto-prices-move-more-in-sync-with-stocks-posing-new-risks
- Alizadeh, S., Brandt, M., Diebold, F. (2002). Range-based estimation of stochastic volatility models. JF 57(3).
- Ang, A., Bekaert, G. (2002). International asset allocation with regime shifts. RFS 15(4), 1137-1187.
  https://www.nber.org/papers/w7056
- Ang, A., Timmermann, A. (2012). Regime changes and financial markets. Annu. Rev. Fin. Econ. 4.
  https://www.netspar.nl/wp-content/uploads/068_Ang.pdf
- Ardia, D., Bluteau, K., Boudt, K., Catania, L. (2018). Forecasting risk with Markov-switching GARCH models: a
  large-scale performance study. IJF 34(4), 733-747.
  https://pure.au.dk/ws/files/137371173/Forecasting_risk_with_markov_switching_garch_models_VOR18.pdf
- Barone-Adesi, G., Giannopoulos, K., Vosper, L. (1999). VaR without correlations for portfolios of derivative
  securities. J. Futures Markets 19(5); (2002) Backtesting derivative portfolios with FHS. EFM 8.
- Berkowitz, J. (2001). Testing density forecasts, with applications to risk management. JBES 19(4).
- Bollerslev, T. (1986). Generalized autoregressive conditional heteroskedasticity. J. Econometrics 31(3).
- Broadie, M., Glasserman, P., Kou, S. (1997). A continuity correction for discrete barrier options. Math. Finance 7(4).
- Brownlees, C., Engle, R., Kelly, B. (2011). A practical guide to volatility forecasting through calm and storm.
  J. Risk 14(2), 3-22. https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1502915
- Busch, T., Christensen, B., Nielsen, M. (2011). The role of implied volatility in forecasting future realized
  volatility and jumps. J. Econometrics 160(1), 48-57. http://qed.econ.queensu.ca/working_papers/papers/qed_wp_1181.pdf
- Christoffersen, P. (1998). Evaluating interval forecasts. IER 39(4), 841-862.
- Christoffersen, P., Diebold, F. (2000). How relevant is volatility forecasting for financial risk management?
  REStat 82(1), 12-22. https://www.sas.upenn.edu/~fdiebold/papers2/Christoffersen-Diebold%20(2000).pdf
- Cont, R. (2001). Empirical properties of asset returns: stylized facts and statistical issues. Quant. Finance 1(2).
- Corsi, F. (2009). A simple approximate long-memory model of realized volatility. JFEC 7(2), 174-196.
  https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1365738
- Dimson, E. (1979). Risk measurement when shares are subject to infrequent trading. JFE 7(2).
- Engle, R. (2002). Dynamic conditional correlation. JBES 20(3), 339-350.
- Engle, R., Mezrich, J. (1996). GARCH for groups. Risk 9(8) (variance targeting).
- Fissler, T., Ziegel, J. (2016). Higher order elicitability and Osband's principle. Ann. Stat. 44(4).
- Forbes, K., Rigobon, R. (2002). No contagion, only interdependence. JF 57(5).
- Glosten, L., Jagannathan, R., Runkle, D. (1993). On the relation between the expected value and the volatility of
  the nominal excess return on stocks. JF 48(5), 1779-1801.
- Gneiting, T. (2011). Making and evaluating point forecasts. JASA 106(494).
- Hamilton, J. (1989). A new approach to the economic analysis of nonstationary time series and the business cycle.
  Econometrica 57(2).
- Hansen, P., Lunde, A. (2005). A forecast comparison of volatility models: does anything beat a GARCH(1,1)?
  JAE 20(7), 873-889. https://onlinelibrary.wiley.com/doi/abs/10.1002/jae.800
- Kuester, K., Mittnik, S., Paolella, M. (2006). Value-at-risk prediction: a comparison of alternative strategies.
  JFEC 4(1), 53-89.
- Kupiec, P. (1995). Techniques for verifying the accuracy of risk measurement models. J. Derivatives 3(2), 73-84.
- Ladikov-Roiev, M. Restoring size, losing power: coverage tests at multi-step horizons. SSRN 7357838.
- Laloux, L., Cizeau, P., Bouchaud, J.-P., Potters, M. (1999). Noise dressing of financial correlation matrices.
  PRL 83.
- Laurent, S., Rombouts, J., Violante, F. (2012). On the forecasting accuracy of multivariate GARCH models.
  JAE 27(6), 934-955.
- Ledoit, O., Wolf, M. (2003). Improved estimation of the covariance matrix of stock returns. JEF 10(5);
  (2004) A well-conditioned estimator for large-dimensional covariance matrices. JMVA 88(2);
  (2004) Honey, I shrunk the sample covariance matrix. JPM 30(4). http://www.ledoit.net/honey.pdf;
  (2017) Nonlinear shrinkage of the covariance matrix for portfolio selection. RFS 30(12);
  (2020) Analytical nonlinear shrinkage of large-dimensional covariance matrices. Ann. Stat. 48(5), 3043-3065.
  https://projecteuclid.org/journals/annals-of-statistics/volume-48/issue-5/Analytical-nonlinear-shrinkage-of-large-dimensional-covariance-matrices/10.1214/19-AOS1921.full
- Longin, F., Solnik, B. (2001). Extreme correlation of international equity markets. JF 56(2), 649-676.
  https://papers.ssrn.com/sol3/papers.cfm?abstract_id=147848
- Magdon-Ismail, M., Atiya, A., Pratap, A., Abu-Mostafa, Y. (2004). On the maximum drawdown of a Brownian motion.
  J. Appl. Prob. 41. https://www.cs.rpi.edu/~magdon/ps/journal/drawdown_journal.pdf
- McNeil, A., Frey, R. (2000). Estimation of tail-related risk measures for heteroscedastic financial time series:
  an extreme value approach. JEF 7(3-4).
- Meucci, A. (2008). Fully flexible views: theory and practice. Risk 21(10).
- Nystrup, P., Hansen, B., Madsen, H., Lindstrom, E. (2015). Regime-based versus static asset allocation. JPM 42;
  Nystrup, Madsen, Lindstrom (2018). Dynamic portfolio optimization across hidden market regimes. Quant. Finance 18(1).
- Page, S. (2013). How to combine long and short return histories efficiently. FAJ 69(1), 45-52.
- Patton, A. (2011). Volatility forecast comparison using imperfect volatility proxies. J. Econometrics 160(1).
- Patton, A., Ziegel, J., Chen, R. (2019). Dynamic semiparametric models for expected shortfall (and VaR).
  J. Econometrics 211(2).
- Poon, S.-H., Granger, C. (2003). Forecasting volatility in financial markets: a review. JEL 41(2).
  https://roycheng.cn/files/papers/paper_Poon&Granger_2003.pdf
- Pritsker, M. (2006). The hidden dangers of historical simulation. JBF 30(2).
  https://www.federalreserve.gov/pubs/feds/2001/200127/200127pap.pdf
- Shu, Y., Yu, C., Mulvey, J. (2024). Downside risk reduction using regime-switching signals: a statistical jump model
  approach. arXiv 2402.05272.
- Stambaugh, R. (1997). Analyzing investments whose histories differ in length. JFE 45(3), 285-331.
- Vasicek, O. (1973). A note on using cross-sectional information in Bayesian estimation of security betas.
  JF 28(5).
- Zumbach, G. (2006). The RiskMetrics 2006 methodology. RiskMetrics Group. SSRN 1420185.
  https://www.msci.com/documents/10199/d0905614-2771-46dc-b000-1a033146586a
- International comparison of implied, realized and GARCH volatility forecasts (13 indices). Univ. of Essex
  repository. https://repository.essex.ac.uk/26581/
- Realized-GARCH-MIDAS-X for Bitcoin and Ethereum volatility indices. Stats 6(4) (MDPI), 2023.
  https://www.mdpi.com/2571-905X/6/4/82 ; A horserace of volatility models for cryptocurrency. arXiv 2010.07402.

### Data and tooling documentation (accessed 2026-12)
- CoinGecko Demo API historical limit (365 days): https://docs.coingecko.com/demo/reference/coins-id-market-chart
- Deribit DVOL endpoint: https://docs.deribit.com/api-reference/market-data/public-get_volatility_index_data
- Binance public data: https://github.com/binance/binance-public-data ; US 451 / data-api.binance.vision reports:
  https://dev.binance.vision/t/http-451-error-and-vps-location/14685
- Stooq API-key change: https://github.com/pydata/pandas-datareader/issues/1012
- Tiingo free-tier limits (third-party summary): https://tradingtoolsdirectory.com/tools/tiingo/
- faer benchmarks: https://crates.io/crates/faer
- Blog-level evidence on 22-day HAR vs GARCH (unreviewed): https://github.com/mmerino90/vol-forecasting ,
  https://github.com/aryans1505/vol-forecast
