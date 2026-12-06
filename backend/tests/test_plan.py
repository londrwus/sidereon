import asyncio
from functools import cached_property

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer, demo_portfolio, holding

from app.core.cache import MemoryCache
from app.domain.models import Holding, Portfolio, SimulationRequest
from app.services.plan import PlanServiceImpl, short_event, short_name


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


class PlanContainer(FakeContainer):
    @cached_property
    def plan(self):
        return PlanServiceImpl(self)


def test_short_event_copy():
    assert short_event("Will China blockade Taiwan by December 31, 2027?") == "China blockade Taiwan in 2027"
    assert short_event("US recession by end of 2027?") == "US recession in 2027"
    assert short_event("Will Bitcoin dip to $40000 by December 31, 2026?") == "Bitcoin dip to $40,000 in 2026"
    s = short_event("Russia military action against an EU country by December 31, 2026?", 26)
    assert s == "Russia military action" and len(s) <= 26
    assert short_event("Will the US ban Nvidia H20 chip exports to China by March 31?", 26).startswith("US ban Nvidia")
    h = holding("NVDA", "NVIDIA Corporation", "equity", 1, 1)
    assert short_name(h) == "Nvidia"
    assert short_name(holding("VWRL", "Vanguard FTSE All-World UCITS ETF", "etf", 1, 1)) == "VWRL"


def test_plan_steps_are_ranked_and_read_on_the_same_paths():
    c = PlanContainer()
    p = run(c.plan.plan("s", 90, 0.5))
    assert p.horizon_days == 90 and p.start_value_usd == pytest.approx(100_000)
    # the baseline is exactly what /risk/simulate (and the in-browser cone) shows
    sim = run(c.risk.simulate("s", SimulationRequest(horizon_days=90)))
    assert p.baseline.p5_usd == pytest.approx(sim.percentiles["p5"], abs=0.01)
    assert p.baseline.bad_case_usd == pytest.approx(sim.percentiles["p5"] - sim.start_value_usd, abs=0.01)
    assert p.baseline.prob_loss_10pct == pytest.approx(sim.prob_loss_10pct, abs=1e-4)

    assert 1 <= len(p.steps) <= 5 and p.verdict == "act"
    assert [s.rank for s in p.steps] == list(range(1, len(p.steps) + 1))
    bar = max(0.0005 * p.start_value_usd, 10.0)
    # stacked: each step is read on top of the ones before it (before/after are cumulative)
    prev = p.baseline
    for s in p.steps:
        assert s.before == prev
        assert s.gain_usd == pytest.approx(s.after.bad_case_usd - s.before.bad_case_usd, abs=0.02)
        assert s.gain_usd > 0 and s.marginal_ce_gain_usd == s.ce_gain_usd and s.marginal_ce_gain_usd > bar
        assert s.stack_bad_case_usd == s.after.bad_case_usd
        prev = s.after
    assert p.with_plan == p.steps[-1].after
    assert [x.step_id for x in p.stack] == [None, *[s.id for s in p.steps]]
    assert p.stack[0].bad_case_usd == p.baseline.bad_case_usd and p.stack[-1].bad_case_usd == p.with_plan.bad_case_usd
    stack_ce = [x.ce_gain_usd for x in p.stack]
    for k, s in enumerate(p.steps, 1):
        assert s.stack_ce_gain_usd == stack_ce[k]
        assert stack_ce[k] - stack_ce[k - 1] == pytest.approx(s.marginal_ce_gain_usd, abs=0.02)
    assert p.ce_gain_usd == pytest.approx(stack_ce[-1], abs=0.02)
    assert p.headline.startswith(f"{len(p.steps)} small step") and p.headline.endswith("better bad case")
    assert p.with_plan.bad_case_usd > p.baseline.bad_case_usd
    assert p.gain_usd == pytest.approx(p.with_plan.bad_case_usd - p.baseline.bad_case_usd, abs=0.02)
    assert p.cost_usd == pytest.approx(sum(s.cost_usd for s in p.steps), abs=0.02)
    assert p.payout_usd == pytest.approx(sum(s.payout_usd or 0 for s in p.steps), abs=0.02)
    assert 0 <= p.upside_kept <= 1 and 0 <= p.coverage_now <= p.coverage_with_plan <= 1


def test_protect_steps_carry_the_hedge_quote():
    c = PlanContainer()
    p = run(c.plan.plan("s"))
    protect = [s for s in p.steps if s.kind == "protect"]
    assert protect, "the fake portfolio has events worth covering"
    for s in protect:
        assert s.id == f"protect:{s.market_id}" and s.quote is not None and s.quote.market_id == s.market_id
        assert s.cost_usd == pytest.approx(s.quote.cost_usd) and s.payout_usd == pytest.approx(s.quote.payout_usd)
        assert s.cost_usd < s.payout_usd
        assert s.title.startswith("Cover ") and len(s.title.split()) <= 7
        assert s.caption.startswith("HITS ") and s.symbols and s.symbols[0] == s.symbol
        assert s.cta == "Review" and s.trade is None and 0 < (s.prob or 0) < 1
    assert p.coverage_with_plan > 0


