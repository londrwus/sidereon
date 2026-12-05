"""Native (PyO3, rayon) vs WebAssembly (single-threaded, run under Node) engine parity.

Both builds use the same per-chunk Xoshiro streams, so for the same inputs and seed the outputs agree to floating
point noise (only libm's exp/ln differ between the MSVC CRT and Rust's wasm libm).

Run from backend/ after engine/build_wasm.sh:  uv run --no-sync pytest ../engine/tests/test_wasm_parity.py
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import sidereon_engine as se
from numpy_ref import synthetic

ENGINE = Path(__file__).resolve().parents[1]
PKG = ENGINE.parent / "frontend" / "src" / "wasm" / "sidereon_engine"
RUNNER = ENGINE / "tests" / "wasm_run.mjs"
ARGS = ("values", "mu", "cov", "event_probs", "event_deltas", "event_corr", "horizon_days", "paths", "seed",
        "student_t_df")

SIMULATION_FIELDS = {"horizon_days", "paths", "start_value_usd", "percentiles", "histogram", "expected_usd", "var95_usd",
                     "cvar95_usd", "prob_loss_10pct", "prob_gain", "event_contributions", "engine", "elapsed_ms"}

pytestmark = pytest.mark.skipif(shutil.which("node") is None or not (PKG / "sidereon_engine_bg.wasm").exists(),
                                reason="needs node and the built wasm package (engine/build_wasm.sh)")


def _cases() -> list[dict]:
    base = synthetic(20_000, 1)
    out = [base, {**base, "seed": 42}, {**base, "student_t_df": 0.0}, {**base, "paths": 100_000, "seed": 9},
           {**base, "event_corr": 0.0, "horizon_days": 365},
           {**base, "event_probs": [], "event_deltas": []}]
    flat = {"values": [1000.0, 1000.0], "mu": [0.0, 0.0], "cov": [[0.0, 0.0], [0.0, 0.0]], "event_probs": [0.3],
            "event_deltas": [[-0.2, 0.1]], "event_corr": 0.0, "horizon_days": 90, "paths": 50_000, "seed": 7,
            "student_t_df": 5.0}
    short = {"values": [5000.0, -2000.0, 800.0], "mu": [0.07, 0.02, 0.0],
             "cov": [[0.09, 0.03, 0.0], [0.03, 0.04, 0.0], [0.0, 0.0, 0.0]], "event_probs": [0.55, 0.12],
             "event_deltas": [[-0.08, -0.03, 1.0], [0.02, -0.05, 0.0]], "event_corr": 0.25, "horizon_days": 30,
             "paths": 20_000, "seed": 123456789012345, "student_t_df": 4.0}
    return out + [flat, short]


def _run_wasm(cases: list[dict], tmp_path: Path) -> list[dict]:
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(cases))
    res = subprocess.run(["node", str(RUNNER), str(f), str(PKG)], capture_output=True, text=True, timeout=120, check=False)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _close(a: float, b: float, scale: float, rel: float = 1e-9) -> bool:
    return abs(a - b) <= rel * max(abs(scale), 1.0)


def test_wasm_matches_native(tmp_path):
    cases = _cases()
    wasm = _run_wasm(cases, tmp_path)
    for case, got in zip(cases, wasm, strict=True):
        native = se.simulate(*(case[k] for k in ARGS))
        raw = got["raw"]
        start = sum(case["values"])
        for k, v in native["percentiles"].items():
            assert _close(raw["percentiles"][k], v, start), (k, raw["percentiles"][k], v)
        for key in ("expected", "var95", "cvar95"):
            assert _close(raw[key], native[key], start), key
        # path counts: identical streams give identical counts (allow one path of libm noise on a threshold)
        n = case["paths"]
        for key in ("prob_loss_10pct", "prob_gain"):
            assert abs(raw[key] - native[key]) <= 1.0 / n + 1e-15, key
        assert len(raw["event_cvar_share"]) == len(native["event_cvar_share"])
        for a, b in zip(raw["event_cvar_share"], native["event_cvar_share"]):
            assert abs(a - b) <= 1e-6
        assert len(raw["histogram"]) == 40
        assert sum(h[2] for h in raw["histogram"]) == n
        for (lo, hi, c), (nlo, nhi, nc) in zip(raw["histogram"], native["histogram"]):
            assert _close(lo, nlo, start) and _close(hi, nhi, start) and abs(c - nc) <= 1


def test_wasm_simulation_shape(tmp_path):
    """`simulate` returns the fields of the backend's Simulation model (backend/app/domain/models.py)."""
    case = {**_cases()[0], "market_ids": [f"m{k}" for k in range(8)], "questions": [f"q{k}" for k in range(8)]}
    sim = _run_wasm([case], tmp_path)[0]["sim"]
    assert set(sim) == SIMULATION_FIELDS
    assert sim["engine"] == "wasm"
    shares = [c["cvar_share"] for c in sim["event_contributions"]]
    assert shares == sorted(shares, reverse=True) and {c["market_id"] for c in sim["event_contributions"]} == {
        f"m{k}" for k in range(8)}
    native = se.simulate(*(case[k] for k in ARGS))
    assert sim["var95_usd"] == pytest.approx(round(native["var95"], 2), abs=0.011)
    assert sim["percentiles"]["p50"] == pytest.approx(round(native["percentiles"]["p50"], 2), abs=0.011)
