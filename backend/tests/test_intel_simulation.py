import numpy as np
import pytest

from app.services.simulation import NumpySimulator, SimulationEngine


def _run(sim, **kw):
    base = {"values": [1000.0, 2000.0], "mu": [0.0, 0.0], "cov": [[0.0, 0.0], [0.0, 0.0]], "event_probs": [], "event_deltas": [],
                "event_corr": 0.2, "horizon_days": 90, "paths": 5000, "seed": 3, "student_t_df": 5.0}
    base.update(kw)
    return sim.simulate(**base) if isinstance(sim, NumpySimulator) else sim.run(**base)


def test_zero_vol_no_events_every_path_is_start_value():
    out = _run(NumpySimulator())
    assert all(v == pytest.approx(3000.0) for v in out["percentiles"].values())
    assert out["var95"] == pytest.approx(0.0, abs=1e-9)
    assert out["cvar95"] == pytest.approx(0.0, abs=1e-9)
    assert out["prob_gain"] == 0.0 and out["prob_loss_10pct"] == 0.0
    assert len(out["histogram"]) == 40 and sum(b[2] for b in out["histogram"]) == 5000


def test_event_jumps_are_mean_zero_and_two_valued():
    # one asset, no vol, one event p=0.2 with Delta=-10%: end is 920 (YES) or 1020 (NO), mean 1000
    out = _run(NumpySimulator(), values=[1000.0], mu=[0.0], cov=[[0.0]], event_probs=[0.2], event_deltas=[[-0.10]],
               paths=200_000)
    assert out["expected"] == pytest.approx(1000.0, rel=2e-3)
    assert out["percentiles"]["p1"] == pytest.approx(920.0)
    assert out["percentiles"]["p99"] == pytest.approx(1020.0)
    assert out["event_cvar_share"] == [pytest.approx(1.0)]


def test_outcome_token_hedge_locks_the_event():
    # holding 1000 with Delta -10% at p=0.2 plus h=100 YES tokens (value h*p, Delta 1/p) paid from cash
    p, h = 0.2, 100.0
    out = _run(NumpySimulator(), values=[1000.0, h * p, -h * p], mu=[0.0] * 3, cov=np.zeros((3, 3)).tolist(),
               event_probs=[p], event_deltas=[[-0.10, 1 / p, 0.0]], paths=20_000)
    # NO leg of the token hits the -99% jump floor (worth 0.01 * h * p instead of 0)
    assert out["percentiles"]["p1"] == pytest.approx(1000.0, abs=0.25)
    assert out["percentiles"]["p99"] == pytest.approx(1000.0, abs=0.25)


def test_diffusion_moments_match_lognormal():
    vol, t = 0.4, 90 / 365
    out = _run(NumpySimulator(), values=[1000.0], mu=[0.05], cov=[[vol**2]], paths=200_000, student_t_df=0.0)
    assert out["expected"] == pytest.approx(1000 * np.exp(0.05 * t), rel=5e-3)
    assert out["percentiles"]["p50"] == pytest.approx(1000 * np.exp((0.05 - vol**2 / 2) * t), rel=5e-3)


def test_engine_wrapper_matches_numpy_statistically():
    eng = SimulationEngine()
    kw = {"values": [5000.0, 3000.0], "mu": [0.06, 0.08], "cov": [[0.04, 0.012], [0.012, 0.36]], "event_probs": [0.3, 0.1],
              "event_deltas": [[-0.1, -0.2], [0.02, -0.3]], "paths": 100_000}
    a = _run(eng, **kw)
    b = _run(NumpySimulator(), **kw)
    assert a["engine"] in ("rust", "numpy")
    assert a["expected"] == pytest.approx(b["expected"], rel=0.01)
    assert a["var95"] == pytest.approx(b["var95"], rel=0.05)
    assert sum(s for s in a["event_cvar_share"] if s > 0) == pytest.approx(1.0)


def test_scenarios_are_gross_returns():
    r = NumpySimulator().scenarios([100.0, 50.0], [0.0, 0.0], [[0.0, 0.0], [0.0, 0.0]], [0.5], [[0.1, 0.0]], 0.0,
                                   90, 1000, 1, 5.0)
    assert r.shape == (1000, 2)
    assert set(np.round(r[:, 0], 6)) == {1.05, 0.95}
    assert np.allclose(r[:, 1], 1.0)
