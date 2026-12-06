"""Fitted quant models (services/quant.py) and where they plug in: covariance, Student-t tails, impact, hedge size,
plan ranking. Every test sets its own pack (or none) so the suite does not depend on backend/data/model_pack.json."""
import asyncio
import itertools
import math
from functools import cached_property

import numpy as np
import pytest
from test_intel_support import MARKETS, FakeContainer, demo_portfolio, holding, make_market

from app.core.cache import MemoryCache
from app.domain.models import HedgeQuoteRequest, Portfolio, SimulationRequest
from app.services import quant
from app.services.impact import PriorModel, combine_factor_route
from app.services.matching import get_factor_graph
from app.services.plan import PlanServiceImpl

FACTORS = ["SPY", "QQQ", "IWM", "EFA", "TLT", "HYG", "GLD", "UUP", "USO", "BTC", "ETH", "SOL"]
VOLS = [0.16, 0.22, 0.22, 0.16, 0.15, 0.08, 0.15, 0.08, 0.35, 0.60, 0.75, 0.95]
WEEK = 7 * 86400
FRIDAY = 2 * 86400 + 6 * 86400 + 20 * 3600  # a Friday 20:00 UTC (1970-01-09)


def run(coro):
    return asyncio.run(coro)


def factor_cov() -> list[list[float]]:
    corr = np.full((12, 12), 0.2)
    eq = [0, 1, 2, 3]
    cr = [9, 10, 11]
    for blk, rho in ((eq, 0.85), (cr, 0.8)):
        for i in blk:
            for j in blk:
                corr[i, j] = rho
    corr[4, :] = corr[:, 4] = -0.2
    np.fill_diagonal(corr, 1.0)
    v = np.array(VOLS)
    return (corr * np.outer(v, v)).tolist()


def full_pack() -> dict:
    garch = {"alpha": 0.05, "gamma": 0.10, "beta": 0.80}
    classes = {"equity_single": 0.32, "etf_equity": 0.17, "bond": 0.08, "commodity": 0.2, "fx": 0.08,
               "crypto_major": 0.6, "crypto_alt": 1.0}
    return {
        "factors": FACTORS,
        "factor_proxy": {f: f for f in FACTORS},
        "factor_cov_annual": factor_cov(),
        "ewma_halflife_weeks": 26,
        "factor_garch": {f: {**garch, "long_run_vol": v} for f, v in zip(FACTORS, VOLS)},
        "class_garch": {c: {**garch, "long_run_vol": v} for c, v in classes.items()},
        "class_beta_prior": {"equity_single": {"SPY": 1.0, "QQQ": 0.2}, "etf_equity": {"SPY": 1.0},
                             "bond": {"TLT": 0.6}, "commodity": {"GLD": 0.8}, "fx": {"UUP": 1.0},
                             "crypto_major": {"BTC": 1.0}, "crypto_alt": {"BTC": 0.8, "SOL": 0.6, "SPY": 0.2}},
        "class_resid_vol": {"equity_single": 0.25, "etf_equity": 0.05, "bond": 0.04, "commodity": 0.12, "fx": 0.04,
                            "crypto_major": 0.3, "crypto_alt": 0.7},
        "beta_prior_weeks": 52,
        "vix_blend": {"weight": 0.5, "bias": 0.15},
        "t_df_by_horizon_days": [[7, 4.0], [30, 5.0], [90, 7.0], [365, 12.0]],
        "event_factor_shocks": {"recession": {"shock": {"SPY": -0.12, "BTC": -0.2, "TLT": 0.06},
                                              "se": {"SPY": 0.01, "BTC": 0.03, "TLT": 0.01},
                                              "n_markets": 40, "n_events": 12}},
    }


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())
    yield
    quant.clear_pack_override()


class PlanContainer(FakeContainer):
    @cached_property
    def plan(self):
        return PlanServiceImpl(self)


