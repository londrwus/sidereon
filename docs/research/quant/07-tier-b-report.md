# 07: Tier B fit report: market odds calibration, how odds move, event correlation

Fitted 2026-12-06 (UTC) by `backend/scripts/fit_tier_b.py` (helpers: `backend/scripts/quant_fit/tierb.py`,
`tierb_data.py`, tables: `tierb_tables.py`). Output: three new sections of `backend/data/model_pack.json`
(`calibration`, `info_arrival`, `event_corr`, plus a small `tier_b` note); the Tier A keys are untouched.
Full diagnostics: `data_probe/raw/fit/tier_b_details.json` (gitignored, next to the raw caches).
Re-run: `cd backend && uv run --no-sync python scripts/fit_tier_b.py` (about 3 minutes on a warm cache; add
`--download` to extend the cache first; every download is cached and never requested twice).

The question for each piece: **does the fitted model beat what the app does today, on markets it never saw?**
A piece ships only where the answer is yes with a 95% confidence interval that excludes "no better".

## In one minute

| Piece | Today | Held-out result (test = events closing from 2025-11-05 on) | Shipped |
|---|---|---|---|
| **M4 odds calibration** | hand-set slope table | log loss 0.1939 (raw price) -> **0.1904** with the shipped cells: gain **-0.0035 [-0.0043, -0.0027]**; vs today's hand-set table -0.0017 [-0.0024, -0.0011], better at every horizon | **yes: 18 of 28 category x horizon cells** (all 30 d and 90 d cells, 4 short-horizon cells); the rest stays the raw price |
| **M5a information arrival** | c = 1 (`sqrt(T/tau)`) for every event | pooled c = 3.7 is **worse** than c = 1 on test (+0.078 [+0.031, +0.119]); only crypto beats c = 1 (-0.54 [-0.93, -0.19]) | **crypto only: c = 3.66 (SE 0.81)**; every other category stays c = 1 |
| **M5b event correlation** | one copula correlation 0.25 for every pair | joint log loss of resolved pairs: fitted loadings beat 0.25 by -0.0010 [-0.0017, -0.0003]; plain independence does about as well (-0.0012 [-0.0022, -0.0003]) | **yes: per-category loadings** (politics 0.11, tech 0.12, economy / crypto / geopolitics ~0, culture / other ~0.25 = the prior) |

Gains are differences in mean log loss (or log score) per event-weighted sample; negative = better than the
baseline; [95% event-clustered bootstrap CI]. In plain words:

- **Polymarket prices are slightly too high on YES and slightly too timid far from the deadline.** The fitted
  intercepts are negative in almost every cell (a = -0.03 to -0.23: YES happens less often than the price says) and
  the slopes are mostly above 1 (b up to 1.21 at 30-90 days: favourites are underpriced, longshots overpriced). Within a
  week of the deadline prices are close to calibrated and mostly stay untouched. The correction is small (about 2% of
  log loss), as the literature expected, and it held on the newer half of the test period too.
- **"Information arrives linearly" (c = 1) could not be beaten except for crypto markets.** The 2024 election year
  (train) moved much more than 2025 (test), so c values fitted on train were too high for test.
- **Event odds barely move together outside a few clusters.** Weekly odds changes of markets from different events
  correlate at 0.06 on average (0.09 within the same factor, 0.00 across factors), and resolved outcomes of test pairs
  are uncorrelated (phi -0.002). Today's 0.25 overstates how often bad events land together.

---

## 1. Data

| | Count |
|---|---|
| Universe (gamma walk: created 2023-2025, volume >= $10k, Yes/No, decisive label, not sports / crypto ladder by regex) | 34,703 markets (Tier A used 4,331) |
| With a non-empty daily price history | 34,478 (225 empty) |
| Used (after dropping events tagged sports and paths with < 2 points) | **25,843 markets in 8,710 events** |
| Categories (markets) | politics 8,866, culture 3,643, economy 3,608, other 3,423, geopolitics 3,112, crypto 1,672, tech 1,519 |
| Base rate of YES | 24% |
| Time cutoff (70% quantile of event close times) | 2025-11-05; 2,613 TEST events close after it |

