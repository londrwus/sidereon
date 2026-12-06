"""Tests for sidereon_engine against its spec and a NumPy reference.

Run from backend/:  uv run pytest ../engine/tests
"""

import itertools
import json
import math
from pathlib import Path

import numpy as np
import pytest

import sidereon_engine as se
from numpy_ref import simulate_ref, synthetic

OLD_KEYS = {"percentiles", "histogram", "expected", "var95", "cvar95", "prob_loss_10pct", "prob_gain",
            "event_cvar_share", "elapsed_ms"}
PATH_KEYS = {"certainty_equivalent", "prob_drawdown_20", "drawdown_p95", "drawdown_median", "prob_recover"}
KEYS = OLD_KEYS | PATH_KEYS
BASELINE = Path(__file__).parent / "fixtures" / "baseline_outputs.json"
ARGS = ("values", "mu", "cov", "event_probs", "event_deltas", "event_corr", "horizon_days", "paths", "seed",
        "student_t_df")


def _call(**kw):
    return se.simulate(kw["values"], kw["mu"], kw["cov"], kw["event_probs"], kw["event_deltas"],
                       kw["event_corr"], kw["horizon_days"], kw["paths"], kw["seed"], kw["student_t_df"])


def _flat(n, **over):
    base = dict(values=[1000.0] * n, mu=[0.0] * n, cov=[[0.0] * n for _ in range(n)], event_probs=[],
                event_deltas=[], event_corr=0.0, horizon_days=90, paths=20_000, seed=3, student_t_df=5.0)
    base.update(over)
    return base


def test_module_surface():
    assert isinstance(se.version(), str)
    assert se.benchmark(1000) > 0
    out = _call(**synthetic(1000))
    assert set(out) == KEYS
    assert list(out["percentiles"]) == ["p1", "p5", "p10", "p25", "p50", "p75", "p90", "p95", "p99"]
    assert len(out["histogram"]) == 40
    assert sum(h[2] for h in out["histogram"]) == 1000
    assert len(out["event_cvar_share"]) == 8


def test_zero_vol_no_events_constant():
    out = _call(**_flat(3, values=[1000.0, 2500.0, -400.0]))
    start = 3100.0
    assert all(v == start for v in out["percentiles"].values())
    assert out["expected"] == start
    assert out["var95"] == 0.0 and out["cvar95"] == 0.0
    assert out["prob_gain"] == 0.0 and out["prob_loss_10pct"] == 0.0
    assert out["event_cvar_share"] == []
    assert sum(1 for h in out["histogram"] if h[2]) == 1


def test_zero_vol_events_discrete_and_mean_preserving():
    p = [0.3, 0.6]
    deltas = [[-0.2, 0.1], [0.05, -0.15]]
    kw = _flat(2, values=[1000.0, 2000.0], event_probs=p, event_deltas=deltas, paths=400_000)
    out = _call(**kw)
    # Exact discrete distribution (rho = 0: independent events).
    outcomes = []
    for yes in itertools.product([True, False], repeat=2):
        prob = math.prod(p[k] if y else 1 - p[k] for k, y in enumerate(yes))
        jump = [sum(((1 - p[k]) if yes[k] else -p[k]) * deltas[k][i] for k in range(2)) for i in range(2)]
        w = sum(v * max(1 + j, 0.01) for v, j in zip(kw["values"], jump))
        outcomes.append((w, prob))
    mean = sum(w * q for w, q in outcomes)
    sd = math.sqrt(sum(q * (w - mean) ** 2 for w, q in outcomes))
    assert mean == pytest.approx(3000.0, abs=1e-9)
    assert abs(out["expected"] - 3000.0) < 4 * sd / math.sqrt(kw["paths"])
    support = {round(w, 6) for w, _ in outcomes}
    for v in out["percentiles"].values():
        assert round(v, 6) in support
    assert sum(1 for h in out["histogram"] if h[2]) <= 4
    exact_p_gain = sum(q for w, q in outcomes if w > 3000.0)
    assert out["prob_gain"] == pytest.approx(exact_p_gain, abs=0.005)


def test_correlated_events_cluster():
    kw = _flat(1, values=[1000.0], event_probs=[0.5] * 4, event_deltas=[[0.1]] * 4, paths=100_000)
    indep = _call(**{**kw, "event_corr": 0.0})
    corr = _call(**{**kw, "event_corr": 0.8})
    # W < 900 only when all four events resolve NO: 1/16 when independent, far likelier when correlated.
    assert indep["prob_loss_10pct"] == pytest.approx(1 / 16, abs=0.004)
    assert corr["prob_loss_10pct"] > 0.2
    assert corr["cvar95"] >= indep["cvar95"]