def rebuild(m: dict, horizon: int, vol: list[float] | None = None) -> np.ndarray:
    """engine/src/whatif.rs covariance from the model's parts (no overrides)."""
    t = horizon / 365.0
    n = len(m["values"])
    ev_var = np.zeros(n)
    for e in m["events"]:
        q = e["prob"]
        d = np.array(e["deltas"]) * math.sqrt(min(1.0, t / max(e["years_to_resolution"], 1e-6)))
        ev_var += q * (1 - q) * d**2
    v = np.array(vol if vol is not None else m["vol"])
    v = np.sqrt(np.maximum(v**2 - ev_var / t, 0.5 * v**2))
    cov = np.array(m["corr"]) * np.outer(v, v)
    return (1 - m["shrink"]) * cov + m["shrink"] * np.diag(np.diag(cov))


# ------------------------------------------------------------------ fallbacks


def test_no_pack_is_todays_model():
    quant.set_pack(None)
    c = FakeContainer()
    m = run(c.risk.model("s", 90))
    assert m["shrink"] == pytest.approx(0.10) and m["student_t_df"] == 5.0
    corr, vol = c.risk.cov_model.parts([c.risk.graph.profile(h) for h in run(c.risk.analysis("s")).holdings])
    np.testing.assert_allclose(m["corr"], corr)
    np.testing.assert_allclose(m["vol"], vol)
    assert set(m["quant"]["vol_source"]) == {"prior"} and m["quant"]["enabled"] is False
    assert quant.factor_route("recession", 1, c.risk.graph.profile_for_symbol("NVDA")) is None


def test_switch_off_flag_wins_over_a_pack(monkeypatch):
    quant.set_pack(full_pack())
    monkeypatch.setenv("SIDEREON_QUANT", "0")
    assert quant.get_pack() is None and quant.t_df(365, 5.0) == 5.0
    assert run(FakeContainer().risk.model("s", 90))["shrink"] == pytest.approx(0.10)


def test_partial_pack_falls_back_section_by_section():
    pack = full_pack()
    pack["factor_cov_annual"] = [[1.0, 0.0]]  # malformed: the correlation stays the prior model
    del pack["event_factor_shocks"]
    pack["class_garch"]["equity_single"] = {"alpha": 0.5, "gamma": 0.2, "beta": 0.6, "long_run_vol": 0.3}  # p >= 1
    quant.set_pack(pack)
    p = quant.get_pack()
    assert p.factor_cov is None and p.class_garch("equity_single") is None and p.class_garch("bond") is not None
    assert p.event_shock("recession") is None and p.t_df(90) == pytest.approx(7.0)
    c = FakeContainer()
    m = run(c.risk.model("s", 90))
    assert m["shrink"] == pytest.approx(0.10) and m["student_t_df"] == pytest.approx(7.0)
    assert m["inputs"]["student_t_df"] == m["student_t_df"]
    quant.set_pack({"t_df_by_horizon_days": [[30, 5.0], [365, 10.0]]})
    assert quant.t_df(30, 5.0) == pytest.approx(5.0) and quant.t_df(1000, 5.0) == pytest.approx(10.0)
    mid = math.exp((math.log(30) + math.log(365)) / 2)
    assert quant.t_df(mid, 5.0) == pytest.approx(7.5)  # linear in log days


# ------------------------------------------------------------------ GARCH and betas


def test_gjr_garch_recursion_matches_hand_computation():
    a, g, b, lr = 0.05, 0.10, 0.85, 0.0004
    omega = lr * (1 - a - g / 2 - b)
    s2 = lr
    for r in (0.01, -0.02, 0.03):
        s2 = omega + (a + (g if r < 0 else 0.0)) * r * r + b * s2
    assert s2 == pytest.approx(0.0003967125)
    assert quant.gjr_garch_next([0.01, -0.02, 0.03], a, g, b, lr) == pytest.approx(0.0003967125)
    p = quant.persistence(a, g, b)
    assert quant.term_variance(2 * lr, lr, p, 1) == pytest.approx(2 * lr)
    assert quant.term_variance(2 * lr, lr, p, 2) == pytest.approx((2 * lr + lr + p * lr) / 2)
    assert quant.term_variance(2 * lr, lr, p, 10_000) == pytest.approx(lr, rel=5e-3)