Download: 30,373 new `prices-history` calls (6 workers, generic UA, backoff on 429/5xx, about 9 requests/s, ~55 min)
plus 264 gamma `/events` calls for the tags, i.e. the whole ~35k target set. Licence: Polymarket allows
non-commercial ML training (informal OK, doc 05). Kalshi and Metaculus were not used; Manifold was not needed (no
second check was run).

**How the table was built (fixed before fitting):**

- **Markets**: every resolved Polymarket Yes/No market created 2023-2025 with lifetime volume >= $10k, from the
  Tier A gamma walk, minus single-game sports and crypto price ladders (the Tier A regex), minus anything whose event
  tags map to "sports". Label = the final `outcomePrices` (decisive >= 0.99 only; voids and 50-50s dropped).
- **Category** = what the app shows: the event's gamma tags mapped by the app's own `pick_category`
  (politics, economy, crypto, tech, geopolitics, culture, other). One extra gamma call per 50 events fetched the tags.
- **Prices**: daily YES price path (`prices-history`, `interval=max`, `fidelity=1440`), price at time t = last
  daily point at or before t, at most 3 days stale.
- **Horizon** is measured to the **scheduled end date** (gamma `endDate`), never to the actual close: a market enters
  a snapshot at t = end - h only if it was open at t (created <= t < closedTime). Measuring to the actual close
  would select on the outcome ("by date" markets close early when they resolve YES).
- **Time split**: an event (all its markets) is TEST when its last market closed on or after the cutoff (the 70%
  quantile of event close times), else TRAIN. Nothing from the test period is used for fitting, penalty choice or
  early stopping.
- **Weights**: every (event, horizon) counts once, so a 30-candidate "who will win" event does not count 30 times.
- **Uncertainty**: event-clustered bootstrap (resample whole events, 2,000 draws) for every gain; pairs of markets use
  a two-way (Poisson "pigeonhole") bootstrap over events.

---

## 2. M4: are market odds miscalibrated, and does a fitted correction help?

**Today**: `adjust_probability` in `backend/app/providers/markets/base.py` pushes prices away from 50% with a
hand-set slope (`logit q = b * logit p`, b = 1 + 0.08 / 0.15 / 0.25 by horizon, +0.05 for politics, b = 1 within a
week).

**Model**: `logit q = a + b * logit p` per category x horizon bucket (1, 7, 30, 90 days before the scheduled end;
at use time <= 3 d -> 1 d, <= 14 d -> 7 d, <= 60 d -> 30 d, else 90 d). Two-level ridge shrinkage (empirical
Bayes): each horizon's pooled (a, b) is shrunk toward identity (0, 1), each category cell toward its horizon; both
penalties chosen by 5-fold event-grouped cross-validation on TRAIN only. Prices at or beyond 0.5c / 99.5c pass
through unchanged (as in the app). Challenger: LightGBM (monotone in logit p) with logit p, horizon, category, log
lifetime volume, neg-risk flag and number of markets in the event; spread is not in the history, so it is not a
feature.

**Acceptance rule** (doc 01 section 2.7): a cell ships if its held-out log-loss gain vs the raw price has a 95% CI
entirely below 0; a whole horizon bucket ships if the bucket's cells beat the raw price pooled (CI below 0) and no
category in that bucket is significantly worse. Everything else is identity (the raw price).

**Ceiling test first (CORP).** MCB = log loss of the raw price minus log loss of its isotonic (PAV) recalibration
fitted in-sample: an upper bound on what any monotone correction could gain (`tier_b_details.json` ->
`calibration.ceiling` has every cell). Pooled over categories, test: 1 d 0.007, 7 d 0.007, 30 d 0.015, 90 d 0.036
(raw ECE 0.007, 0.010, 0.026, 0.066). Something to gain exists mainly far from the deadline, which is where the fitted
model gains.