@pytest.mark.parametrize("case", ["synthetic", "short_gaussian"])
def test_matches_numpy_reference(case):
    if case == "synthetic":
        kw = synthetic(200_000, seed=11)
    else:
        kw = dict(values=[20_000.0, -8_000.0, 5_000.0], mu=[0.06, 0.02, 0.0],
                  cov=[[0.04, 0.018, 0.0], [0.018, 0.09, 0.01], [0.0, 0.01, 0.25]],
                  event_probs=[0.35, 0.7], event_deltas=[[-0.08, -0.05, 0.2], [0.03, 0.06, -0.1]],
                  event_corr=0.4, horizon_days=180, paths=200_000, seed=5, student_t_df=0.0)
    rs = _call(**kw)
    ref = simulate_ref(**{**kw, "seed": kw["seed"] + 1000})
    start = sum(kw["values"])
    for name, v in rs["percentiles"].items():
        assert v == pytest.approx(ref["percentiles"][name], rel=0.01), name
    assert rs["expected"] == pytest.approx(ref["expected"], rel=0.005)
    assert rs["var95"] == pytest.approx(ref["var95"], abs=0.01 * start, rel=0.03)
    assert rs["cvar95"] == pytest.approx(ref["cvar95"], abs=0.01 * start, rel=0.03)
    assert rs["prob_loss_10pct"] == pytest.approx(ref["prob_loss_10pct"], abs=0.006)
    assert rs["prob_gain"] == pytest.approx(ref["prob_gain"], abs=0.006)
    np.testing.assert_allclose(rs["event_cvar_share"], ref["event_cvar_share"], atol=0.05)
    pos = [s for s in rs["event_cvar_share"] if s > 0]
    assert sum(pos) == pytest.approx(1.0)
    rh = np.array([h[2] for h in rs["histogram"]]) / kw["paths"]
    nh = np.array([h[2] for h in ref["histogram"]]) / kw["paths"]
    assert np.abs(rh - nh).max() < 0.01


def test_deterministic_seed():
    kw = synthetic(50_000, seed=99)
    a, b = _call(**kw), _call(**kw)
    a.pop("elapsed_ms"), b.pop("elapsed_ms")
    assert a == b
    c = _call(**{**kw, "seed": 100})
    assert c["percentiles"] != a["percentiles"]


def test_non_pd_cov_gets_jitter():
    kw = _flat(2, cov=[[0.04, 0.04000001], [0.04000001, 0.04]], paths=1000)
    out = _call(**kw)
    assert math.isfinite(out["expected"])


@pytest.mark.parametrize("over, msg", [
    (dict(mu=[0.0]), "mu has length"),
    (dict(cov=[[0.0, 0.0]]), "cov must be"),
    (dict(cov=[[0.04, 0.01], [0.02, 0.04]]), "not symmetric"),
    (dict(cov=[[-0.01, 0.0], [0.0, 0.04]]), "negative"),
    (dict(cov=[[1.0, 3.0], [3.0, 1.0]]), "positive semidefinite"),
    (dict(event_probs=[1.2], event_deltas=[[0.0, 0.0]]), "event_probs"),
    (dict(event_probs=[0.5], event_deltas=[]), "event_deltas"),
    (dict(event_probs=[0.5], event_deltas=[[0.1]]), "event_deltas row 0"),
    (dict(event_corr=1.5), "event_corr"),
    (dict(horizon_days=0), "horizon_days"),
    (dict(paths=10), "paths"),
    (dict(seed=-1), "seed"),
    (dict(values=[]), "values"),
    (dict(values=[float("nan"), 1.0]), "not finite"),
    (dict(student_t_df=float("nan")), "student_t_df"),
])
def test_validation(over, msg):
    with pytest.raises(ValueError, match=msg):
        _call(**_flat(2, **over))


def test_terminal_outputs_unchanged_by_path_metrics():
    """Outputs recorded from the engine before gamma / drawdown were added (fixtures/baseline_outputs.json)."""
    for case in json.loads(BASELINE.read_text()):
        for gamma in (0.0, 3.0):
            out = dict(se.simulate(*(case["input"][k] for k in ARGS), gamma=gamma))
            out.pop("elapsed_ms")
            assert {k: out[k] for k in OLD_KEYS - {"elapsed_ms"}} == case["output"]


