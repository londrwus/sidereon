"""Best mix for gain (services/best_mix): most expected 1y gain at a bad case no worse than today's (mean-CVaR LP)."""
import asyncio

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer, demo_portfolio, holding

from app.api import risk as risk_api
from app.deps import get_container
from app.domain.models import BestMix, Holding, Portfolio
from app.services import best_mix as bm


def run(coro):
    return asyncio.run(coro)


def _analysis(p: Portfolio | None = None):
    c = FakeContainer(portfolio=p)
    return c, run(c.risk.analysis("s"))


def _market(n: int = 3000, seed: int = 1) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Four risky assets on one market factor with different pay for risk, plus cash at 4%; (g, m, vol)."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((n, 1))
    vol = np.array([0.15, 0.25, 0.45, 0.7])
    beta = np.array([0.8, 0.9, 1.0, 1.0])
    m = np.array([0.08, 0.14, 0.12, 0.2, 0.04])
    logs = (m[:4] - 0.5 * vol ** 2) + vol * (beta * z + np.sqrt(1 - beta ** 2) * rng.standard_normal((n, 4)))
    g = np.column_stack([np.exp(logs), np.full(n, 1.04)])
    return g, m, vol


# --------------------------------------------------------------------------------------------- the optimiser
def test_solver_respects_sum_bounds_turnover_and_tails():
    g, m, _ = _market()
    s = g.shape[0]
    f = np.full(s, 0.1)  # a fixed holding worth 10% of the portfolio, flat
    x0 = np.array([0.3, 0.1, 0.2, 0.1, 0.2])
    lo, hi = 0.5 * x0, np.maximum(x0, 0.35)
    cost = np.array([0.001, 0.001, 0.003, 0.003, 0.0])
    for t in (0.05, 0.12, None):
        x = bm.solve(m, g, f, x0, lo, hi, cost, turnover=t)
        assert x.sum() == pytest.approx(x0.sum(), abs=1e-7)
        assert np.all(x >= lo - 1e-8) and np.all(x <= hi + 1e-8)
        if t is not None:
            assert np.clip(x - x0, 0, None).sum() <= t + 1e-7
        assert bm.within_tails(x, x0, g, f, cost, tol=1e-7)  # no worse average of the worst 5% / 10%
        assert (x - x0) @ m - cost @ np.abs(x - x0) >= -1e-9  # never less expected value
    assert (bm.solve(m, g, f, x0, lo, hi, cost) - x0) @ m > 0.003  # and here clearly more


def test_already_optimal_mix_has_no_trades():
    g, m, _ = _market()
    f = np.zeros(g.shape[0])
    x0 = np.full(5, 0.2)
    lo, hi, cost = np.zeros(5), np.full(5, 0.6), np.array([0.001, 0.001, 0.003, 0.003, 0.0])
    best = bm.solve(m, g, f, x0, lo, hi, cost)
    again = bm.clean(bm.solve(m, g, f, best, lo, hi, cost), best, 0.01)
    assert np.allclose(again, best)


def test_order_moves_adds_up_and_frees_room_first():
    g, m, _ = _market()
    f = np.zeros(g.shape[0])
    x0 = np.full(5, 0.2)
    cost = np.zeros(5)
    x = bm.solve(m, g, f, x0, np.zeros(5), np.full(5, 0.6), cost)
    moves = bm.order_moves(x0, x, m, g, f, cost)
    d = np.zeros(5)
    for i, j, amt in moves:
        d[i] -= amt
        d[j] += amt
        assert amt > 0
    assert np.allclose(d, x - x0, atol=1e-9)


def test_shrinkage_toward_equal_pay_for_risk():
    _, m, vol = _market()
    risky = np.array([True, True, True, True, False])
    vols = np.append(vol, 0.0)
    out = bm.shrink_means(m, risky, vols)
    assert out[4] == m[4]  # cash keeps its rate
    k = (m[:4] - 0.04).sum() / vol.sum()
    prior = 0.04 + k * vol
    assert np.allclose(out[:4], prior + 0.5 * (m[:4] - prior))
    on_prior = np.append(prior, 0.04)
    assert np.allclose(bm.shrink_means(on_prior, risky, vols), on_prior)  # nothing to shrink
    grand = bm.shrink_means(m, risky)  # without vols: the grand mean
    assert grand[:4].mean() == pytest.approx(m[:4].mean())


