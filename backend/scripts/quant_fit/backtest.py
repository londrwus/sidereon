"""Point-in-time VaR/ES backtest: today's heuristic (factors.yaml vols + loadings, t5) vs the fitted model."""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from scipy import stats

from .models import (CLASS_FACTORS, CLASS_OF, EQUITY_LIKE, FACTORS, WEEKS, Panel, own_vol_state, ridge_beta,
                     t_quantiles, term_var)

PORTFOLIOS = {
    "sp500_only": {"SPY": 1.0},
    "sixty_forty": {"SPY": 0.6, "IEF": 0.4},
    "retiree_income": {"SPY": 0.3, "IEF": 0.4, "TLT": 0.1, "HYG": 0.1, "GLD": 0.1},
    "equity_heavy": {"SPY": 0.5, "QQQ": 0.2, "IWM": 0.1, "EFA": 0.2},
    "tech_concentrated": {"NVDA": 0.3, "AAPL": 0.2, "MSFT": 0.2, "META": 0.15, "AMZN": 0.15},
    "index_plus_megacaps": {"QQQ": 0.4, "NVDA": 0.15, "TSLA": 0.15, "AAPL": 0.15, "MSFT": 0.15},
    "single_stock_tsla": {"TSLA": 0.5, "SPY": 0.5},
    "dividend_value": {"JPM": 0.25, "XOM": 0.25, "KO": 0.25, "SPY": 0.25},
    "global_diversified": {"SPY": 0.35, "EFA": 0.25, "IEF": 0.2, "GLD": 0.1, "USO": 0.05, "UUP": 0.05},
    "commodities_tilt": {"GLD": 0.5, "SPY": 0.3, "USO": 0.2},
    "bonds_only": {"TLT": 0.5, "IEF": 0.3, "HYG": 0.2},
    "index_plus_btc": {"SPY": 0.8, "BTC": 0.2},
    "mixed_multi_asset": {"SPY": 0.4, "QQQ": 0.15, "TLT": 0.15, "GLD": 0.1, "BTC": 0.1, "ETH": 0.1},
    "crypto_heavy": {"BTC": 0.5, "ETH": 0.3, "SOL": 0.2},
    "crypto_alts": {"BTC": 0.3, "ETH": 0.2, "SOL": 0.1, "DOGE": 0.1, "XRP": 0.1, "ADA": 0.1, "LINK": 0.1},
    "yolo": {"TSLA": 0.3, "NVDA": 0.3, "SOL": 0.2, "DOGE": 0.2},
}


def heuristic_cov(symbols: list[str]) -> np.ndarray:
    """Annual covariance exactly as backend/app/services/risk.py CovarianceModel builds it today (no events)."""
    from app.domain.models import Holding
    from app.services.matching import FactorGraph
    from app.services.risk import CovarianceModel

    SHRINK = 0.10  # risk.py SHRINK at HEAD

    g = FactorGraph.load()
    profs = []
    for s in symbols:
        if s in g.tickers:
            profs.append(g.profile_for_symbol(s))
        else:  # unknown ticker: a broker would label it an ETF
            profs.append(g.profile(Holding(id=f"bt:{s}", account_id="bt", symbol=s, name=s, asset_class="etf",
                                           quantity=0, price_usd=0, value_usd=0, source="manual")))
    # the prior path only (CovarianceModel.parts + fixed diagonal shrink, as in git HEAD 8a40111): build() may now
    # route through the fitted pack, which would make the "heuristic" arm read our own output
    cm = CovarianceModel(g)
    corr, vol = cm.parts(profs)
    cov = corr * np.outer(vol, vol)
    return (1.0 - SHRINK) * cov + SHRINK * np.diag(np.diag(cov))


def pairwise_ewma(panel: Panel, halflife: float) -> list[np.ndarray]:
    """Factor covariance (weekly) known after each row t, pairwise EWMA so late-starting factors join cleanly."""
    lam = 0.5 ** (1 / halflife)
    F = np.column_stack([panel.col(f) for f in FACTORS])
    K = F.shape[1]
    num, den = np.zeros((K, K)), np.zeros((K, K))
    out = []
    for x in F:
        m = np.isfinite(x).astype(float)
        xz = np.where(np.isfinite(x), x, 0.0)
        num = lam * num + (1 - lam) * np.outer(xz, xz)
        den = lam * den + (1 - lam) * np.outer(m, m)
        S = np.where(den > 0.05, num / np.maximum(den, 1e-12), 0.0)
        w, V = np.linalg.eigh((S + S.T) / 2)
        S = (V * np.maximum(w, 1e-10)) @ V.T
        out.append(S)
    return out