**Per cell** (gain = held-out log-loss change vs the raw price, negative = better; (sig.) = individually significant;
the 30 d and 90 d buckets shipped whole by the bucket rule; `*` = all categories of that horizon pooled).
Penalties chosen by CV on train: horizon level lambda = 100, cell level lambda = 30 (the prior counts like 100 / 30
events).

| category | horizon | a | b | train rows | test rows | test events | gain vs raw (log loss) | 95% CI | hand-set gain | 95% CI |
|---|---|---|---|---|---|---|---|---|---|---|
| politics | 1 d | -0.015 | 1.114 | 4330 | 1501 | 400 | +0.0010 | [-0.0015, +0.0037] | +0.0002 | [-0.0009, +0.0014] |
| economy | 1 d | -0.044 | 1.102 | 1350 | 1649 | 522 | +0.0008 | [-0.0021, +0.0037] | -0.0000 | [-0.0000, +0.0000] |
| crypto | 1 d | -0.210 | 1.064 | 732 | 239 | 139 | +0.0014 | [-0.0022, +0.0056] | -0.0000 | [-0.0000, +0.0000] |
| tech | 1 d | -0.075 | 1.147 | 425 | 591 | 153 | +0.0042 | [-0.0021, +0.0119] | -0.0000 | [-0.0000, +0.0000] |
| geopolitics | 1 d | -0.111 | 1.079 | 1238 | 805 | 365 | -0.0015 | [-0.0036, +0.0011] | -0.0000 | [-0.0000, +0.0000] |
| culture (sig.) | 1 d | +0.019 | 1.051 | 1649 | 838 | 259 | -0.0023 | [-0.0035, -0.0010] | +0.0000 | [-0.0000, +0.0000] |
| other (sig.) | 1 d | -0.199 | 1.079 | 1831 | 1112 | 341 | -0.0072 | [-0.0110, -0.0029] | -0.0000 | [-0.0000, +0.0000] |
| * | 1 d | -0.069 | 1.082 | - | 6735 | - | -0.0009 | [-0.0021, +0.0004] | +0.0000 | [-0.0001, +0.0003] |
| politics | 7 d | -0.059 | 1.053 | 2594 | 1641 | 380 | +0.0012 | [-0.0012, +0.0040] | +0.0009 | [-0.0008, +0.0031] |
| economy | 7 d | -0.072 | 1.027 | 1146 | 1493 | 400 | +0.0003 | [-0.0011, +0.0018] | -0.0000 | [-0.0000, +0.0000] |
| crypto | 7 d | -0.165 | 1.138 | 571 | 244 | 139 | +0.0011 | [-0.0066, +0.0112] | +0.0000 | [-0.0000, +0.0000] |
| tech (sig.) | 7 d | -0.077 | 1.159 | 354 | 516 | 128 | -0.0046 | [-0.0081, -0.0009] | -0.0000 | [-0.0000, +0.0000] |
| geopolitics | 7 d | -0.101 | 1.114 | 884 | 716 | 348 | +0.0016 | [-0.0036, +0.0081] | -0.0000 | [-0.0000, +0.0000] |
| culture | 7 d | +0.043 | 1.000 | 815 | 631 | 188 | -0.0006 | [-0.0016, +0.0004] | +0.0000 | [+0.0000, +0.0000] |
| other (sig.) | 7 d | -0.041 | 1.060 | 280 | 277 | 132 | -0.0030 | [-0.0038, -0.0023] | +0.0000 | [-0.0000, +0.0000] |
| * | 7 d | -0.053 | 1.064 | - | 5518 | - | +0.0001 | [-0.0014, +0.0017] | +0.0002 | [-0.0002, +0.0007] |
| politics | 30 d | -0.098 | 1.103 | 1500 | 1036 | 331 | -0.0013 | [-0.0063, +0.0043] | -0.0016 | [-0.0069, +0.0040] |
| economy | 30 d | -0.143 | 1.141 | 689 | 1233 | 259 | -0.0051 | [-0.0102, +0.0011] | -0.0024 | [-0.0044, -0.0002] |
| crypto (sig.) | 30 d | -0.234 | 1.179 | 358 | 196 | 116 | -0.0170 | [-0.0255, -0.0055] | -0.0049 | [-0.0080, -0.0015] |
| tech (sig.) | 30 d | -0.152 | 1.211 | 201 | 680 | 130 | -0.0157 | [-0.0212, -0.0099] | -0.0053 | [-0.0072, -0.0033] |
| geopolitics (sig.) | 30 d | -0.162 | 1.090 | 543 | 557 | 304 | -0.0068 | [-0.0123, -0.0004] | -0.0031 | [-0.0057, +0.0002] |
| culture | 30 d | -0.104 | 1.058 | 397 | 618 | 160 | -0.0027 | [-0.0077, +0.0031] | -0.0043 | [-0.0081, +0.0004] |
| other (sig.) | 30 d | -0.085 | 0.995 | 129 | 262 | 130 | -0.0026 | [-0.0045, -0.0005] | -0.0048 | [-0.0081, +0.0006] |
| * | 30 d | -0.106 | 1.092 | - | 4582 | - | -0.0060 | [-0.0084, -0.0037] | -0.0033 | [-0.0048, -0.0015] |
| politics (sig.) | 90 d | -0.037 | 1.054 | 762 | 741 | 259 | -0.0033 | [-0.0058, -0.0004] | -0.0065 | [-0.0146, +0.0024] |
| economy (sig.) | 90 d | -0.140 | 1.165 | 181 | 440 | 129 | -0.0150 | [-0.0227, -0.0059] | -0.0110 | [-0.0156, -0.0058] |
| crypto | 90 d | -0.068 | 1.072 | 226 | 137 | 86 | -0.0082 | [-0.0168, +0.0025] | +0.0043 | [-0.0106, +0.0221] |
| tech | 90 d | -0.054 | 1.120 | 74 | 227 | 79 | -0.0037 | [-0.0128, +0.0076] | +0.0018 | [-0.0098, +0.0166] |
| geopolitics (sig.) | 90 d | -0.104 | 1.164 | 179 | 276 | 192 | -0.0185 | [-0.0253, -0.0104] | -0.0130 | [-0.0177, -0.0074] |
| culture (sig.) | 90 d | -0.069 | 1.125 | 123 | 543 | 98 | -0.0083 | [-0.0149, -0.0006] | -0.0052 | [-0.0132, +0.0042] |
| other (sig.) | 90 d | -0.031 | 1.110 | 32 | 170 | 111 | -0.0114 | [-0.0194, -0.0011] | -0.0108 | [-0.0207, +0.0021] |
| * | 90 d | -0.052 | 1.084 | - | 2534 | - | -0.0099 | [-0.0126, -0.0071] | -0.0071 | [-0.0107, -0.0036] |