def test_trims_target_the_tail_driver_into_the_users_stablecoin():
    c = PlanContainer()
    p = run(c.plan.plan("s"))
    trims = [s for s in p.steps if s.kind == "rebalance"]
    assert trims, "NVDA (30%) and BTC dominate the fake portfolio's bad tail"
    for rb in trims:
        assert rb.symbol not in ("SPY", "USDC")  # never the broad index fund or the cash
        assert rb.symbols == [rb.symbol, "USDC"] and rb.trade.into == "USDC" and rb.cta == "Show me"
        assert rb.title == f"Trim {'Nvidia' if rb.symbol == 'NVDA' else 'Bitcoin'} into USDC" and rb.cost_usd == 0
        assert rb.trade.to_weight < rb.trade.from_weight
        assert rb.trade.from_weight - rb.trade.to_weight <= rb.trade.from_weight / 3 + 1e-4  # at most a third
    assert len({s.symbol for s in trims}) == len(trims)  # one trim per holding


def test_trim_never_targets_a_broad_index_fund_or_cash():
    from test_intel_support import holding

    rows = [("SPY", "SPDR S&P 500", "etf", 70_000), ("USDC", "USD Coin", "stablecoin", 30_000)]
    port = Portfolio(accounts=[], holdings=[holding(s, n, k, v, 100_000) for s, n, k, v in rows],
                     total_value_usd=100_000)
    c = PlanContainer(portfolio=port)
    a = run(c.risk.analysis("s"))
    assert c.plan._trim_candidates(a, 90) == []
    p = run(c.plan.plan("s"))
    assert not [s for s in p.steps if s.kind == "rebalance"]
    # a concentrated single stock next to the index fund: only the stock is ever trimmed
    rows = [("NVDA", "NVIDIA", "equity", 45_000), ("SPY", "SPDR S&P 500", "etf", 45_000),
            ("USDC", "USD Coin", "stablecoin", 10_000)]
    port = Portfolio(accounts=[], holdings=[holding(s, n, k, v, 100_000) for s, n, k, v in rows],
                     total_value_usd=100_000)
    c = PlanContainer(portfolio=port)
    a = run(c.risk.analysis("s"))
    cands = c.plan._trim_candidates(a, 90)
    assert cands and {a.holdings[x.holding].symbol for x in cands} == {"NVDA"}
    assert all(x.w_from - x.w_to <= x.w_from / 3 + 1e-4 for x in cands)


def test_stacking_is_greedy_on_marginal_gains():
    """Redundant covers: B alone looks almost as good as A, but on top of A it adds nothing, so the second step is C
    (worse alone, better on top of A). Every step is judged with the accepted steps already applied."""
    from types import SimpleNamespace

    from app.services.plan import _Cand

    def out(ce_gain: float) -> dict:
        return {"percentiles": {"p50": 100_000.0, "p5": 80_000.0 + 10 * ce_gain, "p95": 120_000.0},
                "prob_loss_10pct": 0.1, "certainty_equivalent": 90_000.0 + ce_gain}

    table = {(): 0.0, (0,): 100.0, (1,): 90.0, (2,): 60.0, (0, 1): 105.0, (0, 2): 170.0, (1, 2): 150.0,
             (0, 1, 2): 175.0}
    seen = []

    def vals(prot, trims):
        return tuple(sorted(prot))

    def runner(key):
        seen.append(key)
        return out(table[key])

    runs = {"exact": out(0.0), "base": out(0.0), "vals": vals, "run": runner}
    a = SimpleNamespace(total=100_000.0)
    cands = [_Cand("protect", pair=j) for j in range(3)]
    acc = PlanServiceImpl(PlanContainer())._greedy(a, cands, runs)
    assert [x.cand.pair for x in acc] == [0, 2]
    assert [x.dce for x in acc] == [100.0, 70.0]  # marginal: 170 - 100, not C's 60 alone
    assert acc[1].before == acc[0].after
    assert seen[:3] == [(0,), (1,), (2,)] and set(seen[3:5]) == {(0, 1), (0, 2)} and seen[5:] == [(0, 1, 2)]


def test_empty_plan_when_nothing_clears_the_bar(monkeypatch):
    from app.services import materiality

    monkeypatch.setattr(materiality, "STEP_CE_SHARE", 1.0)  # no step can be worth the whole portfolio
    p = run(PlanContainer().plan.plan("s"))
    assert p.steps == [] and p.verdict == "fine" and p.headline == "Nothing urgent. Your plan is in good shape."
    assert p.with_plan == p.baseline and p.gain_usd == 0 and p.cost_usd == 0
    assert len(p.stack) == 1 and p.stack[0].step_id is None and p.stack[0].bad_case_usd == p.baseline.bad_case_usd


