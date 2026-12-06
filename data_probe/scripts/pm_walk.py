"""Walk Gamma /markets/keyset (closed=true, ascending id) and keep compact rows, stop at a creation date.

Usage: python -I pm_walk.py 2026-01-01
"""
import gzip
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW, client, get_json  # noqa: E402

GAMMA = "https://gamma-api.polymarket.com"
stop = sys.argv[1] if len(sys.argv) > 1 else "2026-01-01"
out = RAW / "polymarket" / "closed_walk.jsonl.gz"
out.parent.mkdir(parents=True, exist_ok=True)
c = client()
cursor = None
n = pages = 0
t = time.time()
with gzip.open(out, "wt", encoding="utf-8") as f:
    while True:
        params = {"closed": "true", "limit": 100}
        if cursor:
            params["after_cursor"] = cursor
        d = get_json(c, f"{GAMMA}/markets/keyset", params, sleep=0.04)
        if not isinstance(d, dict) or "markets" not in d:
            print("stop: bad response", str(d)[:200])
            break
        ms = d["markets"]
        for m in ms:
            ev = (m.get("events") or [{}])[0]
            toks = m.get("clobTokenIds")
            f.write(json.dumps({
                "id": m.get("id"), "q": m.get("question"), "created": m.get("createdAt"), "end": m.get("endDate"),
                "closedTime": m.get("closedTime"), "vol": m.get("volumeNum"), "volClob": m.get("volumeClob"),
                "outcomes": m.get("outcomes"), "prices": m.get("outcomePrices"), "toks": toks,
                "negRisk": m.get("negRisk"), "cat": m.get("category"), "ev": ev.get("slug"), "evid": ev.get("id"),
                "uma": m.get("umaResolutionStatuses"), "updated": m.get("updatedAt"), "cond": m.get("conditionId"),
                "obook": m.get("enableOrderBook"), "mm": m.get("marketMakerAddress"),
            }) + "\n")
        n += len(ms)
        pages += 1
        cursor = d.get("next_cursor")
        last = ms[-1].get("createdAt", "") if ms else ""
        if pages % 100 == 0:
            print(pages, n, ms[-1].get("id") if ms else None, last, f"{time.time()-t:.0f}s", flush=True)
        if not cursor or not ms or (last and last >= stop):
            break
print("done", pages, n, f"{time.time()-t:.0f}s")