def test_turnover_cap():
    assert bm.turnover_cap(0.06) == pytest.approx(0.06)  # a short way: all of it
    assert bm.turnover_cap(0.3) == pytest.approx(0.15)  # half the way
    assert bm.turnover_cap(0.9) == pytest.approx(bm.TURNOVER_MAX)


# --------------------------------------------------------------------------------------------- the service
def _check(r: BestMix, total: float) -> None:
    """The answer's invariants: sums, bounds, turnover, more expected value, a bad case no worse than today's."""
    tol = bm.BAD_TOL * total + 0.01
    assert r.after.bad_case_usd >= r.before.bad_case_usd - tol
    assert r.after.worst_avg_usd >= r.before.worst_avg_usd - tol
    if r.status != "ok":
        return
    moved = [h for h in r.holdings if not h.fixed]
    assert sum(h.target_usd for h in moved) == pytest.approx(sum(h.current_usd for h in moved), abs=1.0)
    assert all(h.target_usd >= 0.5 * h.current_usd - 0.01 for h in moved)  # never more than half of a holding
    buys = sum(t.usd for t in r.trades if t.side == "buy")
    sells = sum(t.usd for t in r.trades if t.side == "sell")
    assert buys == pytest.approx(sells, abs=1.0)
    assert r.turnover_usd == pytest.approx(buys, abs=1.0)
    assert r.turnover_share <= r.turnover_cap_share + 1e-6
    assert sum(s.usd for s in r.steps) == pytest.approx(buys, abs=1.0)
    assert r.expected_gain_usd >= max(bm.MIN_GAIN_SHARE * total, 10.0)
    assert r.after.expected_usd == pytest.approx(r.before.expected_usd + r.expected_gain_usd, abs=0.05)
    assert sum(s.gain_usd for s in r.steps) == pytest.approx(r.expected_gain_usd, abs=0.05)
    assert r.steps[-1].cumulative == r.after
    assert all(t.why for t in r.trades) and all(s.why for s in r.steps)


def test_demo_portfolio_gains_at_the_same_bad_case():
    c, a = _analysis()
    r = bm.BestMixAdvisor(c.risk).compute(a)
    assert r.status == "ok" and r.horizon_days == 365
    assert r.after.expected_usd > r.before.expected_usd
    assert "expected" in r.headline
    _check(r, a.total)


def test_before_matches_the_forecast():
    from app.domain.models import SimulationRequest

    c, a = _analysis()
    r = bm.BestMixAdvisor(c.risk).compute(a)
    sim = run(c.risk.simulate("s", SimulationRequest(horizon_days=365)))
    assert r.before.expected_usd == pytest.approx(sim.expected_usd - sim.start_value_usd, abs=1.0)
    assert r.before.bad_case_usd == pytest.approx(sim.percentiles["p5"] - sim.start_value_usd, abs=1.0)
    assert r.before.worst_avg_usd == pytest.approx(-sim.cvar95_usd, abs=1.0)


def test_deterministic():
    c, a = _analysis()
    adv = bm.BestMixAdvisor(c.risk)
    assert adv.compute(a).model_dump() == adv.compute(a).model_dump()


