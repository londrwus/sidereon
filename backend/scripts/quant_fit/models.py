"""Weekly panel, pooled GJR-GARCH with variance targeting, factor covariance, class beta priors, VIX blend, t df."""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
from scipy import optimize, stats

from . import data as D

WEEKS = 52.0
FACTORS = ["SPY", "QQQ", "IWM", "EFA", "TLT", "HYG", "GLD", "UUP", "USO", "BTC", "ETH", "SOL"]
FACTOR_PROXY = {f: f for f in FACTORS} | {"BTC": "BTC-USD", "ETH": "ETH-USD", "SOL": "SOL-USD"}
CLASSES = {
    "equity_single": ["NVDA", "TSLA", "AAPL", "MSFT", "AMZN", "JPM", "XOM", "META", "KO"],
    "etf_equity": ["SPY", "QQQ", "IWM", "EFA"],
    "bond": ["TLT", "IEF", "HYG"],
    "commodity": ["GLD", "USO"],
    "fx": ["UUP"],
    "crypto_major": ["BTC", "ETH"],
    "crypto_alt": ["SOL", "DOGE", "XRP", "ADA", "AVAX", "LINK"],
}
# factors a class is regressed on (the nonzero keys of its beta prior)
CLASS_FACTORS = {
    "equity_single": ["SPY", "QQQ", "IWM", "TLT", "USO"],
    "etf_equity": ["SPY"],
    "bond": ["TLT", "SPY"],
    "commodity": ["GLD", "USO", "SPY"],
    "fx": ["UUP"],
    "crypto_major": ["BTC", "SPY"],
    "crypto_alt": ["BTC", "ETH", "SPY"],
}
CLASS_OF = {s: c for c, ss in CLASSES.items() for s in ss}
EQUITY_LIKE = ("equity_single", "etf_equity")


def friday(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7 if d.weekday() <= 4 else -(d.weekday() - 4))


# ------------------------------------------------------------------ panel
class Panel:
    """Weekly log returns on a common Friday grid; NaN where the asset has no data."""

    def __init__(self) -> None:
        prices: dict[str, dict[date, float]] = {}
        for s in D.AV_SYMBOLS:
            px = D.load_av(s)
            prices[s] = {friday(d): p for d, p in px.items()}
        for c in D.CRYPTO:
            px = D.load_binance(c)
            prices[c] = {d: p for d, p in px.items() if d.weekday() == 4}
        last = min(max(v) for v in prices.values() if v)
        first = min(min(v) for v in prices.values() if v)
        grid = []
        d = friday(first)
        while d <= last:
            grid.append(d)
            d += timedelta(days=7)
        self.dates = grid
        self.symbols = list(prices)
        self.idx = {s: i for i, s in enumerate(self.symbols)}
        lp = np.full((len(grid), len(self.symbols)), np.nan)
        for j, s in enumerate(self.symbols):
            for i, d in enumerate(grid):
                p = prices[s].get(d)
                if p and p > 0:
                    lp[i, j] = math.log(p)
        self.R = np.diff(lp, axis=0)  # R[i] = return over the week ending dates[i+1]
        self.rdates = grid[1:]
        self.vix = self._vix_on_grid()

    def _vix_on_grid(self) -> np.ndarray:
        v = D.load_vix()
        keys = sorted(v)
        out = np.full(len(self.rdates), np.nan)
        j = 0
        for i, d in enumerate(self.rdates):
            while j + 1 < len(keys) and keys[j + 1] <= d:
                j += 1
            if keys[j] <= d and (d - keys[j]).days < 7:
                out[i] = v[keys[j]]
        return out

    def col(self, s: str) -> np.ndarray:
        return self.R[:, self.idx[s]]

    def first_valid(self, s: str) -> int:
        c = self.col(s)
        ok = np.where(np.isfinite(c))[0]
        return int(ok[0]) if len(ok) else len(c)


def series(x: np.ndarray) -> np.ndarray:
    return x[np.isfinite(x)]


# ------------------------------------------------------------------ GJR-GARCH(1,1), variance targeted
def gjr_filter(eps: np.ndarray, alpha: float, gamma: float, beta: float, lr_var: float,
               s0: float | None = None) -> np.ndarray:
    """sigma2[t] = conditional variance of eps[t] given eps[:t]; returns len(eps)+1 (last = one-step-ahead)."""
    p = alpha + gamma / 2 + beta
    omega = lr_var * (1 - p)
    s2 = np.empty(len(eps) + 1)
    s2[0] = lr_var if s0 is None else s0
    for t, e in enumerate(eps):
        s2[t + 1] = omega + (alpha + (gamma if e < 0 else 0.0)) * e * e + beta * s2[t]
    return s2