**Test metrics** (raw = the market price; fitted = all cells; shipped = shipped cells, raw elsewhere; handset =
today's `adjust_probability`). Brier = REL - RES + UNC (Murphy 1973); ECE with 15 equal-mass bins.

| horizon | set | log loss | Brier | REL | RES | UNC | ECE |
|---|---|---|---|---|---|---|---|
| 1 | raw | 0.1747 | 0.0536 | 0.0002 | 0.1159 | 0.1696 | 0.0065 |
| 1 | fitted | 0.1738 | 0.0536 | 0.0007 | 0.1164 | 0.1696 | 0.0069 |
| 1 | shipped | 0.1733 | 0.0533 | 0.0003 | 0.1164 | 0.1696 | 0.0072 |
| 1 | handset | 0.1748 | 0.0536 | 0.0002 | 0.1158 | 0.1696 | 0.0060 |
| 7 | raw | 0.1737 | 0.0512 | 0.0008 | 0.1053 | 0.1561 | 0.0096 |
| 7 | fitted | 0.1738 | 0.0513 | 0.0006 | 0.1047 | 0.1561 | 0.0098 |
| 7 | shipped | 0.1731 | 0.0511 | 0.0007 | 0.1052 | 0.1561 | 0.0098 |
| 7 | handset | 0.1739 | 0.0512 | 0.0006 | 0.1048 | 0.1561 | 0.0106 |
| 30 | raw | 0.2021 | 0.0590 | 0.0012 | 0.0767 | 0.1352 | 0.0257 |
| 30 | fitted | 0.1961 | 0.0579 | 0.0005 | 0.0775 | 0.1352 | 0.0128 |
| 30 | shipped | 0.1961 | 0.0579 | 0.0005 | 0.0775 | 0.1352 | 0.0128 |
| 30 | handset | 0.1989 | 0.0585 | 0.0010 | 0.0765 | 0.1352 | 0.0191 |
| 90 | raw | 0.2618 | 0.0775 | 0.0075 | 0.0510 | 0.1216 | 0.0661 |
| 90 | fitted | 0.2519 | 0.0756 | 0.0055 | 0.0510 | 0.1216 | 0.0493 |
| 90 | shipped | 0.2519 | 0.0756 | 0.0055 | 0.0509 | 0.1216 | 0.0493 |
| 90 | handset | 0.2546 | 0.0765 | 0.0062 | 0.0510 | 0.1216 | 0.0521 |
| all | raw | 0.1939 | 0.0578 | 0.0006 | 0.0939 | 0.1516 | 0.0180 |
| all | fitted | 0.1908 | 0.0573 | 0.0001 | 0.0940 | 0.1516 | 0.0078 |
| all | shipped | 0.1904 | 0.0571 | 0.0002 | 0.0942 | 0.1516 | 0.0102 |
| all | handset | 0.1921 | 0.0576 | 0.0004 | 0.0937 | 0.1516 | 0.0137 |

Reliability (all test rows, event-weighted): raw prices in the 0.1-0.2 bin resolve YES 9.3% of the time (mean price
14.2%), 0.4-0.5 -> 38.7% (44.8%); after the fit 11.9% (14.2%) and 41.9% (44.9%). Full tables in the details file.

- **Selection check** (are the shipped cells just lucky?): the same two rules applied to the older half of the test
  events pick 17 cells; on the newer half those cells gain **-0.0025 [-0.0039, -0.0011]**.
- **Today's hand-set table** also beats the raw price (-0.0018 [-0.0026, -0.0008]), but less. The shipped model beats
  it at every horizon (1 d -0.0014, 7 d -0.0008, 30 d -0.0027, 90 d -0.0027, all CIs below 0), so "fitted cells +
  raw price elsewhere" replaces the table; keeping the table in the non-shipped cells would be no better (-0.0017 vs
  -0.0017).
