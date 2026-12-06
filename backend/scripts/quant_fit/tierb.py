"""Tier B fits on resolved Polymarket markets: M4 calibration, M5a information arrival, M5b event correlation.

Design (fixed before looking at test results, docs/research/quant/07-tier-b-report.md):
- Split by TIME at the event level: an event (all its markets) is TEST when its last market closed on/after the
  cutoff (the 70% quantile of event close times), else TRAIN. Nothing from the test period is used to fit.
- Horizons are measured to the SCHEDULED end date (gamma `endDate`), not the actual close: a market enters a snapshot
  at t = end - h only if it was open at t (created <= t < closedTime), which is information known at t.
- Weights: every (event, horizon) counts once (w = 1 / markets of that event sampled at that horizon).
- Uncertainty: event-clustered bootstrap (resample events); pairs use a two-way (pigeonhole) Poisson bootstrap.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict

import numpy as np
from scipy import optimize, special, stats

from . import data as D
from . import tierb_data as TD

DAY = 86400
H_CAL = (1, 7, 30, 90)
BUCKET_EDGES = (3, 14, 60)  # days to close: <= 3 -> 1 d, <= 14 -> 7 d, <= 60 -> 30 d, else 90 d
H_DYN = (7, 30, 90)
CATS = ("politics", "economy", "crypto", "tech", "geopolitics", "culture", "other")
EPS = 0.005  # same clip as the app's P_CLIP
MAX_STALE = 3 * DAY
RNG_SEED = 20261206


def bucket(days: float) -> int:
    for e, h in zip(BUCKET_EDGES, H_CAL):
        if days <= e:
            return h
    return H_CAL[-1]


def logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoid(x):
    return 0.5 * (1 + np.tanh(0.5 * x))


# ------------------------------------------------------------------ markets
class Mkt:
    __slots__ = ("id", "q", "event", "cat", "yes", "created", "close", "end", "vol", "negRisk", "ts", "ps", "n_event")

    def price_at(self, t: int) -> float | None:
        i = int(np.searchsorted(self.ts, t, side="right")) - 1
        if i < 0 or t - self.ts[i] > MAX_STALE:
            return None
        return float(self.ps[i])


def load_markets() -> list[Mkt]:
    from app.providers.markets.base import pick_category

    tags = json.loads(TD.EVENT_TAGS.read_text(encoding="utf-8")) if TD.EVENT_TAGS.exists() else {}
    out: list[Mkt] = []
    for r in TD.universe():
        if not TD.cached(r["tok"]):
            continue
        hist = D.load_pm_history(r["tok"])
        if len(hist) < 2:
            continue
        cat = pick_category(tags.get(r["event"], [])) or "other"
        if cat == "sports":  # single-game sports and leagues are not portfolio events
            continue
        m = Mkt()
        m.id, m.q, m.event, m.cat, m.yes = r["id"], r["q"], r["event"], cat, r["yes"]
        m.created, m.close = r["created"], r["close"]
        m.end = r["end"] or r["close"]
        m.vol, m.negRisk = r["vol"], r["negRisk"]
        hist.sort()
        m.ts = np.array([h[0] for h in hist], dtype=np.int64)
        m.ps = np.array([h[1] for h in hist], dtype=float)
        out.append(m)
    n_ev = Counter(m.event for m in out)
    for m in out:
        m.n_event = n_ev[m.event]
    return out


def split_events(mkts: list[Mkt], q: float = 0.70) -> tuple[int, set[str]]:
    last = defaultdict(int)
    for m in mkts:
        last[m.event] = max(last[m.event], m.close)
    cutoff = int(np.quantile(np.array(list(last.values())), q))
    return cutoff, {e for e, c in last.items() if c >= cutoff}


# ------------------------------------------------------------------ weighted helpers
def wll(y, q, w):
    q = np.clip(q, 1e-9, 1 - 1e-9)
    return -(w * (y * np.log(q) + (1 - y) * np.log(1 - q)))


def pav(x, y, w):
    """Weighted isotonic (increasing) regression of y on x; returns fitted values in the input order."""
    o = np.argsort(x, kind="mergesort")
    ys, ws = y[o].astype(float), w[o].astype(float)
    vals, wts, cnt = [], [], []
    for yi, wi in zip(ys, ws):
        vals.append(yi)
        wts.append(wi)
        cnt.append(1)
        while len(vals) > 1 and vals[-2] > vals[-1]:
            wt = wts[-2] + wts[-1]
            v = (vals[-2] * wts[-2] + vals[-1] * wts[-1]) / wt
            c = cnt[-2] + cnt[-1]
            vals[-2:], wts[-2:], cnt[-2:] = [v], [wt], [c]
    fit = np.repeat(vals, cnt)
    out = np.empty_like(fit)
    out[o] = fit
    return out


def ece(q, y, w, bins=15):
    o = np.argsort(q)
    cw = np.cumsum(w[o]) / w.sum()
    idx = np.minimum((cw * bins).astype(int), bins - 1)
    tot = 0.0
    for b in range(bins):
        s = o[idx == b]
        if len(s):
            ww = w[s]
            tot += ww.sum() * abs(np.average(q[s], weights=ww) - np.average(y[s], weights=ww))
    return tot / w.sum()


def brier_decomp(q, y, w, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(q, edges) - 1, 0, bins - 1)
    W = w.sum()
    ybar = np.average(y, weights=w)
    rel = res = 0.0
    table = []
    for b in range(bins):
        s = idx == b
        if not s.any():
            continue
        wb = w[s].sum()
        qb, yb = np.average(q[s], weights=w[s]), np.average(y[s], weights=w[s])
        rel += wb / W * (qb - yb) ** 2
        res += wb / W * (yb - ybar) ** 2
        table.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "n": int(s.sum()), "w": round(float(wb), 1),
                      "mean_q": round(float(qb), 4), "freq_yes": round(float(yb), 4)})
    bs = float(np.sum(w * (q - y) ** 2) / W)
    return {"brier": bs, "rel": rel, "res": res, "unc": ybar * (1 - ybar)}, table


def cluster_boot(diff, w, groups, reps=2000, seed=RNG_SEED):
    """Event-clustered bootstrap of sum(diff)/sum(w): returns (point, lo, hi)."""
    g, inv = np.unique(groups, return_inverse=True)
    D_ = np.bincount(inv, weights=diff, minlength=len(g))
    W_ = np.bincount(inv, weights=w, minlength=len(g))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(g), size=(reps, len(g)))
    b = D_[idx].sum(1) / W_[idx].sum(1)
    return float(D_.sum() / W_.sum()), float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))


# ================================================================== M4 calibration
def calibration_rows(mkts: list[Mkt], test_events: set[str]) -> dict[str, np.ndarray]:
    rows = []
    for m in mkts:
        for h in H_CAL:
            t = m.end - h * DAY
            if t < m.created or t >= m.close or t < m.ts[0]:
                continue
            p = m.price_at(t)
            if p is None:
                continue
            rows.append((m.event, m.id, CATS.index(m.cat), h, p, m.yes, m.event in test_events,
                         math.log10(max(m.vol, 1.0)), float(m.negRisk), math.log(m.n_event)))
    ev, mid, cat, h, p, y, test, lv, nr, lne = zip(*rows)
    R = {"event": np.array(ev), "id": np.array(mid), "cat": np.array(cat), "h": np.array(h), "p": np.array(p),
         "y": np.array(y), "test": np.array(test), "logvol": np.array(lv), "negRisk": np.array(nr),
         "log_n_event": np.array(lne)}
    # every (event, horizon) counts once
    key = np.char.add(R["event"].astype(str), np.char.add("|", R["h"].astype(str)))
    _, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    R["w"] = 1.0 / cnt[inv]
    R["z"] = logit(R["p"])
    # like the app: prices at or beyond the 0.5c clip are effectively resolved and pass through unchanged
    R["inner"] = (R["p"] > EPS) & (R["p"] < 1 - EPS)
    R["raw"] = np.clip(R["p"], 1e-4, 1 - 1e-4)
    return R


def _fit_ab(z, y, w, prior=(0.0, 1.0), lam=0.0):
    """argmin sum w*logloss(a + b z) + lam*((a-a0)^2 + (b-b0)^2)  (ridge toward the prior = empirical Bayes)."""
    a0, b0 = prior

    def f(th):
        a, b = th
        x = a + b * z
        q = sigmoid(x)
        nll = np.sum(w * (np.logaddexp(0, x) - y * x))
        g = w * (q - y)
        return (nll + lam * ((a - a0) ** 2 + (b - b0) ** 2),
                np.array([g.sum() + 2 * lam * (a - a0), (g * z).sum() + 2 * lam * (b - b0)]))

    if w.sum() <= 0:
        return a0, b0
    r = optimize.minimize(f, np.array([a0, b0]), jac=True, method="L-BFGS-B",
                          bounds=[(-3, 3), (0.2, 4.0)])
    return float(r.x[0]), float(r.x[1])


def fit_hier(R, mask, lam_h, lam_c):
    """Horizon level shrunk to identity, then category x horizon cells shrunk to their horizon level."""
    par = {}
    mask = mask & R["inner"]
    for h in H_CAL:
        s = mask & (R["h"] == h)
        ah, bh = _fit_ab(R["z"][s], R["y"][s], R["w"][s], (0.0, 1.0), lam_h)
        par[("*", h)] = (ah, bh)
        for c in range(len(CATS)):
            sc = s & (R["cat"] == c)
            par[(c, h)] = _fit_ab(R["z"][sc], R["y"][sc], R["w"][sc], (ah, bh), lam_c) if sc.any() else (ah, bh)
    return par


def predict(R, par, idx=None):
    idx = np.arange(len(R["z"])) if idx is None else idx
    a = np.array([par[(c, h)][0] for c, h in zip(R["cat"][idx], R["h"][idx])])
    b = np.array([par[(c, h)][1] for c, h in zip(R["cat"][idx], R["h"][idx])])
    return np.where(R["inner"][idx], sigmoid(a + b * R["z"][idx]), R["raw"][idx])


def choose_lambda(R, grid=(1, 3, 10, 30, 100, 300, 1000), folds=5):
    """Grouped (by event) K-fold CV on TRAIN only; lam in units of event weight (prior counts like lam events)."""
    tr = ~R["test"]
    ev = R["event"]
    uniq = np.unique(ev[tr])
    rng = np.random.default_rng(RNG_SEED)
    fold_of = dict(zip(uniq, rng.integers(0, folds, len(uniq))))
    fold = np.array([fold_of.get(e, -1) for e in ev])
    best, scores = None, {}
    for lh in grid:
        for lc in grid:
            tot = 0.0
            for k in range(folds):
                fit_m = tr & (fold != k)
                val = np.where(tr & (fold == k))[0]
                par = fit_hier(R, fit_m, lh, lc)
                tot += wll(R["y"][val], predict(R, par, val), R["w"][val]).sum()
            scores[(lh, lc)] = tot
            if best is None or tot < scores[best]:
                best = (lh, lc)
    return best, {f"{k[0]},{k[1]}": round(v, 3) for k, v in scores.items()}


def handset(R):
    from app.providers.markets.base import adjust_probability
    return np.array([adjust_probability(float(p), float(h), CATS[c]) for p, h, c in zip(R["p"], R["h"], R["cat"])])


def gbm_challenger(R):
    try:
        import lightgbm as lgb
    except ImportError:
        return {"skipped": "lightgbm not installed"}
    X = np.column_stack([R["z"], np.log(R["h"]), R["cat"], R["logvol"], R["negRisk"], R["log_n_event"]])
    tr = np.where(~R["test"])[0]
    te = np.where(R["test"])[0]
    # early stopping on the newest 20% of TRAIN events (time order kept inside train)
    params = dict(objective="binary", learning_rate=0.03, num_leaves=7, min_data_in_leaf=200, feature_fraction=0.9,
                  bagging_fraction=0.8, bagging_freq=1, lambda_l2=10.0, monotone_constraints=[1, 0, 0, 0, 0, 0],
                  verbose=-1, seed=RNG_SEED)
    ev_close = R["_event_close"]
    cut = np.quantile(ev_close[tr], 0.8)
    fit_i, val_i = tr[ev_close[tr] < cut], tr[ev_close[tr] >= cut]
    dtr = lgb.Dataset(X[fit_i], R["y"][fit_i], weight=R["w"][fit_i], categorical_feature=[2])
    dva = lgb.Dataset(X[val_i], R["y"][val_i], weight=R["w"][val_i], categorical_feature=[2], reference=dtr)
    bst = lgb.train(params, dtr, 2000, valid_sets=[dva], callbacks=[lgb.early_stopping(100, verbose=False)])
    n_iter = bst.best_iteration or 100
    full = lgb.Dataset(X[tr], R["y"][tr], weight=R["w"][tr], categorical_feature=[2])
    bst = lgb.train(params, full, n_iter)
    raw = R["raw"][te]
    q = np.where(R["inner"][te], bst.predict(X[te]), raw)
    d = wll(R["y"][te], q, R["w"][te]) - wll(R["y"][te], raw, R["w"][te])
    pt, lo, hi = cluster_boot(d, R["w"][te], R["event"][te])
    out = {"n_iter": int(n_iter), "features": ["logit_p", "log_h", "category", "log10_lifetime_volume", "negRisk",
                                                 "log_markets_in_event"],
           "gain": pt, "ci": [lo, hi], "by_h": {}}
    for h in H_CAL:
        s = R["h"][te] == h
        pt, lo, hi = cluster_boot(d[s], R["w"][te][s], R["event"][te][s])
        out["by_h"][str(h)] = {"gain": pt, "ci": [lo, hi]}
    return out, q


def fit_calibration(mkts, test_events, log=print) -> tuple[dict, dict]:
    R = calibration_rows(mkts, test_events)
    ev_close = defaultdict(int)
    for m in mkts:
        ev_close[m.event] = max(ev_close[m.event], m.close)
    R["_event_close"] = np.array([ev_close[e] for e in R["event"]])
    tr, te = ~R["test"], R["test"]
    log(f"  calibration rows: {len(R['p'])} (train {tr.sum()}, test {te.sum()}), events "
        f"{len(np.unique(R['event'][tr]))}/{len(np.unique(R['event'][te]))}")
    raw = R["raw"]

    # ---- ceiling test (CORP): MCB of raw prices = LL(raw) - LL(PAV(raw)), per cell, on train and on test
    ceiling = {}
    for split_name, sm in (("train", tr), ("test", te)):
        for h in H_CAL:
            for c in list(range(len(CATS))) + ["*"]:
                s = sm & (R["h"] == h) & ((R["cat"] == c) if c != "*" else True)
                if s.sum() < 30:
                    continue
                y, w, q = R["y"][s], R["w"][s], raw[s]
                iso = pav(q, y, w)
                ll_raw = wll(y, q, w).sum() / w.sum()
                ll_iso = wll(y, iso, w).sum() / w.sum()
                key = f"{CATS[c] if c != '*' else '*'}|{h}"
                ceiling.setdefault(key, {})[split_name] = {
                    "n": int(s.sum()), "events": int(len(np.unique(R["event"][s]))),
                    "logloss_raw": round(ll_raw, 4), "mcb": round(ll_raw - ll_iso, 4),
                    "ece_raw": round(ece(q, y, w), 4), "base_rate": round(float(np.average(y, weights=w)), 3)}

    # ---- logit-linear model, ridge toward identity; penalties by grouped CV on train
    (lh, lc), cv = choose_lambda(R)
    log(f"  calibration: CV penalties lam_h={lh}, lam_c={lc}")
    par = fit_hier(R, tr, lh, lc)
    q_fit = predict(R, par)
    q_hand = handset(R)

    cells, details = {}, {"cv_lambda": {"horizon": lh, "cell": lc}, "cv_scores": cv, "cells": {}, "ceiling": ceiling}
    d_fit = wll(R["y"], q_fit, R["w"]) - wll(R["y"], raw, R["w"])
    d_hand = wll(R["y"], q_hand, R["w"]) - wll(R["y"], raw, R["w"])
    for h in H_CAL:
        for c in range(len(CATS)):
            s = te & (R["h"] == h) & (R["cat"] == c)
            a, b = par[(c, h)]
            n_tr = int((tr & (R["h"] == h) & (R["cat"] == c)).sum())
            rec = {"a": round(a, 4), "b": round(b, 4), "n_train": n_tr, "n_test": int(s.sum())}
            if s.sum() >= 30:
                g, lo, hi = cluster_boot(d_fit[s], R["w"][s], R["event"][s])
                gh, loh, hih = cluster_boot(d_hand[s], R["w"][s], R["event"][s])
                rec.update(gain=g, ci=[lo, hi], handset_gain=gh, handset_ci=[loh, hih],
                           test_events=int(len(np.unique(R["event"][s]))))
                if hi < 0:
                    cells[f"{CATS[c]}|{h}"] = {"a": round(a, 4), "b": round(b, 4), "n": n_tr + int(s.sum()),
                                               "gain": round(g, 5), "ci": [round(lo, 5), round(hi, 5)]}
            details["cells"][f"{CATS[c]}|{h}"] = rec
        s = te & (R["h"] == h)
        g, lo, hi = cluster_boot(d_fit[s], R["w"][s], R["event"][s])
        gh, loh, hih = cluster_boot(d_hand[s], R["w"][s], R["event"][s])
        details["cells"][f"*|{h}"] = {"a": round(par[('*', h)][0], 4), "b": round(par[('*', h)][1], 4),
                                      "gain": g, "ci": [lo, hi], "handset_gain": gh, "handset_ci": [loh, hih],
                                      "n_test": int(s.sum())}
        # bucket rule (doc 01 section 2.7, "per cell and pooled"): when the fitted cells of a horizon bucket beat the
        # raw price pooled (CI < 0) and no category in that bucket is significantly worse, ship the whole bucket
        recs = [details["cells"].get(f"{cn}|{h}", {}) for cn in CATS]
        if hi < 0 and not any(r.get("ci") and r["ci"][0] > 0 for r in recs):
            details["cells"][f"*|{h}"]["bucket_shipped"] = True
            for c in range(len(CATS)):
                key = f"{CATS[c]}|{h}"
                r = details["cells"][key]
                if key not in cells and r["n_train"] > 0:
                    cells[key] = {"a": r["a"], "b": r["b"], "n": r["n_train"] + r["n_test"],
                                  "gain": round(r.get("gain", float("nan")), 5) if "gain" in r else None,
                                  "ci": [round(x, 5) for x in r["ci"]] if "ci" in r else None, "via": "bucket"}
    g, lo, hi = cluster_boot(d_fit[te], R["w"][te], R["event"][te])
    gh, loh, hih = cluster_boot(d_hand[te], R["w"][te], R["event"][te])
    details["pooled"] = {"gain": g, "ci": [lo, hi], "handset_gain": gh, "handset_ci": [loh, hih]}

    # shipped-cells-only predictions (what the app would actually apply) on test
    q_ship = raw.copy()
    for key, v in cells.items():
        cname, h = key.split("|")
        s = (R["cat"] == CATS.index(cname)) & (R["h"] == int(h)) & R["inner"]
        q_ship[s] = sigmoid(v["a"] + v["b"] * R["z"][s])
    d_ship = wll(R["y"], q_ship, R["w"]) - wll(R["y"], raw, R["w"])
    g, lo, hi = cluster_boot(d_ship[te], R["w"][te], R["event"][te])
    details["pooled_shipped_cells"] = {"gain": g, "ci": [lo, hi]}
    # vs today's hand-set table: shipped cells + identity elsewhere, and shipped cells + hand-set elsewhere
    shipped_mask = np.zeros(len(raw), bool)
    for key in cells:
        cname, h = key.split("|")
        shipped_mask |= (R["cat"] == CATS.index(cname)) & (R["h"] == int(h))
    q_ship_hand = np.where(shipped_mask, q_ship, q_hand)
    vs_hand = {}
    for name, qq in (("shipped_identity", q_ship), ("shipped_handset_fallback", q_ship_hand)):
        dd = wll(R["y"], qq, R["w"]) - wll(R["y"], q_hand, R["w"])
        rec = {"all": list(cluster_boot(dd[te], R["w"][te], R["event"][te]))}
        for h in H_CAL:
            sh = te & (R["h"] == h)
            rec[str(h)] = list(cluster_boot(dd[sh], R["w"][sh], R["event"][sh]))
        vs_hand[name] = rec
    details["vs_handset"] = vs_hand

    # selection check: pick cells on the older half of the test events, score that pick on the newer half
    te_close = R["_event_close"][te]
    mid = np.median(te_close)
    first, second = te.copy(), te.copy()
    first[te] = te_close < mid
    second[te] = te_close >= mid
    q_pick = raw.copy()
    picked = []
    for h in H_CAL:
        sh = first & (R["h"] == h)
        cis = {c: cluster_boot(d_fit[sh & (R["cat"] == c)], R["w"][sh & (R["cat"] == c)],
                               R["event"][sh & (R["cat"] == c)]) if (sh & (R["cat"] == c)).sum() >= 30 else None
               for c in range(len(CATS))}
        bucket = cluster_boot(d_fit[sh], R["w"][sh], R["event"][sh])[2] < 0 and not any(
            v is not None and v[1] > 0 for v in cis.values())
        for c in range(len(CATS)):
            if bucket or (cis[c] is not None and cis[c][2] < 0):
                picked.append(f"{CATS[c]}|{h}")
                s = (R["h"] == h) & (R["cat"] == c)
                q_pick[s] = q_fit[s]
    d_pick = wll(R["y"], q_pick, R["w"]) - wll(R["y"], raw, R["w"])
    g, lo, hi = cluster_boot(d_pick[second], R["w"][second], R["event"][second])
    details["selection_check"] = {"picked_on_older_half": picked, "gain_on_newer_half": g, "ci": [lo, hi],
                                  "newer_half_rows": int(second.sum())}

    # test metrics: log loss, Brier decomposition, ECE, reliability, per horizon and pooled
    metrics = {}
    for h in list(H_CAL) + ["all"]:
        s = te & ((R["h"] == h) if h != "all" else True)
        y, w = R["y"][s], R["w"][s]
        mrec = {}
        for name, q in (("raw", raw[s]), ("fitted", q_fit[s]), ("shipped", q_ship[s]), ("handset", q_hand[s])):
            bd, table = brier_decomp(q, y, w)
            mrec[name] = {"logloss": round(float(wll(y, q, w).sum() / w.sum()), 5),
                          **{k: round(float(v), 5) for k, v in bd.items()}, "ece": round(ece(q, y, w), 4)}
            if name in ("raw", "fitted"):
                mrec[name]["reliability"] = table
        metrics[str(h)] = mrec
    details["test_metrics"] = metrics

    try:
        gbm, _ = gbm_challenger(R)
    except Exception as e:  # noqa: BLE001
        gbm = {"error": repr(e)}
    details["gbm_challenger"] = gbm
    details["rows"] = {"train": int(tr.sum()), "test": int(te.sum()),
                       "train_events": int(len(np.unique(R["event"][tr]))),
                       "test_events": int(len(np.unique(R["event"][te])))}
    section = {"cells": cells, "default": {"a": 0.0, "b": 1.0}, "buckets_days": list(H_CAL),
               "bucket_edges_days": list(BUCKET_EDGES),
               "form": "logit q = a + b * logit(clip(p, 0.005, 0.995)); cell = category|bucket; others identity",
               "note": "clamp q to [bid, ask] at use time"}
    return section, details


# ================================================================== M5a information arrival
def dyn_rows(mkts, test_events):
    rows = []
    for m in mkts:
        start = max(m.created, int(m.ts[0]))
        for h in H_DYN:
            t = start
            while t < m.close and (m.end - t) > h * DAY:
                p = m.price_at(t)
                if p is not None and 0.02 <= p <= 0.98:
                    t2 = t + h * DAY
                    x = m.yes if t2 >= m.close else m.price_at(t2)
                    if x is not None:
                        rows.append((m.event, CATS.index(m.cat), h, (m.end - t) / DAY, p, x, m.event in test_events))
                t += h * DAY
    ev, cat, h, tau, p, x, test = zip(*rows)
    R = {"event": np.array(ev), "cat": np.array(cat), "h": np.array(h, dtype=float), "tau": np.array(tau),
         "p": np.array(p), "x": np.array(x), "test": np.array(test)}
    key = np.char.add(R["event"].astype(str), np.char.add("|", R["h"].astype(int).astype(str)))
    _, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    R["w"] = 1.0 / cnt[inv]
    return R


LO, HI = 0.01, 0.99


def beta_logscore(p, x, F):
    """Censored-Beta log score of x under p_T ~ Beta(p k, (1-p) k), k = 1/F - 1 (Var = F p (1-p))."""
    F = np.clip(F, 1e-4, 0.999)
    k = 1.0 / F - 1.0
    a, b = p * k, (1 - p) * k
    out = np.empty_like(p)
    lo, hi = x <= LO, x >= HI
    mid = ~(lo | hi)
    out[lo] = np.log(np.maximum(special.betainc(a[lo], b[lo], LO), 1e-300))
    out[hi] = np.log(np.maximum(special.betainc(b[hi], a[hi], 1 - HI), 1e-300))
    out[mid] = stats.beta.logpdf(x[mid], a[mid], b[mid])
    return out


def gauss_logscore(p, x, F):
    """Gaussian log score of the move x - p with variance F p (1 - p) (= -QLIKE/2 + const): scores the variance,
    which is all the engine's late-event scaling uses."""
    v = np.clip(F, 1e-6, 1.0) * p * (1 - p)
    return -0.5 * (np.log(2 * np.pi * v) + (x - p) ** 2 / v)


