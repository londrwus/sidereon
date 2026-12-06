"""Event impact: factor-return gap Delta_f per factors.yaml id from resolved Polymarket markets.

Delta = d E[R] / d p (return if YES minus return if NO, YES = the factor's 'up' reading). Regression of factor returns on
signed probability changes (probability units), including the final resolution jump, stacked over events, two-way
clustered by event and by date; daily for BTC/ETH/SOL (Binance), TLT (Treasury 20y yield x fitted duration) and UUP
(Fed H.10 broad dollar x fitted beta), weekly for the equity/credit/commodity ETFs (Alpha Vantage). Empirical-Bayes
shrinkage toward the factors.yaml prior.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import numpy as np

from . import data as D
from .models import FACTORS, Panel

sys.path.insert(0, str(D.ROOT / "data_probe" / "scripts"))
from pm_probe import classify, parse_ts  # noqa: E402

MIN_MARKETS, MIN_EVENTS = 15, 20  # cluster-robust SEs need >= ~20 independent events
SKIP_KINDS = ("company", "price_level")


def _ts(d: date, hour: int = 0) -> int:
    return int(datetime.combine(d, time(hour), tzinfo=timezone.utc).timestamp())


# ------------------------------------------------------------------ market selection
def select_markets(graph) -> list[dict]:
    out = []
    for r in D.pm_walk_rows():
        if (r.get("created") or "")[:4] not in ("2023", "2024", "2025") or (r.get("vol") or 0) < 10_000:
            continue
        q = r.get("q") or ""
        if not r.get("toks") or classify(q) != "other":
            continue
        try:
            prices = [float(x) for x in json.loads(r.get("prices") or "[]")]
            outcomes = json.loads(r.get("outcomes") or "[]")
            toks = json.loads(r["toks"])
        except (ValueError, TypeError):
            continue
        if not prices or max(prices) < 0.99 or not outcomes or str(outcomes[0]).lower() != "yes" or not toks:
            continue
        hits = graph.detect_text(q)
        if not hits:
            continue
        h = hits[0]
        f = graph.factors[h.factor]
        if f.kind in SKIP_KINDS or h.polarity == 0:
            continue
        close = parse_ts(r.get("closedTime")) or parse_ts(r.get("end"))
        if close is None:
            continue
        out.append({"id": r["id"], "q": q, "factor": h.factor, "pol": h.polarity, "pconf": h.polarity_conf,
                    "tok": str(toks[0]), "yes": 1.0 if prices[0] >= 0.99 else 0.0,
                    "close": int(close.timestamp()), "event": str(r.get("evid") or r["id"]),
                    "negRisk": bool(r.get("negRisk")), "vol": r.get("vol") or 0})
    return out


# ------------------------------------------------------------------ factor return series (obs time -> return)
def factor_series(panel: Panel) -> tuple[dict[str, list[tuple[int, float]]], dict]:
    """Daily series for BTC/ETH/SOL/TLT/UUP, weekly for the rest. Times are when the price is observed (UTC)."""
    out: dict[str, list[tuple[int, float]]] = {}
    meta = {}
    for c in ("BTC", "ETH", "SOL"):
        px = D.load_binance(c)
        days = sorted(d for d in px if d.year >= 2022)
        out[c] = [(_ts(d + timedelta(days=1)), math.log(px[d] / px[p]))
                  for p, d in zip(days, days[1:]) if (d - p).days == 1]
        meta[c] = "daily, Binance close 00:00 UTC"
    # TLT from the 20y par yield: slope fitted on weekly TLT returns vs weekly yield changes (2022+)
    tr = D.load_treasury()
    y20 = {d: v["20 Yr"] for d, v in tr.items() if "20 Yr" in v}
    h10 = D.load_h10()
    slope_tlt = _weekly_slope(panel, "TLT", y20, log=False)
    slope_uup = _weekly_slope(panel, "UUP", h10, log=True)
    days = sorted(y20)
    out["TLT"] = [(_ts(d + timedelta(days=1)), slope_tlt * (y20[d] - y20[p])) for p, d in zip(days, days[1:]) if (d - p).days <= 4]
    days = sorted(h10)
    out["UUP"] = [(_ts(d, 17), slope_uup * math.log(h10[d] / h10[p])) for p, d in zip(days, days[1:]) if (d - p).days <= 4]
    meta["TLT"] = f"daily, {slope_tlt:.4f} x change in 20y par yield (pp), slope fitted on weekly TLT 2022+"
    meta["UUP"] = f"daily, {slope_uup:.3f} x log change of Fed H.10 broad dollar index, slope fitted on weekly UUP 2022+"
    for f in FACTORS:
        if f in out:
            continue
        col = panel.col(f)
        # observed at the first daily Polymarket point after the US close (Saturday 00:00 UTC)
        out[f] = [(_ts(d + timedelta(days=1)), float(r)) for d, r in zip(panel.rdates, col)
                  if np.isfinite(r) and d.year >= 2022]
        meta[f] = "weekly (Friday close), Alpha Vantage adjusted"
    return out, meta


def _weekly_slope(panel: Panel, sym: str, level: dict[date, float], log: bool) -> float:
    keys = sorted(level)
    xs, ys = [], []
    col = panel.col(sym)
    for i, d in enumerate(panel.rdates):
        if d.year < 2022 or not np.isfinite(col[i]):
            continue
        a = _asof(keys, level, d)
        b = _asof(keys, level, d - timedelta(days=7))
        if a is None or b is None:
            continue
        xs.append(math.log(a / b) if log else a - b)
        ys.append(col[i])
    x, y = np.array(xs), np.array(ys)
    return float(np.polyfit(x, y, 1)[0])


def _asof(keys, level, d):
    import bisect
    i = bisect.bisect_right(keys, d) - 1
    if i < 0 or (d - keys[i]).days > 4:
        return None
    return level[keys[i]]


# ------------------------------------------------------------------ build stacked rows
_HIST: dict[str, list[tuple[int, float]]] = {}


def _hist(tok: str) -> list[tuple[int, float]]:
    if tok not in _HIST:
        _HIST[tok] = D.load_pm_history(tok)
    return _HIST[tok]


def event_signal(markets: list[dict], times: np.ndarray) -> dict[str, dict[int, float]]:
    """event -> {obs index: signed probability change of the factor's 'up' reading}."""
    by_event: dict[str, list[dict]] = defaultdict(list)
    for m in markets:
        by_event[m["event"]].append(m)
    out: dict[str, dict[int, float]] = {}
    for eid, ms in by_event.items():
        acc: dict[int, float] = defaultdict(float)
        pols = {m["pol"] for m in ms}
        divisor = 2.0 if (ms[0]["negRisk"] and len(ms) > 1 and pols == {1, -1}) else float(len(ms))
        for m in ms:
            hist = _hist(m["tok"])
            hist = [(t, p) for t, p in hist if t <= m["close"]]
            if len(hist) < 2:
                continue
            hist.append((m["close"], m["yes"]))  # the resolution jump
            ts = np.array([h[0] for h in hist])
            ps = np.array([h[1] for h in hist])
            lo = np.searchsorted(times, ts[0], side="left")
            hi = np.searchsorted(times, m["close"], side="left") + 1
            if hi - lo < 1:
                continue
            idx = np.arange(max(lo, 1), min(hi, len(times)))
            if not len(idx):
                continue
            pa = ps[np.maximum(np.searchsorted(ts, times[idx], side="right") - 1, 0)]
            pb_i = np.searchsorted(ts, times[idx - 1], side="right") - 1
            pb = np.where(pb_i >= 0, ps[np.maximum(pb_i, 0)], ps[0])
            dp = (pa - pb) * m["pol"] / divisor
            for i, v in zip(idx.tolist(), dp.tolist()):
                acc[i] += v
        if acc:
            out[eid] = dict(acc)
    return out


def ols_2way(y, X, g1, g2):
    """OLS with two-way cluster-robust covariance (Cameron, Gelbach & Miller 2011)."""
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b

    def meat(groups):
        M = np.zeros((X.shape[1], X.shape[1]))
        order = np.argsort(groups, kind="stable")
        gs = groups[order]
        S = X[order] * e[order, None]
        cuts = np.flatnonzero(np.diff(gs)) + 1
        for blk in np.split(S, cuts):
            s = blk.sum(axis=0)
            M += np.outer(s, s)
        return M

    white = (X * e[:, None]).T @ (X * e[:, None])
    V = XtX_inv @ (meat(g1) + meat(g2) - white) @ XtX_inv
    V1 = XtX_inv @ meat(g1) @ XtX_inv
    return b, V, V1


def estimate(markets: list[dict], fseries: dict[str, list[tuple[int, float]]]) -> dict:
    """Per factor id and factor: Delta (sum of lag -1, 0, +1 coefficients for daily series; contemporaneous weekly)."""
    by_factor: dict[str, list[dict]] = defaultdict(list)
    for m in markets:
        by_factor[m["factor"]].append(m)
    res = {}
    for fid, ms in sorted(by_factor.items()):
        n_events = len({m["event"] for m in ms})
        cell = {"n_markets": len(ms), "n_events": n_events, "est": {}, "se": {}, "lambda": {}}
        for k, ser in fseries.items():
            times = np.array([t for t, _ in ser])
            r = np.array([v for _, v in ser])
            sd = r.std()
            r = np.clip(r - np.median(r), -5 * sd, 5 * sd) + np.median(r)
            daily = len(times) > 600
            sig = event_signal(ms, times)
            ys, xs, ge, gd = [], [], [], []
            for ei, (eid, acc) in enumerate(sig.items()):
                lo, hi = min(acc), max(acc)
                for i in range(max(lo - 1, 1), min(hi + 2, len(times))):
                    x0 = acc.get(i, 0.0)
                    row = [1.0, x0]
                    if daily:
                        row += [acc.get(i - 1, 0.0), acc.get(i + 1, 0.0)]
                    ys.append(r[i]); xs.append(row); ge.append(ei); gd.append(i)
            if len(ys) < 30:
                continue
            y, X = np.array(ys), np.array(xs)
            b, V, V1 = ols_2way(y, X, np.array(ge), np.array(gd))
            gvec = np.zeros(X.shape[1]); gvec[1:] = 1.0
            est = float(gvec @ b)
            var = float(gvec @ V @ gvec)
            var = max(var, float(gvec @ V1 @ gvec), 1e-12)
            # Roll-type attenuation factor from the event signal's own first-order autocovariance
            dx = X[:, 1]
            cov1 = np.mean([acc.get(i, 0.0) * acc.get(i - 1, 0.0) for acc in sig.values() for i in acc]) if sig else 0.0
            vx = float(np.mean(dx**2)) if len(dx) else 0.0
            lam = 1.0 - 2.0 * max(-cov1, 0.0) / vx if vx > 0 else 1.0
            lam = float(np.clip(lam, 0.5, 1.0)) if not daily else 1.0  # summed lags already absorb the bounce
            cell["est"][k] = est / lam
            cell["se"][k] = math.sqrt(var) / lam
            cell["lambda"][k] = round(lam, 3)
        res[fid] = cell
    return res


def prior_deltas(graph, fid: str) -> dict[str, float]:
    out = {}
    for k in FACTORS:
        prof = graph.profile_for_symbol(k)
        out[k] = float(graph.sensitivity(fid, prof))
    return out


def shrink(raw: dict, graph) -> tuple[dict, dict]:
    """Empirical Bayes per factor k across ids: tau^2 = max(DerSimonian-Laird omega^2, (0.5 prior)^2)."""
    keep = {fid: c for fid, c in raw.items() if c["n_markets"] >= MIN_MARKETS and c["n_events"] >= MIN_EVENTS}
    priors = {fid: prior_deltas(graph, fid) for fid in keep}
    omega2 = {}
    for k in FACTORS:
        ys, ws = [], []
        for fid, c in keep.items():
            if k in c["est"]:
                ys.append(c["est"][k] - priors[fid][k]); ws.append(1 / c["se"][k] ** 2)
        if len(ys) < 3:
            omega2[k] = 0.0
            continue
        y, w = np.array(ys), np.array(ws)
        ybar = np.sum(w * y) / np.sum(w)
        Q = float(np.sum(w * (y - ybar) ** 2))
        omega2[k] = max(0.0, (Q - (len(y) - 1)) / (np.sum(w) - np.sum(w**2) / np.sum(w)))
    out = {}
    for fid, c in keep.items():
        shock, se, raw_e, raw_s, pri = {}, {}, {}, {}, {}
        for k in FACTORS:
            if k not in c["est"]:
                continue
            p = priors[fid][k]
            tau2 = max(omega2[k], (0.5 * p) ** 2, 1e-8)
            s2 = c["se"][k] ** 2
            post_var = 1 / (1 / tau2 + 1 / s2)
            post = post_var * (p / tau2 + c["est"][k] / s2)
            shock[k], se[k] = round(post, 5), round(math.sqrt(post_var), 5)
            raw_e[k], raw_s[k], pri[k] = round(c["est"][k], 5), round(c["se"][k], 5), round(p, 5)
        out[fid] = {"shock": shock, "se": se, "n_markets": c["n_markets"], "n_events": c["n_events"],
                    "raw": raw_e, "raw_se": raw_s, "prior": pri}
    return out, {k: round(math.sqrt(v), 5) for k, v in omega2.items()}