- **LightGBM challenger** (155 trees of 7 leaves, monotone in p): -0.0042 [-0.0062, -0.0023] vs raw, a bit more than
  the logit model (-0.0031 for all fitted cells), all at 30-90 days. Not shipped: two of its features (lifetime
  volume, which includes volume after the outcome was clear, and event size) are leaky or not available the same way
  at request time, and the logit model is monotone, tiny and explainable. Worth a second look with as-of volume.
- Not done: trade-size cells (Le 2026), multi-outcome normalisation (Shin / power), a deadline flag, spread (no
  historical books).

---

## 3. M5a: how fast does information arrive before a market closes?

**Today**: an event that resolves after the user's horizon T moves only part of the way: `d = Delta * sqrt(T / tau)`
(`risk.sim_inputs` and `engine/src/whatif.rs`), i.e. a share F = T / tau of its uncertainty is resolved by T. That is
the c = 1 case of `F(T) = 1 - (1 - T/tau)^c`. The fitted rule keeps the same form: **`d = Delta * sqrt(F)`** with the
category's c.

**Fit**: from every market's daily path, non-overlapping pairs (t, t + h) for h = 7, 30, 90 days with tau = days to
the scheduled end > h and p_t in [0.02, 0.98]; the value at t + h is the price, or the outcome if the market had
closed by then. Score = Gaussian log score of the move with variance `F(h/tau; c) p (1 - p)` (equivalently QLIKE,
the standard loss for variance forecasts; it scores exactly the one number the engine uses). c per category by
maximum likelihood, event-weighted, with a hierarchical prior `log c ~ N(log c_pooled, 0.3^2)`; SE by an
event-clustered sandwich. Held-out: mean log-score difference vs c = 1 on TEST, clustered bootstrap CI. Also shown:
the variance ratio (realised squared moves / predicted) on train and test, and the score under a censored Beta
predictive (`p_T ~ Beta(p k, (1-p) k)`, k = 1/F - 1) as a second check.