class Fitted:
    def __init__(self, panel: Panel, pit: dict, fixed: dict):
        self.p = panel
        self.pit = pit  # year -> {"garch": {class: params}, "lrv": {class: vol}, "beta": {...}, "resid": {...}}
        self.fixed = fixed  # k, n0, vix (w, b), df table, halflife
        self.SF = pairwise_ewma(panel, fixed["halflife"])

    def cov(self, symbols: list[str], t: int, H: int) -> np.ndarray | None:
        Y = self.p.rdates[t].year
        pit = self.pit.get(Y)
        if not pit:
            return None
        n = len(symbols)
        sig2 = np.zeros(n)
        B = np.zeros((n, len(FACTORS)))
        Dv = np.zeros(n)
        k, n0 = self.fixed["k"], self.fixed["n0"]
        spy = self.p.col("SPY")
        for i, s in enumerate(symbols):
            c = CLASS_OF[s]
            par, lrv_c = pit["garch"].get(c), pit["lrv"].get(c)
            prior = pit["beta"].get(c)
            if not par or not lrv_c or prior is None:
                return None
            r = self.p.col(s)
            win = r[t - 51:t + 1]
            if np.isfinite(win).sum() < 40:
                return None
            lrv, s2n, pp = own_vol_state(win, par, lrv_c, n0)
            hv = term_var(s2n, lrv, pp, H)
            vix = self.p.vix[t]
            if c in EQUITY_LIKE and np.isfinite(vix):
                ra, rs = win[np.isfinite(win)], spy[t - 51:t + 1]
                rs = rs[np.isfinite(rs)]
                ratio = math.sqrt(np.mean(ra**2) / max(np.mean(rs**2), 1e-10))
                iv = (vix / 100 * ratio) ** 2 / WEEKS * H
                w, b = self.fixed["vix"]
                hv = math.exp(w * math.log(hv) + (1 - w) * (math.log(iv) - 2 * b))
            sig2[i] = hv
            fs = CLASS_FACTORS[c]
            X = np.column_stack([self.p.col(f)[t - 51:t + 1] for f in fs])
            ok = np.isfinite(win) & np.all(np.isfinite(X), axis=1)
            b0 = np.array([prior[f] for f in fs])
            prior_res = (pit["resid"].get(c, 0.0) ** 2) / WEEKS
            if s in fs:
                bb, rv = np.array([1.0 if f == s else 0.0 for f in fs]), 0.0
            elif ok.sum() >= 20:
                bb, rv = ridge_beta(win[ok], X[ok], b0, k)
                rv = (ok.sum() * rv + k * prior_res) / (ok.sum() + k)
            else:
                bb, rv = b0, prior_res
            for f, v in zip(fs, bb):
                B[i, FACTORS.index(f)] = v
            Dv[i] = rv
        S = B @ self.SF[t] @ B.T + np.diag(Dv)
        d = np.sqrt(np.maximum(np.diag(S), 1e-14))
        R = S / np.outer(d, d)
        sd = np.sqrt(sig2)
        return R * np.outer(sd, sd)


def kupiec(x: int, T: int, p: float) -> float:
    if T == 0:
        return float("nan")
    ph = x / T
    ll0 = (T - x) * math.log(1 - p) + x * math.log(p)
    ll1 = ((T - x) * math.log(1 - ph) if ph < 1 else 0) + (x * math.log(ph) if ph > 0 else 0)
    return float(stats.chi2.sf(-2 * (ll0 - ll1), 1))


def christoffersen(n00, n01, n10, n11) -> float:
    p01 = n01 / max(n00 + n01, 1)
    p11 = n11 / max(n10 + n11, 1)
    p = (n01 + n11) / max(n00 + n01 + n10 + n11, 1)

    def L(n0, n1, q):
        out = 0.0
        if n0:
            out += n0 * math.log(1 - q) if q < 1 else -1e9
        if n1:
            out += n1 * math.log(q) if q > 0 else -1e9
        return out

    lr = -2 * (L(n00 + n10, n01 + n11, p) - L(n00, n01, p01) - L(n10, n11, p11))
    return float(stats.chi2.sf(max(lr, 0.0), 1))