SCORE = gauss_logscore


def F_of(h, tau, c):
    return 1.0 - (1.0 - np.minimum(h / tau, 1.0)) ** c


def fit_c(R, s, prior_logc=None, prior_sd=0.3):
    p, x, w, h, tau = R["p"][s], R["x"][s], R["w"][s], R["h"][s], R["tau"][s]

    def nll(lc):
        v = -np.sum(w * SCORE(p, x, F_of(h, tau, math.exp(lc))))
        if prior_logc is not None:
            v += 0.5 * ((lc - prior_logc) / prior_sd) ** 2
        return v

    r = optimize.minimize_scalar(nll, bounds=(math.log(0.1), math.log(10.0)), method="bounded",
                                 options={"xatol": 1e-4})
    lc = float(r.x)
    # event-clustered sandwich SE on log c
    dl = 1e-3
    lp = SCORE(p, x, F_of(h, tau, math.exp(lc + dl)))
    l0 = SCORE(p, x, F_of(h, tau, math.exp(lc)))
    lm = SCORE(p, x, F_of(h, tau, math.exp(lc - dl)))
    score = w * (lp - lm) / (2 * dl)
    hess = np.sum(w * (lp - 2 * l0 + lm)) / dl ** 2
    if prior_logc is not None:
        hess -= 1.0 / prior_sd ** 2
    _, inv = np.unique(R["event"][s], return_inverse=True)
    S = np.bincount(inv, weights=score)
    se_lc = math.sqrt(np.sum(S ** 2)) / abs(hess) if hess != 0 else float("nan")
    return math.exp(lc), se_lc