Pooled c = 3.66 (SE 0.56). Per category (train fit with the prior toward the pooled c; gain = held-out Gaussian
log-score change vs c = 1, negative = better; "Beta" = the censored-Beta score, second check; variance ratio =
realised squared moves / predicted, 1 = right):

| category | c | SE | train rows | test rows | gain vs c=1 (Gauss log score) | 95% CI | Beta-score gain | var ratio train c=1 | test c=1 | test fitted |
|---|---|---|---|---|---|---|---|---|---|---|
| politics | 4.82 | 1.44 | 27653 | 24392 | +0.2087 | [+0.1596, +0.2518] | +1.4586 [+1.2959, +1.6103] | 1.14 | 0.80 | 0.41 |
| economy | 1.58 | 0.35 | 8828 | 18794 | +0.0296 | [+0.0103, +0.0466] | +0.2455 [+0.1979, +0.2890] | 0.85 | 0.78 | 0.63 |
| crypto | 3.66 | 0.81 | 8083 | 7491 | -0.5357 | [-0.9336, -0.1949] | -0.7216 [-1.6268, +0.0247] | 1.24 | 1.48 | 0.83 |
| tech | 1.39 | 0.37 | 3327 | 8951 | +0.0253 | [+0.0101, +0.0393] | +0.1058 [+0.0698, +0.1412] | 0.99 | 0.91 | 0.75 |
| geopolitics | 2.10 | 0.71 | 7943 | 12885 | +0.1008 | [+0.0756, +0.1238] | +0.4723 [+0.3927, +0.5407] | 1.07 | 0.87 | 0.61 |
| culture | 8.25 | 1.96 | 5228 | 12019 | +0.2152 | [+0.1462, +0.2752] | +2.0913 [+1.8054, +2.3624] | 1.34 | 0.86 | 0.39 |
| other | 5.66 | 1.69 | 1891 | 10291 | +0.0974 | [-0.0610, +0.2122] | +1.2220 [+0.7005, +1.5812] | 1.43 | 0.90 | 0.42 |

By horizon (pooled c): h = 7 d +0.05 [-0.02, +0.12], 30 d +0.11 [+0.07, +0.15], 90 d +0.07 [+0.04, +0.10].

What it says: on train (2023 to Nov 2025, with the US election year) odds moved 7-43% more than linear arrival
predicts (variance ratio > 1), so every fitted c is > 1 (news arrives early). On test (from Nov 2025) odds moved
9-22% **less** than c = 1 predicts, so those c values lose. The dynamics are regime-dependent and c = 1 sits in the
middle. Crypto is the exception in both periods (variance ratio 1.24 train, 1.48 test): its markets (ETF decisions,
"above X by date" events that survive the ladder filter) move early and a lot; c = 3.66 cuts the test ratio to 0.83
and passes the primary score, and the Beta score is not worse (CI [-1.63, +0.02]).

**Shipped:** `info_arrival = {"crypto": {"c": 3.66, "se": 0.81}, "default": 1.0}`. Example: a crypto event resolving
in a year, 90-day horizon: F = 1 - 0.753^3.66 = 0.65 instead of 0.25, so its jump is scaled by sqrt(0.65) = 0.81
instead of 0.50.

---

## 4. M5b: do event odds move together?

**Today**: every pair of simulated events shares one copula correlation, `EVENT_CORR = 0.25` (one common factor, all
events oriented so YES = the bad state for the portfolio).

