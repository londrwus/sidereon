import numpy as np
import pytest

from app.services.simulation import NumpySimulator, SimulationEngine, t_mixing_terms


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


def test_numpy_twin_path_metrics():
    sim = NumpySimulator()
    flat = _run(sim, values=[1000.0], mu=[0.0], cov=[[0.0]], event_probs=[0.4], event_deltas=[[-0.6]], paths=50_000)
    assert flat["drawdown_p95"] == pytest.approx(0.36, abs=1e-12)
    assert flat["drawdown_median"] == 0.0
    assert flat["certainty_equivalent"] is None
    assert flat["prob_recover"] == pytest.approx(1 - flat["prob_drawdown_20"], abs=1e-12)
    kw = {"values": [1000.0], "mu": [0.08], "cov": [[0.16]], "horizon_days": 365, "paths": 100_000, "student_t_df": 0.0}
    ces = [_run(sim, gamma=g, **kw)["certainty_equivalent"] for g in (1e-7, 1.0, 2.0, 5.0)]
    assert ces == sorted(ces, reverse=True)
    assert ces[0] == pytest.approx(_run(sim, **kw)["expected"], rel=1e-6)
    assert ces[2] == pytest.approx(1000 * np.exp(0.08 - 0.16), rel=5e-3)  # lognormal CRRA closed form
    base = _run(sim, **kw)
    with_gamma = _run(sim, gamma=3.0, **kw)
    assert base["percentiles"] == with_gamma["percentiles"] and base["drawdown_p95"] == with_gamma["drawdown_p95"]


def test_engine_path_metrics_match_numpy_twin():
    """Rust and the twin use different RNG streams: agreement is within Monte Carlo error."""
    eng = SimulationEngine()
    kw = {"values": [5000.0, 3000.0, 400.0], "mu": [0.06, 0.08, 0.0],
          "cov": [[0.04, 0.012, 0.0], [0.012, 0.36, 0.0], [0.0, 0.0, 0.0]], "event_probs": [0.3, 0.1],
          "event_deltas": [[-0.1, -0.2, 0.0], [0.02, -0.3, 2.0]], "paths": 200_000, "horizon_days": 180,
          "gamma": 3.0}
    a = _run(eng, **kw)
    b = _run(NumpySimulator(), **kw)
    assert a["prob_drawdown_20"] == pytest.approx(b["prob_drawdown_20"], abs=0.006)
    assert a["drawdown_p95"] == pytest.approx(b["drawdown_p95"], abs=0.006)
    assert a["drawdown_median"] == pytest.approx(b["drawdown_median"], abs=0.004)
    assert a["prob_recover"] == pytest.approx(b["prob_recover"], abs=0.006)
    assert a["certainty_equivalent"] == pytest.approx(b["certainty_equivalent"], rel=0.005)
    assert a["certainty_equivalent"] < a["expected"]


# The demo portfolio's shape (VWRL, BTC, cash, USDC, TSLA, NVDA, SOL, JUP) with its 1Y vols and a one-factor
# correlation; event = "Will Bitcoin hit $150k by Dec 31, 2027?" (mechanical deltas, 0.9 cap) at a 1Y horizon.
_DEMO_V = [52706.76, 20276.65, 12400.0, 11496.68, 10266.25, 9716.7, 6191.0, 419.29]
_DEMO_MU = [0.0825, 0.187, 0.035, 0.04, 0.165, 0.179, 0.171, 0.166]
_DEMO_VOL = [0.155, 0.551, 0.0, 0.005, 0.528, 0.61, 0.678, 0.973]
_DEMO_B = [0.6, 0.7, 0.0, 0.0, 0.6, 0.6, 0.75, 0.75]
_BTC150K = [0.068, 0.9, 0.0, 0.0, 0.342, 0.285, 0.9, 0.9]


def _demo_cov():
    b, v = np.array(_DEMO_B), np.array(_DEMO_VOL)
    corr = np.outer(b, b)
    np.fill_diagonal(corr, 1.0)
    return (corr * np.outer(v, v)).tolist()


def test_t_mixing_terms_keep_variance_and_fix_the_mean():
    """Reference values from scipy.integrate.quad over chi2_df (see engine/src/sim.rs t_mixing_terms)."""
    c, k, log_m = t_mixing_terms(5.92, np.array([0.97**2, 1e-6, 0.0]))
    assert c[0] == pytest.approx(2.0 / 0.97) and c[1] == c[2] == 3.0
    assert k[0] == pytest.approx(0.96925879**-0.5, abs=1e-6)  # k^2 E[min(u, c)^2] = 1: the variance is kept
    assert log_m[0] == pytest.approx(0.55513653, abs=1e-5)
    assert log_m[1] == pytest.approx(0.5e-6, abs=1e-12) and log_m[2] == 0.0


@pytest.mark.parametrize("sim", [NumpySimulator(), SimulationEngine()], ids=["numpy", "engine"])
def test_student_t_mean_is_stable_on_a_one_year_belief(sim):
    """Regression (Future, 1Y, belief "Bitcoin hits $150k: NO"): exp of an uncapped Student-t shock has an infinite
    mean, so `expected` rode on single paths: 40 seeds of this what-if read up to 192.8k on a 133.2k analytic mean
    (base 182.8k on the screen, the expected line far above the cone's p95). It must sit at the model's mean."""
    t = 1.0
    q, p, sc = 0.0, 0.155, (1 / 1.0676) ** 0.5  # override NO on a 15.5% market, resolves 1.07y out
    mu = [m + (q - p) * d * sc / t for m, d in zip(_DEMO_MU, _BTC150K)]
    analytic = sum(v * np.exp(m * t) for v, m in zip(_DEMO_V, mu))
    means = []
    for seed in range(1, 41):
        out = _run(sim, values=_DEMO_V, mu=mu, cov=_demo_cov(), event_probs=[1.0 - q],
                   event_deltas=[[-d * sc for d in _BTC150K]], horizon_days=365, paths=20_000, seed=seed,
                   student_t_df=5.92)
        assert out["expected"] < out["percentiles"]["p95"], seed
        means.append(out["expected"])
    assert max(means) < 1.03 * analytic and min(means) > 0.97 * analytic
    assert np.mean(means) == pytest.approx(analytic, rel=0.01)


@pytest.mark.parametrize("sim", [NumpySimulator(), SimulationEngine()], ids=["numpy", "engine"])
def test_student_t_high_vol_coin_mean_matches_drift(sim):
    """A 97%-vol coin over 1Y: E[g] = e^(mu T) under the t mixture too (the drift carries ln M_i, not s^2/2)."""
    means = [_run(sim, values=[1000.0], mu=[0.1], cov=[[0.97**2]], horizon_days=365, paths=20_000, seed=s,
                  student_t_df=5.92)["expected"] for s in range(1, 31)]
    assert max(means) < 1.3 * 1000 * np.exp(0.1) and min(means) > 0.85 * 1000 * np.exp(0.1)
    assert np.mean(means) == pytest.approx(1000 * np.exp(0.1), rel=0.04)