def fit_info_arrival(mkts, test_events, log=print):
    R = dyn_rows(mkts, test_events)
    tr, te = ~R["test"], R["test"]
    log(f"  info arrival rows: {len(R['p'])} (train {tr.sum()}, test {te.sum()})")
    c_bar, se_bar = fit_c(R, tr)
    det = {"pooled": {"c": c_bar, "se": c_bar * se_bar, "n_train": int(tr.sum())}, "categories": {}}
    base = SCORE(R["p"], R["x"], F_of(R["h"], R["tau"], 1.0))
    base_b = beta_logscore(R["p"], R["x"], F_of(R["h"], R["tau"], 1.0))

    def held_out(c, s, score=SCORE, b0=base):
        d = -(R["w"][s] * (score(R["p"][s], R["x"][s], F_of(R["h"][s], R["tau"][s], c)) - b0[s]))
        return cluster_boot(d, R["w"][s], R["event"][s])  # negative = better than c = 1 (log-score units)

    def held_out_beta(c, s):
        return held_out(c, s, beta_logscore, base_b)

    def var_ratio(c, s):
        F = F_of(R["h"][s], R["tau"][s], c)
        pv = F * R["p"][s] * (1 - R["p"][s])
        return float(np.sum(R["w"][s] * (R["x"][s] - R["p"][s]) ** 2) / np.sum(R["w"][s] * pv))

    g, lo, hi = held_out(c_bar, te)
    det["pooled"].update(gain=g, ci=[lo, hi], var_ratio_test_c1=var_ratio(1.0, te),
                         var_ratio_test_fit=var_ratio(c_bar, te), var_ratio_train_c1=var_ratio(1.0, tr),
                         beta_score_gain=held_out_beta(c_bar, te))
    for h in H_DYN:
        s = te & (R["h"] == h)
        gh, loh, hih = held_out(c_bar, s)
        det["pooled"][f"gain_h{h}"] = {"gain": gh, "ci": [loh, hih], "var_ratio_c1": var_ratio(1.0, s),
                                        "var_ratio_fit": var_ratio(c_bar, s)}
    section = {"default": 1.0}
    for ci_, cat in enumerate(CATS):
        s_tr, s_te = tr & (R["cat"] == ci_), te & (R["cat"] == ci_)
        if s_tr.sum() < 50 or s_te.sum() < 30:
            det["categories"][cat] = {"n_train": int(s_tr.sum()), "n_test": int(s_te.sum()), "skipped": "too few"}
            continue
        c, se_lc = fit_c(R, s_tr, prior_logc=math.log(c_bar))
        g, lo, hi = held_out(c, s_te)
        rec = {"c": round(c, 4), "se": round(float(c * se_lc), 4), "n_train": int(s_tr.sum()), "n_test": int(s_te.sum()),
               "train_events": int(len(np.unique(R["event"][s_tr]))), "gain": g, "ci": [lo, hi],
               "var_ratio_test_c1": var_ratio(1.0, s_te), "var_ratio_test_fit": var_ratio(c, s_te),
               "var_ratio_train_c1": var_ratio(1.0, s_tr), "beta_score_gain": held_out_beta(c, s_te)}
        det["categories"][cat] = rec
        if hi < 0:
            section[cat] = {"c": round(c, 4), "se": round(float(c * se_lc), 4), "n": int(s_tr.sum() + s_te.sum())}
    if det["pooled"]["ci"][1] < 0:
        det["pooled"]["shipped_as_default"] = True
        section["default"] = round(c_bar, 4)
    section["form"] = "F(T) = 1 - (1 - min(T/tau, 1))^c; late-event delta scale = sqrt(F) (c = 1: sqrt(T/tau))"
    section["score"] = "Gaussian log score of p_(t+h) - p_t with variance F p (1 - p) (QLIKE), event-weighted"
    return section, det


