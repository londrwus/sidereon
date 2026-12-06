"""Tier B fit (M4 calibration, M5a information arrival, M5b event correlation) -> new sections of
backend/data/model_pack.json ("calibration", "info_arrival", "event_corr"); existing keys are left untouched.

Run:  cd backend && uv run --no-sync python scripts/fit_tier_b.py [--download] [--workers 6]
  --download   first extend the cached Polymarket set (idempotent; cached tokens are never requested again)
Diagnostics: data_probe/raw/fit/tier_b_details.json (gitignored). Report: docs/research/quant/07-tier-b-report.md.
Only pieces whose held-out gain CI is below zero are written as fitted values; everything else stays identity/default.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BACKEND))

from quant_fit import data as D  # noqa: E402
from quant_fit import tierb as T  # noqa: E402
from quant_fit import tierb_data as TD  # noqa: E402

PACK = BACKEND / "data" / "model_pack.json"
DETAILS = D.CACHE / "tier_b_details.json"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _round(o, nd=5):
    if isinstance(o, float):
        return round(o, nd)
    if isinstance(o, dict):
        return {k: _round(v, nd) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_round(v, nd) for v in o]
    return o


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--only", default="", help="comma list of calibration,info,corr (default all)")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    only = set(filter(None, a.only.split(","))) or {"calibration", "info", "corr"}
    if a.download:
        TD.main(["--workers", str(a.workers)])
    TD.fetch_event_tags()
    log("load markets")
    mkts = T.load_markets()
    cutoff, test_events = T.split_events(mkts)
    n_ev = len({m.event for m in mkts})
    log(f"  {len(mkts)} markets with prices, {n_ev} events; time cutoff "
        f"{datetime.fromtimestamp(cutoff, timezone.utc):%Y-%m-%d} ({len(test_events)} test events)")
    from collections import Counter
    data_info = {"markets": len(mkts), "events": n_ev, "universe": len(TD.universe()),
                 "cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).strftime("%Y-%m-%d"),
                 "test_events": len(test_events), "by_category": dict(Counter(m.cat for m in mkts)),
                 "yes_rate": sum(m.yes for m in mkts) / len(mkts)}
    details: dict = json.loads(DETAILS.read_text(encoding="utf-8")) if DETAILS.exists() else {}
    details["data"] = data_info
    sections = {}
    if "calibration" in only:
        log("M4 calibration")
        sections["calibration"], details["calibration"] = T.fit_calibration(mkts, test_events, log)
        log(f"  shipped cells: {list(sections['calibration']['cells'])}; pooled {details['calibration']['pooled']}")
    if "info" in only:
        log("M5a information arrival")
        sections["info_arrival"], details["info_arrival"] = T.fit_info_arrival(mkts, test_events, log)
        log(f"  {sections['info_arrival']}")
    if "corr" in only:
        log("M5b event correlation")
        from app.services.matching import FactorGraph
        sections["event_corr"], details["event_corr"] = T.fit_event_corr(mkts, test_events, FactorGraph.load(), log)
        log(f"  {sections['event_corr']}; held out {details['event_corr'].get('held_out')}")
    DETAILS.write_text(json.dumps(_round(details), indent=1, default=str), encoding="utf-8")
    if a.no_write:
        return
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    for k, v in sections.items():
        pack[k] = _round(v, 4)
    pack.setdefault("tier_b", {})
    pack["tier_b"] = {"fitted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                      "data": {k: data_info[k] for k in ("markets", "events", "cutoff_utc", "test_events")},
                      "source": "Polymarket resolved markets 2023-2025 (non-commercial ML use)",
                      "report": "docs/research/quant/07-tier-b-report.md"}
    PACK.write_text(json.dumps(pack, indent=1), encoding="utf-8")
    log(f"wrote {PACK} ({PACK.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