def summarise(rows: list[dict], a_var=0.05, a_es=0.025) -> dict:
    T = len(rows)
    x = sum(r["breach"] for r in rows)
    trans = defaultdict(int)
    by_pf = defaultdict(list)
    for r in rows:
        by_pf[r["pf"]].append(r)
    for rs in by_pf.values():
        rs.sort(key=lambda r: r["t"])
        for a, b in zip(rs, rs[1:]):
            trans[(a["breach"], b["breach"])] += 1
    z2 = sum(r["ret"] / r["es"] for r in rows if r["ret"] < -r["var975"]) / (T * a_es) + 1 if T else float("nan")
    z = np.array([r["ret"] / r["sd"] for r in rows])
    pf_p = [kupiec(sum(r["breach"] for r in rs), len(rs), a_var) for rs in by_pf.values()]
    tick = np.array([(a_var - r["breach"]) * (r["ret"] + r["var95"]) for r in rows])
    return {"breach_rate": round(x / T, 4), "tick_loss_bp": round(float(tick.mean()) * 1e4, 3), "breaches": x, "n": T, "kupiec_p": round(kupiec(x, T, a_var), 4),
            "christoffersen_p": round(christoffersen(trans[(0, 0)], trans[(0, 1)], trans[(1, 0)], trans[(1, 1)]), 4),
            "es_z2": round(z2, 3), "bias_stat": round(float(z.std()), 3),
            "portfolios_kupiec_pass": f"{sum(p > 0.05 for p in pf_p)}/{len(pf_p)}"}


def run(panel: Panel, fitted: Fitted, H: int, start_year: int = 2015) -> dict:
    df_tab = dict((d, v) for d, v in fitted.fixed["df"])
    df_fit = df_tab[7] if H == 1 else df_tab[30]
    q_h = t_quantiles(5.0, 0.05), t_quantiles(5.0, 0.025)
    q_f = t_quantiles(df_fit, 0.05), t_quantiles(df_fit, 0.025)
    rows = {"heuristic": [], "fitted": []}
    per_pf = {}
    for name, wts in PORTFOLIOS.items():
        syms = list(wts)
        w = np.array([wts[s] for s in syms])
        Sh = heuristic_cov(syms) * H / WEEKS
        sd_h = float(math.sqrt(w @ Sh @ w))
        cols = np.column_stack([panel.col(s) for s in syms])
        t0 = next(i for i, d in enumerate(panel.rdates) if d.year >= start_year)
        for t in range(t0, len(panel.rdates) - H, H):
            fut = cols[t + 1:t + 1 + H]
            if not np.all(np.isfinite(fut)) or not np.all(np.isfinite(cols[t - 51:t + 1]).sum(axis=0) >= 40):
                continue
            S = fitted.cov(syms, t, H)
            if S is None:
                continue
            weekly = (np.exp(fut) - 1) @ w
            ret = float(np.prod(1 + weekly) - 1)
            sd_f = float(math.sqrt(w @ S @ w))
            for model, sd, (q95, q975) in (("heuristic", sd_h, q_h), ("fitted", sd_f, q_f)):
                var95, var975, es975 = sd * q95[0], sd * q975[0], sd * q975[1]
                rows[model].append({"pf": name, "t": t, "ret": ret, "sd": sd, "breach": int(ret < -var95),
                                    "var975": var975, "es": es975, "var95": var95})
        per_pf[name] = {m: summarise([r for r in rows[m] if r["pf"] == name]) for m in rows}
    period = (str(panel.rdates[min(r["t"] for r in rows["fitted"])]),
              str(panel.rdates[max(r["t"] for r in rows["fitted"]) + H]))
    sub = {}
    for label, years in (("calm_2016_2019", range(2016, 2020)), ("covid_2020", (2020,)), ("y2022", (2022,)),
                         ("2023_2026", range(2023, 2027))):
        sub[label] = {m: summarise([r for r in rows[m] if panel.rdates[r["t"]].year in years]) for m in rows}
    avg_var = {m: round(float(np.mean([r["var95"] for r in rows[m]])), 4) for m in rows}
    # Diebold-Mariano style paired test on the VaR95 tick (quantile) loss, fitted minus heuristic (negative = fitted
    # better); rows are aligned (same portfolio-weeks), SE clustered by week to respect cross-portfolio correlation
    lf = {m: {(r["pf"], r["t"]): (0.05 - r["breach"]) * (r["ret"] + r["var95"]) for r in rows[m]} for m in rows}
    by_t = defaultdict(float)
    for key, v in lf["fitted"].items():
        by_t[key[1]] += v - lf["heuristic"][key]
    dsum = np.array(list(by_t.values()))
    dm = {"mean_diff_bp": round(float(dsum.sum() / len(lf["fitted"])) * 1e4, 3),
          "t_stat": round(float(dsum.mean() / (dsum.std(ddof=1) / math.sqrt(len(dsum)))), 2)}
    return {"heuristic": summarise(rows["heuristic"]), "fitted": summarise(rows["fitted"]),
            "period": f"{period[0]}..{period[1]}", "horizon_weeks": H, "per_portfolio": per_pf,
            "subperiods": sub, "mean_var95": avg_var, "tick_loss_dm": dm, "df_fitted": df_fit}