# ================================================================== M5b event correlation
def bad_sign(graph, q: str):
    """(factor id, s): s = +1 when YES is the bad state for a broad portfolio (market exposure of the factor's YES
    reading < 0), -1 when YES is good; None when no usable factor."""
    hits = graph.detect_text(q)
    if not hits:
        return None
    h = hits[0]
    f = graph.factors[h.factor]
    if f.kind in ("company", "price_level") or h.polarity == 0:
        return None
    ex = f.exposures
    m = float(ex.get("market") or 0.0) or float(ex.get("crypto") or 0.0)
    if m == 0:
        return None
    return h.factor, (1 if h.polarity * m < 0 else -1)


def weekly_innovations(mkts, graph):
    """Weekly grid (Mondays 00:00 UTC). e = s * dp / sqrt(p (1 - p) * 7 / tau)  (c = 1 normaliser), winsorised at 5."""
    t0 = int(min(m.created for m in mkts))
    t0 = t0 - (t0 - 4 * DAY) % (7 * DAY)  # epoch day 4 = Monday
    t1 = int(max(m.close for m in mkts))
    grid = np.arange(t0, t1 + 7 * DAY, 7 * DAY)
    sel, cols = [], []
    for m in mkts:
        bs = bad_sign(graph, m.q)
        if bs is None:
            continue
        g = grid[(grid >= max(m.created, m.ts[0])) & (grid < m.close - DAY) & (grid < m.end - 7 * DAY)]
        if len(g) < 5:
            continue
        idx = np.searchsorted(m.ts, g, side="right") - 1
        ok = (idx >= 0) & (g - m.ts[np.maximum(idx, 0)] <= MAX_STALE)
        p = np.where(ok, m.ps[np.maximum(idx, 0)], np.nan)
        col = np.full(len(grid), np.nan, dtype=np.float32)
        gi = np.searchsorted(grid, g)
        dp = p[1:] - p[:-1]
        p0 = p[:-1]
        tau = (m.end - g[:-1]) / DAY
        scale = np.sqrt(np.clip(p0 * (1 - p0), 1e-9, None) * 7.0 / tau)
        e = np.where((p0 >= 0.03) & (p0 <= 0.97), bs[1] * dp / scale, np.nan)
        col[gi[1:]] = np.clip(e, -5, 5)
        sel.append((m, bs[0], bs[1]))
        cols.append(col)
    return grid, sel, np.array(cols, dtype=np.float32)  # markets x weeks


