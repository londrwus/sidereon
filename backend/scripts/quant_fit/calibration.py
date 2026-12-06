"""Calibration audit + refit of Market.prob_adj (adjust_probability) on resolved Polymarket markets.

Question: does our fair probability make money? For every resolved market we take the YES price at several
horizons before the scheduled end (point in time: the market must be open then), compare raw price, today's
prob_adj and a refit against the outcome (log loss, Brier, reliability by price bucket x category x horizon), and
simulate the app's edge rule: bet the side whose fair probability beats its ask by > k, sized with belief.kelly_stake
(shrink 0.3, quarter Kelly, 2% cap), paying a half spread on entry.

Data (all Polymarket public API, read-only, non-commercial ML use; Kalshi is never used for fitting):
  OLD   = the Tier B universe (tierb_data: binary markets created 2023-2025, volume >= $10k); the live pack was fit
          and selected on it, so it is in-sample for the live calibration.
  FRESH = markets created on/after 2026-01-01 and resolved by the download date, same filters, never seen by any fit.
Raw data stays in data_probe/raw/fit/ (gitignored).

Time split for the refit: TRAIN = OLD + FRESH events that closed before FRESH_CUT; TEST = FRESH events closing on/after
FRESH_CUT. Model form, penalties and the edge threshold are chosen on TRAIN only.
"""
from __future__ import annotations

import gzip
import json
import math
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import data as D

FRESH_DIR = D.CACHE / "calib2026"
FRESH_WALK = FRESH_DIR / "closed_2026.jsonl.gz"
FRESH_UNIVERSE = FRESH_DIR / "universe_2026.json"
FRESH_CREATED_MIN = "2026-01-01"
GAMMA = "https://gamma-api.polymarket.com"


# ================================================================== download (idempotent)
def walk_fresh(end_min: str = "2026-01-01", min_vol: float = 10_000, pause: float = 0.05, log=print) -> int:
    """Gamma /markets/keyset: closed markets with endDate >= end_min and volume >= min_vol, compact rows + tags."""
    import httpx

    FRESH_DIR.mkdir(parents=True, exist_ok=True)
    if FRESH_WALK.exists():
        return sum(1 for _ in gzip.open(FRESH_WALK, "rt", encoding="utf-8"))
    tmp = FRESH_WALK.with_suffix(".part")
    n = pages = 0
    cursor = None
    with D._client(60) as c, gzip.open(tmp, "wt", encoding="utf-8") as f:
        while True:
            params = {"closed": "true", "limit": 100, "volume_num_min": int(min_vol),
                      "end_date_min": f"{end_min}T00:00:00Z", "include_tag": "true"}
            if cursor:
                params["after_cursor"] = cursor
            d = None
            for k in range(6):
                try:
                    r = c.get(f"{GAMMA}/markets/keyset", params=params)
                except httpx.HTTPError:
                    time.sleep(2.0 * (k + 1))
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(3.0 * (k + 1))
                    continue
                d = r.json() if r.status_code == 200 else None
                break
            if not isinstance(d, dict) or "markets" not in d:
                raise RuntimeError(f"gamma walk failed at page {pages}: {str(d)[:200]}")
            ms = d["markets"]
            for m in ms:
                ev = (m.get("events") or [{}])[0]
                tags = [x for t in (m.get("tags") or []) if isinstance(t, dict) for x in (t.get("slug"), t.get("label"))
                        if x]
                f.write(json.dumps({
                    "id": m.get("id"), "q": m.get("question"), "created": m.get("createdAt"), "end": m.get("endDate"),
                    "closedTime": m.get("closedTime"), "vol": m.get("volumeNum"), "outcomes": m.get("outcomes"),
                    "prices": m.get("outcomePrices"), "toks": m.get("clobTokenIds"), "negRisk": m.get("negRisk"),
                    "ev": ev.get("slug"), "evid": ev.get("id"), "tags": tags, "fees": m.get("feesEnabled"),
                    "spread": m.get("spread"), "tick": m.get("orderPriceMinTickSize"),
                }) + "\n")
            n += len(ms)
            pages += 1
            cursor = d.get("next_cursor")
            if pages % 50 == 0:
                log(f"  walk: {pages} pages, {n} markets")
            if not cursor or not ms:
                break
            time.sleep(pause)
    tmp.replace(FRESH_WALK)
    return n


