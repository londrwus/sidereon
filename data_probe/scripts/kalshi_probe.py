"""Kalshi probe: series-sample census of settled markets + candlestick coverage.

Usage: python -I kalshi_probe.py census   |   python -I kalshi_probe.py candles   |   report
"""
import json
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import client, dump, get_json, load  # noqa: E402

B = "https://api.elections.kalshi.com/trade-api/v2"
CUTOFF = "2026-10-07T00:00:00Z"
KEY_SERIES = ["KXFED", "FED", "KXCPI", "CPI", "KXCPIYOY", "KXGDP", "GDP", "KXPAYROLLS", "KXU3", "KXRECSSNBER", "INX", "KXINX",
              "NASDAQ100", "KXNASDAQ100", "KXBTCD", "KXETHD", "KXFEDDECISION", "KXPRES", "PRES", "KXGOVSHUT", "KXTARIFF",
              "KXWTI", "KXGOLDD", "KXHIGHNY", "KXMORTGAGE", "KXJOBLESS", "KXEURUSD"]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def all_markets(c, series):
    out = []
    for path, extra in (("/historical/markets", {}), ("/markets", {"status": "settled"})):
        cursor = None
        for _ in range(30):  # <= 30k markets per series per endpoint
            p = {"series_ticker": series, "limit": 1000} | extra
            if cursor:
                p["cursor"] = cursor
            d = get_json(c, B + path, p, sleep=0.08)
            if not isinstance(d, dict) or "markets" not in d:
                break
            for m in d["markets"]:
                m["_src"] = "hist" if path.startswith("/historical") else "live"
            out += d["markets"]
            cursor = d.get("cursor")
            if not cursor or not d["markets"]:
                break
    return out


def census():
    series = load("kalshi_series.json")["series"]
    rng = random.Random(3)
    by_cat = defaultdict(list)
    for s in series:
        by_cat[s.get("category") or "?"].append(s)
    picked = {s["ticker"]: s for s in series if s["ticker"] in KEY_SERIES}
    for cat, ss in by_cat.items():
        rng.shuffle(ss)
        k = 12 if cat in ("Sports", "Entertainment", "Elections", "Politics") else 18
        for s in ss[:k]:
            picked[s["ticker"]] = s
    print("series picked", len(picked))
    c = client()
    rows = []
    for i, (tk, s) in enumerate(picked.items()):
        ms = all_markets(c, tk)
        compact = [{k: m.get(k) for k in ("ticker", "event_ticker", "open_time", "close_time", "settlement_ts", "result",
                                          "status", "volume_fp", "market_type", "last_price_dollars", "settlement_value_dollars",
                                          "_src", "yes_sub_title", "strike_type")} for m in ms]
        rows.append({"series": tk, "category": s.get("category"), "frequency": s.get("frequency"),
                     "key": tk in KEY_SERIES, "markets": compact})
        if i % 20 == 0:
            print(i, tk, s.get("category"), len(ms), flush=True)
    dump("kalshi/census.json", {"n_series_total": len(series), "cat_counts": Counter(s.get("category") for s in series),
                                "rows": rows})
    report()


def report():
    d = load("kalshi/census.json")
    rows = d["rows"]
    cat_total = d["cat_counts"]
    sampled = Counter(r["category"] for r in rows if not r["key"])
    per_cat = defaultdict(list)
    for r in rows:
        if not r["key"]:
            per_cat[r["category"]].append(r)
    grand = grand_vol = 0
    print(f"{'category':24} {'series':>6} {'smpl':>4} {'mkts/ser':>9} {'%vol>0':>7} {'est mkts':>10} {'est vol>0':>10}")
    for cat, rs in sorted(per_cat.items(), key=lambda x: -cat_total.get(x[0], 0)):
        n = [len(r["markets"]) for r in rs]
        nv = [sum(1 for m in r["markets"] if float(m["volume_fp"] or 0) > 0) for r in rs]
        mean = statistics.mean(n)
        est = mean * cat_total.get(cat, 0)
        estv = statistics.mean(nv) * cat_total.get(cat, 0)
        grand += est
        grand_vol += estv
        print(f"{cat:24} {cat_total.get(cat,0):6} {len(rs):4} {mean:9.1f} {sum(nv)/max(1,sum(n)):7.1%} {est:10,.0f} {estv:10,.0f}")
    print(f"TOTAL est settled markets (non-MVE series) ~{grand:,.0f}; with volume>0 ~{grand_vol:,.0f}")
    allm = [m for r in rows for m in r["markets"]]
    print("results:", Counter(m["result"] for m in allm).most_common())
    print("status:", Counter(m["status"] for m in allm).most_common())
    print("close year:", sorted(Counter((m["close_time"] or "")[:4] for m in allm).items()))
    print("src:", Counter(m["_src"] for m in allm))
    for r in rows:
        if r["key"]:
            yrs = Counter((m["close_time"] or "")[:4] for m in r["markets"])
            print(f"  key {r['series']:14} {len(r['markets']):6} markets, events {len({m['event_ticker'] for m in r['markets']}):4}, years {dict(sorted(yrs.items()))}")