def test_weekly_closes_take_the_friday_close():
    day = 86400
    series = [(FRIDAY - 4 * day, 100.0), (FRIDAY, 110.0), (FRIDAY + day, 111.0), (FRIDAY + WEEK, 121.0)]
    closes = quant.weekly_closes(series)
    assert list(closes.values()) == [110.0, 121.0]  # Saturday's crypto print belongs to the next week
    assert list(quant.weekly_returns(series).values()) == [pytest.approx(math.log(121 / 110))]


def test_betas_shrink_to_the_prior_with_short_history():
    rng = np.random.default_rng(1)
    var_f = np.array([0.16**2 / 52])
    prior = np.array([1.0])

    def fit(n):
        x = rng.normal(0, math.sqrt(var_f[0]), (n, 1))
        y = 2.0 * x[:, 0] + rng.normal(0, 0.01, n)
        return quant.ridge_betas(y, x, prior, 52.0, var_f, 0.03**2)

    short, short_var, _ = fit(6)
    long, long_var, _ = fit(2000)
    assert 1.0 < short[0] < 1.6  # mostly the prior
    assert long[0] == pytest.approx(2.0, abs=0.05)  # mostly the data
    assert long_var[0] < short_var[0]
    b0, bv0, s0 = quant.ridge_betas(np.zeros(0), np.zeros((0, 1)), prior, 52.0, var_f, 0.03**2)
    assert b0[0] == 1.0 and s0 == pytest.approx(0.03**2) and bv0[0] > 0


def _series(weekly: np.ndarray, start: float = 100.0) -> list[tuple[int, float]]:
    px = start * np.exp(np.concatenate([[0.0], np.cumsum(weekly)]))
    return [(FRIDAY + i * WEEK, float(p)) for i, p in enumerate(px)]


def test_live_estimates_from_cached_prices_drive_vol_and_betas():
    quant.set_pack(full_pack())
    rng = np.random.default_rng(3)
    spy = rng.normal(0, 0.16 / math.sqrt(52), 52)
    calm = 0.5 * spy + rng.normal(0, 0.002, 52)
    stressed = np.concatenate([calm[:44], -np.abs(rng.normal(0, 0.08, 8))])  # a sell-off in the last two months

    class History:
        async def _series(self, key, spec):
            return {"yahoo:SPY": _series(spy), "yahoo:CALM": _series(calm), "yahoo:HOT": _series(stressed)}.get(key, [])

    class Portfolio_:
        def __init__(self, p):
            self.p = p

        async def get_portfolio(self, session):
            return self.p

        async def price_keys(self, session):
            return {"acc1:CALM": "yahoo:CALM", "acc1:HOT": "yahoo:HOT"}

    p = Portfolio(accounts=[], holdings=[holding("CALM", "Calm Corp", "equity", 50_000, 100_000),
                                         holding("HOT", "Hot Corp", "equity", 50_000, 100_000)], total_value_usd=100_000)
    c = FakeContainer(portfolio=p)
    c.portfolio = Portfolio_(p)
    c.portfolio_history = History()
    graph = get_factor_graph()
    profiles = {h.id: graph.profile(h) for h in p.holdings}
    risks = run(quant.store().prepare(c, "s", p.holdings, profiles, wait=True))
    calm_r, hot_r = risks["acc1:CALM"], risks["acc1:HOT"]
    assert calm_r.source == hot_r.source == "own" and calm_r.n_weeks == 52
    assert hot_r.next_var > calm_r.next_var  # GJR reacts to the recent negative shocks
    spy_beta = calm_r.betas[FACTORS.index("SPY")]
    assert 0.5 < spy_beta < 1.0  # data say 0.5, prior 1.0 (QQQ prior 0.2 untouched: no QQQ series)
    assert calm_r.betas[FACTORS.index("QQQ")] == pytest.approx(0.2)
    parts = quant.covariance_parts([profiles["acc1:CALM"], profiles["acc1:HOT"]], [calm_r, hot_r], 30,
                                   np.eye(2), np.array([0.3, 0.3]), 0.1)
    assert parts.sources == ["garch", "garch"] and parts.shrink == 0.0
    assert parts.vol[1] > parts.vol[0]
    long = quant.covariance_parts([profiles["acc1:HOT"]], [hot_r], 3650, np.eye(1), np.array([0.3]), 0.1)
    assert long.vol[0] < parts.vol[1]  # a stressed vol decays toward its long-run level with the horizon
    assert long.vol[0] == pytest.approx(parts.vol_long_run[1], rel=0.05)


