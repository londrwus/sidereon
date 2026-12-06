# Quant 03: Portfolio construction and advice models

How to turn Sidereon's forecasts (prediction-market odds, per-holding impacts Delta, the Rust Monte Carlo) into
advice that is better, simple and honest, for part-time investors who think in weeks to years.

Scope: views and scenario reweighting (Entropy Pooling, Black-Litterman), expected-return priors, allocation methods,
hedge sizing under costs, goal-based outputs, rebalancing and Autopilot rules, Kelly for belief trades, guardrails and
regulatory framing. It builds on `docs/research/03-methodology.md` sections 4-6 and `docs/PLATFORM_V3.md` (plan,
Autopilot), and on the current code: `backend/app/services/{allocation,plan,autopilot,hedge,belief,risk}.py` and
`engine/src/sim.rs`.

Tags: [book/paper] = cited source, [estimate] = our arithmetic or judgement, [check] = needs verification before it
goes in front of users.

---

## TL;DR

1. **One currency for every decision: CRRA certainty equivalent (CE) computed on the simulated scenarios.** The user
   picks a risk level (Cautious / Balanced / Bold, i.e. gamma = 8 / 4 / 2). The same gamma sizes hedges, caps
   belief stakes (fractional Kelly = 1/gamma), sanity-checks concentration (Merton share) and ranks plan steps. A step
   is shown only if it raises CE by more than twice its Monte Carlo standard error. This stops the app from
   recommending protection that costs more than it is worth, which the current "bad-case gain >= $50" filter cannot do.
2. **Entropy Pooling (Meucci 2008) on the simulator's scenarios** is the right way to add views: market odds,
   price ladders ("BTC above $X"), the user's belief and stress tests ("if the Fed hikes"). It reweights the existing
   20k-100k paths with the smallest information change that satisfies the views. The dual has one variable per view and
   is solved by Newton in 5-20 iterations: about 1-10 ms for 20k paths and about 10-60 ms for 100k in Rust
   [estimate]. A single binary view has a closed form. Unlike today's override-and-rerun approach, correlated events
   move coherently and all candidates share one scenario set.
3. **Do not forecast expected returns.** Use a small, fixed premium per asset class (equities about 4-5% over cash,
   based on the 1900-2024 record), an equal-Sharpe cap for volatile assets, and keep market odds mean-neutral. Means move
   only through an explicit, opt-in user view. Over 90 days the drift is about 1% against a 10-25% spread, so the cone
   is about risk, and the copy should say so.
4. **Advice = small moves from the user's own portfolio, never a new "optimal" portfolio.** Diagnose with
   risk-contribution budgets (Euler contributions to CVaR). Fix with discrete, rounded trims or protections, under
   turnover, concentration and minimum-improvement limits. The 1/N result of DeMiguel, Garlappi & Uppal (2009) and the
   constraints-as-shrinkage result of Jagannathan & Ma (2003) say that optimisers only add value when they are heavily
   constrained.
5. **Hedge rule with cost in it:** `theta* = 1 - W (c' - q) / (gamma q (1-q) V|Delta|)`, capped to [0, 1]. Hedge only
   events that move total wealth by more than `(c'-q)/(gamma q(1-q))`, which is about 3-4% for a 2-cent markup at
   q = 0.2-0.3 and gamma = 4. Small single-stock events are not worth insuring. Perps are for short windows only:
   borrow or funding runs about 7-13% a year on Solana venues (Oct-Nov 2026 snapshots).
6. **Autopilot = user-authored rules with bands, hysteresis and weekly digests.** Rebalance on 5-percentage-point or
   20-25%-relative bands, use cash flows first, sell losers before winners where taxes apply, and never execute
   trades. Frame everything as scenarios and options, not personal recommendations.

---

## 1. Views on scenarios: Entropy Pooling with prediction-market odds

### 1.1 Why scenario reweighting, and what it adds over the current code

What exists today:
- `RiskService.sim_inputs` takes `prob_overrides` and re-simulates with the new probability. It also adds
  `mu += (q - p_mkt) * Delta / t`.
- `plan.py` re-runs the engine once per candidate (about 6-8 runs), using common random numbers (CRN) and unit hedge
  columns.

This works, but it has four limits:

1. **Correlated events do not respond.** The copula draws each event with its own fixed marginal. If the user says
   "recession 60%" (the market says 30%), the Fed-cut and S&P-down markets keep their market odds. In reality those
   odds would move with a recession.
2. **Only marginal probabilities can be expressed.** The current approach cannot take a joint view ("recession AND a
   cut"), a conditional view ("cut given recession"), a price ladder ("BTC above 80k / 100k / 120k at 31 Mar"), a
   stress test ("assume the export ban happens"), or a confidence blend.
3. **The prior diffusion is a guess** (Ledoit-Wolf covariance with Student-t tails). Prediction markets that quote
   price ladders on BTC, ETH, SOL or the S&P give a market-implied distribution that could calibrate it.
4. **Re-running the engine for every candidate and every view costs a full simulation each time.**

Meucci's **Entropy Pooling (EP)** solves all four. Take the simulator's J scenarios with prior probabilities p0
(normally 1/J). Find new probabilities p that satisfy the views and stay as close as possible to p0 in relative
entropy (Kullback-Leibler). The scenarios themselves never change, only their weights. So CRN comparisons, hedge
payoffs and trims all stay exact, and no repricing or re-simulation is needed [paper: Meucci 2008, "Fully Flexible
Views: Theory and Practice", Risk 21(10):97-102, SSRN 1213325; book: Meucci, *Risk and Asset Allocation*, Springer
2005, Ch. 9 for the Bayesian / Black-Litterman background].

### 1.2 Exact math

Scenarios `j = 1..J`. Each scenario carries a vector `x_j`:
- asset returns `R_ij`
- event outcomes `X_ej` (0/1), or the terminal mark `p_T,ej` for events that resolve after the horizon
- optionally the path drawdown

A view is any function `g_k(x)` with a target. Equality views are `E_p[g_k] = b_k`. Inequality views are
`E_p[g_k] <= b_k`.

```
min_p   sum_j p_j log(p_j / p0_j)
s.t.    sum_j p_j g_k(x_j) = b_k      (k in Eq)
        sum_j p_j g_k(x_j) <= b_k     (k in Ineq)
        sum_j p_j = 1,  p_j >= 0
```

**Solution (exponential tilt).** Set the Lagrangian's gradient to zero:

```
p_j(lam) = p0_j * exp( sum_k lam_k g_kj ) / Z(lam),      Z(lam) = sum_j p0_j exp( sum_k lam_k g_kj )
```

**Dual.** The dual is a smooth convex problem in K variables, where K is the number of views (not the number of
scenarios):

```
min_lam   D(lam) = log Z(lam) - lam' b          s.t. lam_k <= 0 for "<=" views (lam_k free for "=")
grad D  = E_p(lam)[g] - b                        (K-vector: view error)
Hess D  = Cov_p(lam)[g] = G diag(p) G' - (G p)(G p)'      (K x K, positive semidefinite)
```

This is Meucci's formulation, written in the notation of Vorobets [paper: Vorobets 2021, "Sequential Entropy Pooling
Heuristics", SSRN 3936392; code: `fortitudo.tech` / `entropy-pooling` on PyPI, BSD-3]. Meucci's appendix gives the
same dual with multipliers on `F p <= f` and `H p = h`, solved there with a generic optimiser.

**Algorithm (Rust).**

```
lam = 0
repeat (<= 30 times):
    s_j  = log p0_j + sum_k lam_k G[k,j]              # J*K multiply-adds
    m    = max_j s_j;  w_j = exp(s_j - m);  Z = sum w  # log-sum-exp for stability
    p_j  = w_j / Z
    mu_g = G p ;  grad = mu_g - b
    H    = G diag(p) G' - mu_g mu_g' + 1e-12 I        # J*K^2/2 multiply-adds
    d    = -H^{-1} grad (Cholesky)                     # K <= 20: negligible
    backtracking line search on D; project lam onto lam_k <= 0 for inequality views (active set)
until max_k |grad_k| < 1e-9
```

**Cost** [estimate]. One iteration costs about `J*K*(K/2 + 2)` flops:
- J = 20k, K = 10: about 1.4M flops, under 1 ms.
- J = 100k, K = 20: about 24M flops, about 5-10 ms scalar and 2-4 ms with SIMD or rayon.
- Newton converges in 5-20 iterations, so EP costs about 1-10 ms at 20k paths and 10-60 ms at 100k.
- WASM runs about 1.3-2x slower.
- If there are inequality views or K > 50, L-BFGS-B on the same dual is the fallback.

The `fortitudo.tech` author reports fast, stable Python implementations. We found no published benchmark for 1M
scenarios [check].

**Closed form for one binary view.** For a view `P(X_e = 1) = p*` on a prior where that event has frequency q (the
market odds the simulator used):

```
p_j = p0_j * (p*/q)^{X_ej} * ((1-p*)/(1-q))^{1-X_ej}
```

This is an O(J) weight update. Every other quantity (other events, assets, drawdowns) moves in proportion to how it
co-varies with `X_e` in the simulated paths. That is exactly the coherent response that limit 1 above lacks: if the
copula links recession to Fed cuts, raising recession odds raises cut odds.

**Confidence.** Two options:
- Meucci's opinion pooling: `p_c = (1-c) p0 + c p_EP`, with c in [0, 1] = "probability the view is right" [paper:
  Meucci 2008].