**Fit**: markets the app's `FactorGraph` maps to a factor (company and price-level factors excluded, polarity
known), oriented so YES = the bad state for a broad portfolio (the sign of the factor's `market` exposure in
factors.yaml, `crypto` if that is 0). Weekly (Monday 00:00 UTC) probability changes normalised by the c = 1 model
volatility `sqrt(p (1 - p) 7 / tau)`, winsorised at 5. Correlation of every pair of markets from **different**
events (outcomes of one event are mutually exclusive and are not a copula question) with >= 8 common weeks, TRAIN
events only. One-factor model with per-category loadings, `latent_k = sqrt(rho_k) M + sqrt(1 - rho_k) eps_k`, so
`corr(k, l) = sqrt(rho_k rho_l)`, fitted by weighted least squares on Fisher-z (weights n - 3); SEs from a two-way
event bootstrap (200 draws); empirical-Bayes shrinkage toward 0.25 (prior SD = the between-category spread, at least
0.05).

**Held-out test** (doc 01 section 3.6): pairs of TEST markets from different events that were both open 30 days
before the earlier scheduled end; joint outcome log loss under the Gaussian copula with the market prices as
marginals and (a) 0.25, (b) the fitted `sqrt(rho_k rho_l)`, (c) independence. Marginals are identical in all three,
so the difference measures only the dependence.

**Fitted on 49,179 train pairs** (2,044 factor-tagged markets with >= 5 weekly observations; the factor-tagged
markets are the Tier A set, the extended download added no new ones). Mean pair correlation 0.06; within the same
factor 0.09 (32,122 pairs, mostly US-election pairs), across factors -0.001 (17,057 pairs). Within-factor means:
crypto_etf 0.34 (23 pairs), fed_rates 0.12 (187), middle_east_conflict 0.12 (62), us_politics_gop 0.09 (31,488),
ai_boom -0.01, tariffs_trade -0.01, russia_ukraine -0.05.

| category | rho raw | SE | rho shrunk | train pairs |
|---|---|---|---|---|
| politics | +0.087 | +0.020 | 0.109 | 44935 |
| economy | +0.000 | +0.003 | 0.001 | 8262 |
| crypto | +0.000 | +0.007 | 0.006 | 5667 |
| tech | +0.006 | +0.045 | 0.115 | 1808 |
| geopolitics | +0.001 | +0.005 | 0.003 | 5418 |
| culture | +0.000 | +0.311 | 0.244 | 32 |
| other | +0.328 | +0.273 | 0.253 | 506 |

The prior SD is 0.05 (the between-category spread net of noise was smaller), so categories with little data
(culture, other: SE ~0.3) stay at the 0.25 prior and precisely measured ones (economy, crypto, geopolitics) go to ~0.

**Held out**: 300,000 sampled test pairs (360 test events): joint outcome log loss with 0.25 0.5026, fitted 0.5016,
independence 0.5014. Fitted vs 0.25: **-0.0010 [-0.0017, -0.0003]**; same-factor pairs only (59,589): -0.0011
[-0.0025, +0.0000]. The realised correlation of oriented outcomes is -0.002.

**Shipped:** the shrunk per-category loadings (`event_corr.loadings`; a category without one, e.g. sports, gets the
default 0.25). Not modelled: a second, within-factor block; with one common factor, the within-factor 0.09-0.12 and the
across-factor ~0 cannot both be matched, and the category loadings sit in between. A block copula in the engine
(doc 01 section 3.6 step 3) would be the next step.

---

## 5. What changed in the app

All pieces read the pack through `backend/app/services/quant.py` and fall back to today's behaviour when the
section is missing or `SIDEREON_QUANT=0`.

- **Calibration**: `quant.calibrate(p, category, days_to_close, bid, ask)` returns the fitted q for a shipped
  `category|bucket` cell (None otherwise). `adjust_probability(p, days, category, spread=None)` in
  `providers/markets/base.py` uses it when the pack has a `calibration` section (raw price in non-shipped cells,
  prices <= 0.5c / >= 99.5c untouched), and the hand-set table only when the section is absent. **The result is
  clamped to the quoted band [p - spread/2, p + spread/2]** (spread passed by the Polymarket, Kalshi and World
  providers; spread unknown = no clamp). With a 1c spread the shift is at most 0.5c; larger corrections show on thin
  books. Hedge sizing keeps using executable prices.
