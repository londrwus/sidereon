"""Long-lived Polymarket markets: daily (interval=max, fidelity=1440) vs chunked hourly (<=14d windows) coverage."""
import gzip, json, random, statistics, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW, client, dump, get_json
from pm_probe import classify, parse_ts, series_stats
CLOB = "https://clob.polymarket.com"
rows = []
for l in gzip.open(RAW / "polymarket" / "closed_walk.jsonl.gz", "rt", encoding="utf-8"):
    r = json.loads(l)
    if r["created"][:4] not in ("2023", "2024", "2025") or (r["vol"] or 0) < 10000 or not r["toks"] or classify(r["q"] or "") != "other":
        continue
    t0, t1 = parse_ts(r["created"]), parse_ts(r["closedTime"]) or parse_ts(r["end"])
    if t0 and t1 and (t1 - t0).days >= 45:
        rows.append((r, int(t0.timestamp()), int(t1.timestamp())))
print("eligible long-lived (>=45d) other-class vol>=10k markets 2023-2025:", len(rows), flush=True)
rng = random.Random(9)
by = {}
for x in rows:
    by.setdefault(x[0]["created"][:4], []).append(x)
sample = []
for y, xs in sorted(by.items()):
    rng.shuffle(xs); sample += xs[:25]
c = client()
out = []
for r, t0, t1 in sample:
    tok = json.loads(r["toks"])[0]
    d = get_json(c, f"{CLOB}/prices-history", {"market": tok, "interval": "max", "fidelity": 1440}, sleep=0.03)
    daily = d.get("history", []) if isinstance(d, dict) else []
    hourly = []
    s = t0
    while s < t1:
        e = min(t1, s + 14 * 86400)
        d = get_json(c, f"{CLOB}/prices-history", {"market": tok, "startTs": s, "endTs": e, "fidelity": 60}, sleep=0.03)
        hourly += d.get("history", []) if isinstance(d, dict) else []
        s = e
    hs = series_stats(hourly, t0, t1); ds = series_stats(daily, t0, t1)
    out.append({"year": r["created"][:4], "q": r["q"][:80], "life": round((t1 - t0) / 86400), "daily": ds, "hourly": hs,
                "prices": r["prices"], "dup_ts": len(hourly) - len({h["t"] for h in hourly})})
dump("polymarket/long_probe.json", out)
for y in ("2023", "2024", "2025"):
    o = [x for x in out if x["year"] == y]
    dn = [x for x in o if x["daily"]["n"]]; hn = [x for x in o if x["hourly"]["n"]]
    print(y, "n", len(o), "| daily nonempty", len(dn), "med pts", statistics.median([x["daily"]["n"] for x in dn]) if dn else 0,
          "med cover", round(statistics.median([x["daily"]["days_with_obs"] / x["life"] for x in dn]), 2) if dn else 0,
          "p90 max gap d", sorted(x["daily"]["max_gap_d"] for x in dn)[int(len(dn) * .9)] if dn else None,
          "| hourly nonempty", len(hn), "med pts", statistics.median([x["hourly"]["n"] for x in hn]) if hn else 0,
          "med day-cover", round(statistics.median([x["hourly"]["days_with_obs"] / x["life"] for x in hn]), 2) if hn else 0,
          "med pts/day", round(statistics.median([x["hourly"]["n"] / x["life"] for x in hn]), 1) if hn else 0)
print("dup timestamps in chunked hourly:", sum(x["dup_ts"] for x in out), " oob:", sum(x["hourly"].get("oob", 0) + x["daily"].get("oob", 0) for x in out))
print("median life days", statistics.median(x["life"] for x in out))
