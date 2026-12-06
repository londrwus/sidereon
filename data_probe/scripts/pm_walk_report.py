"""Summarise the closed-market walk (closed_walk.jsonl.gz)."""
import gzip, json, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW
from pm_probe import classify

rows = [json.loads(l) for l in gzip.open(RAW / "polymarket" / "closed_walk.jsonl.gz", "rt", encoding="utf-8")]
rows = [r for r in rows if (r["created"] or "") < "2026-01-01"]
print("closed markets created before 2026:", len(rows))
def res(r):
    try: p = [float(x) for x in json.loads(r["prices"] or "[]")]
    except Exception: return "unparseable"
    if not p: return "missing"
    if max(p) >= 0.99: return "decisive"
    if all(abs(x-0.5) < 0.01 for x in p): return "50-50"
    if all(x == 0 for x in p): return "zeros"
    return "fractional"
def vb(v):
    v = v or 0
    return ">=100k" if v >= 1e5 else ">=10k" if v >= 1e4 else ">=1k" if v >= 1e3 else ">0" if v > 0 else "0"
print("by year:", sorted(Counter(r["created"][:4] for r in rows).items()))
print("resolution:", Counter(res(r) for r in rows).most_common())
print("resolution by year:")
for y in ("2020","2021","2022","2023","2024","2025"):
    print("  ", y, Counter(res(r) for r in rows if r["created"][:4]==y).most_common())
print("n outcomes:", Counter(len(json.loads(r["outcomes"] or "[]")) for r in rows).most_common(5))
print("orderbook enabled:", Counter(r.get("obook") for r in rows).most_common())
print("has clob tokens:", sum(1 for r in rows if r.get("toks")))
print("negRisk:", Counter(r.get("negRisk") for r in rows).most_common())
cls = Counter(classify(r["q"] or "") for r in rows); print("class:", cls)
tab = Counter((r["created"][:4], vb(r["vol"])) for r in rows)
print("year x volume bucket:")
for y in ("2020","2021","2022","2023","2024","2025"):
    print("  ", y, {b: tab[(y,b)] for b in ("0",">0",">=1k",">=10k",">=100k")})
nonsc = [r for r in rows if classify(r["q"] or "") == "other"]
print("non-sports non-crypto-price with vol>=10k:", sum(1 for r in nonsc if (r["vol"] or 0) >= 1e4), " >=1k:", sum(1 for r in nonsc if (r["vol"] or 0) >= 1e3))
print("events:", len({r["ev"] for r in rows}), " markets in events with >1 market:", sum(c for c in Counter(r["ev"] for r in rows).values() if c > 1))
# multi-outcome sum check: negRisk events, sum of final YES prices
from collections import defaultdict
ev = defaultdict(list)
for r in rows:
    if r.get("negRisk"):
        try: ev[r["ev"]].append(float(json.loads(r["prices"])[0]))
        except Exception: pass
sums = [sum(v) for v in ev.values() if len(v) > 1]
import statistics
print("negRisk events:", len(sums), "final YES-sum ==1 (+-0.02):", sum(1 for s in sums if abs(s-1) < 0.02), " 0:", sum(1 for s in sums if s < 0.02), " >1.02:", sum(1 for s in sums if s > 1.02))
# question edits: updatedAt long after close
late = 0
from datetime import datetime
for r in rows:
    try:
        u = datetime.fromisoformat(r["updated"].replace("Z","+00:00")); c = r["closedTime"]
        if c:
            c = datetime.fromisoformat(c.replace(" ","T").replace("+00","+00:00"))
            if (u - c).days > 30: late += 1
    except Exception: pass
print("updatedAt > 30 days after closedTime:", late)