def _walk_rows():
    with gzip.open(FRESH_WALK, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def fresh_universe() -> list[dict]:
    """Same filters as the Tier B universe (decisive binary Yes/No, volume >= $10k, no single-game sports or crypto
    price ladders), created on/after FRESH_CREATED_MIN."""
    if FRESH_UNIVERSE.exists():
        return json.loads(FRESH_UNIVERSE.read_text(encoding="utf-8"))
    import sys

    sys.path.insert(0, str(D.ROOT / "data_probe" / "scripts"))
    from pm_probe import classify, parse_ts  # noqa: E402

    out = []
    for r in _walk_rows():
        if (r.get("created") or "")[:10] < FRESH_CREATED_MIN or (r.get("vol") or 0) < 10_000:
            continue
        q = r.get("q") or ""
        if not r.get("toks") or classify(q) != "other":
            continue
        try:
            prices = [float(x) for x in json.loads(r.get("prices") or "[]")]
            outcomes = [str(o).lower() for o in json.loads(r.get("outcomes") or "[]")]
            toks = json.loads(r["toks"])
        except (ValueError, TypeError):
            continue
        if len(prices) != 2 or outcomes != ["yes", "no"] or not toks or max(prices) < 0.99:
            continue
        close, end, created = parse_ts(r.get("closedTime")), parse_ts(r.get("end")), parse_ts(r.get("created"))
        if close is None or created is None:
            continue
        out.append({"id": r["id"], "q": q, "tok": str(toks[0]), "yes": 1.0 if prices[0] >= 0.99 else 0.0,
                    "created": int(created.timestamp()), "close": int(close.timestamp()),
                    "end": int(end.timestamp()) if end else None, "event": str(r.get("evid") or r["id"]),
                    "slug": r.get("ev") or "", "negRisk": bool(r.get("negRisk")), "vol": float(r.get("vol") or 0),
                    "tags": r.get("tags") or [], "fees": bool(r.get("fees"))})
    FRESH_UNIVERSE.write_text(json.dumps(out), encoding="utf-8")
    return out


def download_fresh(workers: int = 6, log=print) -> None:
    n = walk_fresh(log=log)
    u = fresh_universe()
    log(f"fresh walk {n} markets; universe {len(u)} (created >= {FRESH_CREATED_MIN})")
    u = [m for m in u if fresh_keep(m)]
    log(f"  {len(u)} after dropping sports and weather")
    u.sort(key=lambda m: -m["vol"])
    D.fetch_pm_histories([m["tok"] for m in u], workers=workers)


def fresh_keep(r: dict) -> bool:
    """Single-game sports (as in the Tier B set) and the recurring daily weather ladders (27k near-identical 1-2 day
    markets in 2026, absent from 2023-2025) are not portfolio events."""
    from app.providers.markets.base import pick_category

    tags = r.get("tags") or []
    return pick_category(tags) != "sports" and "weather" not in {t.lower() for t in tags}


# ================================================================== markets -> point-in-time snapshots
DAY = 86400
HORIZONS = (1, 7, 30, 90)
CATS = ("politics", "economy", "crypto", "tech", "geopolitics", "culture", "other")
EPS = 0.005  # the app's P_CLIP
PRICE_EDGES = (0.0, 0.05, 0.15, 0.35, 0.65, 0.85, 0.95, 1.0)
PRICE_LABELS = ("<5", "5-15", "15-35", "35-65", "65-85", "85-95", ">95")
MAX_STALE = 3 * DAY


# Only markets whose scheduled end had passed when the data was pulled: a market ending later is in the closed set only
# if it resolved early, which is mostly YES ("X happens by <date>"), a look-ahead selection (36% YES vs 25%).
DATA_END = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())


def _load(rows: list[dict], tags_of) -> list[dict]:
    from app.providers.markets.base import pick_category

    out = []
    for r in rows:
        if (r.get("end") or r["close"]) > DATA_END:
            continue
        hist = D.load_pm_history(r["tok"])
        if len(hist) < 2:
            continue
        cat = pick_category(tags_of(r)) or "other"
        if cat == "sports":
            continue
        hist.sort()
        out.append({**r, "cat": cat, "end": r.get("end") or r["close"],
                    "ts": np.array([h[0] for h in hist], dtype=np.int64),
                    "ps": np.array([h[1] for h in hist], dtype=float)})
    return out


def old_markets() -> list[dict]:
    from . import tierb_data as TD

    tags = json.loads(TD.EVENT_TAGS.read_text(encoding="utf-8")) if TD.EVENT_TAGS.exists() else {}
    return _load([r for r in TD.universe() if TD.cached(r["tok"])], lambda r: tags.get(r["event"], []))


def fresh_markets() -> list[dict]:
    return _load([r for r in fresh_universe() if fresh_keep(r)], lambda r: r.get("tags") or [])


def _price_at(m: dict, t: int) -> float | None:
    i = int(np.searchsorted(m["ts"], t, side="right")) - 1
    if i < 0 or t - m["ts"][i] > MAX_STALE:
        return None
    return float(m["ps"][i])


def snapshots(mkts: list[dict], source: str, horizons=HORIZONS) -> dict[str, np.ndarray]:
    """One row per (market, horizon h): YES price at scheduled end - h days, only if the market was open then."""
    ev_close: dict[str, int] = defaultdict(int)
    for m in mkts:
        ev_close[m["event"]] = max(ev_close[m["event"]], m["close"])
    n_ev = Counter(m["event"] for m in mkts)
    rows = []
    for m in mkts:
        for h in horizons:
            t = m["end"] - h * DAY
            if t < m["created"] or t >= m["close"] or t < m["ts"][0]:
                continue
            p = _price_at(m, t)
            if p is None:
                continue
            rows.append((m["event"], str(m["id"]), CATS.index(m["cat"]), h, p, m["yes"], ev_close[m["event"]], t,
                         math.log10(max(m["vol"], 1.0)), n_ev[m["event"]], source))
    keys = ("event", "id", "cat", "h", "p", "y", "ev_close", "t", "logvol", "n_event", "src")
    return {k: np.array(v) for k, v in zip(keys, zip(*rows))}