def pair_stats(E, min_n=8, block=1500):
    """All pairs with >= min_n common weeks: (i, j, r, n). Pairwise-complete Pearson via masked matrix products."""
    M = (~np.isnan(E)).astype(np.float32)
    X = np.nan_to_num(E).astype(np.float32)
    X2 = X * X
    out_i, out_j, out_r, out_n = [], [], [], []
    N = len(E)
    for a in range(0, N, block):
        Xa, Ma, X2a = X[a:a + block], M[a:a + block], X2[a:a + block]
        n = Ma @ M.T
        sx = Xa @ M.T          # sum x_i over weeks where j present
        sy = Ma @ X.T          # sum x_j over weeks where i present
        sxx = X2a @ M.T
        syy = Ma @ X2.T
        sxy = Xa @ X.T
        with np.errstate(invalid="ignore", divide="ignore"):
            cov = sxy - sx * sy / n
            vx = sxx - sx * sx / n
            vy = syy - sy * sy / n
            r = cov / np.sqrt(vx * vy)
        ii, jj = np.nonzero(n >= min_n)
        gi = ii + a
        keep = (jj > gi) & np.isfinite(r[ii, jj]) & (vx[ii, jj] > 1e-6) & (vy[ii, jj] > 1e-6)
        out_i.append(gi[keep]); out_j.append(jj[keep])
        out_r.append(r[ii[keep], jj[keep]]); out_n.append(n[ii[keep], jj[keep]])
    return (np.concatenate(out_i), np.concatenate(out_j), np.clip(np.concatenate(out_r), -0.999, 0.999),
            np.concatenate(out_n))


