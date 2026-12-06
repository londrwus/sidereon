"""Manifold probe: walk /v0/markets (all, compact), then bets-based probability series for resolved sample.

Usage: python -I manifold_probe.py walk | report | bets
"""
import gzip
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RAW, client, dump, get_json, load  # noqa: E402

API = "https://api.manifold.markets/v0"
OUT = RAW / "manifold" / "markets.jsonl.gz"


def walk():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    c = client(60)
    before = None
    n = 0
    with gzip.open(OUT, "wt", encoding="utf-8") as f:
        while True:
            p = {"limit": 1000}
            if before:
                p["before"] = before
            d = get_json(c, f"{API}/markets", p, sleep=0.2)
            if not isinstance(d, list) or not d:
                print("stop", str(d)[:200])
                break
            for m in d:
                f.write(json.dumps({k: m.get(k) for k in (
                    "id", "createdTime", "closeTime", "resolutionTime", "question", "outcomeType", "mechanism", "isResolved",
                    "resolution", "resolutionProbability", "probability", "volume", "uniqueBettorCount", "lastBetTime",
                    "token", "slug")}) + "\n")
            n += len(d)
            before = d[-1]["id"]
            if (n // 1000) % 25 == 0:
                print(n, datetime.fromtimestamp(d[-1]["createdTime"] / 1000, timezone.utc).date(), flush=True)
            if len(d) < 1000:
                break
    print("done", n)


def rows():
    with gzip.open(OUT, "rt", encoding="utf-8") as f:
        return [json.loads(x) for x in f]


def report():
    ms = rows()
    print("total markets", len(ms))
    print("token:", Counter(m.get("token") for m in ms).most_common())
    print("types:", Counter(m["outcomeType"] for m in ms).most_common(8))
    res = [m for m in ms if m["isResolved"]]
    print("resolved", len(res))
    b = [m for m in res if m["outcomeType"] == "BINARY"]
    print("resolved BINARY", len(b), "resolution:", Counter(m["resolution"] for m in b).most_common())
    yrs = Counter(datetime.fromtimestamp(m["createdTime"] / 1000, timezone.utc).year for m in b)
    print("resolved binary by created year", sorted(yrs.items()))
    for thr in (1, 5, 10, 20, 50):
        print(f"  resolved binary YES/NO with >= {thr} bettors:",
              sum(1 for m in b if m["resolution"] in ("YES", "NO") and (m.get("uniqueBettorCount") or 0) >= thr))
    mana = [m for m in b if m.get("token") in (None, "MANA")]
    cash = [m for m in b if m.get("token") == "CASH"]
    print("mana", len(mana), "cash(sweepcash)", len(cash))


def bets():
    ms = [m for m in rows() if m["isResolved"] and m["outcomeType"] == "BINARY" and m["resolution"] in ("YES", "NO", "MKT", "CANCEL")
          and (m.get("uniqueBettorCount") or 0) >= 10]
    rng = random.Random(5)
    rng.shuffle(ms)
    ms = ms[:220]
    c = client(60)
    out = []
    for i, m in enumerate(ms):
        allb = []
        before = None
        for _ in range(10):
            p = {"contractId": m["id"], "limit": 1000}
            if before:
                p["before"] = before
            d = get_json(c, f"{API}/bets", p, sleep=0.15)
            if not isinstance(d, list) or not d:
                break
            allb += d
            before = d[-1]["id"]
            if len(d) < 1000:
                break
        allb = [x for x in allb if x.get("probAfter") is not None]
        allb.sort(key=lambda x: x["createdTime"])
        t = [x["createdTime"] / 1000 for x in allb]
        p = [x["probAfter"] for x in allb]
        t0 = m["createdTime"] / 1000
        t1 = (m.get("resolutionTime") or m.get("closeTime") or m["createdTime"]) / 1000
        life = max(1, (t1 - t0) / 86400)
        days = len({int(x // 86400) for x in t})
        gaps = [(b_ - a) / 86400 for a, b_ in zip(t, t[1:])]
        out.append({"id": m["id"], "res": m["resolution"], "n_bets": len(allb), "life_days": round(life, 1),
                    "days_with_bet": days, "cover": round(days / life, 3), "max_gap_d": round(max(gaps), 1) if gaps else None,
                    "oob": sum(1 for x in p if x < 0 or x > 1), "last_p": p[-1] if p else None,
                    "redemptions": sum(1 for x in allb if x.get("isRedemption")),
                    "year": datetime.fromtimestamp(t0, timezone.utc).year})
        if i % 40 == 0:
            print(i, out[-1], flush=True)
    dump("manifold/bets_probe.json", out)
    ok = [r for r in out if r["n_bets"]]
    print("nonempty", len(ok), "/", len(out))
    print("median bets", statistics.median(r["n_bets"] for r in ok), "median life d", statistics.median(r["life_days"] for r in ok),
          "median day-cover", statistics.median(r["cover"] for r in ok), "median max gap d", statistics.median(r["max_gap_d"] or 0 for r in ok))
    yn = [r for r in ok if r["res"] in ("YES", "NO")]
    print("last prob agrees with resolution", sum((r["last_p"] > 0.5) == (r["res"] == "YES") for r in yn), "/", len(yn))
    print("oob points", sum(r["oob"] for r in out))


if __name__ == "__main__":
    {"walk": walk, "report": report, "bets": bets}[sys.argv[1]]()