def _negll(theta, sets):
    a, g, b = theta
    if a < 0 or g < 0 or b < 0 or a + g / 2 + b >= 0.998:
        return 1e12
    ll = 0.0
    for eps, lrv in sets:
        s2 = gjr_filter(eps, a, g, b, lrv)[:-1]
        s2 = np.maximum(s2, 1e-12)
        ll += np.sum(np.log(s2) + eps * eps / s2)
    return 0.5 * ll


def fit_gjr(returns: list[np.ndarray]) -> dict:
    """Pooled Gaussian QMLE over several series; each series is demeaned and variance-targeted to its own sample var."""
    sets = []
    for r in returns:
        r = series(r)
        if len(r) < 60:
            continue
        eps = r - r.mean()
        sets.append((eps, float(eps.var())))
    if not sets:
        return {}
    best = None
    for x0 in ([0.05, 0.05, 0.85], [0.1, 0.0, 0.8], [0.03, 0.1, 0.9]):
        res = optimize.minimize(_negll, x0, args=(sets,), method="Nelder-Mead",
                                options={"xatol": 1e-5, "fatol": 1e-4, "maxiter": 2000})
        if best is None or res.fun < best.fun:
            best = res
    a, g, b = (float(max(v, 0.0)) for v in best.x)
    vols = [math.sqrt(lrv * WEEKS) for _, lrv in sets]
    p = a + g / 2 + b
    return {"alpha": round(a, 4), "gamma": round(g, 4), "beta": round(b, 4), "persistence": round(p, 4),
            "half_life_weeks": round(math.log(0.5) / math.log(p), 1) if 0 < p < 1 else None,
            "long_run_vol": round(float(np.median(vols)), 4), "n_series": len(sets),
            "n_weeks": int(sum(len(e) for e, _ in sets))}


def term_var(s2_next: float, lr_var: float, p: float, h: int) -> float:
    """Sum of expected weekly variances over the next h weeks."""
    if abs(1 - p) < 1e-9:
        return h * s2_next
    return h * lr_var + (s2_next - lr_var) * (1 - p**h) / (1 - p)


