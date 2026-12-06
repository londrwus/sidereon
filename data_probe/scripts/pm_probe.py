"""Polymarket probe: (1) random-id census of Gamma markets, (2) prices-history availability on resolved markets.

Usage: python -I pm_probe.py census N   |   python -I pm_probe.py history
"""
import json
import random
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import client, dump, get_json, load  # noqa: E402

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
MAX_ID = 7_630_000

SPORTS = re.compile(r"\b(vs\.?|v\.|win the|O/U|over/under|spread|exact score|FC|NBA|NFL|MLB|NHL|UFC|match|game \d|map \d|"
                    r"set \d|halftime|both teams|goals?|points?|rebounds|assists|touchdown|innings?|Premier League|LoL|CS2|Dota|Valorant)\b", re.I)
CRYPTO_SHORT = re.compile(r"(up or down|above .* on [A-Z][a-z]+ \d|price of (bitcoin|ethereum|solana|xrp)|"
                          r"(bitcoin|ethereum|solana|xrp|btc|eth|sol|doge|bnb).*(\d{1,2}(:\d\d)?\s?(am|pm)|reach|dip|between))", re.I)


def classify(q: str) -> str:
    if CRYPTO_SHORT.search(q):
        return "crypto_price"
    if SPORTS.search(q):
        return "sports"
    return "other"


def parse_ts(s):
    if not s:
        return None
    s = s.replace(" ", "T").replace("+00", "+00:00") if s.endswith("+00") else s.replace(" ", "T")
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def resolution(m):
    try:
        prices = [float(p) for p in json.loads(m.get("outcomePrices") or "[]")]
    except (ValueError, TypeError):
        return "unparseable"
    if not prices:
        return "missing"
    if max(prices) >= 0.99:
        return "decisive"
    if all(abs(p - 0.5) < 0.01 for p in prices):
        return "50-50"
    if all(p == 0 for p in prices):
        return "zeros"
    return "fractional"


def census(n: int):
    rng = random.Random(42)
    ids = sorted(rng.sample(range(1, MAX_ID), n))
    c = client()
    out = []
    for i in range(0, len(ids), 60):
        chunk = ids[i:i + 60]
        params = [("closed", "any"), ("limit", "100")] + [("id", str(x)) for x in chunk]
        d = get_json(c, f"{GAMMA}/markets", params=params, sleep=0.05)
        if isinstance(d, list):
            for m in d:
                ev = (m.get("events") or [{}])[0]
                out.append({k: m.get(k) for k in ("id", "question", "createdAt", "endDate", "closedTime", "closed", "active",
                                                  "volumeNum", "outcomes", "outcomePrices", "clobTokenIds", "category",
                                                  "umaResolutionStatuses", "negRisk", "conditionId", "slug", "archived",
                                                  "enableOrderBook", "updatedAt")}
                           | {"event_slug": ev.get("slug"), "event_title": ev.get("title"), "series": ev.get("seriesSlug")})
        else:
            print("err", d)
    dump("polymarket/census_sample.json", {"n_ids": n, "max_id": MAX_ID, "found": out})
    report_census(out, n)


def report_census(out, n):
    print(f"sampled {n} ids, found {len(out)} ({len(out)/n:.1%})  -> est. total markets ~{len(out)/n*MAX_ID:,.0f}")
    closed = [m for m in out if m["closed"]]
    print(f"closed {len(closed)} ({len(closed)/max(1,len(out)):.1%})")
    by_year = Counter((m["createdAt"] or "????")[:4] for m in closed)
    print("closed by created year:", dict(sorted(by_year.items())))
    cls = Counter(classify(m["question"] or "") for m in closed)
    print("class:", dict(cls))
    res = Counter(resolution(m) for m in closed)
    print("resolution:", dict(res))
    vol = [m["volumeNum"] or 0 for m in closed]
    for thr in (0, 1, 1_000, 10_000, 100_000):
        k = sum(v > thr for v in vol)
        print(f"  volume > {thr:>7}: {k} ({k/max(1,len(closed)):.1%}) -> est {k/n*MAX_ID:,.0f}")
    ny = Counter(len(json.loads(m["outcomes"] or "[]")) for m in closed)
    print("n outcomes:", dict(ny))
    oth = [m for m in closed if classify(m["question"] or "") == "other" and (m["volumeNum"] or 0) > 1000]
    print(f"'other' class with volume>1k: {len(oth)} -> est {len(oth)/n*MAX_ID:,.0f}")
    for m in oth[:25]:
        print("   ", m["createdAt"][:10], int(m["volumeNum"] or 0), m["question"][:90])