def candle_stats(cs, t0, t1):
    pts = []
    for cd in cs:
        bid = cd.get("yes_bid", {}).get("close")
        ask = cd.get("yes_ask", {}).get("close")
        pr = (cd.get("price") or {}).get("close")
        pts.append((cd["end_period_ts"], bid, ask, pr, float(cd.get("volume") or cd.get("volume_fp") or 0)))
    if not pts:
        return {"n": 0}
    t = [p[0] for p in pts]
    gaps = [(b - a) / 86400 for a, b in zip(t, t[1:])]
    life = max(1, (t1 - t0) / 86400)
    traded = sum(1 for p in pts if p[3] is not None)
    mids = []
    for p in pts:
        if p[1] is not None and p[2] is not None:
            mids.append((float(p[1]) + float(p[2])) / 2)
    wide = sum(1 for p in pts if p[1] is not None and p[2] is not None and float(p[2]) - float(p[1]) >= 0.5)
    return {"n": len(pts), "life_days": round(life, 1), "max_gap_d": round(max(gaps), 1) if gaps else 0,
            "cover": round(len({x // 86400 for x in t}) / life, 3), "with_trade": traded, "wide_spread": wide,
            "last_mid": mids[-1] if mids else None, "last_price": next((p[3] for p in reversed(pts) if p[3] is not None), None)}


def candles():
    d = load("kalshi/census.json")
    rng = random.Random(11)
    pool = []
    for r in d["rows"]:
        ms = [m for m in r["markets"] if float(m["volume_fp"] or 0) > 0 and m["result"] in ("yes", "no")]
        rng.shuffle(ms)
        pool += [(r["series"], r["category"], m) for m in ms[:4]]
    rng.shuffle(pool)
    pool = pool[:120]
    c = client()
    out = []
    for i, (ser, cat, m) in enumerate(pool):
        t0, t1 = int(ts(m["open_time"])), int(ts(m["close_time"]))
        hist = m["_src"] == "hist"
        url = (f"{B}/historical/markets/{m['ticker']}/candlesticks" if hist
               else f"{B}/series/{ser}/markets/{m['ticker']}/candlesticks")
        row = {"series": ser, "cat": cat, "ticker": m["ticker"], "src": m["_src"], "result": m["result"],
               "vol": float(m["volume_fp"] or 0), "year": m["close_time"][:4]}
        for per in (1440, 60):
            # API caps the number of candles per request (5000): chunk hourly requests
            cs = []
            step = 4900 * per * 60
            s = t0
            while s < t1:
                e = min(t1, s + step)
                r = get_json(c, url, {"start_ts": s, "end_ts": e, "period_interval": per}, sleep=0.08)
                if isinstance(r, dict) and "candlesticks" in r:
                    cs += r["candlesticks"]
                else:
                    row[f"err{per}"] = str(r)[:150]
                    break
                s = e
            row[f"c{per}"] = candle_stats(cs, t0, t1)
        out.append(row)
        if i % 40 == 0:
            print(i, ser, row["c1440"].get("n"), row["c60"].get("n"), flush=True)
    dump("kalshi/candles.json", out)
    creport()


def creport():
    out = load("kalshi/candles.json")
    print("n markets", len(out))
    for per in ("c1440", "c60"):
        ne = [r for r in out if r[per].get("n", 0) > 0]
        print(per, "nonempty", len(ne), "/", len(out), "errors", Counter(r.get("err" + per[1:], "")[:60] for r in out if r.get("err" + per[1:])))
        if ne:
            print("   median cover", statistics.median(r[per]["cover"] for r in ne), "median n", statistics.median(r[per]["n"] for r in ne),
                  "median max gap d", statistics.median(r[per]["max_gap_d"] for r in ne),
                  "share candles w/ trade", round(sum(r[per]["with_trade"] for r in ne) / sum(r[per]["n"] for r in ne), 3),
                  "share wide spread >=0.5", round(sum(r[per]["wide_spread"] for r in ne) / sum(r[per]["n"] for r in ne), 3))
    by = defaultdict(list)
    for r in out:
        by[(r["year"], r["src"])].append(r)
    for k in sorted(by):
        rs = by[k]
        print("  ", k, len(rs), "nonempty daily", sum(1 for r in rs if r["c1440"].get("n")), "hourly", sum(1 for r in rs if r["c60"].get("n")))
    agree = tot = 0
    for r in out:
        lp = r["c60"].get("last_mid") or r["c1440"].get("last_mid")
        if lp is not None:
            tot += 1
            agree += (lp > 0.5) == (r["result"] == "yes")
    print(f"last mid on resolved side: {agree}/{tot}")


if __name__ == "__main__":
    {"census": census, "report": report, "candles": candles, "creport": creport}[sys.argv[1]]()