def test_gamma_keyword_and_certainty_equivalent():
    kw = synthetic(50_000, seed=4)
    base = _call(**kw)
    assert base["certainty_equivalent"] is None
    ces = [se.simulate(*(kw[k] for k in ARGS), gamma=g)["certainty_equivalent"] for g in (1e-7, 0.5, 1, 3, 10)]
    assert ces == sorted(ces, reverse=True) and len(set(ces)) == len(ces)
    assert ces[0] == pytest.approx(base["expected"], rel=1e-6)
    w_log = se.simulate(*(kw[k] for k in ARGS), gamma=1.0)["certainty_equivalent"]
    assert ces[1] > w_log > ces[3]
    with pytest.raises(ValueError, match="gamma"):
        se.simulate(*(kw[k] for k in ARGS), gamma=float("inf"))


def test_zero_vol_drawdown_exact():
    kw = _flat(1, values=[1000.0], event_probs=[0.4], event_deltas=[[-0.6]], paths=50_000)
    out = _call(**kw)
    # YES: 1000 (1 - 0.36) = 640 -> drawdown 0.36; NO: 1000 (1 + 0.24) -> 0
    assert out["drawdown_p95"] == pytest.approx(0.36, abs=1e-12)
    assert out["drawdown_median"] == 0.0
    assert out["prob_drawdown_20"] == pytest.approx(0.4, abs=0.01)
    assert out["prob_recover"] == pytest.approx(1 - out["prob_drawdown_20"], abs=1e-12)


def test_negative_start_gives_none():
    out = se.simulate(*(_flat(2, values=[100.0, -300.0], cov=[[0.04, 0.0], [0.0, 0.04]])[k] for k in ARGS), gamma=2.0)
    assert out["certainty_equivalent"] is None and out["prob_drawdown_20"] is None and out["drawdown_p95"] is None
    assert 0.0 <= out["prob_recover"] <= 1.0


def _brute_force_drawdowns(vol, mu, t, paths, steps, seed):
    """Running max drawdown of a single GBM on a time grid, Broadie-Glasserman shifted to continuous monitoring."""
    rng = np.random.default_rng(seed)
    dt = t / steps
    shift = 0.5826 * vol * math.sqrt(dt)
    out = np.empty(paths)
    for s0 in range(0, paths, 5000):
        m = min(5000, paths - s0)
        incr = (mu - 0.5 * vol * vol) * dt + vol * math.sqrt(dt) * rng.standard_normal((m, steps))
        low = np.minimum(np.cumsum(incr, axis=1).min(axis=1), 0.0)
        out[s0:s0 + m] = -np.expm1(np.minimum(low - shift * (low < 0), 0.0))
    return out


@pytest.mark.parametrize("df", [0.0, 5.0])
def test_bridge_drawdown_matches_multi_step_gbm(df):
    vol, mu, days = 0.45, 0.05, 365
    paths = 200_000
    out = _call(**_flat(1, values=[1000.0], mu=[mu], cov=[[vol * vol]], horizon_days=days, paths=paths,
                        student_t_df=0.0))
    dd = _brute_force_drawdowns(vol, mu, days / 365, 40_000, 1000, seed=17)
    p_bf = float((dd >= 0.2).mean())
    se_p = math.sqrt(p_bf * (1 - p_bf) * (1 / 40_000 + 1 / paths))
    assert abs(out["prob_drawdown_20"] - p_bf) < 4 * se_p + 0.005, (out["prob_drawdown_20"], p_bf)
    assert out["drawdown_p95"] == pytest.approx(float(np.percentile(dd, 95)), abs=0.01)
    assert out["drawdown_median"] == pytest.approx(float(np.percentile(dd, 50)), abs=0.01)
    if df:
        # fat tails at the same variance: the bridge uses each path's t scale, so the 1-in-20 dip is deeper
        t_out = _call(**_flat(1, values=[1000.0], mu=[mu], cov=[[vol * vol]], horizon_days=days, paths=paths,
                              student_t_df=df))
        assert t_out["drawdown_p95"] > out["drawdown_p95"]


def test_path_metrics_deterministic():
    kw = synthetic(30_000, seed=8)
    a = se.simulate(*(kw[k] for k in ARGS), gamma=2.0)
    b = se.simulate(*(kw[k] for k in ARGS), gamma=2.0)
    assert {k: a[k] for k in PATH_KEYS} == {k: b[k] for k in PATH_KEYS}
