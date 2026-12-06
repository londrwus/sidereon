"""Tier B data: resolved binary Polymarket markets (2023-2025, volume >= $10k, sports and crypto price ladders removed)
with their daily YES price paths. Reuses the Tier A walk (data_probe/raw/polymarket/closed_walk.jsonl.gz) and the
Tier A history cache (data_probe/raw/fit/pm_hist/, one JSON per YES token). Idempotent: cached tokens are never
requested again.

Run the download alone:  cd backend && uv run --no-sync python -m scripts.quant_fit.tierb_data [--workers 6] [--limit N]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import data as D

sys.path.insert(0, str(D.ROOT / "data_probe" / "scripts"))
from pm_probe import classify, parse_ts  # noqa: E402

UNIVERSE = D.CACHE / "tierb_universe.json"


def select_universe(min_vol: float = 10_000) -> list[dict]:
    """Every decisive Yes/No 'other' market created 2023-2025 with volume >= min_vol (no factor filter)."""
    out = []
    for r in D.pm_walk_rows():
        if (r.get("created") or "")[:4] not in ("2023", "2024", "2025") or (r.get("vol") or 0) < min_vol:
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
        close = parse_ts(r.get("closedTime"))
        end = parse_ts(r.get("end"))
        created = parse_ts(r.get("created"))
        if close is None or created is None:
            continue
        out.append({"id": r["id"], "q": q, "tok": str(toks[0]), "yes": 1.0 if prices[0] >= 0.99 else 0.0,
                    "created": int(created.timestamp()), "close": int(close.timestamp()),
                    "end": int(end.timestamp()) if end else None,
                    "event": str(r.get("evid") or r["id"]), "slug": r.get("ev") or "",
                    "negRisk": bool(r.get("negRisk")), "vol": float(r.get("vol") or 0)})
    return out


def universe() -> list[dict]:
    if not UNIVERSE.exists():
        UNIVERSE.write_text(json.dumps(select_universe()), encoding="utf-8")
    return json.loads(UNIVERSE.read_text(encoding="utf-8"))


def cached(tok: str) -> bool:
    return (D.CACHE / "pm_hist" / f"{tok[-40:]}.json").exists()


def main(argv: list[str]) -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args(argv)
    u = universe()
    # newest-volume first so a partial download still covers the most liquid markets
    u.sort(key=lambda m: -m["vol"])
    toks = [m["tok"] for m in u]
    if a.limit:
        toks = toks[: a.limit]
    have = sum(cached(t) for t in toks)
    print(f"universe {len(u)} markets; cached {have}; to fetch {len(toks) - have}", flush=True)
    D.fetch_pm_histories(toks, workers=a.workers)
    print("done", flush=True)



EVENT_TAGS = D.CACHE / "tierb_event_tags.json"


def fetch_event_tags(batch: int = 50, pause: float = 0.25) -> dict[str, list[str]]:
    """event id -> tag slugs + labels (gamma /events batch lookup, the same tags the app maps with pick_category)."""
    import time

    import httpx

    have: dict[str, list[str]] = json.loads(EVENT_TAGS.read_text(encoding="utf-8")) if EVENT_TAGS.exists() else {}
    todo = sorted({m["event"] for m in universe()} - set(have))
    if not todo:
        return have
    print(f"  gamma events: fetching tags for {len(todo)} events", flush=True)
    with D._client(30) as c:
        for i in range(0, len(todo), batch):
            ids = todo[i: i + batch]
            for k in range(5):
                try:
                    r = c.get("https://gamma-api.polymarket.com/events",
                              params=[("id", e) for e in ids] + [("limit", batch), ("closed", "true")])
                except httpx.HTTPError:
                    time.sleep(2.0 * (k + 1))
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    time.sleep(3.0 * (k + 1))
                    continue
                for ev in r.json() if r.status_code == 200 else []:
                    tags = ev.get("tags") or []
                    have[str(ev.get("id"))] = [x for t in tags if isinstance(t, dict)
                                               for x in (t.get("slug"), t.get("label")) if x]
                break
            for e in ids:  # events the API did not return: remember as untagged so re-runs stay idempotent
                have.setdefault(e, [])
            if (i // batch) % 40 == 0:
                EVENT_TAGS.write_text(json.dumps(have), encoding="utf-8")
            time.sleep(pause)
    EVENT_TAGS.write_text(json.dumps(have), encoding="utf-8")
    return have


if __name__ == "__main__":
    main(sys.argv[1:])