# ------------------------------------------------------------------ covariance


def test_factor_covariance_is_psd_and_the_browser_rebuild_is_exact():
    quant.set_pack(full_pack())
    c = FakeContainer()
    m = run(c.risk.model("s", 90))
    assert m["shrink"] == 0.0 and m["student_t_df"] == pytest.approx(7.0) == m["inputs"]["student_t_df"]
    corr = np.array(m["corr"])
    assert np.allclose(corr, corr.T) and np.allclose(np.diag(corr), 1.0)
    assert np.linalg.eigvalsh(corr).min() > -1e-9
    cov = np.array(m["inputs"]["cov"])
    assert np.linalg.eigvalsh(cov).min() > -1e-9
    np.testing.assert_allclose(rebuild(m, 90), cov, rtol=1e-6, atol=1e-12)
    # other horizons: the horizon's own vols (vol_by_horizon) rebuild the server's inputs too
    a = run(c.risk.analysis("s"))
    want = c.risk.sim_inputs(a, 30)
    want.pop("events")
    np.testing.assert_allclose(rebuild(m, 30, m["quant"]["vol_by_horizon"]["30"]), np.array(want["cov"]),
                               rtol=1e-6, atol=1e-12)
    syms = [x["symbol"] for x in m["assets"]]
    usdc, btc, spy = syms.index("USDC"), syms.index("BTC"), syms.index("SPY")
    assert corr[usdc, btc] == 0.0 and corr[btc, spy] > 0
    assert m["quant"]["vol_source"][btc] == "prior"  # known ticker without a price series keeps its listed vol


def test_simulation_reports_engine_path_metrics():
    quant.set_pack(full_pack())
    c = FakeContainer()
    sim = run(c.risk.simulate("s", SimulationRequest(horizon_days=90)))
    if quant.engine_kwargs(c.risk.engine):
        assert sim.certainty_equivalent is not None and sim.certainty_equivalent < sim.expected_usd
        assert 0.0 <= sim.prob_drawdown_20 <= 1.0 and sim.drawdown_p95 >= sim.drawdown_median >= 0.0
        assert 0.0 <= sim.prob_recover <= 1.0
    assert quant.crra_ce(np.array([5.0, 5.0]), np.array([1.0, 3.0])) == pytest.approx(5.0)
    hist = {"histogram": [[90.0, 100.0, 1], [100.0, 110.0, 1]]}
    assert 95.0 < quant.certainty_equivalent(hist) < 100.0  # risk costs something at gamma 4


# ------------------------------------------------------------------ impact


def test_fitted_route_sign_follows_polarity():
    quant.set_pack(full_pack())
    g = get_factor_graph()
    nvda, tlt, usdc = g.profile_for_symbol("NVDA"), g.profile_for_symbol("TLT"), g.profile_for_symbol("USDC")
    up, down = quant.factor_route("recession", 1, nvda), quant.factor_route("recession", -1, nvda)
    assert up.delta < 0 < down.delta and up.delta == pytest.approx(-down.delta) and up.se > 0
    assert quant.factor_route("recession", 1, tlt).delta > 0
    assert quant.factor_route("recession", 1, usdc) is None and quant.factor_route("recession", 0, nvda) is None
    assert quant.factor_route("fed_rates", 1, nvda) is None  # no fitted shock for this factor