@pytest.mark.parametrize("rows", [
    [("NVDA", "NVIDIA", "equity", 30_000), ("BTC", "Bitcoin", "crypto", 25_000), ("SPY", "SPDR S&P 500", "etf", 35_000),
     ("USDC", "USD Coin", "stablecoin", 10_000)],
    [("SPY", "SPDR S&P 500", "etf", 150.0), ("USDC", "USD Coin", "stablecoin", 850.0)],
    [("BTC", "Bitcoin", "crypto", 600.0), ("NVDA", "NVIDIA", "equity", 300.0), ("USDC", "USD Coin", "stablecoin", 100.0)],
])
def test_never_raises_the_bad_case(rows):
    total = sum(r[3] for r in rows)
    p = Portfolio(accounts=[], holdings=[holding(s, n, cl, v, total) for s, n, cl, v in rows], total_value_usd=total)
    c, a = _analysis(p)
    r = bm.BestMixAdvisor(c.risk).compute(a)
    assert r.status in ("ok", "close")
    _check(r, total)


def test_already_best_mix_is_close(monkeypatch):
    """One unrestricted round reaches the best mix; a second read on that mix finds little or nothing to trade."""
    monkeypatch.setattr(bm, "TURNOVER_MIN", 1.0)
    monkeypatch.setattr(bm, "TURNOVER_MAX", 1.0)
    c, a = _analysis()
    first = bm.BestMixAdvisor(c.risk).compute(a)
    assert first.status == "ok"
    target = {h.symbol: h.target_usd for h in first.holdings}
    total = sum(target.values())
    hs = [h.model_copy(update={"value_usd": target[h.symbol], "price_usd": target[h.symbol],
                               "weight": target[h.symbol] / total}) for h in a.portfolio.holdings]
    c2, a2 = _analysis(Portfolio(accounts=[], holdings=hs, total_value_usd=total))
    second = bm.BestMixAdvisor(c2.risk).compute(a2)
    assert second.status == "close" or second.expected_gain_usd < 0.5 * first.expected_gain_usd
    if second.status == "close":
        assert not second.trades and not second.steps and second.after == second.before


def _with_fixed() -> Portfolio:
    def h(**kw) -> Holding:
        kw.setdefault("account_id", "a")
        kw.setdefault("name", kw["symbol"])
        return Holding(**kw)

    base = demo_portfolio().holdings
    extra = [
        h(id="phx:USDC", symbol="USDC-M", asset_class="stablecoin", quantity=2000, price_usd=1.0, value_usd=2000,
          source="phoenix"),
        h(id="phx:NVDA", symbol="NVDA-PERP", asset_class="equity", quantity=-10, price_usd=150.0, value_usd=-1500,
          source="phoenix", exit_price_usd=180.0),
        h(id="acc1:DUST", symbol="AAPL", asset_class="equity", quantity=0.1, price_usd=200.0, value_usd=20.0,
          source="demo"),
    ]
    hs = base + extra
    return Portfolio(accounts=[], holdings=hs, total_value_usd=sum(x.value_usd for x in hs))


def test_fixed_positions_stay_put():
    c, a = _analysis(_with_fixed())
    r = bm.BestMixAdvisor(c.risk).compute(a)
    rows = {h.symbol: h for h in r.holdings}
    for sym in ("USDC-M", "NVDA-PERP", "AAPL"):
        assert rows[sym].fixed and rows[sym].target_usd == pytest.approx(rows[sym].current_usd)
    traded = {t.symbol for t in r.trades} | {s.sell for s in r.steps} | {s.buy for s in r.steps}
    assert not traded & {"USDC-M", "NVDA-PERP", "AAPL"}
    assert any("perp" in n for n in r.notes)
    _check(r, a.total)


def test_nothing_to_move():
    p = Portfolio(accounts=[], holdings=[holding("SPY", "SPDR S&P 500", "etf", 5000.0, 5000.0)],
                  total_value_usd=5000.0)
    c, a = _analysis(p)
    r = bm.BestMixAdvisor(c.risk).compute(a)
    assert r.status == "none" and not r.trades and not r.steps


def test_route():
    c = FakeContainer()
    app = FastAPI()
    app.include_router(risk_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    with TestClient(app) as client:
        res = client.get("/api/risk/best-mix", headers={"X-Sidereon-Session": "bm"})
    assert res.status_code == 200
    body = BestMix.model_validate(res.json())
    assert body.status in ("ok", "close") and body.holdings