- **Information arrival**: `risk.sim_inputs` scales a late event by `sqrt(F)`, `F = quant.arrival_fraction(T, tau,
  c) = 1 - (1 - min(T/tau, 1))^c`, `c = quant.info_arrival_c(category)` (exactly `T/tau` when c = 1, so every
  non-crypto event is bit-identical to before). `/risk/model` events carry `info_c`; `engine/src/whatif.rs` applies the
  same rule (`EventSpec.info_c`, default 1).
- **Event correlation**: `engine/src/sim.rs` takes an optional `event_corr_vec` (per-event loadings; when absent the
  scalar path is bit-identical, checked by a Rust test); PyO3 `simulate(..., event_corr_vec=None)`, WASM
  `SimInput.event_corr_vec`, the NumPy twin and `SimulationEngine.run(..., event_corr_vec=None)`.
  `risk.sim_inputs` adds `event_corr_vec` (one loading per event, by category) when the pack has loadings, and every
  caller that unpacks those inputs into `engine.run` (simulate, monitor, coverage) uses it. `/risk/model` events carry
  `corr_loading` and `whatif.rs` rebuilds `event_corr_vec` from them, so the browser matches the server. Callers that
  pass engine arguments one by one (plan.py scenarios and its own run, allocation.py) still use the scalar 0.25; those
  files belong to other work in progress and need one keyword each.
- Rebuilt: the PyO3 extension (`maturin develop --release`) and the WASM package (`engine/build_wasm.sh`; `wasm-opt`
  is not installed on this machine, so the wasm is not size-optimised, 223 KB).
- Tests: `cargo test` 18 passed (2 new); backend + engine pytest 446 passed, 1 skipped. New `tests/test_tier_b.py`:
  helpers, the engine vector, and server vs Python reference vs WASM model parity with fitted c and loadings; the
  hand-set table test now pins the fallback path.

---

## 6. Honest caveats

- **Two analysis choices were made after seeing partial results** (the first ~30% of the download, whose test
  period overlaps the final one): (1) M5a was first scored with a censored-Beta predictive; its fitted c rewarded tail
  shape rather than variance, so the primary score became the Gaussian log score (QLIKE), which scores the one number
  the engine uses; the Beta score is still reported and the shipped crypto c is not worse on it. (2) For M4 the
  "whole bucket" rule (doc 01 section 2.7: per cell **and pooled**) was added when the pooled 90-day cells were
  clearly better while single cells were noisy. The selection check on the newer half of the test events supports (2).
- **Multiple testing**: 28 calibration cells and 7 categories are tested; at 95% one or two could pass by luck. The
  pooled and newer-half results do not hinge on any single cell.
- **Regime drift**: odds dynamics differed a lot between the 2024 election year and 2025. The crypto c = 3.66 rests on
  ~300 train events and may not hold in a calmer crypto year (SE 0.81).
- **Categories come from Polymarket event tags** mapped by the app's own rules; Kalshi and World markets use their
  own labels mapped the same way, but the fit has seen only Polymarket.
- **Scheduled end dates** are gamma's final `endDate`; if a market's end date was moved, its horizon is measured to
  the final date.
- **Daily prices are forward-filled** last trades, not book mids: thin markets look calm between trades and jump at
  trades (Epps effect: weekly correlations are biased toward 0, which is why the M5b test uses outcomes).
- **M5b uses the Tier A factor-tagged set only** (2,044 markets with long enough paths, 360 test events).
- **Orientation**: "YES = bad state" is judged for a broad portfolio (sign of the factor's equity-market exposure);
  the engine orients per portfolio. The demo fixture's markets have no category, so they get the "other" loading
  (0.25) and its risk numbers barely move.
- Tooling: `lightgbm` 4.7.0 (+ `narwhals`) was installed into the backend venv with `uv pip install`, for the
  challenger only; the fit script skips the challenger without it. Not added to pyproject.