def pick_history_sample(per_cell=10):
    import gzip
    from common import RAW
    out = load("polymarket/census_sample.json")["found"]
    for r in (json.loads(l) for l in gzip.open(RAW / "polymarket" / "closed_walk.jsonl.gz", "rt", encoding="utf-8")):
        out.append({"id": r["id"], "question": r["q"], "createdAt": r["created"], "endDate": r["end"], "closedTime": r["closedTime"],
                    "closed": True, "volumeNum": r["vol"], "outcomePrices": r["prices"], "clobTokenIds": r["toks"]})
    rng = random.Random(7)
    cells = defaultdict(list)
    seen = set()
    for m in out:
        if not m["closed"] or not m.get("clobTokenIds") or m["id"] in seen:
            continue
        seen.add(m["id"])
        y = (m["createdAt"] or "")[:4]
        v = m["volumeNum"] or 0
        vb = "v>=10k" if v >= 10_000 else ("1k-10k" if v >= 1000 else "<1k")
        c = classify(m["question"] or "")
        cells[(y, "other" if c == "other" else "sport/crypto", vb)].append(m)
    sample = []
    for k, ms in sorted(cells.items()):
        rng.shuffle(ms)
        sample += ms[:per_cell if k[1] == "other" else per_cell // 2]
    return sample


def series_stats(hist, t0, t1):
    if not hist:
        return {"n": 0}
    ts = [h["t"] for h in hist]
    ps = [h["p"] for h in hist]
    gaps = [(b - a) / 86400 for a, b in zip(ts, ts[1:])]
    days = len({int(t // 86400) for t in ts})
    life_days = max(1, (t1 - t0) / 86400) if t0 and t1 else None
    flat_runs = 0
    run = 1
    for a, b in zip(ps, ps[1:]):
        run = run + 1 if a == b else 1
        flat_runs = max(flat_runs, run)
    return {"n": len(hist), "first": ts[0], "last": ts[-1], "max_gap_d": round(max(gaps), 2) if gaps else 0,
            "days_with_obs": days, "life_days": round(life_days, 2) if life_days else None,
            "oob": sum(1 for p in ps if p < 0 or p > 1), "last_p": ps[-1], "max_flat_run": flat_runs,
            "monotone_ts": all(b > a for a, b in zip(ts, ts[1:]))}


def history():
    sample = pick_history_sample()
    print("history sample size", len(sample))
    c = client()
    rows = []
    for i, m in enumerate(sample):
        tok = json.loads(m["clobTokenIds"])[0]
        t0 = parse_ts(m["createdAt"])
        t1 = parse_ts(m["closedTime"]) or parse_ts(m["endDate"])
        t0s = int(t0.timestamp()) if t0 else None
        t1s = int(t1.timestamp()) if t1 else None
        r = {"id": m["id"], "year": (m["createdAt"] or "")[:4], "cls": classify(m["question"] or ""),
             "vol": m["volumeNum"], "q": m["question"][:100], "res": resolution(m), "outcomePrices": m["outcomePrices"],
             "t0": t0s, "t1": t1s}
        d = get_json(c, f"{CLOB}/prices-history", {"market": tok, "interval": "max", "fidelity": 1440}, sleep=0.03)
        r["max_1440"] = series_stats(d.get("history", []) if isinstance(d, dict) else [], t0s, t1s)
        d = get_json(c, f"{CLOB}/prices-history", {"market": tok, "interval": "max", "fidelity": 60}, sleep=0.03)
        r["max_60"] = series_stats(d.get("history", []) if isinstance(d, dict) else [], t0s, t1s)
        if t0s and t1s:
            d = get_json(c, f"{CLOB}/prices-history", {"market": tok, "startTs": t0s, "endTs": t1s, "fidelity": 60},
                         sleep=0.03)
            r["range_60"] = series_stats(d.get("history", []) if isinstance(d, dict) else [], t0s, t1s)
            if isinstance(d, dict) and "error" in d:
                r["range_60_err"] = str(d)[:200]
            if isinstance(d, dict) and "_status" in d:
                r["range_60_err"] = str(d)[:200]
            d = get_json(c, f"{CLOB}/prices-history", {"market": tok, "startTs": t0s, "endTs": t1s, "fidelity": 1440},
                         sleep=0.03)
            r["range_1440"] = series_stats(d.get("history", []) if isinstance(d, dict) else [], t0s, t1s)
        rows.append(r)
        if i % 25 == 0:
            print(i, r["year"], r["cls"], r["max_1440"].get("n"), r["max_60"].get("n"), r.get("range_60", {}).get("n"))
    dump("polymarket/history_probe.json", rows)
    report_history(rows)


def report_history(rows):
    cells = defaultdict(list)
    for r in rows:
        vb = "v>=10k" if (r["vol"] or 0) >= 10_000 else ("1k-10k" if (r["vol"] or 0) >= 1000 else "<1k")
        cells[(r["year"], vb)].append(r)
    print(f"{'year':5} {'vol':7} {'n':>3} | nonempty: max/1440 max/60 range/60 range/1440 | med pts r60 | med cover r60")
    for k in sorted(cells):
        rs = cells[k]
        ne = lambda key: sum(1 for r in rs if r.get(key, {}).get("n", 0) > 0)  # noqa: E731
        pts = [r["range_60"]["n"] for r in rs if r.get("range_60", {}).get("n", 0) > 0]
        cov = [r["range_60"]["days_with_obs"] / max(1, r["range_60"]["life_days"]) for r in rs
               if r.get("range_60", {}).get("n", 0) > 0 and r["range_60"].get("life_days")]
        print(f"{k[0]:5} {k[1]:7} {len(rs):3} | {ne('max_1440'):3} {ne('max_60'):3} {ne('range_60'):3} {ne('range_1440'):3} |"
              f" {statistics.median(pts) if pts else 0:6} | {statistics.median(cov) if cov else 0:.2f}")
    errs = Counter(r.get("range_60_err", "")[:80] for r in rows if r.get("range_60_err"))
    print("range errors:", errs.most_common(5))
    # last price vs resolution
    agree = tot = 0
    for r in rows:
        h = r.get("range_60") or r.get("max_60")
        if h and h.get("n") and r["res"] == "decisive":
            prices = [float(p) for p in json.loads(r["outcomePrices"])]
            tot += 1
            agree += (h["last_p"] > 0.5) == (prices[0] > 0.5)
    print(f"last hourly price side agrees with resolution: {agree}/{tot}")
    oob = sum(r.get(k, {}).get("oob", 0) for r in rows for k in ("max_60", "range_60"))
    print("out-of-[0,1] points:", oob)


if __name__ == "__main__":
    if sys.argv[1] == "census":
        census(int(sys.argv[2]))
    elif sys.argv[1] == "report":
        report_census(load("polymarket/census_sample.json")["found"], load("polymarket/census_sample.json")["n_ids"])
    elif sys.argv[1] == "history":
        history()
    elif sys.argv[1] == "hreport":
        report_history(load("polymarket/history_probe.json"))