def test_rebalance_caption_names_the_account():
    from app.domain.models import Account

    base = demo_portfolio()
    p0 = base.model_copy(update={"accounts": [Account(id="acc1", provider="trading212", label="Trading 212")]})
    c = PlanContainer(portfolio=p0)
    rb = next(s for s in run(c.plan.plan("s")).steps if s.kind == "rebalance")
    w = f"{rb.trade.from_weight * 100:.0f}% → {rb.trade.to_weight * 100:.0f}%"
    assert rb.caption == f"TRADING 212 · {w}" and rb.trade.account_label == "Trading 212"


def test_plan_without_holdings_is_empty():
    c = PlanContainer(portfolio=Portfolio(accounts=[], holdings=[], total_value_usd=0))
    p = run(c.plan.plan("s"))
    assert p.steps == [] and p.gain_usd == 0 and p.cost_usd == 0 and p.baseline.bad_case_usd == 0
    assert p.verdict == "fine" and p.headline == "Nothing urgent. Your plan is in good shape."


def test_plan_is_cached_per_portfolio_horizon_and_coverage(monkeypatch):
    c = PlanContainer()
    calls = []
    orig = PlanServiceImpl._compute

    async def counting(self, *args):
        calls.append(args[2:])
        return await orig(self, *args)

    monkeypatch.setattr(PlanServiceImpl, "_compute", counting)
    a = run(c.plan.plan("s", 90, 0.5))
    b = run(c.plan.plan("s", 90, 0.5))
    assert len(calls) == 1 and a.model_dump() == b.model_dump()
    run(c.plan.plan("s", 30, 0.5))
    run(c.plan.plan("s", 90, 1.0))
    assert len(calls) == 3


def test_held_outcome_shares_count_as_coverage():
    c0 = PlanContainer()
    step = next(s for s in run(c0.plan.plan("s")).steps if s.kind == "protect")
    base = demo_portfolio()
    shares = Holding(id="acc2:pos", account_id="acc2", symbol=step.quote.side.upper(), name="position",
                     asset_class="prediction", quantity=step.quote.payout_usd, price_usd=0.3,
                     value_usd=0.3 * step.quote.payout_usd, source="polymarket", market_id=step.market_id)
    c = PlanContainer(portfolio=base.model_copy(update={"holdings": [*base.holdings, shares]}))
    p = run(c.plan.plan("s"))
    assert p.coverage_now > 0


def test_plan_route():
    from app.api import plan as plan_api
    from app.deps import get_container

    c = PlanContainer()
    app = FastAPI()
    app.include_router(plan_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    client = TestClient(app)
    r = client.get("/api/plan", params={"horizon_days": 90, "coverage": 0.5}, headers={"X-Sidereon-Session": "s"})
    assert r.status_code == 200
    body = r.json()
    assert {"baseline", "with_plan", "steps", "coverage_now", "upside_kept", "generated_at"} <= body.keys()
    assert body["steps"][0]["rank"] == 1 and body["steps"][0]["before"]["bad_case_usd"] < 0
    assert client.get("/api/plan", params={"coverage": 2}).status_code == 422
    assert client.get("/api/plan", params={"horizon_days": 0}).status_code == 422


def test_slow_quotes_fall_back_to_the_local_sizing(monkeypatch):
    from app.services import plan as plan_mod

    fast = run(PlanContainer().plan.plan("s"))
    monkeypatch.setattr(plan_mod, "QUOTE_WAIT", 0.05)
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())  # no cached plan or quote from the first run
    c = PlanContainer()
    used = []
    orig = plan_mod.PlanServiceImpl._local_quote
    monkeypatch.setattr(plan_mod.PlanServiceImpl, "_local_quote",
                        lambda self, *args: used.append(1) or orig(self, *args))
    real = c.hedge.quote

    async def slow(session, req):
        await asyncio.sleep(0.5)
        return await real(session, req)

    monkeypatch.setattr(c.hedge, "quote", slow)
    p = run(c.plan.plan("s"))
    a = {s.id: s for s in fast.steps if s.kind == "protect"}
    b = {s.id: s for s in p.steps if s.kind == "protect"}
    assert used and a.keys() == b.keys() and a
    for k, x in a.items():
        assert b[k].quote.shares == pytest.approx(x.quote.shares)
        assert b[k].cost_usd == pytest.approx(x.cost_usd) and b[k].gain_usd == pytest.approx(x.gain_usd)
        assert b[k].quote.executable_on_solana == x.quote.executable_on_solana
