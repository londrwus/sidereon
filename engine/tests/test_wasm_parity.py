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
                     "cvar95_usd", "prob_loss_10pct", "prob_gain", "event_contributions", "engine", "elapsed_ms",
                     "certainty_equivalent", "prob_drawdown_20", "drawdown_p95", "drawdown_median", "prob_recover"}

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
        for key in ("prob_loss_10pct", "prob_gain", "prob_recover", "prob_drawdown_20"):
            assert abs(raw[key] - native[key]) <= 1.0 / n + 1e-15, key
        for key in ("drawdown_p95", "drawdown_median"):
            assert abs(raw[key] - native[key]) <= 1e-9, key
        assert raw["certainty_equivalent"] is None and native["certainty_equivalent"] is None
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
    assert sim["certainty_equivalent"] is None
    assert sim["drawdown_p95"] == pytest.approx(native["drawdown_p95"], abs=1e-4)


def test_wasm_gamma(tmp_path):
    """`gamma` is accepted by simulate / simulateRaw and by simulateModel (model or what-if)."""
    case = {**_cases()[0], "gamma": 2.5}
    got = _run_wasm([case], tmp_path)[0]
    native = se.simulate(*(case[k] for k in ARGS), gamma=2.5)
    assert abs(got["raw"]["certainty_equivalent"] - native["certainty_equivalent"]) <= 1e-9 * sum(case["values"])
    assert got["sim"]["certainty_equivalent"] == pytest.approx(native["certainty_equivalent"], abs=0.006)
    model = {"values": [1000.0, 500.0], "mu": [0.05, 0.08], "vol": [0.2, 0.6], "corr": [[1.0, 0.3], [0.3, 1.0]],
             "shrink": 0.1, "event_corr": 0.25, "events": [], "gamma": 2.0}
    res = _run_wasm([{"model": model}, {"model": model, "what_if": {"gamma": 5.0}},
                     {"model": {**model, "gamma": 0}}], tmp_path)
    ce2, ce5 = res[0]["sim"]["certainty_equivalent"], res[1]["sim"]["certainty_equivalent"]
    assert ce5 < ce2 < res[0]["sim"]["expected_usd"]
    assert res[2]["sim"]["certainty_equivalent"] is None
    assert res[0]["inputs"]["gamma"] == 2.0 and res[1]["inputs"]["gamma"] == 5.0


def test_wasm_event_corr_vec_and_info_c(tmp_path):
    """Per-event copula loadings (event_corr_vec) and the information-arrival exponent (info_c) match native."""
    base = _cases()[0]
    vec = [0.0, 0.05, 0.1, 0.2, 0.0, 0.3, 0.02, 0.25]
    case = {**base, "event_corr_vec": vec}
    got = _run_wasm([case], tmp_path)[0]["raw"]
    native = se.simulate(*(base[k] for k in ARGS), event_corr_vec=vec)
    same = se.simulate(*(base[k] for k in ARGS), event_corr_vec=[base["event_corr"]] * 8)
    scalar = se.simulate(*(base[k] for k in ARGS))
    start = sum(base["values"])
    assert same["percentiles"] == scalar["percentiles"] and same["expected"] == scalar["expected"]
    assert native["percentiles"] != scalar["percentiles"]
    for k, v in native["percentiles"].items():
        assert _close(got["percentiles"][k], v, start), k
    model = {"values": [1000.0, 500.0], "mu": [0.05, 0.08], "vol": [0.2, 0.6], "corr": [[1.0, 0.3], [0.3, 1.0]],
             "shrink": 0.1, "event_corr": 0.25,
             "events": [{"market_id": "a", "prob_market": 0.4, "prob": 0.4, "years_to_resolution": 1.0,
                         "flip": False, "deltas": [-0.05, -0.1], "info_c": 0.5, "corr_loading": 0.1},
                        {"market_id": "b", "prob_market": 0.3, "prob": 0.3, "years_to_resolution": 0.1,
                         "flip": False, "deltas": [-0.02, 0.0], "corr_loading": 0.2}]}
    plain = {**model, "events": [{k: v for k, v in e.items() if k not in ("info_c", "corr_loading")}
                                 for e in model["events"]]}
    res = _run_wasm([{"model": model}, {"model": plain}], tmp_path)
    inp, inp0 = res[0]["inputs"], res[1]["inputs"]
    assert inp["event_corr_vec"] == [0.1, 0.2] and "event_corr_vec" not in inp0
    t = 90 / 365
    f = 1 - (1 - t) ** 0.5
    assert abs(inp["event_deltas"][0][0] - (-0.05 * f ** 0.5)) < 1e-12
    assert abs(inp0["event_deltas"][0][0] - (-0.05 * t ** 0.5)) < 1e-12
    assert inp["event_deltas"][1] == inp0["event_deltas"][1]


def test_wasm_exit_ratio_matches_native(tmp_path):
    """Per-asset exit ratios (a perp's stop): same bound and the same numbers in both builds."""
    short = _cases()[-1]
    ratios = [0.85, 1.3, 0.0]
    got = _run_wasm([{**short, "exit_ratio": ratios}], tmp_path)[0]["raw"]
    native = se.simulate(*(short[k] for k in ARGS), exit_ratio=ratios)
    plain = se.simulate(*(short[k] for k in ARGS))
    start = sum(short["values"])
    assert native["percentiles"] != plain["percentiles"]
    assert native["percentiles"]["p1"] >= 5000.0 * 0.85 - 2000.0 * 1.3 + 800.0 * 0.01 - 1e-9
    for k, v in native["percentiles"].items():
        assert _close(got["percentiles"][k], v, start), k
    for key in ("expected", "var95", "cvar95"):
        assert _close(got[key], native[key], start), key
