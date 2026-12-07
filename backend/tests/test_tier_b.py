"""Tier B pack sections (scripts/fit_tier_b.py): odds calibration, information arrival, per-event copula loadings."""
import math

import pytest

from app.providers.markets.base import adjust_probability
from app.services import quant
from app.services.simulation import NumpySimulator, SimulationEngine

PACK = {
    "calibration": {"cells": {"politics|90": {"a": -0.1, "b": 1.2, "n": 900}}, "default": {"a": 0.0, "b": 1.0},
                    "buckets_days": [1, 7, 30, 90], "bucket_edges_days": [3, 14, 60]},
    "info_arrival": {"crypto": {"c": 1.3, "se": 0.1, "n": 500}, "default": 1.0},
    "event_corr": {"loadings": {"politics": 0.1, "economy": 0.02}, "default": 0.25},
}


@pytest.fixture
def pack():
    quant.set_pack(PACK)
    yield
    quant.clear_pack_override()


def test_calibrate_cells_identity_and_band(pack):
    z = math.log(0.3 / 0.7)
    q = 1 / (1 + math.exp(-(-0.1 + 1.2 * z)))
    assert quant.calibrate(0.3, "politics", 120.0) == pytest.approx(q)
    assert quant.calibrate(0.3, "politics", 20.0) is None  # 30-day bucket did not ship
    assert quant.calibrate(0.3, "crypto", 120.0) is None
    assert quant.calibrate(0.3, "politics", 120.0, bid=0.29, ask=0.31) == pytest.approx(0.29)
    # adjust_probability: shipped cell -> fitted value; other cells -> raw price (identity)
    assert adjust_probability(0.3, 120.0, "politics") == pytest.approx(q)
    assert adjust_probability(0.3, 20.0, "politics") == 0.3
    assert adjust_probability(0.3, 120.0, "politics", spread=0.02) == pytest.approx(0.29)


def test_no_pack_section_keeps_handset_table():
    quant.set_pack({})
    try:
        b = 1.0 + 0.15 + 0.05
        z = b * math.log(0.3 / 0.7)
        assert adjust_probability(0.3, 120.0, "politics") == pytest.approx(1 / (1 + math.exp(-z)))
    finally:
        quant.clear_pack_override()


def test_info_arrival_and_loadings(pack):
    assert quant.info_arrival_c("crypto") == 1.3
    assert quant.info_arrival_c("politics") == 1.0
    assert quant.arrival_fraction(0.25, 1.0, 1.0) == 0.25
    assert quant.arrival_fraction(0.25, 1.0, 1.3) == pytest.approx(1 - 0.75**1.3)
    assert quant.arrival_fraction(2.0, 1.0, 0.5) == 1.0
    assert quant.event_corr_loading("politics") == 0.1
    assert quant.event_corr_loading("tech") == 0.25  # category without a fitted loading -> default
    quant.set_pack({})
    assert quant.event_corr_loading("politics") is None and quant.info_arrival_c("crypto") == 1.0


def test_engine_event_corr_vec():
    args = {"values": [1000.0, 500.0], "mu": [0.05, 0.08], "cov": [[0.04, 0.01], [0.01, 0.09]],
                "event_probs": [0.3, 0.4, 0.2], "event_deltas": [[-0.1, -0.2], [-0.05, 0.0], [0.0, -0.3]], "event_corr": 0.25,
                "horizon_days": 90, "paths": 20_000, "seed": 3, "student_t_df": 5.0}
    eng = SimulationEngine()
    a = eng.run(**args)
    assert eng.run(**args, event_corr_vec=[0.25] * 3)["percentiles"] == a["percentiles"]
    assert eng.run(**args, event_corr_vec=[0.0] * 3)["percentiles"] != a["percentiles"]
    assert eng.run(**args, event_corr_vec=[0.1])["percentiles"] == a["percentiles"]  # wrong length: ignored
    npy = NumpySimulator()
    x = npy.simulate(*args.values())
    assert npy.simulate(*args.values(), event_corr_vec=None)["percentiles"] == x["percentiles"]
    # independence lowers the chance that several bad events land together -> a less extreme 1st percentile
    lo = npy.simulate(*args.values(), event_corr_vec=[0.0] * 3)
    hi = npy.simulate(*args.values(), event_corr_vec=[0.9] * 3)
    assert lo["percentiles"]["p1"] > hi["percentiles"]["p1"]


def test_risk_model_with_tier_b_matches_server_and_wasm(tmp_path):
    """With fitted c and loadings for every category, the browser model (Python reference and WASM) rebuilds the
    server's engine inputs, including event_corr_vec and the c-scaled late-event deltas."""
    import json
    import subprocess

    import test_overview_model as T

    raw = json.loads(quant.PACK_PATH.read_text(encoding="utf-8"))
    cats = ("politics", "economy", "crypto", "tech", "geopolitics", "sports", "culture", "other")
    raw["info_arrival"] = {**{c: {"c": 0.6, "se": 0.1, "n": 100} for c in cats}, "default": 0.6}
    raw["event_corr"] = {"loadings": {c: 0.05 for c in cats}, "default": 0.05}
    quant.set_pack(raw)
    try:
        c = T.Container()
        m = T.run(c.risk.model("s", 90))
        a = T.run(c.risk.analysis("s"))
        assert all(e["info_c"] == 0.6 and e["corr_loading"] == 0.05 for e in m["events"])
        assert m["inputs"]["event_corr_vec"] == [0.05] * len(m["events"])
        mid = m["events"][0]["market_id"]
        want = c.risk.sim_inputs(a, 30, {mid: 0.9})
        assert want["event_corr_vec"] == [0.05] * len(m["events"])
        want.pop("events")
        T._assert_inputs_close(T._build_from_model(m, 30, {mid: 0.9}), want)
        if not T.HAS_WASM:
            return
        f = tmp_path / "cases.json"
        f.write_text(json.dumps([{"model": m, "what_if": {"horizon_days": 30, "prob_overrides": {mid: 0.9}}}]))
        res = subprocess.run(["node", str(T.RUNNER), str(f), str(T.PKG)], capture_output=True, text=True,
                             timeout=120, check=False)
        assert res.returncode == 0, res.stderr
        got = json.loads(res.stdout)[0]["inputs"]
        T._assert_inputs_close(got, want)
        assert got["event_corr_vec"] == want["event_corr_vec"]
    finally:
        quant.clear_pack_override()
