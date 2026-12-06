"""Audit + refit of the odds calibration behind Market.prob_adj (scripts/quant_fit/calibration.py).

Run:  cd backend && uv run --no-sync python scripts/fit_calibration.py [--download] [--no-write]
  --download   first fetch the FRESH set (Polymarket markets created in 2026, resolved; idempotent cache)
Report: data_probe/raw/fit/calib2026/calibration_report.json (gitignored, with the raw data).
The pack's "calibration" section is replaced only when the refit beat the live section out of sample; the section it
replaces is kept under "calibration_prev". Without either section adjust_probability falls back to the hand-set table.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(BACKEND))

from quant_fit import calibration as C  # noqa: E402

PACK = BACKEND / "data" / "model_pack.json"
REPORT = C.FRESH_DIR / "calibration_report.json"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _round(o, nd=5):
    if isinstance(o, float):
        return round(o, nd)
    if isinstance(o, dict):
        return {str(k): _round(v, nd) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_round(v, nd) for v in o]
    return o


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    if a.download:
        C.download_fresh(workers=a.workers, log=log)
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    rep, section = C.run(pack, log=log)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(_round(rep), indent=1, default=str), encoding="utf-8")
    log(f"report -> {REPORT}")
    log(f"decision: {json.dumps(_round(rep['decision']))}")
    if section is None or a.no_write:
        log("pack unchanged")
        return
    pack = json.loads(PACK.read_text(encoding="utf-8"))  # re-read: other fits may have written meanwhile
    if "calibration" in pack:
        pack["calibration_prev"] = pack["calibration"]
    pack["calibration"] = _round(section, 4)
    PACK.write_text(json.dumps(pack, indent=1), encoding="utf-8")
    log(f"wrote calibration section to {PACK}")


if __name__ == "__main__":
    main()