- Shrink the target instead: `b_k <- b_prior + lambda (b_view - b_prior)`, done in logit space for probabilities.

For binary views the second option is what `belief.kelly_stake` already does (lambda = 0.3). Use it: it keeps the
posterior a single exponential tilt, so it stays explainable.

**Diagnostics** (always compute them, and refuse or re-simulate when they fail):
- **Effective number of scenarios**: `ENS = exp(-sum_j p_j log p_j) / J` [paper: Meucci 2012, "Effective Number of
  Scenarios in Fully Flexible Probabilities", SSRN 1971808]. Also the Kish ESS: `1 / sum p_j^2`. If ENS < 0.2,
  the view sits too far in the tail of the prior (for example, a 2% event pushed to 60%). Then re-simulate with the
  override probability, which the current code already supports, and EP only the remaining views.
- **Feasibility**: each `b_k` must lie strictly between the minimum and maximum of `g_k` over scenarios with weight
  above 0. A binary view needs both outcomes present in enough paths (at least 200 of each [estimate]).
- **Weighted MC error**: a probability estimate has `SE ~ sqrt(p(1-p) / ESS)`.

### 1.3 Which views Sidereon should pool

| View | g(x) | Target b | Default |
|---|---|---|---|
| Market odds of a simulated event | `X_e` (or `p_T,e`) | adjusted q_e | Already true by construction (the sim draws at q). Becomes active when events are added after the fact, or after a ladder view moves things. |
| Market price ladder for an asset (Kalshi/Polymarket "BTC above k_m on date") | `1{S_i,T > k_m}` for each strike m | q_m (de-biased, monotone-fixed) | On when the ladder's date is inside the horizon and its liquidity is high. It calibrates the tails of the diffusion to the market. Note: the methodology currently excludes price-level markets to avoid double counting. EP is the way to *use* them without double counting, because it reweights instead of adding a jump. |
| Mean preservation | `R_i` | the prior premium mu_i | On, so that event or ladder views do not quietly change expected returns (the "mean-neutral" principle, methodology 5.1). Released for an asset only when the user states a belief about it. |
| User belief (opt-in) | `X_e`, or any expression of `X` and `R` | shrunk p* | Off until the user asks "what if I'm right?" |
| Stress ("assume it happens") | `X_e` | 1 (or 0.95) | A button on an event card. Equivalent to conditioning on the event, but keeps the other weights smooth. |
| Joint / conditional market (combinatorial or conditional markets, as they appear) | `X_a X_b`, or `X_a X_b - q_cond X_b` | q_joint, or 0 | When such a market exists and is liquid. |

Calibration notes for the ladder view:
- Prediction-market ladders are close to the market's average belief, but they are not exactly physical
  probabilities. Wolfers & Zitzewitz (2006) show that prices approximate mean beliefs under mild conditions. For
  contracts that pay in bad states (recession, crash), risk-averse traders pay a premium, so the price is above the
  physical probability. Treat ladder and crash odds as **risk-neutral-like**: use them for the shape of the
  distribution (risk), never to infer expected return.
- Fix non-monotone ladders first: isotonic regression across strikes, with q decreasing in k.

### 1.4 Black-Litterman as the special case, and why we do not need it separately

Black-Litterman (BL) [paper: Black & Litterman 1992, FAJ 48(5):28-43; He & Litterman 1999, Goldman Sachs; Idzorek
2005, "A step-by-step guide to the Black-Litterman model"]:
- Prior means: equilibrium returns `Pi = delta Sigma w_mkt`.
- Views: `P mu = Q + eps`, with `eps ~ N(0, Omega)`.
- Posterior: `mu_BL = [(tau Sigma)^-1 + P' Omega^-1 P]^-1 [(tau Sigma)^-1 Pi + P' Omega^-1 Q]`.
- Idzorek maps a user's "% confidence" to Omega.

For a normal prior and linear views on means, EP gives the BL posterior. EP also handles non-normal priors, views on
probabilities, tails and correlations, and partial confidence [paper: Meucci 2008, section on BL as a special case;
Meucci 2010, "The Black-Litterman Approach: Original Model and Extensions", SSRN 1117574].

Our prior is a jump-diffusion with binary events. That is exactly where BL's normality breaks:
- BL-style mean shifting (`mu += (p* - q) Delta`) moves the whole distribution.
- EP also changes the event variance from `q(1-q)Delta^2` to `p*(1-p*)Delta^2`, and it puts the mass in the correct
  tail.

For a recession view going from 30% to 60%, the mean shift alone understates the bad-case change. Keep BL's language
for the UI ("your view vs the market's"), use EP for the numbers, and keep Idzorek's idea of "confidence in %" as the
slider that sets lambda.

### 1.5 What the simulator must export

`engine/src/sim.rs::simulate` returns aggregates only (percentiles, CVaR, event CVaR share). Add a
`simulate_scenarios` entry point (native and WASM) that returns, per path j:

| Array | Type | Size at J = 20k, N = 12 assets, M = 16 events |
|---|---|---|
| `asset_ret[j, i]` (terminal simple return per holding, plus a zero-vol cash column) | f32 | 1.0 MB |
| `event_bits[j]` (bit e = X_e for events resolved inside the horizon) | u32/u64 | 0.1 MB |
| `event_mark[j, e]` (p_T,e for events resolving after the horizon) | f32 | 1.3 MB |
| `path_min[j]` (worst running drawdown of the base portfolio; optional) | f32 | 0.1 MB |

With these arrays, every plan candidate is linear algebra on one scenario set. There is no new engine run per
candidate:
- **Trim**: `dV_j = -a * R_ij + a * R_cash`.
- **Outcome-token protection**: `dV_j = h * (X_ej - c')` (or `h * (p_T,ej - c')` marked to market).
- **Perp short**: `dV_j = -N * R_ij - N * (fees + borrow * T)`.
- **Belief stake**: `S * (X_ej / c' - 1)`.

Weighted percentiles need one sort plus a cumulative sum of the weights. `plan.py` would go from about 8 engine runs
to one run plus about 1 ms of vector maths [estimate]. Drawdown metrics for new candidates still need a run, because
the path is not stored. Keep those for the final "with plan" read only.

---

## 2. Expected returns: what to assume and why

### 2.1 Do not forecast them

- **Estimation error dominates.** Merton (1980, JFE 8(4), "On estimating the expected return on the market") shows
  that the precision of a mean estimate depends on the length of the sample in years, not on how often you sample
  inside it. With 20% volatility, 25 years of data give a mean with a standard error of about 4% a year. That is the
  same size as the premium itself.
- **Optimisers maximise the errors.** Michaud (1989, FAJ, "The Markowitz optimization enigma") calls mean-variance an
  "error maximiser". DeMiguel, Garlappi & Uppal (2009, RFS 22(5):1915-1953) find that the sample mean-variance rule
  needs an estimation window of about 3,000 months (25 assets) or 6,000 months (50 assets) to beat 1/N. Of 14
  models on 7 datasets, none consistently beat 1/N out of sample on Sharpe ratio, certainty equivalent or turnover.
- **Counterpoint**, worth knowing: Kritzman, Page & Turkington (2010, FAJ 66(2), "In defense of optimization: the
  fallacy of 1/N") show that optimisers fed with long-run, structural inputs (not rolling sample means) do beat 1/N.
  The lesson is to use *priors*, not *estimates*.
- **Shrink any active forecast.** Grinold & Kahn [book: *Active Portfolio Management*, 2nd ed. 2000, Ch. 10
  "Forecasting Basics"] give the rule `alpha = IC * sigma * z`: a refined forecast equals the information coefficient
  times volatility times the score. With realistic ICs of 0.02-0.10, forecasts shrink to a few percent of
  volatility. The same logic underlies shrinking a user's belief toward the market (section 7).

### 2.2 Minimal priors that are good enough

The current code uses `premium = 0.04` flat for every asset (`matching.py`). Replace it with a small, published table
plus one rule:

| Class | Prior excess return over cash, per year | Basis |
|---|---|---|
| Global / US equity index | 4.0-4.5% | World equities 1900-2024: 5.2% real, bills 0.5% real, so about 4.7% over bills; 4.3% over 2000-2024 [book/report: Dimson, Marsh & Staunton, UBS Global Investment Returns Yearbook 2025] |
| Single large-cap stock | Same as its index times beta, minus nothing | No stock-picking alpha. Higher volatility means a lower Merton share (2.4) |
| Government bonds (intermediate) | 1.0% | About 1.2% real over bills, 1900-2024 [same source] |
| Cash, stablecoins | 0 | Ignore stablecoin depeg risk in the mean; model it as an event |
| Gold | 0.5-1% | Low long-run real return [estimate; see Erb & Harvey 2013, FAJ "The golden dilemma"] |
| BTC / ETH / SOL | Equal-Sharpe rule, capped (below) | No credible long-run premium estimate exists. Treat as speculative |

**Equal-Sharpe rule** (Carver's handcrafting default) [book: Carver, *Systematic Trading* 2015, Ch. 4; *Smart
Portfolios* 2017, Ch. 3-4]: for assets with no reliable premium estimate, set `mu_i = SR_prior * sigma_i`, with
`SR_prior = 0.2-0.25`, and cap it at the equity premium plus 4% (so about 8%). Without the cap, a 65%-volatility coin
would get a 13-16% premium, which is a forecast we cannot defend.

**Horizon honesty.** Over 90 days, a 4.5% premium adds about 1.1% to the median. The 5-95% band of a balanced
portfolio is 20-30 points wide. So:
- The cone is a risk statement.
- The copy should never imply "expected growth" beyond "markets have historically drifted up about X% a year".

### 2.3 How event odds may shift the mean, honestly

- **Market odds: no mean shift.** The event jump is centred, `Delta * (X - q)`, because the price already reflects the
  odds (methodology 3.1). The current code does this correctly.
- **Known bias corrections (favourite-longshot, section 1.2 of the methodology): small shift.** `dmu = (q_adj - q_mkt)
  * Delta` is legitimate, but the correction is usually 1-3 points, so `dmu` is a few basis points. Show it only in
  the attribution, not as advice.
- **User beliefs: the only real mean change, opt-in and labelled "if you are right".** Apply it through the EP view
  (section 1). The mean shift then comes from the reweighting itself, so you do not need a separate `mu +=` line. Keep
  the existing `mu += (q - p_mkt) * Delta / t` only for the legacy override-and-rerun path.

---

## 3. Allocation methods for retail: which ones give stable, explainable small tweaks

### 3.1 The comparison

| Method | What it needs | Stability out of sample | Explainability | Evidence | Fit for Sidereon |
|---|---|---|---|---|---|
| 1/N, or the user's own policy mix | nothing | best | best | DeMiguel et al. 2009 | Use as the anchor and the sanity check |
| Inverse volatility / risk parity (equal risk contribution, ERC) | Sigma only | high | "each holding gets an equal share of the risk" | Maillard, Roncalli & Teiletche 2010, JPM 36(4):60-70; Roncalli, *Introduction to Risk Parity and Budgeting*, 2013, Ch. 2-3 | Good *diagnostic* ("NVDA is 8% of money, 21% of risk"). Do not use it as a target for a stock + crypto portfolio: it would push the user into bonds they don't own |
| Hierarchical risk parity (HRP) | Sigma, clustering | high: lower out-of-sample variance than minimum variance (critical line algorithm) in Monte Carlo tests | medium (tree) | Lopez de Prado 2016, JPM 42(4):59-69; *Advances in Financial Machine Learning* 2018, Ch. 16; *ML for Asset Managers* 2020, Ch. 7 (nested clustered optimisation, NCO) | Use the clusters to *explain* ("your tech, crypto and TSLA all fall together"). Not needed for N < 15 |
| Minimum variance / minimum CVaR, long-only with caps | Sigma or scenarios | medium. Constraints act like shrinkage | low-medium | Jagannathan & Ma 2003, JF 58(4); Rockafellar & Uryasev 2000/2002 | Already in `allocation.py`. Keep as a *direction finder*, with a turnover cap, resampling and rounding |
| Mean-variance / mean-CVaR with forecast means | mu, Sigma | poor | low | DeMiguel et al. 2009; Michaud 1989 | No |
| Resampled efficiency (Michaud) | mu, Sigma, bootstrap | better than plain mean-variance, more diversified | medium | Michaud 1998, *Efficient Asset Management*; Markowitz & Usmen 2003, J. Investment Mgmt 1(4) (resampling beat diffuse Bayes in their test); critique: Scherer 2002, FAJ 58(6) | Cheap with scenarios: average the CVaR-LP solution over B = 20 bootstrap scenario subsets. It cuts LP noise more than it adds theory |
| Robust optimisation (uncertainty sets) | mu, Sigma, set sizes | good, but set sizes are tuning knobs | low | Goldfarb & Iyengar 2003, Math. OR 28(1); Ceria & Stubbs 2006, J. Asset Mgmt 7(2) | Not worth the complexity for retail |
| Volatility targeting / volatility-managed | a volatility forecast | Moreira & Muir 2017 (JF 72(4)) found alphas. Cederburg, O'Doherty, Wang & Yan 2020 (JFE 138(1):95-117) found no systematic real-time gain across 103 strategies. Harvey et al. 2018 (JPM, "The impact of volatility targeting") found smaller left tails for risk assets | high | mixed | Use as a *display and alert*: "your portfolio's risk is 1.6x its usual level". Not an automatic trade |
| Drawdown control / CPPI | a floor | high if followed; costly in whipsaws | high ("never below $X") | Grossman & Zhou 1993, Math. Finance 3(3); Ang, *Asset Management* 2014, Ch. 4 (rebalancing as short volatility, portfolio insurance as long volatility) | For a goal floor only (the retiree): exposure = m * (W - Floor), shown as a guide, not executed |
| Concentration limits | none | high | high | Jagannathan & Ma 2003 | Yes: flags plus suggested trims (3.3) |

### 3.2 Why small tweaks, mathematically

**Constraints are shrinkage.** Jagannathan & Ma (2003) show that a long-only constraint on a minimum-variance
portfolio is equivalent to shrinking the covariance of the assets that hit the bound. Turnover and weight caps do the
same thing to the forecast.

**The utility loss near the optimum is quadratic, so the first few percent of a move capture most of the gain.**
Suppose the optimiser says to move from w0 to w*. A move of size t along that direction captures a fraction
`1 - (1-t)^2` of the CE gain, if the model is right. A 30% step captures about 51%. A 50% step captures 75%.

The model is not right, though. The estimated gain is biased upward (winner's curse), and the cost of trading is
real. So:
- Go 30-50% of the way.
- Cap turnover at 10-15%.
- Round to "nice" amounts (whole percentage points, at least $50 or 1.5% of the portfolio, whichever is larger).

`allocation.py` already has `TURNOVER = 0.15` and `MIN_TRADE = 0.015`. Keep them.

**Anchor on the user's portfolio, not on an "optimal" one.** People hold what they hold for reasons the model does not
see: conviction, taxes, employer stock, lock-ups. Advice framed as "keep your plan, trim the one thing that dominates
the bad case" is both more robust and more likely to be followed. Retail investors who trade more earn less: Barber &
Odean 2000 (JF 55(2)) found that the most active household quintile earned 11.4% a year against 17.9% for the market.

### 3.3 The diagnostic: risk budgets from the scenarios

Use the Euler decomposition of CVaR on the EP-weighted scenarios. For portfolio loss `L = -sum_i w_i R_i`:

```
CVaR_beta = sum_i RC_i,     RC_i = w_i * E_p[ -R_i | L >= VaR_beta ]       (tail-conditional mean, weighted by p_j)
risk share s_i = RC_i / CVaR_beta;    budget ratio  b_i = s_i / w_i
```

Flags:
- `b_i > 2` and `s_i > 15%`: "X is 8% of your money but 21% of your bad case." This is already in
  `allocation._tail_flags`.
- The cluster version: sum `RC` over an HRP cluster.

Suggested fix: trim toward `b_i <= 1.5`, but by at most a third of the position, into cash or the user's own index
fund. Prefer the user's existing diversifier over USDC when one exists ("into your index fund"). It keeps upside and
needs no new product.

**Merton sanity check per volatile holding.** The Merton share is `w_M = (mu_i - r) / (gamma * sigma_i^2)` [paper:
Merton 1969, REStat 51(3); book: Campbell & Viceira, *Strategic Asset Allocation*, 2002, Ch. 2]:
- A broad equity index (premium 4.5%, sigma 16%, gamma 4) gets about 44%.
- A 65%-volatility coin, even granted a 4% premium, gets `0.04 / (4 * 0.42) = 2.4%` (4.7% at gamma 2).

This gives an honest, explainable statement: "at your risk level, standard theory supports about 2-5% in a single
coin unless you expect much more than stock-like returns". It is a flag, not a rule. Crypto holders often hold
deliberately.

### 3.4 Lifecycle and human capital

- **Young investors.** Their future earnings work like a bond-like asset, so a younger person can rationally hold more
  equity in financial wealth [paper: Bodie, Merton & Samuelson 1992, JEDC 16(3-4); book: Campbell & Viceira 2002,
  Ch. 6; Ang 2014, Ch. 5]. For the 29-year-old persona, the plan should *not* push toward bonds. It should target
  concentration and event tails.
- **Retirees.** For the 61-year-old, human capital is small and spending needs are known. Goals and withdrawals
  (section 5) are the main lens, and sequence risk dominates.
- **Mental accounts.** Goals-based investing splits wealth into accounts per goal, each with its own probability
  threshold. The aggregate of these sub-portfolios is still on the mean-variance frontier [paper: Das, Markowitz,
  Scheid & Statman 2010, JFQA 45(2); book: Brunel, *Goals-Based Wealth Management*, Wiley 2015]. UI consequence: the
  app may show "Safety money / Growth money / Bets" buckets. Belief trades live only in "Bets".

---

## 4. Hedge sizing and cost-benefit

### 4.1 Definitions to show the user (outcome token)

For h shares of the side that pays in the bad state:
- `c` = ask (walk the book for size), `f` = fee per share, `c' = c + f`. Kalshi uses `f = 0.07 c (1-c)`.
- q = de-biased probability.

| Quantity | Formula | Plain words |
|---|---|---|
| Premium paid now | `h * c'` | "You pay $X" |
| Payout if it happens | `h * $1` | "You get $Y" |
| Expected cost (the true price of the cover) | `h * (c' - q)` | "On average this costs you $Z" |
| Markup over fair | `(c' - q) / q` | "You pay N% over the fair price" |
| Cents per $1 of cover | `c'` | "22c buys $1 of cover" |

The premium is not the cost. A fair hedge returns its premium on average. Today's PAY -> GET card should add the
expected-cost line, or users will over-perceive the price of protection.

**Risk premium inside q.** Contracts that pay in bad states (recession, crash) can trade above the physical
probability, because buyers pay for insurance [paper: Wolfers & Zitzewitz 2006, NBER w12200]. So the true expected
cost may be larger than spread plus fee. Show the de-biased q and say "markets may charge extra for disaster cover".

### 4.2 Optimal hedge ratio with costs (closed form)

Event e. Portfolio dollar delta `D = sum_i V_i Delta_ie` (negative: YES hurts). Total wealth W. Absolute risk aversion
`gamma / W`, where gamma is the user's relative risk aversion. Hedge P&L is `h (X - c')`. The portfolio's event P&L is
`D (X - q)` (centred).

Mean-variance on the event term:

```
max_h   -h (c' - q)  -  (gamma / 2W) * (D + h)^2 * q (1 - q)          (D < 0, h >= 0)
FOC:    h* = |D| - W (c' - q) / (gamma q (1-q))
theta* = h*/|D| = 1 - (W/|D|) * (c' - q) / (gamma q (1-q))   clipped to [0, 1]
```

Consequences [our derivation, standard mean-variance hedging with a cost term; compare the minimum-variance hedge
ratio in Ederington 1979, JF 34(1)]:
- **The worth-it threshold is in units of wealth.** Hedge only if `|D| / W > (c' - q) / (gamma q (1-q))`. With a
  2-cent markup, q = 0.2 and gamma = 4, the threshold is 0.02 / 0.64 = 3.1% of total wealth.
- **The methodology's NVDA example.** `|D|` = $1,000 on W = $125k is 0.8%, so theta* < 0: do not hedge. Insuring a
  $1,000 swing costs $22 for a risk that a diversified $125k investor barely feels.
- **The recession example.** `|D|` = $18k (14% of W), q = 0.30, c' = 0.335, gamma 4. Threshold = 0.035 / 0.84 = 4.2%.
  theta* = 1 - 0.042/0.144 = 0.71. Here a 70% hedge is reasonable [estimate].
- **Impact uncertainty (Delta with sd s) does not change h* in this model** if the Delta estimate is unbiased. It does
  lower the variance reduction achieved. If Delta errors are proportional and the estimate is noisy, shrink `|D|`
  toward the factor-model value first. The 0.5 default ("half hedge") in `hedge.py` is a reasonable prior when the
  inputs are uncertain, but theta* should replace it when the user has chosen a risk level.
- **For exact results, maximise CE directly on the scenarios** (one dimension, concave):
  `max_h sum_j p_j u(W_j + h (X_ej - c'))` with CRRA `u`. This handles fat tails, joint events and the binary
  payoff, which the quadratic approximation understates. Golden-section search with 20 evaluations on 20k
  scenarios takes about 0.5 ms.

### 4.3 CVaR per dollar and portfolio selection of hedges

For ranking several candidate hedges under a premium budget B (`hedge.py`: 2% per event; methodology: 5% total):
- Efficiency `E_e = dCVaR_e / (h_e (c'_e - q_e))`: bad-case dollars removed per dollar of expected cost.
- Greedy: add hedges in descending `E_e` while the total premium is at most B and `dCE > 0`.
- Correlated events: after each add, recompute the next candidate's `dCVaR` on the scenarios. The tail is shared, so
  the second recession-like hedge adds little. The current `plan.py` evaluates each protection alone and then runs
  them all together; greedy re-evaluation is the cheap improvement.
- Show "with/without" on the same scenarios (CRN), which is already done.

### 4.4 Perps as hedges (Solana: Jupiter, Phoenix, Drift)

Short notional `N = theta * beta * V`, where beta is the holding's beta to the perp's underlying (1 for BTC against
BTC-PERP). Costs over horizon T:

```
cost = N * (2 * taker_fee + borrow_or_funding_rate * T) + slippage
```

- **Jupiter Perps** charges 0.06% to open and 0.06% to close, plus an hourly borrow fee scaled by pool utilisation
  (no long/short funding). Trackers in Oct-Nov 2026 showed about 0.0008-0.0015% per hour, which is about 7-13% a year
  [docs: Jupiter Perps fees; tracker snapshots, check live].
- **Orderbook perps** (Phoenix, Drift) charge funding that can be paid or received. Crypto funding is usually positive
  in bull markets (longs pay shorts), so a short hedge can *earn* carry, but the sign flips.
- **90-day hedge at 12% a year**: about 3.1% of notional. A short perp removes upside as well as downside, so this is
  "selling, without selling".
- **1-week event window** (ETF decision, FOMC): about 0.35% of notional. Reasonable.

Rules:
1. Use perps for **short, dated windows** around a known event, or when selling the spot is impossible or taxable.
   For long-lasting de-risking, trimming is cheaper.
2. **Liquidation risk is real even if the economics are hedged.** The spot sits in another account (Phantom, Trading
   212), so a rally liquidates the isolated short. At 2x leverage, liquidation comes at roughly +40-45%. Default to
   1-1.5x (`PERP_LEVERAGE = 2.0` today), show the liquidation price, and add a "top up margin" alert in Autopilot.
3. Compare per dollar of bad-case protection: an outcome token protects against *the event*; a perp protects against
   *all down moves*. Rank them with the same CE metric.

---

## 5. Goal-based outputs and how to present uncertainty

### 5.1 Quantities (all from scenarios, weighted by p_j)

| Output | Formula | Horizon model |
|---|---|---|
| P(reach goal G by T) | `sum_j p_j 1{W_T,j >= G}` | Long-horizon sim (yearly steps, class premia, fat tails, contributions) |
| P(drawdown > X within T) | `sum_j p_j 1{max drawdown_j > X}` | 90-day sim (weekly steps), already supported |
| Time to recover from a loss L | Median first-passage time back to the peak. Closed-form guide: `t ~ -ln(1-L) / g` with `g = mu - sigma^2/2` | Use the sim. The formula overstates recovery times for diversified portfolios with mean reversion, so label it "rough" |
| Safe spending (retiree) | Largest real spending s with P(money lasts to age 95) >= target, under guardrails | Yearly sim over 30-35 years |
| Goal-optimal risk level (dynamic) | Dynamic program on a wealth grid, choosing among K frontier portfolios to maximise P(W_T >= G) [paper: Das, Ostrov, Radhakrishnan & Srivastav 2020, Comput. Manag. Sci. 17:613-640] | Offline grid, about 100 wealth nodes x 30 years x 15 portfolios, milliseconds. It shows the "take more risk when behind, less when ahead" glide. Explain it plainly; do not auto-apply it |

### 5.2 The retiree: withdrawals with guardrails

- Bengen (1994, J. Financial Planning 7(4)) found that an inflation-adjusted 4% from a 50-75% stock portfolio survived
  every 30-year US period since 1926. It is a worst-case rule, not an average.
- Guyton & Klinger (2006, J. Financial Planning) let initial rates of about 5.2-5.6% survive 40-year periods with 99%
  confidence, using decision rules:
  - no inflation raise after a losing year
  - cut spending 10% if the current withdrawal rate rises 20% above the initial rate
  - raise it 10% if it falls 20% below
- Critique: the cuts in a bad sequence can be deep [blog: Kitces, "Why Guyton-Klinger guardrails are too risky"].
  Risk-based guardrails (keep P(success) between about 70% and 95%; adjust spending when outside the band) give
  smaller, earlier adjustments [practitioner: Income Lab].

**Sidereon output for the retiree:**
- "At $X a year, your money lasts past 95 in 9 of 10 futures."
- "If markets do badly (about 1 in 10), you'd trim spending to $Y around year Z."
- Event layer: "A 2027 recession (30% today) lowers this to 8 in 10. Holding 2 years of spending in cash keeps it at
  9 in 10."

That is the bucket strategy, which also helps against sequence risk.

### 5.3 Presenting uncertainty plainly

- **Natural frequencies beat percentages for lay readers**: "17 out of 100 futures" [paper: Gigerenzer & Hoffrage
  1995, Psych. Review 102(4)]. Use icon arrays of 20 or 100 for P(goal) and P(loss > 10%).
- **Fan charts with 2 bands** (50% and 90%), as in the Bank of England's inflation fan charts. The Future cone already
  does this. Label the 5th percentile as "bad case (1 in 20)", never "worst case".
- **Round to what the model can support**: probabilities to 5 points (or "about 1 in 10"), dollars to 2 significant
  figures. Show model uncertainty as a range when two reasonable premium priors disagree by more than 5 points.
- **Separate three kinds of uncertainty**: luck (the cone), the odds may move (event pins), and our model may be wrong
  (an "estimate" badge on Delta).
- **Frame horizons to fight myopic loss aversion.** Investors who see returns often take less risk and feel more pain
  [paper: Benartzi & Thaler 1995, QJE 110(1); experiment: Gneezy & Potters 1997, QJE 112(2)]. For long-term money,
  default the Today screen to the 1-year or goal view, and show the 90-day cone for event risk only.

---

## 6. Rebalancing and Autopilot rules

### 6.1 Evidence on rebalancing

- **Vanguard** [report: Jaconetti, Kinniry & Zilbering 2010, updated Zilbering, Jaconetti & Kinniry 2015, "Best
  practices for portfolio rebalancing"]:
  - The goal is risk control, not return.
  - Risk-adjusted returns barely differ across rules.
  - Annual or semiannual monitoring with 5-percentage-point thresholds balances risk control and cost.
  - Over 1926-2009, monthly checks with no threshold rebalanced 1,008 times; annual checks with a 5% threshold
    rebalanced 28 times.
- **Daryanani** [paper: 2008, J. Financial Planning 21(1), "Opportunistic Rebalancing"]: look every 2 weeks, trade
  only the asset classes outside a band of ±20% of their own target weight (a 10% target trades below 8% or above
  12%). This added about 62 bp a year over 1995-2004 against annual rebalancing in his test. Bands narrower than 20%
  traded too much; much wider bands missed opportunities.
- **Theory of no-trade regions** with proportional costs [paper: Magill & Constantinides 1976, JET; Davis & Norman
  1990, Math. OR 15(4)]: keep weights inside a band and trade only to its edge, not back to the target. The band's
  half-width grows with the cube root of the cost rate [paper: Janecek & Shreve 2004, Finance & Stochastics 8(2);
  Rogers 2004]. Practical upshot: doubling costs widens the band by only about 26%, and you trade to the band edge.
- **Taxes** [paper: Constantinides 1983, Econometrica, tax-loss options; Leland 2000 working paper on transaction
  costs and capital gains taxes]:
  - Rebalance with cash flows first (new deposits buy the underweight asset; withdrawals sell the overweight one).
  - Then use tax-sheltered accounts (ISA/SIPP, IRA).
  - Then sell lots with losses or long-term gains.
  - Never realise short-term gains just to rebalance a small drift.

### 6.2 Recommended Autopilot rules (defaults, all user-editable)

The user's **policy mix** is set at onboarding (their current mix, or a chosen preset). Trigger and action types
match the `RuleTrigger` set in `PLATFORM_V3.md` where possible.

| Rule | Trigger | Action | Hysteresis / cooldown |
|---|---|---|---|
| Drift band | A holding outside `max(5 pp, 25% of its target)`, checked at the weekly check-up | Prepare a "back to band edge" ticket, cash flows first | Re-arm only after it returns inside 80% of the band |
| Concentration | A single non-index holding > 20% of the portfolio (or the user's own cap), or a cluster's risk share > 50% | Notify with the risk-budget card | Once per 30 days unless it worsens by 5 pp |
| Event odds | Odds of a top-3 event by `|D_e|` cross `max(q0 + 10 pts, 40%)` (exists) | Prepare protection sized by theta* (4.2) | Fire on the upward cross, re-arm only below threshold minus 5 pts (hysteresis), 24 h minimum (exists) |
| Bad case worse | 90-day CVaR or 5th percentile worse than 1.25x the value when the rule was set (exists) | Notify with the top contributors | Re-arm when back under 1.1x |
| Risk regime | Realised 1-month portfolio volatility > 1.5x its 1-year median | Notify "your risk is higher than usual" (no trade) | Monthly at most |
| Goal check (retiree) | P(success) leaves the 70-95% band | Prepare a spending adjustment suggestion of ±10% | Quarterly at most |
| Perp margin | Distance to liquidation < 15% | Notify "top up or close" | Each crossing |
| Weekly digest | Monday 08:00 (exists) | One summary; batch everything else into it unless urgent | n/a |

**Notification budget**: at most 1 urgent and 1 digest per week by default. Frequent checking increases trading and
loss aversion (5.3). Users also avoid looking at their portfolios in down markets [paper: Karlsson, Loewenstein & Seppi
2009, J. Risk & Uncertainty 38(2), "The ostrich effect"]. Calm, scheduled contact is better than alarms.

**Pre-commitment is the behavioural value of Autopilot.** Rules written in calm markets and executed later work like
the Save More Tomorrow pre-commitment [paper: Thaler & Benartzi 2004, JPE 112(S1)]. Defaults matter a lot [paper:
Madrian & Shea 2001, QJE 116(4)], so ship conservative, sensible defaults (above) and let users opt into more.

### 6.3 Guardrails: the app never gives reckless advice

Hard rules in code, not prompts:
1. **No leverage, no shorting of non-hedge positions, no margin advice.** A perp is allowed only as a hedge with
   notional at most the matching long exposure, and at most 1.5x leverage by default.
2. **Caps**:
   - Plan turnover 15% per plan, 30% per quarter.
   - Protection premium at most 2% per event and 5% total.
   - Belief stakes at most 2% per market and 10% across all contracts (already in `belief.py`).
   - Nothing that would *raise* any single holding above 25%, or any cluster's risk share above 50%.
3. **Show only what beats noise.** A step is shown only if `dCE > 2 * SE(dCE)` under common random numbers, and its
   bad-case gain is at least `max($50, 0.5% of |bad case|)` (exists).
4. **Always offer "do nothing"**, with its numbers. Never more than 3 steps (choice overload).
5. **Belief trades are labelled "speculation"**, sit in the Bets bucket, and are never suggested unprompted.
6. **Shared-tail check**: a belief bet that adds to an exposure the user already has gets a warning (exists in
   methodology 6.2).
7. **Do not chase.** No step may be justified by a recent price move alone. Any mean change requires an explicit user
   view.
8. **Stale data and low liquidity**: a market with less than $X of depth within 2 cents, or no update in 24 h, cannot
   drive a plan step. Model drift: if ENS < 0.2 after views, show "too uncertain to suggest".
9. **Jurisdiction filter**: only venues the user can legally access (Kalshi US / CFTC; Polymarket international
   geoblocks the US; perps restricted in the UK and other places) [check per launch market].
10. **Audit log**: every shown step stores inputs, seed, model version and numbers, so advice can be reproduced.

### 6.4 Regulatory framing (education, not investment advice)

This section is not legal advice. It flags where the line usually falls; get counsel before launch.

- **US.** Personalised advice about securities for compensation makes you an investment adviser. The "publisher's
  exclusion" covers impersonal, general, regularly published content [case: Lowe v. SEC, 472 U.S. 181 (1985)].
  Robo-advisers are registered investment advisers and must disclose their algorithm's limits [SEC IM Guidance Update
  2017-02, "Robo-Advisers"; FINRA, "Report on Digital Investment Advice", March 2016]. Advice on event contracts or
  perps touches CFTC territory (commodity trading advisor) [check].
- **UK.** The boundary is the *personal recommendation*: a recommendation presented as suitable for the person or
  based on their circumstances [FCA PERG 8.28-8.30B]. "Generic advice" (asset classes, financial planning in general)
  is not regulated. The FCA's "targeted support" proposals (CP25/17, 2025) create a lighter regime for suggestions to
  groups of similar consumers [check status].
- **EU.** MiFID II, Art. 4(1)(4): "investment advice" is a personal recommendation. ESMA's suitability guidelines
  apply once the line is crossed.

What this means for product design until licensed:
- Present **scenarios and what-ifs of options**, not instructions.
- Rank options by the user's own chosen objective and risk level. Use "you could" or "option", never "you should",
  "recommended" or "best for you".
- Autopilot rules are user-authored, and the app prepares tickets but never sends them. This matches the current
  design (`autopilot.py`: notifications and prepared tickets only).
- Show the model's limits on every card ("estimate", "the market can be wrong", "past patterns").
- Keep a persistent "Education and simulation, not investment advice" footer, and a one-time onboarding
  acknowledgement.
- Personalising by holdings probably *is* a personal recommendation in the UK and EU, whatever the disclaimer says.
  The legal path is either a licensed partner, or keeping outputs as user-driven simulations [check with counsel].

---

## 7. Kelly for belief trades

### 7.1 Basics and the link to risk aversion

For a binary contract bought at all-in price c' with the user's (shrunk) probability p*:

```
f_Kelly = (p* - c') / (1 - c')
```

- Betting a fraction a of Kelly keeps about `a(2-a)` of the growth rate, with far smaller drawdowns.
- Betting 2x Kelly takes growth to about zero.

[book: MacLean, Thorp & Ziemba (eds.), *The Kelly Capital Growth Investment Criterion: Theory and Practice*, World
Scientific 2011; paper: MacLean, Thorp & Ziemba 2010, "Good and bad properties of the Kelly criterion", Quantitative
Finance 10(7); Thorp 2006, "The Kelly criterion in blackjack, sports betting and the stock market", Handbook of Asset
and Liability Management.]

**Unifying fact.** For lognormal-like bets, fractional Kelly with fraction a is the optimal policy of a CRRA investor
with `gamma ~ 1/a` [MacLean, Thorp & Ziemba 2010]. So quarter-Kelly means gamma = 4, which is "Balanced". That is why
the whole engine can run on one gamma: hedges (4.2), plan ranking (8), Merton flags (3.3) and stakes.

### 7.2 Uncertainty in p: shrink the bet, not only the probability

- **Expected log growth is linear in p for a single binary bet.** So a Bayesian with posterior mean `E[p]` bets Kelly
  at `E[p]`. Parameter uncertainty enters through *which mean* you use, so shrink the user toward the market first.
- **Estimation error still argues for betting less.** The growth curve penalises over-betting more than
  under-betting, and the estimated edge is noisy. Baker & McHale [paper: 2013, Decision Analysis 10(3):189-199,
  "Optimal betting under parameter uncertainty: improving the Kelly criterion"] show that shrinking the bet improves
  out-of-sample growth, and give a back-of-envelope shrink factor.
- **A quadratic approximation in that spirit** [our derivation]. Let `e = p* - c'` be the edge and `sigma_e` the sd of
  our estimate of p*. Minimising the expected growth loss `E[(k f_hat - f*)^2]` gives:

```
k = e^2 / (e^2 + sigma_e^2)          stake fraction = k * (1/gamma) * f_Kelly
```

  - An edge of 10 points with an sd of 10 points gives k = 0.5.
  - An edge of 5 points with an sd of 10 points gives k = 0.2.
  - Small edges are mostly noise.

### 7.3 Where p* comes from: pool user and market by track record

Pool in logit space:

```
logit p* = (1 - lambda) logit q_mkt + lambda logit p_user,
lambda = (1/s_u^2) / (1/s_u^2 + 1/s_m^2)
```

- `s_m` is the market's forecast error at this horizon. Methodology section 1 reports a Brier skill of about 0.5 one
  month out.
- `s_u` is the user's error, estimated from their resolved past beliefs, with a Beta-Binomial or Brier-score prior
  that starts so that lambda = 0.3 (today's constant).
- After about 20 resolved beliefs, lambda adapts. A user who beats the market gets a larger lambda; most will not.
  Show their calibration ("your 70% calls came true 52% of the time") as feedback. This is honest and educational.
- `sigma_e` for the shrink in 7.2: take the sd of the pooled logit, mapped back to probability.

### 7.4 Scenario Kelly: size the bet together with the portfolio

The closed-form Kelly treats the bet as if it were the user's only risk. But the 29-year-old's "Fed cuts" belief
correlates with their NVDA, SOL and index holdings. Solve on the EP-reweighted scenarios, with the user's view as the
pooled view:

```
S* = argmax_S  sum_j p_j u( W_j + S (X_ej / c' - 1) ),      u = CRRA(gamma),  S in [0, caps]
then  stake = k * S*        (k from 7.2)   and  min(stake, 2% portfolio, 10% all contracts)
```

- If the bet pays in states where the portfolio already does well, S* drops (concentration).
- If it pays where the portfolio suffers, S* rises, because it is partly a hedge. Then label that part as a hedge and
  size it with 4.2.

One-dimensional concave search: about 0.5 ms. This replaces `belief.kelly_stake`'s standalone formula and makes the
"your portfolio already bets on this" warning quantitative.

---

## 8. Recommended advice engine for Sidereon

### 8.1 Components

```
          market index + Delta model                user profile (risk level gamma, goals, policy mix, tax wrapper)
                     |                                          |
 [A] Simulator (Rust) ---- simulate_scenarios ----> scenario store S = {asset_ret, event_bits, event_mark, path_min}
                     |                                          |
 [B] Views / Entropy Pooling (Rust): market ladders, mean preservation, user belief (opt-in), stress -> weights p, ENS
                     |
 [C] Metrics on (S, p): weighted percentiles, CVaR, P(loss>X), P(goal), CE(gamma), Euler risk shares, SEs
                     |
 [D] Candidate generator: trims (Euler-guided, rounded), protections (theta*), perp windows, belief stake (scenario Kelly)
                     |
 [E] Scorer + selector: dCE (CRN, +- 2 SE), greedy under budgets/caps, <= 3 steps + "do nothing"
                     |
 [F] Guardrails (hard filters, section 6.3) -> [G] Copy templates (no LLM needed) -> /api/plan, Protect, Ask
                     |
 [H] Autopilot: rule evaluator with bands + hysteresis, prepared tickets, digest   [I] Goals module (long horizon)
```

### 8.2 Inputs and outputs

- **Inputs:**
  - Holdings and values.
  - `profiles` (betas, volatility, class).
  - Events (q de-biased, Delta with sd, resolution date).
  - Price ladders.
  - User: gamma (3 presets), horizon, goals (amount, date, spending), policy mix, tax wrapper flags, belief text and
    confidence slider.
- **Outputs** (the `PlanResponse` shape stays; fields are added):
  - Per step: `pay`, `get`, `expected_cost`, `bad_case_before/after`, `ce_gain` (internal), `noise_ok`, and
    `why` (one templated line: "Cuts your bad case by $3.6K for $210 expected cost").
  - Per portfolio: risk shares per holding and cluster, P(goal), P(drawdown > 20%), ENS, the model version and seed.

### 8.3 Algorithms (choices)

| Need | Algorithm | Notes |
|---|---|---|
| Views | EP dual Newton (closed form for a single binary view) | Mean-preservation constraints on by default |
| Risk diagnosis | Euler CVaR contributions; HRP clusters (single linkage on a correlation distance) for grouping | Explanation only |
| Rebalance direction | Min-CVaR LP (HiGHS, existing) averaged over 20 bootstrap scenario subsets, then move 30-50% of the way and round | Or the simple rule: trim the top `b_i` holding toward `b_i <= 1.5`, by at most a third |
| Hedge size | `theta*` closed form, refined by 1-D CE search | Budget caps; greedy for several events |
| Belief stake | Scenario Kelly with CRRA(gamma), shrink k | Caps as today |
| Ranking | dCE with paired SE, ties broken by bad-case gain | Replaces "rank by gain_usd" |
| Goals | Yearly lognormal-t sim with contributions and withdrawals; risk-based spending guardrails; optional Das et al. dynamic program for the "risk level vs goal" curve | Server-side, cached daily |
| Rebalance timing | Band rule (5 pp / 25% relative) checked weekly, trade to the band edge, cash flows first | Autopilot |

### 8.4 Inference cost [estimate]

| Step | 20k paths | 100k paths |
|---|---|---|
| Simulation (existing engine, plus scenario export) | 10-30 ms (WASM about 8 ms per the platform doc) | 50-150 ms |
| EP (K <= 20 views) | 1-10 ms | 10-60 ms |
| Metrics plus 10-20 candidates on stored scenarios | about 2-5 ms | 10-25 ms |
| CVaR LP x 20 resamples (optional, server) | 0.5-2 s with HiGHS at 3k scenarios each | n/a: subsample |
| **Total plan (without LP)** | **under 50 ms** | **about 250 ms** |

Compare today: about 8 engine runs per plan in `plan.py`. One run plus vector maths removes about 85% of the plan's
simulation time, and makes "what if you're right?" an EP reweight (about 1 ms) instead of a re-simulation.

### 8.5 What it replaces in current code

| Current | Replace with | Why |
|---|---|---|
| `risk.sim_inputs` `mu += (q - p_mkt) Delta / t` plus re-simulation for overrides | EP view on `X_e` (re-simulate only if ENS < 0.2) | Coherent correlated response, correct tails, CRN preserved |
| `matching.py` flat `premium = 0.04` | Class premia table plus capped equal-Sharpe rule (2.2) | Defensible priors; crypto not given an equity premium by accident |
| `plan.py` one engine run per candidate | `simulate_scenarios` once, candidates as payoff vectors | Speed, plus exact pairing |
| `plan.py` trim rule (biggest holding > 28% -> 25%, else trim to 60%) | Euler risk-share trim toward `b_i <= 1.5`, at most a third of the position, into the user's diversifier | Targets the actual tail driver; smaller, explainable moves |
| `plan.py` keep/rank by `gain_usd` (bad-case dollars) | Keep if `dCE > 2 SE` and the bad-case gain meets the existing floor; rank by dCE | A bad-case gain alone always favours buying protection, whatever its price |
| `hedge.size_outcome_hedge` fixed coverage (0.5 default) | `theta*` with cost, wealth and gamma; 0.5 only when gamma is unknown | Stops hedging small exposures; scales up for large ones |
| `allocation.solve_min_cvar` single LP on 3k scenarios | Same LP, resampled and averaged, then partial step and rounding; used only to pick the direction | LP noise and winner's curse |
| `belief.kelly_stake` (lambda = 0.3, quarter Kelly) | Logit pooling with an adaptive lambda, shrink k, scenario Kelly with CRRA(gamma) | Accounts for edge noise and the portfolio's existing exposure |
| Autopilot thresholds without hysteresis on re-arm | Band and hysteresis rules (6.2), notification budget | Fewer, calmer, more useful alerts |

### 8.6 Guardrails (summary)

These are the hard filters in 6.3, plus:
- **Model-risk switches**: if Delta has sd larger than its mean for a step's event, or ENS < 0.2, or the market's
  liquidity is below the floor, downgrade the step to "watch" (notify only).
- **Monotonicity tests in CI**:
  - A hedge never increases CVaR in the scenarios.
  - A higher gamma never increases stake size or turnover.
  - Raising the fee never raises theta*.
  - The plan is identical when re-run with the same seed and inputs.
- **Copy rules**: no "should/recommended"; always show "do nothing"; show expected cost next to the premium; use
  frequencies ("1 in 10"); keep the "estimate" badges.

---

## Sources

**Books (chapters)**
- Meucci, A. (2005). *Risk and Asset Allocation*. Springer. Ch. 5-6 (evaluating and optimising allocations,
  satisfaction indices); Ch. 9 (Bayesian allocation, Black-Litterman, resampled and robust allocation).
- Lopez de Prado, M. (2018). *Advances in Financial Machine Learning*. Wiley. Ch. 16 (Machine Learning Asset
  Allocation: HRP).
- Lopez de Prado, M. (2020). *Machine Learning for Asset Managers*. Cambridge UP. Ch. 2 (denoising), Ch. 7 (portfolio
  construction, NCO).
- Roncalli, T. (2013). *Introduction to Risk Parity and Budgeting*. CRC Press. Ch. 2-3.
- Grinold, R. & Kahn, R. (2000). *Active Portfolio Management*, 2nd ed. McGraw-Hill. Ch. 6 (fundamental law), Ch. 10
  (forecasting basics).
- Carver, R. (2015). *Systematic Trading*. Harriman House. Ch. 4 (portfolio allocation, handcrafting), Ch. 9
  (volatility targeting). Carver, R. (2017). *Smart Portfolios*. Harriman House (equal-Sharpe priors, costs).
- MacLean, L., Thorp, E. & Ziemba, W. (eds.) (2011). *The Kelly Capital Growth Investment Criterion*. World
  Scientific.
- Ang, A. (2014). *Asset Management: A Systematic Approach to Factor Investing*. Oxford UP. Ch. 4 (investing for the
  long run, rebalancing), Ch. 5 (life cycle).
- Michaud, R. (1998). *Efficient Asset Management*. HBS Press (resampled efficiency).
- Campbell, J. & Viceira, L. (2002). *Strategic Asset Allocation*. Oxford UP. Ch. 2, Ch. 6.
- Brunel, J. (2015). *Goals-Based Wealth Management*. Wiley.
- Dimson, E., Marsh, P. & Staunton, M. (2025). *UBS Global Investment Returns Yearbook 2025*.
  https://www.ubs.com/global/en/investment-bank/insights-and-data/2025/global-investment-returns-yearbook-2025.html

**Papers**
- Meucci, A. (2008). Fully Flexible Views: Theory and Practice. *Risk* 21(10):97-102.
  https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1213325 ; https://arxiv.org/abs/1012.2848
- Meucci, A. (2010). Historical Scenarios with Fully Flexible Probabilities. SSRN 1696802.
  https://papers.ssrn.com/sol3/papers.cfm?abstract_id=1696802
- Meucci, A. (2012). Effective Number of Scenarios in Fully Flexible Probabilities. SSRN 1971808.
- Meucci, A., Ardia, D. & Keel, S. (2011). Fully Flexible Extreme Views. *Journal of Risk* 14(2).
- Vorobets, A. (2021). Sequential Entropy Pooling Heuristics. SSRN 3936392. https://ssrn.com/abstract=3936392 ; code:
  https://os.fortitudo.tech/documentation , https://pypi.org/project/entropy-pooling
- Black, F. & Litterman, R. (1992). Global Portfolio Optimization. *Financial Analysts Journal* 48(5):28-43.
- He, G. & Litterman, R. (1999). The Intuition Behind Black-Litterman Model Portfolios. Goldman Sachs.
- Idzorek, T. (2005). A Step-by-Step Guide to the Black-Litterman Model. Zephyr Associates.
- Rockafellar, R.T. & Uryasev, S. (2000). Optimization of Conditional Value-at-Risk. *Journal of Risk* 2(3):21-41;
  (2002) *J. Banking & Finance* 26(7):1443-1471.
- Maillard, S., Roncalli, T. & Teiletche, J. (2010). The Properties of Equally Weighted Risk Contribution Portfolios.
  *J. Portfolio Management* 36(4):60-70.
- Lopez de Prado, M. (2016). Building Diversified Portfolios that Outperform Out of Sample. *J. Portfolio Management*
  42(4):59-69. https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2708678
- DeMiguel, V., Garlappi, L. & Uppal, R. (2009). Optimal Versus Naive Diversification. *Review of Financial Studies*
  22(5):1915-1953. https://academic.oup.com/rfs/article-abstract/22/5/1915/1592901
- Kritzman, M., Page, S. & Turkington, D. (2010). In Defense of Optimization: The Fallacy of 1/N. *FAJ* 66(2).
- Jagannathan, R. & Ma, T. (2003). Risk Reduction in Large Portfolios: Why Imposing the Wrong Constraints Helps.
  *Journal of Finance* 58(4):1651-1684.
- Michaud, R. (1989). The Markowitz Optimization Enigma: Is "Optimized" Optimal? *FAJ* 45(1).
- Markowitz, H. & Usmen, N. (2003). Resampled Frontiers versus Diffuse Bayes: An Experiment. *J. Investment
  Management* 1(4).
- Scherer, B. (2002). Portfolio Resampling: Review and Critique. *FAJ* 58(6).
- Goldfarb, D. & Iyengar, G. (2003). Robust Portfolio Selection Problems. *Math. of Operations Research* 28(1).
- Ceria, S. & Stubbs, R. (2006). Incorporating Estimation Errors into Portfolio Selection. *J. Asset Management* 7(2).
- Merton, R. (1969). Lifetime Portfolio Selection under Uncertainty. *Rev. Econ. Stat.* 51(3). Merton, R. (1980). On
  Estimating the Expected Return on the Market. *JFE* 8(4).
- Bodie, Z., Merton, R. & Samuelson, W. (1992). Labor Supply Flexibility and Portfolio Choice. *JEDC* 16(3-4).
- Moreira, A. & Muir, T. (2017). Volatility-Managed Portfolios. *Journal of Finance* 72(4).
- Cederburg, S., O'Doherty, M., Wang, F. & Yan, X. (2020). On the Performance of Volatility-Managed Portfolios. *JFE*
  138(1):95-117. https://www.lehigh.edu/~xuy219/research/COWY.pdf
- Harvey, C., Hoyle, E., Korgaonkar, R., Rattray, S., Sargaison, M. & Van Hemert, O. (2018). The Impact of Volatility
  Targeting. *J. Portfolio Management* 45(1).
- Grossman, S. & Zhou, Z. (1993). Optimal Investment Strategies for Controlling Drawdowns. *Mathematical Finance* 3(3).
- Das, S., Markowitz, H., Scheid, J. & Statman, M. (2010). Portfolio Optimization with Mental Accounts. *JFQA* 45(2).
- Das, S., Ostrov, D., Radhakrishnan, A. & Srivastav, D. (2020). Dynamic Portfolio Allocation in Goals-Based Wealth
  Management. *Computational Management Science* 17:613-640. https://link.springer.com/article/10.1007/s10287-019-00351-7
- MacLean, L., Thorp, E. & Ziemba, W. (2010). Good and Bad Properties of the Kelly Criterion. *Quantitative Finance*
  10(7).
- Baker, R. & McHale, I. (2013). Optimal Betting Under Parameter Uncertainty: Improving the Kelly Criterion. *Decision
  Analysis* 10(3):189-199. https://pubsonline.informs.org/doi/10.1287/deca.2013.0271
- Wolfers, J. & Zitzewitz, E. (2006). Interpreting Prediction Market Prices as Probabilities. NBER w12200.
- Ederington, L. (1979). The Hedging Performance of the New Futures Markets. *Journal of Finance* 34(1).
- Davis, M. & Norman, A. (1990). Portfolio Selection with Transaction Costs. *Math. of Operations Research* 15(4).
  Magill, M. & Constantinides, G. (1976). Portfolio Selection with Transactions Costs. *JET* 13(2). Janecek, K. &
  Shreve, S. (2004). Asymptotic Analysis for Optimal Investment and Consumption with Transaction Costs. *Finance &
  Stochastics* 8(2). Constantinides, G. (1983). Capital Market Equilibrium with Personal Tax. *Econometrica* 51(3).
- Jaconetti, C., Kinniry, F. & Zilbering, Y. (2010; updated 2015). Best Practices for Portfolio Rebalancing. Vanguard.
  https://indexacapital.com/bundles/unaiadvisor/docs/papers/2010-Vanguard-Best-practices-for-portfolio-rebalancing.pdf
- Daryanani, G. (2008). Opportunistic Rebalancing: A New Paradigm for Wealth Managers. *J. Financial Planning* 21(1).
  https://www.financialplanningassociation.org/article/journal/JAN08-opportunistic-rebalancing-new-paradigm-wealth-managers
- Bengen, W. (1994). Determining Withdrawal Rates Using Historical Data. *J. Financial Planning* 7(4). Guyton, J. &
  Klinger, W. (2006). Decision Rules and Maximum Initial Withdrawal Rates. *J. Financial Planning* 19(3).
- Barber, B. & Odean, T. (2000). Trading Is Hazardous to Your Wealth. *Journal of Finance* 55(2).
- Benartzi, S. & Thaler, R. (1995). Myopic Loss Aversion and the Equity Premium Puzzle. *QJE* 110(1). Gneezy, U. &
  Potters, J. (1997). An Experiment on Risk Taking and Evaluation Periods. *QJE* 112(2).
- Thaler, R. & Benartzi, S. (2004). Save More Tomorrow. *JPE* 112(S1). Madrian, B. & Shea, D. (2001). The Power of
  Suggestion. *QJE* 116(4).
- Karlsson, N., Loewenstein, G. & Seppi, D. (2009). The Ostrich Effect. *J. Risk and Uncertainty* 38(2).
- Gigerenzer, G. & Hoffrage, U. (1995). How to Improve Bayesian Reasoning Without Instruction: Frequency Formats.
  *Psychological Review* 102(4).
- Erb, C. & Harvey, C. (2013). The Golden Dilemma. *FAJ* 69(4).

**Regulatory and venue docs**
- FCA Handbook PERG 8.28 (advice or information), 8.30B (personal recommendation).
  https://handbook.fca.org.uk/handbook/perg8/perg8s29 ; FCA automated advice FAQ:
  https://www.fca.org.uk/firms/innovation/innovation-pathways/automated-advice-rules-guidance ; PS18/3:
  https://www.fca.org.uk/publication/policy/ps18-03.pdf ; CP25/17 targeted support [check status].
- SEC Division of Investment Management, IM Guidance Update 2017-02, Robo-Advisers. FINRA (2016), Report on Digital
  Investment Advice. Lowe v. SEC, 472 U.S. 181 (1985).
- MiFID II Directive 2014/65/EU Art. 4(1)(4); Delegated Regulation (EU) 2017/565 Art. 9; ESMA Guidelines on
  suitability (2018).
- Jupiter Perps fees: https://docs.jup.ag/user-docs/trade/perps/fees ; borrow-rate snapshots:
  https://bykaranteli.com/jupiter-perps , https://bykaranteli.com/solana-perps (Oct-Nov 2026, check live).
- Kitces, M. "Why Guyton-Klinger Guardrails Are Too Risky For Retirees" (kitces.com); Income Lab, "Risk-Based
  Guardrails vs Guyton-Klinger": https://incomelaboratory.com/risk-based-vs-guyton-klinger-guardrails/