def test_impact_blends_the_fitted_route_by_precision():
    # strong data dominate, weak data barely move the prior, contested signs meet in between
    strong, w_strong = combine_factor_route(-0.05, -0.20, 0.005)
    assert -0.20 < strong < -0.12 and w_strong > 0.6  # significant, same sign: mostly the data (model error caps it)
    assert combine_factor_route(-0.05, -0.20, 1.0) == (-0.05, 0.0)  # insignificant: the prior stands
    mid, w_mid = combine_factor_route(-0.05, 0.05, 0.01)
    assert -0.05 < mid < 0 and 0 < w_mid < 1  # significant, opposite sign: shrinks the prior, never flips it
    assert combine_factor_route(-0.05, 0.02, 0.0001)[0] == pytest.approx(-0.05 * 0.25)
    assert combine_factor_route(0.0, -0.1, 0.01) == (-0.1, 1.0) and combine_factor_route(0.0, -0.1, 0.1) == (0.0, 0.0)

    g = get_factor_graph()
    market = next(m for m in MARKETS if m.id == "polymarket:102")  # "US recession in 2027?"
    quant.set_pack(None)
    prior = PriorModel(g).estimate(market, g.profile_for_symbol("SPY"), None)
    quant.set_pack(full_pack())
    fitted = PriorModel(g).estimate(market, g.profile_for_symbol("SPY"), None)
    assert prior.factor == fitted.factor == "recession" and prior.data_weight == 0.0
    assert fitted.delta < 0 and prior.delta < 0 and fitted.data_weight > 0.5
    assert fitted.confidence >= prior.confidence and "past markets" in fitted.rationale


# ------------------------------------------------------------------ hedge size (M8)


def test_theta_edge_cases():
    w, move = 100_000.0, 10_000.0
    assert quant.hedge_theta(w, 0.25, 0.30, move) == 1.0  # cheaper than fair: full cover
    assert quant.hedge_theta(w, 0.30, 0.30, move) == 1.0  # fair: full cover
    assert quant.hedge_theta(w, 0.60, 0.30, move) == 0.0  # overpriced: none
    assert quant.hedge_theta(w, 0.30, 0.30, 0.0) == 0.0
    fees = [quant.hedge_theta(w, 0.30 + f, 0.30, move) for f in (0.001, 0.003, 0.005, 0.01)]
    assert all(a > b for a, b in itertools.pairwise(fees)) and 0 < fees[0] < 1
    gammas = [quant.hedge_theta(w, 0.305, 0.30, move, gamma=g) for g in (2.0, 4.0, 8.0)]
    assert all(a < b for a, b in itertools.pairwise(gammas))
    # quant/03 section 4.2 recession example: |D| 14% of W, q 0.30, c' 0.335, gamma 4 -> about 0.71
    assert quant.hedge_theta(125_000, 0.335, 0.30, 0.144 * 125_000) == pytest.approx(0.71, abs=0.01)


def test_automatic_quote_skips_overpriced_insurance():
    wide = make_market("polymarket:102", "US recession in 2027?", 0.30, days=200, spread=0.60)
    c = FakeContainer(markets=[wide if m.id == "polymarket:102" else m for m in MARKETS])
    q = run(c.hedge.quote("s", HedgeQuoteRequest(market_id="polymarket:102")))
    assert q.shares == 0 and q.theta == 0.0 and "Not worth covering" in q.note
    fixed = run(c.hedge.quote("s", HedgeQuoteRequest(market_id="polymarket:102", coverage=0.5)))
    assert fixed.shares > 0  # an explicit coverage still sizes the hedge
    fair = run(FakeContainer().hedge.quote("s", HedgeQuoteRequest(market_id="polymarket:102")))
    assert fair.theta == 1.0 and fair.shares > 0 and fair.expected_cost_usd == pytest.approx(0.0, abs=0.01)


# ------------------------------------------------------------------ plan (M8 ranking)