# ------------------------------------------------------------------ factor covariance
def factor_cov_longrun(panel: Panel, upto: int | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Annualised covariance: vols from each factor's full history, correlation on the common window."""
    F = np.column_stack([panel.col(f) for f in FACTORS])
    if upto is not None:
        F = F[:upto]
    vols = np.array([np.nanstd(F[:, k]) * math.sqrt(WEEKS) for k in range(len(FACTORS))])
    ok = np.all(np.isfinite(F), axis=1)
    corr = np.corrcoef(F[ok].T)
    return np.outer(vols, vols) * corr, vols, corr


def ewma_cov(F: np.ndarray, halflife: float, init: np.ndarray) -> np.ndarray:
    """EWMA covariance after the last row of F (rows without NaN only), started from `init` (weekly)."""
    lam = 0.5 ** (1.0 / halflife)
    S = init.copy()
    for x in F:
        if not np.all(np.isfinite(x)):
            continue
        S = lam * S + (1 - lam) * np.outer(x, x)
    return S


def choose_halflife(panel: Panel, grid=(8, 13, 26, 39, 52, 78, 104, 156, 260, 520)) -> dict:
    """Out-of-sample Gaussian log-likelihood of next-week factor returns (common window; first 104 weeks warm-up)."""
    F = np.column_stack([panel.col(f) for f in FACTORS])
    ok = np.all(np.isfinite(F), axis=1)
    X = F[ok]
    X = X - X.mean(axis=0)
    warm = 104
    init = np.cov(X[:warm].T)
    scores = {}
    for h in grid:
        lam = 0.5 ** (1.0 / h)
        S = init.copy()
        for x in X[:warm]:
            S = lam * S + (1 - lam) * np.outer(x, x)
        ll = 0.0
        for x in X[warm:]:
            sign, logdet = np.linalg.slogdet(S)
            ll += -0.5 * (logdet + x @ np.linalg.solve(S, x))
            S = lam * S + (1 - lam) * np.outer(x, x)
        scores[h] = ll / (len(X) - warm)
    # constant expanding sample covariance as the no-dynamics benchmark
    ll = 0.0
    for t in range(warm, len(X)):
        S = np.cov(X[:t].T)
        x = X[t]
        ll += -0.5 * (np.linalg.slogdet(S)[1] + x @ np.linalg.solve(S, x))
    scores["expanding"] = ll / (len(X) - warm)
    best = max((h for h in scores if h != "expanding"), key=lambda h: scores[h])
    return {"best": best, "scores": {str(k): round(v, 3) for k, v in scores.items()},
            "test_weeks": int(len(X) - warm), "window": [str(np.array(panel.rdates)[ok][warm]),
                                                         str(np.array(panel.rdates)[ok][-1])]}


# ------------------------------------------------------------------ betas
def ridge_beta(y: np.ndarray, X: np.ndarray, prior: np.ndarray, k: float) -> tuple[np.ndarray, float]:
    """Ridge toward prior: b = (X'X + k S)^-1 (X'y + k S b0), S = diag(var X) (k = pseudo-weeks). Returns b, resid var."""
    Xc = X - X.mean(axis=0)
    yc = y - y.mean()
    S = np.diag(Xc.var(axis=0) + 1e-12)
    A = Xc.T @ Xc + k * S
    b = np.linalg.solve(A, Xc.T @ yc + k * S @ prior)
    resid = yc - Xc @ b
    return b, float(resid.var())


def class_priors(panel: Panel, upto: int | None = None, exclude: str | None = None) -> tuple[dict, dict]:
    """Class beta prior = mean of members' OLS betas on the class factor set; resid vol = median member resid vol."""
    betas, resid = {}, {}
    for c, members in CLASSES.items():
        fs = CLASS_FACTORS[c]
        bs, rv, selfs = [], [], []
        for s in members:
            if s == exclude:
                continue
            y = panel.col(s)[:upto]
            X = np.column_stack([panel.col(f)[:upto] for f in fs])
            ok = np.isfinite(y) & np.all(np.isfinite(X), axis=1)
            if ok.sum() < 52:
                continue
            if s in fs:  # the asset is itself a factor: beta 1 on itself; idio vol vs the other class factors
                b = np.array([1.0 if f == s else 0.0 for f in fs])
                others = [j for j, f in enumerate(fs) if f != s]
                if others:
                    _, r = ridge_beta(y[ok], X[ok][:, others], np.zeros(len(others)), 0.0)
                else:
                    r = float(np.var(y[ok]))
                selfs.append(math.sqrt(r * WEEKS))
                bs.append(b)
                continue
            else:
                b, r = ridge_beta(y[ok], X[ok], np.zeros(len(fs)), 0.0)
            bs.append(b)
            rv.append(math.sqrt(r * WEEKS))
        if bs:
            betas[c] = dict(zip(fs, np.mean(bs, axis=0).round(3).tolist()))
            pool = rv or selfs  # members that are themselves factors count only when the class has no others
            resid[c] = round(float(np.median(pool)), 4)
    return betas, resid


def choose_prior_weeks(panel: Panel, grid=(0, 2, 4, 8, 13, 26, 52, 104, 208, 520), windows=(8, 13, 26, 52)) -> dict:
    """Pick k by out-of-sample fit: betas from the 52 weeks before each test year, shrunk toward the leave-one-out
    class prior (estimated on data before that year); score = residual MSE in the test year (normalised per asset)."""
    test_assets = [s for c in ("equity_single", "bond", "crypto_alt", "crypto_major", "etf_equity")
                   for s in CLASSES[c] if s not in CLASS_FACTORS[c]]
    rdates = panel.rdates
    years = range(2016, 2027)
    loss = {(W, k): [] for W in windows for k in grid}
    for Y in years:
        start = next(i for i, d in enumerate(rdates) if d.year == Y)
        end = next((i for i, d in enumerate(rdates) if d.year == Y + 1), len(rdates))
        priors_cache = {}
        for s in test_assets:
            c = CLASS_OF[s]
            fs = CLASS_FACTORS[c]
            if s not in priors_cache:
                pb, _ = class_priors(panel, upto=start, exclude=s)
                priors_cache[s] = pb
            pr = priors_cache[s].get(c)
            if pr is None:
                continue
            b0 = np.array([pr[f] for f in fs])
            y = panel.col(s)
            X = np.column_stack([panel.col(f) for f in fs])
            te_y, te_X = y[start:end], X[start:end]
            okt = np.isfinite(te_y) & np.all(np.isfinite(te_X), axis=1)
            if okt.sum() < 20:
                continue
            v = float(np.var(te_y[okt]))
            for W in windows:
                tr = slice(max(0, start - W), start)
                ok = np.isfinite(y[tr]) & np.all(np.isfinite(X[tr]), axis=1)
                if ok.sum() < 0.75 * W:
                    continue
                for k in grid:
                    b, _ = ridge_beta(y[tr][ok], X[tr][ok], b0, k)
                    e = te_y[okt] - te_X[okt] @ b
                    loss[(W, k)].append(float(np.mean((e - e.mean()) ** 2)) / v)
    # one k for every history length: pooled over the windows (each window weighted equally)
    pooled = {k: float(np.mean([np.mean(loss[(W, k)]) for W in windows])) for k in grid}
    best = min(pooled, key=pooled.get)
    by_window = {str(W): {str(k): round(float(np.mean(loss[(W, k)])), 4) for k in grid} for W in windows}
    best_by_window = {str(W): min(grid, key=lambda k: np.mean(loss[(W, k)])) for W in windows}
    return {"best": best, "relative_mse_pooled": {str(k): round(v, 4) for k, v in pooled.items()},
            "relative_mse_by_window": by_window, "best_by_window": best_by_window,
            "n_asset_years": len(loss[(windows[-1], grid[0])])}


# ------------------------------------------------------------------ own-asset vol forecast (live recipe)
def own_vol_state(r_hist: np.ndarray, params: dict, class_lrv_annual: float, n0: float) -> tuple[float, float, float]:
    """From the trailing window (weekly log returns): shrunk long-run var, next-week var, persistence."""
    r = series(r_hist)
    a, g, b = params["alpha"], params["gamma"], params["beta"]
    p = a + g / 2 + b
    prior = class_lrv_annual**2 / WEEKS
    if len(r) < 4:
        return prior, prior, p
    eps = r - r.mean()
    lrv = (len(eps) * float(np.mean(eps**2)) + n0 * prior) / (len(eps) + n0)
    s2 = gjr_filter(eps, a, g, b, lrv)
    return lrv, float(s2[-1]), p


def qlike(rv: np.ndarray, h: np.ndarray) -> np.ndarray:
    x = np.maximum(rv, 1e-10) / h
    return x - np.log(x) - 1


def vol_forecasts(panel: Panel, members: list[str], params_by_year: dict, lrv_by_year: dict, n0: float, H: int = 4):
    """Rows (asset, t, garch 4w var, VIX-implied 4w var, realised 4w var) for each Friday t with a full next window."""
    rows = []
    spy = panel.col("SPY")
    for s in members:
        c = CLASS_OF[s]
        r = panel.col(s)
        first = panel.first_valid(s)
        for t in range(max(first + 52, 52), len(r) - H):
            Y = panel.rdates[t].year
            par = params_by_year.get(Y, {}).get(c)
            if not par or not np.isfinite(panel.vix[t]):
                continue
            fut = r[t + 1:t + 1 + H]
            if not np.all(np.isfinite(fut)):
                continue
            lrv, s2n, p = own_vol_state(r[t - 51:t + 1], par, lrv_by_year[Y][c], n0)
            hv = term_var(s2n, lrv, p, H)
            # VIX scaled by the asset's trailing vol relative to SPY's over the same window
            ra, rs = series(r[t - 51:t + 1]), series(spy[t - 51:t + 1])
            ratio = math.sqrt(np.mean(ra**2) / max(np.mean(rs**2), 1e-10)) if len(ra) > 20 and len(rs) > 20 else 1.0
            iv = (panel.vix[t] / 100.0 * ratio) ** 2 / WEEKS * H
            rows.append((s, t, hv, iv, float(np.sum(fut**2))))
    return rows


def fit_vix_blend(rows, train_end_year: int | None = None, rdates=None) -> dict:
    """log h = w log h_garch + (1-w) (log h_iv - 2b): minimise mean QLIKE over (w, b)."""
    if not rows:
        return {}
    arr = np.array([(hv, iv, rv) for _, _, hv, iv, rv in rows])
    years = np.array([rdates[t].year for _, t, *_ in rows]) if rdates is not None else None

    def fit(mask):
        hv, iv, rv = arr[mask].T

        def loss(x):
            w, b = x
            h = np.exp(w * np.log(hv) + (1 - w) * (np.log(iv) - 2 * b))
            return float(np.mean(qlike(rv, h)))

        res = optimize.minimize(loss, [0.5, 0.1], method="L-BFGS-B", bounds=[(0, 1), (-1, 1)])
        return res.x, res.fun

    out = {}
    (w, b), _ = fit(np.ones(len(arr), bool))
    out["weight"], out["bias"] = round(float(w), 3), round(float(b), 3)
    if years is not None and train_end_year:
        tr, te = years <= train_end_year, years > train_end_year
        (wt, bt), _ = fit(tr)
        hv, iv, rv = arr[te].T
        blend = np.exp(wt * np.log(hv) + (1 - wt) * (np.log(iv) - 2 * bt))
        out["oos"] = {"train_years": f"..{train_end_year}", "test_years": f"{train_end_year + 1}..",
                      "w_train": round(float(wt), 3), "b_train": round(float(bt), 3),
                      "qlike_garch": round(float(np.mean(qlike(rv, hv))), 4),
                      "qlike_vix_only": round(float(np.mean(qlike(rv, iv * math.exp(-2 * bt)))), 4),
                      "qlike_blend": round(float(np.mean(qlike(rv, blend))), 4), "n_test": int(te.sum())}
    out["n"] = len(arr)
    return out


def choose_lrv_prior_weeks(panel: Panel, params_by_year, lrv_by_year, grid=(0, 13, 26, 52, 104, 208, 520)) -> dict:
    members = [s for c in CLASSES for s in CLASSES[c]]
    scores = {}
    for n0 in grid:
        rows = vol_forecasts(panel, members, params_by_year, lrv_by_year, n0)
        rows = [r for r in rows if panel.rdates[r[1]].year >= 2010]
        a = np.array([(hv, rv) for _, _, hv, _, rv in rows])
        scores[n0] = float(np.mean(qlike(a[:, 1], a[:, 0])))
    best = min(scores, key=scores.get)
    return {"best": best, "qlike": {str(k): round(v, 4) for k, v in scores.items()}}


# ------------------------------------------------------------------ t degrees of freedom by horizon
def t_df_by_horizon(panel: Panel, params: dict, lrv: dict, horizons=((7, 1), (30, 4), (90, 13), (365, 52))) -> dict:
    """Non-overlapping horizon returns standardised by the GJR term-structure forecast (pooled over all assets).
    df by Student-t MLE (used); the kurtosis-implied 4 + 6/kurt is reported but its SE is too large at 1 month."""
    out = {}
    for days, H in horizons:
        zs = []
        for c, members in CLASSES.items():
            par = params[c]
            p = par["alpha"] + par["gamma"] / 2 + par["beta"]
            for s in members:
                r = panel.col(s)
                first = panel.first_valid(s)
                for t in range(first + 52, len(r) - H, H):
                    fut = r[t + 1:t + 1 + H]
                    if not np.all(np.isfinite(fut)):
                        continue
                    lrvv, s2n, _ = own_vol_state(r[t - 51:t + 1], par, lrv[c], 52)
                    v = term_var(s2n, lrvv, p, H)
                    zs.append(float(np.sum(fut)) / math.sqrt(v))
        z = np.array(zs)
        z = (z - z.mean()) / z.std()
        k = float(stats.kurtosis(z, fisher=True, bias=False))
        # bootstrap SE of the kurtosis
        rng = np.random.default_rng(0)
        ks = [stats.kurtosis(rng.choice(z, len(z)), fisher=True) for _ in range(200)]
        df_k = 4 + 6 / k if k > 0.06 else 100.0
        df_mle = float(stats.t.fit(z, floc=0)[0])
        out[days] = {"df_raw": round(min(df_mle, 100.0), 2), "df_from_kurtosis": round(min(df_k, 100.0), 2),
                     "excess_kurtosis": round(k, 3), "kurtosis_se": round(float(np.std(ks)), 3), "n": len(z)}
    # monotone non-decreasing in horizon, clipped to [4.5, 60]
    dfs, run = [], 0.0
    for days in sorted(out):
        run = max(run, min(max(out[days]["df_raw"], 4.5), 60.0))
        dfs.append([days, round(run, 2)])
    return {"table": dfs, "detail": {str(k): v for k, v in out.items()}}


def t_quantiles(df: float, a: float) -> tuple[float, float]:
    """VaR and ES multipliers (positive numbers) for a unit-variance Student t at tail prob a."""
    if not np.isfinite(df) or df > 1000:
        q = stats.norm.ppf(a)
        return -q, stats.norm.pdf(q) / a
    sc = math.sqrt((df - 2) / df)
    q = stats.t.ppf(a, df)
    es = stats.t.pdf(q, df) / a * (df + q * q) / (df - 1)
    return -q * sc, es * sc