def concat(*Rs: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {k: np.concatenate([R[k] for R in Rs]) for k in Rs[0]}


def finish(R: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Event-horizon weights (every (event, horizon) counts once) and helper columns."""
    key = np.char.add(R["event"].astype(str), np.char.add("|", R["h"].astype(str)))
    _, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    R["w"] = 1.0 / cnt[inv]
    R["z"] = logit(R["p"])
    R["inner"] = (R["p"] > EPS) & (R["p"] < 1 - EPS)
    R["raw"] = np.clip(R["p"], 1e-4, 1 - 1e-4)
    R["pb"] = np.clip(np.digitize(R["p"], PRICE_EDGES[1:-1]), 0, len(PRICE_LABELS) - 1)
    return R


def logit(p):
    p = np.clip(p, EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoid(x):
    return 0.5 * (1 + np.tanh(0.5 * x))


def bucket_of(days: np.ndarray, edges=(3, 14, 60), buckets=HORIZONS) -> np.ndarray:
    out = np.full(len(days), buckets[-1])
    for e, b in reversed(list(zip(edges, buckets))):
        out = np.where(days <= e, b, out)
    return out


# ================================================================== fair-probability models (vectorised)
def apply_cells(R, section: dict | None) -> np.ndarray:
    """Pack calibration section -> q (no spread clamp); identity where no cell. Mirrors quant.calibrate."""
    q = R["raw"].copy()
    if not section:
        return q
    cells = section.get("cells") or {}
    hb = bucket_of(R["h"].astype(float), section.get("bucket_edges_days") or (3, 14, 60),
                   section.get("buckets_days") or HORIZONS)
    for key, v in cells.items():
        cname, h = key.split("|")
        if cname not in CATS:
            continue
        s = (R["cat"] == CATS.index(cname)) & (hb == int(h)) & R["inner"]
        q[s] = sigmoid(v["a"] + v["b"] * R["z"][s])
    return q


def handset(R) -> np.ndarray:
    """The no-pack fallback in adjust_probability (horizon_beta table)."""
    h = R["h"].astype(float)
    beta = np.where(h <= 7, 0.0, np.where(h <= 30, 0.08, np.where(h <= 180, 0.15, 0.25)))
    pol = (R["cat"] == CATS.index("politics")).astype(float) * 0.05
    return np.where(R["inner"], sigmoid((1 + beta + pol) * R["z"]), R["raw"])


# ================================================================== scores
def wll(y, q, w):
    q = np.clip(q, 1e-9, 1 - 1e-9)
    return -(w * (y * np.log(q) + (1 - y) * np.log(1 - q)))


def cluster_boot(x, w, groups, reps=2000, seed=20261206):
    """sum(x)/sum(w) with an event-clustered bootstrap 95% CI."""
    if len(x) == 0:
        return float("nan"), float("nan"), float("nan")
    g, inv = np.unique(groups, return_inverse=True)
    X = np.bincount(inv, weights=x, minlength=len(g))
    W = np.bincount(inv, weights=w, minlength=len(g))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(g), size=(reps, len(g)))
    num, den = X[idx].sum(1), W[idx].sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        b = num / np.where(den == 0, np.nan, den)
    return float(X.sum() / W.sum()), float(np.nanpercentile(b, 2.5)), float(np.nanpercentile(b, 97.5))


def scores(R, mask, models: dict[str, np.ndarray]) -> dict:
    y, w = R["y"][mask], R["w"][mask]
    out = {"rows": int(mask.sum()), "events": int(len(np.unique(R["event"][mask])))}
    for name, q in models.items():
        qq = q[mask]
        out[name] = {"logloss": float(wll(y, qq, w).sum() / w.sum()),
                     "brier": float(np.sum(w * (qq - y) ** 2) / w.sum())}
    if "raw" in models:
        for name, q in models.items():
            if name == "raw":
                continue
            d = wll(y, q[mask], w) - wll(y, models["raw"][mask], w)
            out[name]["gain_vs_raw"] = list(cluster_boot(d, w, R["event"][mask]))
    return out


def reliability(R, mask, models: dict[str, np.ndarray], by=("pb",)) -> list[dict]:
    """Event-weighted mean forecast vs outcome frequency per group (price bucket and optional cat / h)."""
    cols = [R[c][mask] for c in by]
    y, w = R["y"][mask], R["w"][mask]
    out = []
    for k in sorted(set(zip(*cols))):
        s = np.ones(int(mask.sum()), bool)
        for c, v in zip(cols, k):
            s &= c == v
        if s.sum() < 20:
            continue
        rec = {c: _label(c, v) for c, v in zip(by, k)}
        rec.update(n=int(s.sum()), freq_yes=float(np.average(y[s], weights=w[s])))
        for name, q in models.items():
            rec[name] = float(np.average(q[mask][s], weights=w[s]))
        out.append(rec)
    return out


def _label(col: str, v):
    return PRICE_LABELS[int(v)] if col == "pb" else (CATS[int(v)] if col == "cat" else int(v))


# ================================================================== the edge rule (what the app would bet)
SHRINK_LAMBDA, KELLY_FRACTION, STAKE_CAP = 0.3, 0.25, 0.02  # app/services/belief.py


def edge_bets(R, q, mask, k: float, half_spread: float, lam: float = SHRINK_LAMBDA, ask_range=(0.02, 0.98),
              fee_rate: float = 0.0):
    """Per row: side (+1 YES / -1 NO / 0 none), cost c (price + half spread), stake (belief.kelly_stake on a bankroll
    of 1), pnl, flat $1 return. Bets the side whose fair probability beats its ask by more than k."""
    p = R["p"]
    ask_y, ask_n = p + half_spread, (1 - p) + half_spread
    e_y, e_n = q - ask_y, (1 - q) - ask_n
    side = np.where((e_y > k) & (e_y >= e_n), 1, np.where(e_n > k, -1, 0))
    c = np.where(side == 1, ask_y, ask_n)
    side = np.where(mask & (c >= ask_range[0]) & (c <= ask_range[1]), side, 0)
    fair = np.where(side == 1, q, 1 - q)
    win = np.where(side == 1, R["y"], 1 - R["y"])
    cc = np.clip(c, 0.01, 0.99)
    if fee_rate and "fee" in R:  # Polymarket 2026 taker fee: rate x p (1 - p) of the notional on fee-enabled markets
        cc = np.where(R["fee"], cc * (1 + fee_rate * cc * (1 - cc)), cc)
    p_star = cc + lam * (fair - cc)
    f = np.maximum((p_star - cc) / (1 - cc), 0)
    stake = np.where(side != 0, np.minimum(KELLY_FRACTION * f, STAKE_CAP), 0.0)
    pnl = stake * (win / cc - 1)
    flat = np.where(side != 0, win / cc - 1, 0.0)
    return side, cc, stake, pnl, flat


def pnl_summary(R, q, mask, k, half_spread, lam=SHRINK_LAMBDA, fee_rate=0.0) -> dict:
    side, c, stake, pnl, flat = edge_bets(R, q, mask, k, half_spread, lam, fee_rate=fee_rate)
    b = side != 0
    n = int(b.sum())
    if n == 0:
        return {"bets": 0}
    roi = cluster_boot(pnl[b], stake[b], R["event"][b])
    froi = cluster_boot(flat[b], np.ones(n), R["event"][b])
    claimed = np.where(side[b] == 1, q[b] - c[b], (1 - q[b]) - c[b])
    return {"bets": n, "events": int(len(np.unique(R["event"][b]))), "yes_share": float((side[b] == 1).mean()),
            "staked": float(stake[b].sum()), "pnl": float(pnl[b].sum()), "kelly_roi": list(roi),
            "flat_roi": list(froi), "mean_edge_claimed": float(claimed.mean()),
            "mean_ask": float(c[b].mean())}


# ================================================================== side-of-the-book returns per cell (where is the edge?)
def cell_returns(R, mask, half_spread: float, by=("pb", "h"), min_events=25) -> list[dict]:
    """Flat $1 ROI of buying YES and of buying NO at price + half spread per cell, event-clustered CI."""
    out = []
    keys = sorted(set(zip(*[R[c][mask] for c in by])))
    for k in keys:
        s = mask.copy()
        for c, v in zip(by, k):
            s &= R[c] == v
        if len(np.unique(R["event"][s])) < min_events:
            continue
        rec = {c: _label(c, v) for c, v in zip(by, k)}
        rec["n"], rec["events"] = int(s.sum()), int(len(np.unique(R["event"][s])))
        for side in ("yes", "no"):
            c = (R["p"][s] if side == "yes" else 1 - R["p"][s]) + half_spread
            ok = (c >= 0.02) & (c <= 0.98)
            win = R["y"][s] if side == "yes" else 1 - R["y"][s]
            r = win[ok] / c[ok] - 1
            rec[side] = list(cluster_boot(r, np.ones(len(r)), R["event"][s][ok])) if ok.sum() >= 20 else None
        out.append(rec)
    return out


# ================================================================== refit (same form as the live pack: logit q = a + b logit p)
def fit_cells(R, mask, lam_h=None, lam_c=None) -> tuple[dict, dict]:
    """Hierarchical logit-linear fit (horizon level shrunk to identity, category x horizon cells shrunk to their
    horizon level), penalties by event-grouped 5-fold CV on `mask` only. Every cell ships (shrinkage handles thin
    cells): no cell is picked on test results."""
    from . import tierb as T

    RT = dict(R)
    RT["test"] = ~mask
    if lam_h is None or lam_c is None:
        (lam_h, lam_c), _ = T.choose_lambda(RT)
    par = T.fit_hier(RT, mask, lam_h, lam_c)
    cells = {}
    for c in range(len(CATS)):
        for h in HORIZONS:
            s = mask & (R["cat"] == c) & (R["h"] == h) & R["inner"]
            if not s.any():
                continue
            a, b = par[(c, h)]
            cells[f"{CATS[c]}|{h}"] = {"a": round(a, 4), "b": round(b, 4), "n": int(s.sum())}
    return cells, {"lam_h": lam_h, "lam_c": lam_c}


def section_of(cells: dict, meta: dict | None = None) -> dict:
    sec = {"cells": cells, "default": {"a": 0.0, "b": 1.0}, "buckets_days": list(HORIZONS),
           "bucket_edges_days": [3, 14, 60],
           "form": "logit q = a + b * logit(clip(p, 0.005, 0.995)); cell = category|bucket; others identity",
           "note": "clamp q to [bid, ask] at use time"}
    if meta:
        sec["fit"] = meta
    return sec


# ================================================================== boost check (profile.boost_for cost filter)
def boost_check(R, q, mask, half_spread: float, price=(0.03, 0.67), max_cost=0.10) -> list[dict]:
    """Every side priced inside BOOST_PRICE: predicted return fair/ask - 1 vs realised return, by predicted bucket.
    boost_for admits a side when the predicted return is >= -max_cost."""
    out = []
    for side in ("yes", "no"):
        c = (R["p"] if side == "yes" else 1 - R["p"]) + half_spread
        fair = q if side == "yes" else 1 - q
        win = R["y"] if side == "yes" else 1 - R["y"]
        ok = mask & (c >= price[0]) & (c <= price[1])
        pred = fair / np.clip(c, 0.01, 0.99) - 1
        for lo, hi, lab in ((-9, -max_cost, "rejected <-10%"), (-max_cost, -0.03, "admitted -10..-3%"),
                            (-0.03, 0.0, "admitted -3..0%"), (0.0, 9, "admitted >=0%")):
            s = ok & (pred >= lo) & (pred < hi)
            if s.sum() < 20:
                continue
            r = win[s] / c[s] - 1
            out.append({"side": side, "bucket": lab, "n": int(s.sum()), "pred": float(pred[s].mean()),
                        "realised": list(cluster_boot(r, np.ones(len(r)), R["event"][s]))})
    return out


# ================================================================== near-certain carry (yield_ideas.near_certain_ideas)
CARRY_DAYS = (1, 2, 3, 5, 7, 10, 14, 21, 28, 30)  # snapshot days before the scheduled end
NC_ASK, SETTLE_DAYS, EXEC_COST, TAIL_FLOOR, MIN_EXCESS_APY = (0.85, 0.985), 2.0, 0.002, 0.005, 0.03
USDC_APY = 0.033


def carry_bets(R, q_yes, mask, half_spread: float = 0.005, conf: float = 1.0, min_excess: float = MIN_EXCESS_APY,
               benchmark: float = USDC_APY, filter_on: bool = True, fee_rate: float = 0.0):
    """yield_ideas' rule per snapshot row (days = R["h"]): for the side with ask (mid + half spread) in NC_ASK,
    fair = ask + conf (calibrated fair - ask) capped at 1 - TAIL_FLOOR, shares = (1 - EXEC_COST)/ask,
    expected APY = (fair shares - 1) 365 / (days + SETTLE_DAYS); bet when it beats benchmark + min_excess.
    filter_on=False takes every favourite in the ask band (the no-model baseline). Returns per row: taken, side
    (+1/-1), ask, predicted return, realised return, realised excess over USDC for the holding period."""
    days = R["h"].astype(float)
    n = len(days)
    taken = np.zeros(n, bool)
    side = np.zeros(n, int)
    ask = np.zeros(n)
    pred = np.zeros(n)
    for sgn in (1, -1):
        a = (R["p"] if sgn == 1 else 1 - R["p"]) + half_spread
        if fee_rate and "fee" in R:
            a = np.where(R["fee"], a * (1 + fee_rate * a * (1 - a)), a)
        fair = q_yes if sgn == 1 else 1 - q_yes
        fair = np.minimum(a + conf * (fair - a), 1 - TAIL_FLOOR)
        er = fair * (1 - EXEC_COST) / a - 1
        apy = er * 365 / (days + SETTLE_DAYS)
        ok = mask & (a >= NC_ASK[0]) & (a <= NC_ASK[1]) & (days >= 1) & (days <= 30)
        if filter_on:
            ok &= (er > 0) & (apy >= benchmark + min_excess)
        ok &= ~taken
        taken |= ok
        side = np.where(ok, sgn, side)
        ask = np.where(ok, a, ask)
        pred = np.where(ok, er, pred)
    win = np.where(side == 1, R["y"], 1 - R["y"])
    ret = np.where(taken, win * (1 - EXEC_COST) / np.where(taken, ask, 1) - 1, 0.0)
    excess = ret - benchmark * (days + SETTLE_DAYS) / 365
    return taken, side, ask, pred, ret, excess


def carry_summary(R, q_yes, mask, **kw) -> dict:
    taken, side, ask, pred, ret, excess = carry_bets(R, q_yes, mask, **kw)
    if taken.sum() == 0:
        return {"bets": 0}
    ev = R["event"][taken]
    hold = (R["h"][taken] + SETTLE_DAYS).astype(float)
    r = cluster_boot(ret[taken], np.ones(int(taken.sum())), ev)
    x = cluster_boot(excess[taken], np.ones(int(taken.sum())), ev)
    # annualised: total return / total capital-days (each bet $1 for days + settle)
    apy = cluster_boot(ret[taken] * 365, hold, ev)
    return {"bets": int(taken.sum()), "events": int(len(np.unique(ev))), "no_share": float((side[taken] == -1).mean()),
            "mean_ask": float(ask[taken].mean()), "win_rate": float(np.mean(ret[taken] > 0)),
            "pred_return": float(pred[taken].mean()),
            "pred_apy": float(np.sum(pred[taken] * 365) / hold.sum()),
            "return": list(r), "excess_vs_usdc": list(x), "realised_apy": list(apy)}


def carry_report(RC, models: dict[str, np.ndarray], masks: dict[str, np.ndarray]) -> dict:
    out: dict = {}
    for split_name, m in masks.items():
        rec = {"baseline_all_favourites": carry_summary(RC, RC["raw"], m, filter_on=False)}
        for name, q in models.items():
            rec[name] = {"conf1": carry_summary(RC, q, m), "conf0.5": carry_summary(RC, q, m, conf=0.5),
                         "conf1_hs1c": carry_summary(RC, q, m, half_spread=0.01),
                         "conf1_fee5": carry_summary(RC, q, m, fee_rate=0.05)}
        # by ask band and days band, live model, conf 1 (where it works / where it does not)
        taken, side, ask, pred, ret, excess = carry_bets(RC, models["live"], m)
        bands = {}
        for lo, hi in ((0.85, 0.90), (0.90, 0.95), (0.95, 0.985)):
            for dlo, dhi in ((1, 3), (5, 10), (14, 30)):
                s = taken & (ask >= lo) & (ask < hi + 1e-9) & (RC["h"] >= dlo) & (RC["h"] <= dhi)
                if s.sum() >= 20:
                    bands[f"ask{lo:.2f}-{hi:.3f}|d{dlo}-{dhi}"] = {
                        "bets": int(s.sum()), "events": int(len(np.unique(RC["event"][s]))),
                        "pred_return": float(pred[s].mean()),
                        "excess_vs_usdc": list(cluster_boot(excess[s], np.ones(int(s.sum())), RC["event"][s]))}
        rec["live_bands"] = bands
        # baseline by ask band: does the favourite side beat its price at all (no model)?
        tb, _, ab, _, rb, xb = carry_bets(RC, RC["raw"], m, filter_on=False)
        rec["baseline_by_ask"] = {}
        for lo, hi in ((0.85, 0.90), (0.90, 0.95), (0.95, 0.985)):
            s = tb & (ab >= lo) & (ab < hi + 1e-9)
            if s.sum() >= 20:
                rec["baseline_by_ask"][f"{lo:.2f}-{hi:.3f}"] = {
                    "bets": int(s.sum()), "events": int(len(np.unique(RC["event"][s]))),
                    "return": list(cluster_boot(rb[s], np.ones(int(s.sum())), RC["event"][s])),
                    "excess_vs_usdc": list(cluster_boot(xb[s], np.ones(int(s.sum())), RC["event"][s]))}
        out[split_name] = rec
    return out


# ================================================================== full run
HALF_SPREADS = (0.005, 0.01)  # app default (half of an unknown 1c spread) and a conservative 2c spread
K_GRID = (0.0, 0.01, 0.02, 0.03, 0.05)
FRESH_CUT_Q = 0.5  # TEST = fresh events whose last market closed at/after the median fresh event close (fixed up front)


def _iso(ts) -> str:
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")


def build_rows(log=print) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """(R, RC): calibration snapshots at HORIZONS and near-certain carry snapshots at CARRY_DAYS."""
    old, fresh = old_markets(), fresh_markets()
    log(f"markets: old {len(old)}, fresh {len(fresh)}")
    fee_ids = sorted({str(m["id"]) for m in fresh if m.get("fees")})
    out = []
    for hs in (HORIZONS, CARRY_DAYS):
        R = finish(concat(snapshots(old, "old", hs), snapshots(fresh, "fresh", hs)))
        R["fee"] = np.isin(R["id"], fee_ids)
        R["_counts"] = np.array([len(old), len(fresh)])
        out.append(R)
    return out[0], out[1]


def split(R) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    is_fresh = R["src"] == "fresh"
    ev_close: dict[str, int] = {}
    for e, c in zip(R["event"][is_fresh], R["ev_close"][is_fresh]):
        ev_close[e] = int(c)
    cut = int(np.quantile(np.array(list(ev_close.values())), FRESH_CUT_Q))
    test = is_fresh & (R["ev_close"] >= cut)
    return is_fresh, ~test, test, cut


def _better(rec: dict) -> float:
    return (rec.get("kelly_roi") or [-9.0])[0] if rec.get("bets", 0) >= 300 else -9.0


def run(pack: dict, R: dict | None = None, RC: dict | None = None, log=print) -> tuple[dict, dict | None]:
    """Returns (report, new_section or None). new_section = the refit on ALL rows, only when it won out of sample."""
    if R is None or RC is None:
        R, RC = build_rows(log)
    is_fresh, train, test, cut = split(R)
    ev = R["event"]
    rep: dict = {"data": {
        "old_markets": int(R["_counts"][0]), "fresh_markets": int(R["_counts"][1]), "rows": int(len(R["p"])),
        "old_rows": int((~is_fresh).sum()), "fresh_rows": int(is_fresh.sum()), "events": int(len(np.unique(ev))),
        "fresh_events": int(len(np.unique(ev[is_fresh]))),
        "old_close_range": [_iso(R["ev_close"][~is_fresh].min()), _iso(R["ev_close"][~is_fresh].max())],
        "fresh_close_range": [_iso(R["ev_close"][is_fresh].min()), _iso(R["ev_close"][is_fresh].max())],
        "fresh_cut": _iso(cut), "train_rows": int(train.sum()), "test_rows": int(test.sum()),
        "test_events": int(len(np.unique(ev[test]))),
        "rows_by_cat_fresh": {CATS[c]: int((is_fresh & (R["cat"] == c)).sum()) for c in range(len(CATS))},
        "rows_by_h_fresh": {int(h): int((is_fresh & (R["h"] == h)).sum()) for h in HORIZONS},
        "fresh_fee_row_share": float(R["fee"][is_fresh].mean())}}
    log(json.dumps(rep["data"]))

    q_live, q_hand = apply_cells(R, pack.get("calibration")), handset(R)
    log("refit on TRAIN")
    cells_tr, lam = fit_cells(R, train)
    q_refit = apply_cells(R, section_of(cells_tr))
    models = {"raw": R["raw"], "live": q_live, "handset": q_hand, "refit": q_refit}
    rep["refit_train_cells"] = cells_tr

    # 1) scores: live on markets it never saw (all fresh) and everything on the time-split TEST
    rep["scores"] = {}
    for name, m in (("fresh_all", is_fresh), ("test", test), ("train", train)):
        sc = scores(R, m, models)
        if name != "train":
            for a, b in (("refit", "live"), ("live", "handset")):
                d = wll(R["y"][m], models[a][m], R["w"][m]) - wll(R["y"][m], models[b][m], R["w"][m])
                sc[f"{a}_minus_{b}"] = list(cluster_boot(d, R["w"][m], ev[m]))
            sc["by_h"] = {int(h): {n: v for n, v in scores(R, m & (R["h"] == h), models).items() if isinstance(v, dict)}
                          for h in HORIZONS}
        rep["scores"][name] = sc
    # lifetime-volume terciles (cut on TRAIN). Lifetime volume is partly look-ahead (a surprise attracts volume), so
    # this is a diagnostic of selection, not a usable signal
    vq = np.quantile(R["logvol"][train], [1 / 3, 2 / 3])
    R["vt"] = np.digitize(R["logvol"], vq)
    rep["reliability"] = {"fresh_by_vol_price": reliability(R, is_fresh, models, ("vt", "pb")),
                          "fresh_by_price": reliability(R, is_fresh, models, ("pb",)),
                          "fresh_by_h_price": reliability(R, is_fresh, models, ("h", "pb")),
                          "fresh_by_cat_price": reliability(R, is_fresh, models, ("cat", "pb")),
                          "old_by_price": reliability(R, ~is_fresh, models, ("pb",))}

    # 2) edge rule P&L; k chosen on TRAIN by Kelly ROI at the app half spread (>= 300 bets)
    rep["pnl"] = {}
    for name in ("live", "handset", "refit"):
        grid = {f"hs{hs}_k{k}": {s: pnl_summary(R, models[name], m, k, hs)
                                 for s, m in (("train", train), ("test", test), ("fresh_all", is_fresh))}
                for hs in HALF_SPREADS for k in K_GRID}
        for k in K_GRID:  # fee sensitivity on the fresh rows (5% rate = the high tier; most markets pay 1%)
            grid[f"hs0.005_k{k}"]["test_fee5"] = pnl_summary(R, models[name], test, k, 0.005, fee_rate=0.05)
            grid[f"hs0.005_k{k}"]["fresh_all_fee5"] = pnl_summary(R, models[name], is_fresh, k, 0.005, fee_rate=0.05)
        best_k = max(K_GRID, key=lambda k: _better(grid[f"hs0.005_k{k}"]["train"]))
        rep["pnl"][name] = {"grid": grid, "k_chosen_on_train": best_k}
    # sizing: belief.SHRINK_LAMBDA vs realised mean log growth per bet (live model, k = 0, app spread)
    rep["lambda"] = {}
    for lam_ in (0.1, 0.2, 0.3, 0.5, 0.75, 1.0):
        rec = {}
        for s, m in (("train", train), ("test", test)):
            side, _, stake, pnl, _ = edge_bets(R, q_live, m, 0.0, 0.005, lam_)
            b = side != 0
            rec[s] = {"sum_log_growth": float(np.sum(np.log1p(pnl[b]))), "mean_stake": float(stake[b].mean())}
        rep["lambda"][lam_] = rec

    # 3) where is the edge: side-of-book flat ROI per cell, candidate on TRAIN (CI lower > 0), read on TEST
    rep["cells"] = {}
    for by in (("pb", "h"), ("pb", "cat"), ("pb", "vt")):
        tr_c = {tuple(r[c] for c in by): r for r in cell_returns(R, train, 0.005, by)}
        te_c = {tuple(r[c] for c in by): r for r in cell_returns(R, test, 0.005, by, min_events=10)}
        rows = []
        for key, r in tr_c.items():
            for side in ("yes", "no"):
                if r[side] is None or r[side][1] <= 0:
                    continue
                rows.append({**dict(zip(by, key)), "side": side, "train": r[side], "train_events": r["events"],
                             "test": te_c.get(key, {}).get(side), "test_events": te_c.get(key, {}).get("events")})
        rep["cells"]["_".join(by)] = rows
    rep["cells"]["all_pb_h_test"] = cell_returns(R, test, 0.005, ("pb", "h"), min_events=10)
    # persistent = candidate on TRAIN (flat ROI CI > 0) that is also CI > 0 on TEST; lifetime-volume cells excluded
    rep["persistent_edges"] = [r for k in ("pb_h", "pb_cat") for r in rep["cells"][k]
                               if r["test"] is not None and r["test"][1] > 0]
    rep["boost_check"] = {"live_test": boost_check(R, q_live, test, 0.005),
                          "live_fresh_all": boost_check(R, q_live, is_fresh, 0.005),
                          "refit_test": boost_check(R, q_refit, test, 0.005)}

    # near-certain carry (yield_ideas): favourite side, ask 85-98.5c, 1-30 days, net of half spread + exec cost
    cf, _, ct, _ = split(RC)
    cmodels = {"live": apply_cells(RC, pack.get("calibration")), "refit": apply_cells(RC, section_of(cells_tr))}
    rep["carry"] = carry_report(RC, cmodels, {"fresh_all": cf, "test": ct, "old": ~cf})

    # 4) decision (fixed before reading TEST): ship the refit when on TEST its log loss beats the live pack with the
    # clustered CI of the difference below zero AND its edge rule (k chosen on TRAIN, app spread) earns >= the live one.
    d = rep["scores"]["test"]["refit_minus_live"]
    kr, kl = rep["pnl"]["refit"]["k_chosen_on_train"], rep["pnl"]["live"]["k_chosen_on_train"]
    roi_r = (rep["pnl"]["refit"]["grid"][f"hs0.005_k{kr}"]["test"].get("kelly_roi") or [-9.0])[0]
    roi_l = (rep["pnl"]["live"]["grid"][f"hs0.005_k{kl}"]["test"].get("kelly_roi") or [-9.0])[0]
    ship = bool(d[2] < 0 and roi_r >= roi_l)
    # identity rule (no fitting involved, so no selection on TEST): when the live cells are worse than the raw price
    # on the never-seen fresh markets (CI above zero) and not better on TEST, the raw price is the honest fair value
    live_fresh = rep["scores"]["fresh_all"]["live"]["gain_vs_raw"]
    live_test = rep["scores"]["test"]["live"]["gain_vs_raw"]
    identity = bool(not ship and live_fresh[1] > 0 and live_test[0] > 0)
    rep["decision"] = {"refit_minus_live_test_logloss": d, "refit_test_kelly_roi": roi_r,
                       "live_test_kelly_roi": roi_l, "ship_refit": ship, "penalties": lam,
                       "live_minus_raw_fresh": live_fresh, "live_minus_raw_test": live_test,
                       "ship_identity": identity}
    if not ship and not identity:
        return rep, None
    if ship:
        log("refit won out of sample: refitting on ALL rows (same penalties) for the pack")
        cells_all, _ = fit_cells(R, np.ones(len(R["p"]), bool), lam["lam_h"], lam["lam_c"])
    else:
        log("live cells lose to the raw price on unseen markets: shipping identity (no cells)")
        cells_all = {}
    meta = {"script": "scripts/fit_calibration.py", "fitted_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "choice": "refit" if ship else "identity",
            "data": "Polymarket resolved binary markets, volume >= $10k, no sports / crypto price ladders",
            "rows": rep["data"]["rows"], "events": rep["data"]["events"],
            "close_range": [rep["data"]["old_close_range"][0], rep["data"]["fresh_close_range"][1]],
            "oos": {"test_from": rep["data"]["fresh_cut"], "test_rows": rep["data"]["test_rows"],
                    "logloss_refit_minus_live": [round(x, 5) for x in d],
                    "logloss_refit_minus_raw": [round(x, 5) for x in rep["scores"]["test"]["refit"]["gain_vs_raw"]],
                    "logloss_live_minus_raw_fresh": [round(x, 5) for x in live_fresh],
                    "logloss_live_minus_raw_test": [round(x, 5) for x in live_test],
                    "edge_rule_kelly_roi_refit": round(roi_r, 4), "edge_rule_kelly_roi_live": round(roi_l, 4),
                    "near_certain_carry_live_fresh_return_per_bet": [
                        round(x, 4) for x in rep["carry"]["fresh_all"]["live"]["conf1"].get("return", [])]},
            "penalties": lam,
            "persistent_edges": [{k: (v if not isinstance(v, list) else [round(x, 4) for x in v]) for k, v in r.items()}
                                 for r in rep["persistent_edges"]]}
    return rep, section_of(cells_all, meta)