def test_plan_ranks_by_certainty_equivalent_with_a_pack():
    quant.set_pack(full_pack())
    c = PlanContainer()
    p = run(c.plan.plan("s", 90))
    assert p.gamma == quant.GAMMA
    if not quant.engine_kwargs(c.risk.engine):
        pytest.skip("engine without certainty equivalent")
    floor = max(quant_floor(p.start_value_usd), 0)
    ranks = [s.ce_gain_usd for s in p.steps]
    assert ranks == sorted(ranks, reverse=True)
    for s in p.steps:
        assert s.ce_gain_usd > floor and s.gain_usd > 0 and s.why.startswith("Cuts your bad case by $")
        if s.kind == "protect":
            assert 0 < s.theta <= 1 and s.quote.theta == s.theta
    sim = run(c.risk.simulate("s", SimulationRequest(horizon_days=90)))
    assert p.baseline.p5_usd == pytest.approx(sim.percentiles["p5"], abs=0.01)


def quant_floor(start: float) -> float:
    from app.services.plan import MIN_CE_SHARE, MIN_CE_USD

    return max(MIN_CE_SHARE * start, MIN_CE_USD)


def test_do_nothing_is_a_valid_plan():
    cash = Portfolio(accounts=[], holdings=[holding("USDC", "USD Coin", "stablecoin", 50_000, 50_000)],
                     total_value_usd=50_000)
    p = run(PlanContainer(portfolio=cash).plan.plan("s", 90))
    assert p.steps == [] and p.gain_usd == 0
    # overpriced protection everywhere: no protect step survives
    dear = [m.model_copy(update={"spread": 0.4}) for m in MARKETS]
    p = run(PlanContainer(markets=dear, portfolio=demo_portfolio()).plan.plan("s", 90))
    assert not [s for s in p.steps if s.kind == "protect"]


def test_vix_blend_scales_by_the_assets_relative_vol():
    pack = full_pack()
    pack["vix_blend"] = {"weight": 0.3, "bias": 0.15, "applies_to": ["equity_single", "etf_equity"],
                         "by_class": {"etf_equity": {"weight": 0.1, "bias": 0.15}}}
    quant.set_pack(pack)
    p = quant.get_pack()
    assert p.vix_blend("etf_equity") == (0.1, 0.15) and p.vix_blend("equity_single") == (0.3, 0.15)
    assert p.vix_blend("crypto_major") is None
    fs = quant.FactorState({}, {}, 0.40, 0.0, {"SPY": 0.02})
    calm = quant.blended(0.15, "etf_equity", 0.02, p, fs)  # VIX at 40: an S&P-like fund's vol jumps toward it
    assert calm == pytest.approx(math.exp(0.1 * math.log(0.15) + 0.9 * (math.log(0.40) - 0.15)))
    assert quant.blended(0.15, "etf_equity", 0.04, p, fs) > calm  # twice as volatile as the S&P: twice the IV
    assert quant.blended(0.6, "crypto_major", 0.08, p, fs) == 0.6
    assert quant.blended(0.15, "etf_equity", 0.02, p, quant.FactorState({}, {}, None, 0.0, {"SPY": 0.02})) == 0.15


def test_the_shipped_pack_parses():
    if not quant.PACK_PATH.exists():
        pytest.skip("no model pack yet")
    import json

    quant.set_pack(json.loads(quant.PACK_PATH.read_text(encoding="utf-8")))
    p = quant.get_pack()
    assert p.k == 12 and p.factor_cov is not None and np.linalg.eigvalsh(p.factor_cov).min() > 0
    assert all(p.class_garch(c) is not None for c in ("equity_single", "etf_equity", "crypto_major", "crypto_alt"))
    assert p.t_df(90) is not None and p.beta_prior_weeks >= 0
    c = FakeContainer()
    m = run(c.risk.model("s", 90))
    assert m["quant"]["enabled"] and m["shrink"] == 0.0
    assert np.linalg.eigvalsh(np.array(m["inputs"]["cov"])).min() > -1e-9