def _gl(n=24):
    x, w = np.polynomial.legendre.leggauss(n)
    return x, w


_GX, _GW = _gl()


def bvn_cdf(h, k, rho):
    """P(X <= h, Y <= k) for a standard bivariate normal with correlation rho (|rho| <= 0.95), vectorised.
    Plackett: Phi2 = Phi(h) Phi(k) + int_0^rho phi2(h, k; r) dr, Gauss-Legendre in r."""
    h, k, rho = np.broadcast_arrays(np.asarray(h, float), np.asarray(k, float), np.asarray(rho, float))
    r = 0.5 * rho[..., None] * (_GX + 1.0)
    one = 1.0 - r * r
    f = np.exp(-(h[..., None] ** 2 - 2 * r * h[..., None] * k[..., None] + k[..., None] ** 2) / (2 * one)) / (
        2 * np.pi * np.sqrt(one))
    return stats.norm.cdf(h) * stats.norm.cdf(k) + 0.5 * rho * (f @ _GW)


def joint_logloss(p1, p2, y1, y2, rho):
    p1, p2 = np.clip(p1, 0.01, 0.99), np.clip(p2, 0.01, 0.99)
    # YES iff latent < Phi^-1(p): P(both YES) = Phi2(Phi^-1 p1, Phi^-1 p2; rho)
    p11 = bvn_cdf(stats.norm.ppf(p1), stats.norm.ppf(p2), rho)
    p10, p01 = p1 - p11, p2 - p11
    p00 = 1 - p1 - p2 + p11
    pr = np.where(y1 == 1, np.where(y2 == 1, p11, p10), np.where(y2 == 1, p01, p00))
    return -np.log(np.clip(pr, 1e-12, 1))


def fit_event_corr(mkts, test_events, graph, log=print, prior=0.25):
    grid, sel, E = weekly_innovations(mkts, graph)
    n_mk = len(sel)
    is_test = np.array([m.event in test_events for m, _, _ in sel])
    cat = np.array([CATS.index(m.cat) for m, _, _ in sel])
    fac = np.array([f for _, f, _ in sel])
    ev = np.array([m.event for m, _, _ in sel])
    log(f"  event corr: {n_mk} factor-tagged markets with weekly innovations")
    # TRAIN pairs only for the fit (both markets' events in train)
    tr_idx = np.where(~is_test)[0]
    i, j, r, n = pair_stats(E[tr_idx])
    i, j = tr_idx[i], tr_idx[j]
    diff_ev = ev[i] != ev[j]
    i, j, r, n = i[diff_ev], j[diff_ev], r[diff_ev], n[diff_ev]
    log(f"  event corr: {len(r)} train pairs (different events, >= 8 common weeks)")
    z = np.arctanh(r)
    w = np.maximum(n - 3, 1).astype(float)
    K = len(CATS)
    ci, cj = np.minimum(cat[i], cat[j]), np.maximum(cat[i], cat[j])
    cell = ci * K + cj
    ev_ids, ev_inv = np.unique(ev, return_inverse=True)

    def fit_rho(weights):
        sw = np.bincount(cell, weights=weights, minlength=K * K)
        sz = np.bincount(cell, weights=weights * z, minlength=K * K)
        live = sw > 0
        a_idx, b_idx = np.divmod(np.arange(K * K), K)

        def loss(lr):
            rho = 1 / (1 + np.exp(-lr))
            pred = np.arctanh(np.clip(np.sqrt(rho[a_idx] * rho[b_idx]), 0, 0.999))
            zbar = np.where(live, sz / np.maximum(sw, 1e-12), 0)
            return float(np.sum(sw[live] * (zbar[live] - pred[live]) ** 2))

        res = optimize.minimize(loss, np.full(K, -2.0), method="L-BFGS-B", bounds=[(-9, 3)] * K)
        rho = 1 / (1 + np.exp(-res.x))
        has = np.array([sw[(a_idx == k) | (b_idx == k)].sum() > 0 for k in range(K)])
        return np.where(has, rho, np.nan)

    rho_hat = fit_rho(w)
    rng = np.random.default_rng(RNG_SEED)
    boots = []
    for _ in range(200):
        m_e = rng.poisson(1.0, len(ev_ids)).astype(float)
        boots.append(fit_rho(w * m_e[ev_inv[i]] * m_e[ev_inv[j]]))
    se = np.nanstd(np.array(boots), axis=0)
    # empirical-Bayes shrinkage toward the prior (normal-normal; prior SD = between-category spread, >= 0.05)
    ok = np.isfinite(rho_hat) & np.isfinite(se) & (se > 0)
    tau2 = max(float(np.nanvar(rho_hat[ok]) - np.nanmean(se[ok] ** 2)), 0.05 ** 2) if ok.sum() > 1 else 0.1 ** 2
    post = np.where(ok, (rho_hat / np.maximum(se, 1e-6) ** 2 + prior / tau2) / (1 / np.maximum(se, 1e-6) ** 2 + 1 / tau2),
                    prior)
    det = {"n_markets": int(n_mk), "train_pairs": int(len(r)), "prior": prior, "prior_sd": math.sqrt(tau2),
           "pooled_mean_r_train": float(np.tanh(np.sum(w * z) / np.sum(w))),
           "categories": {}}
    for k, cname in enumerate(CATS):
        npairs = int(((cat[i] == k) | (cat[j] == k)).sum())
        det["categories"][cname] = {"rho_raw": None if not np.isfinite(rho_hat[k]) else float(rho_hat[k]),
                                    "se": None if not np.isfinite(se[k]) else float(se[k]),
                                    "rho_shrunk": float(post[k]), "pairs": npairs}
    # within- vs between-factor block summary (train)
    same = fac[i] == fac[j]
    det["block"] = {"within_factor_mean_r": float(np.tanh(np.sum(w[same] * z[same]) / max(np.sum(w[same]), 1))),
                    "within_pairs": int(same.sum()),
                    "between_factor_mean_r": float(np.tanh(np.sum(w[~same] * z[~same]) / max(np.sum(w[~same]), 1))),
                    "between_pairs": int((~same).sum())}
    by_f = {}
    for f in np.unique(fac):
        s = same & (fac[i] == f)
        if s.sum() >= 20:
            by_f[str(f)] = {"mean_r": float(np.tanh(np.sum(w[s] * z[s]) / np.sum(w[s]))), "pairs": int(s.sum())}
    det["block"]["within_by_factor"] = by_f

    # ---- held out: joint outcome log loss on TEST pairs (different events, both open 30 d before the earlier end)
    te_idx = np.where(is_test)[0]
    rows = []
    rng2 = np.random.default_rng(RNG_SEED + 1)
    by_time = sorted(te_idx, key=lambda q: sel[q][0].created)
    for a_ in by_time:
        ma = sel[a_][0]
        for b_ in by_time:
            if b_ <= a_:
                continue
            mb = sel[b_][0]
            if ma.event == mb.event:
                continue
            s_t = min(ma.end, mb.end) - 30 * DAY
            if s_t < max(ma.created, mb.created) or s_t >= min(ma.close, mb.close):
                continue
            pa, pb = ma.price_at(s_t), mb.price_at(s_t)
            if pa is None or pb is None:
                continue
            rows.append((a_, b_, pa, pb))
    if len(rows) > 300_000:
        rows = [rows[q] for q in rng2.choice(len(rows), 300_000, replace=False)]
    if rows:
        A = np.array([q[0] for q in rows]); B = np.array([q[1] for q in rows])
        pa = np.array([q[2] for q in rows]); pb = np.array([q[3] for q in rows])
        sa = np.array([sel[q][2] for q in A]); sb = np.array([sel[q][2] for q in B])
        ya = np.array([sel[q][0].yes for q in A]); yb = np.array([sel[q][0].yes for q in B])
        # orient YES = bad state
        pa, ya = np.where(sa > 0, pa, 1 - pa), np.where(sa > 0, ya, 1 - ya)
        pb, yb = np.where(sb > 0, pb, 1 - pb), np.where(sb > 0, yb, 1 - yb)
        rho_fit = np.sqrt(post[cat[A]] * post[cat[B]])
        ll_fit = joint_logloss(pa, pb, ya, yb, rho_fit)
        ll_25 = joint_logloss(pa, pb, ya, yb, np.full(len(A), prior))
        ll_0 = joint_logloss(pa, pb, ya, yb, np.zeros(len(A)))
        test_ev, tinv = np.unique(np.concatenate([ev[A], ev[B]]), return_inverse=True)
        ia, ib = tinv[: len(A)], tinv[len(A):]

        def pig(d, mask=None):
            mask = np.ones(len(d), bool) if mask is None else mask
            d, xa, xb = d[mask], ia[mask], ib[mask]
            reps = []
            for _ in range(500):
                m_e = rng.poisson(1.0, len(test_ev)).astype(float)
                ww = m_e[xa] * m_e[xb]
                reps.append(np.sum(ww * d) / max(np.sum(ww), 1e-9))
            return float(np.mean(d)), float(np.percentile(reps, 2.5)), float(np.percentile(reps, 97.5))

        g, lo, hi = pig(ll_fit - ll_25)
        g0, lo0, hi0 = pig(ll_0 - ll_25)
        same_f = fac[A] == fac[B]
        gs, los, his = pig(ll_fit - ll_25, same_f) if same_f.sum() > 30 else (None, None, None)
        # realised dependence on test pairs: phi coefficient of oriented outcomes
        det["held_out"] = {"pairs": int(len(A)), "same_factor_pairs": int(same_f.sum()),
                           "test_events": int(len(test_ev)),
                           "gain_vs_0.25": g, "ci": [lo, hi], "indep_vs_0.25": g0, "indep_ci": [lo0, hi0],
                           "same_factor_gain_vs_0.25": gs, "same_factor_ci": [los, his],
                           "logloss_0.25": float(ll_25.mean()), "logloss_fit": float(ll_fit.mean()),
                           "logloss_indep": float(ll_0.mean()),
                           "phi_oriented_outcomes": float(np.corrcoef(ya, yb)[0, 1])}
    passed = bool(rows) and det["held_out"]["ci"][1] < 0
    det["shipped"] = passed
    section = {"loadings": {c: round(float(post[k]), 4) for k, c in enumerate(CATS)} if passed else {},
               "se": {c: round(float(se[k]), 4) for k, c in enumerate(CATS) if np.isfinite(se[k])} if passed else {},
               "default": prior,
               "form": "latent_k = sqrt(rho_k) M + sqrt(1 - rho_k) eps_k; corr(k, l) = sqrt(rho_k rho_l); "
                       "events oriented so YES = bad state"}
    return section, det
