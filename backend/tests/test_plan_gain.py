"""Gain steps in the plan: positive-EV bets, cash-into-holding adds and plug-in candidates, judged by the same
certainty-equivalent rule as protection (services/plan.py)."""
import asyncio
import dataclasses
from functools import cached_property
from types import SimpleNamespace

import pytest
from test_intel_support import MARKETS, FakeContainer, holding, make_market

from app.core.cache import MemoryCache
from app.domain.models import Holding, Portfolio
from app.services import quant
from app.services.plan import (
    ADD_MAX,
    TRIM_TO,
    BetLeg,
    GainCandidate,
    GainContext,
    LockedLeg,
    MoveLeg,
    PlanServiceImpl,
    _Cand,
    bet_candidates,
    plan_headline,
)

SWIFT = next(m for m in MARKETS if m.id == "polymarket:106")  # no holding moves with it


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


def container(portfolio=None, sources=None, fair_prob=None, markets=None):
    class C(FakeContainer):
        @cached_property
        def plan(self):
            return PlanServiceImpl(self, sources=sources, fair_prob=fair_prob)

    return C(markets=markets, portfolio=portfolio)


def spy_usdc(total: float, cash: float = 0.3) -> Portfolio:
    rows = [("SPY", "SPDR S&P 500", "etf", (1 - cash) * total), ("USDC", "USD Coin", "stablecoin", cash * total)]
    return Portfolio(accounts=[], holdings=[holding(s, n, k, v, total) for s, n, k, v in rows], total_value_usd=total)


def ctx(wealth: float, cash: float, fair=None) -> GainContext:
    return GainContext(session="s", analysis=None, horizon_days=90, wealth=wealth, gamma=quant.risk_gamma(wealth),
                       cash_usd=cash, fair_yes=fair or (lambda m: m.prob_adj))


def check_stack(p):
    """The invariants every plan keeps, gain steps included."""
    prev = p.baseline
    bar = max(0.0005 * p.start_value_usd, 10.0)
    for s in p.steps:
        assert s.before == prev and s.marginal_ce_gain_usd > bar
        assert s.gain_usd == pytest.approx(s.after.bad_case_usd - s.before.bad_case_usd, abs=0.02)
        if s.kind in ("protect", "rebalance"):
            assert s.gain_usd > 0
        prev = s.after
    assert len(p.steps) <= 5 and [s.rank for s in p.steps] == list(range(1, len(p.steps) + 1))
    if p.steps:
        assert p.with_plan == p.steps[-1].after
        assert p.expected_gain_usd == pytest.approx(sum(s.expected_gain_usd for s in p.steps), abs=0.05)


# ------------------------------------------------------------------------------------------------ bets
def test_bet_candidates_size_by_crra_kelly_net_of_held_shares():
    from app.services.belief import kelly_stake

    m = make_market("polymarket:900", "Will it rain in Lisbon?", 0.40)
    c = ctx(20_000, 6_000, fair=lambda _m: 0.50)
    [b] = bet_candidates([m], c)
    frac, cap = quant.kelly_scale(c.gamma)
    stake, _ = kelly_stake(0.50, 0.40, 20_000, lam=1.0, fraction=frac, cap=cap)
    assert b.kind == "bet" and b.id == "bet:polymarket:900:yes" and b.group == "market:polymarket:900"
    assert b.spend == pytest.approx(stake, abs=0.5) and b.bets[0].price == pytest.approx(0.40)
    assert b.edge_usd == pytest.approx(b.bets[0].shares * 0.10, abs=0.01) and b.bets[0].fair == pytest.approx(0.50)
    assert b.quote.side == "yes" and b.quote.payout_usd == pytest.approx(b.bets[0].shares, abs=0.01)
    # shares already held count toward the Kelly size; holding the other side: no bet against it
    held = bet_candidates([m], c, held={(m.id, "yes"): 1000.0})
    assert held and held[0].spend == pytest.approx(stake - 400.0, abs=0.5)
    assert bet_candidates([m], c, held={(m.id, "no"): 10.0}) == []
    # the fair side is NO when the view is below the price
    [no] = bet_candidates([m], ctx(20_000, 6_000, fair=lambda _m: 0.30))
    assert no.bets[0].side == "no" and no.bets[0].price == pytest.approx(0.60)


def test_bet_candidates_need_an_edge_after_the_spread_cash_and_liquidity():
    m = make_market("polymarket:901", "Will it snow in Rome?", 0.40, spread=0.04)
    assert bet_candidates([m], ctx(20_000, 6_000, fair=lambda _m: 0.41)) == []  # ask is 0.42: no edge
    assert bet_candidates([m], ctx(20_000, 6_000, fair=lambda _m: 0.45))
    assert bet_candidates([m], ctx(20_000, 0.0, fair=lambda _m: 0.60)) == []  # no cash to fund it
    thin = m.model_copy(update={"id": "polymarket:902", "liquidity_usd": 500.0})
    [b] = bet_candidates([thin], ctx(20_000, 6_000, fair=lambda _m: 0.60))
    assert b.spend <= 0.02 * 500 + 0.01
    far = make_market("polymarket:903", "Will it hail in Oslo?", 0.40, days=800)
    assert bet_candidates([far], ctx(20_000, 6_000, fair=lambda _m: 0.60)) == []
    # the calibrated prob_adj alone (fitted inside the quoted band) never beats the ask
    assert bet_candidates(MARKETS, ctx(20_000, 6_000)) == []


def test_fair_prob_provider_turns_a_simulated_event_into_a_bet():
    """A view on an event the holdings move with: the bet is read on that same event (correlated with them), and the
    view is applied to the event everywhere in the plan's simulation."""
    recession = "polymarket:102"
    c = container(portfolio=spy_usdc(20_000), fair_prob=lambda m: 0.55 if m.id == recession else None)
    p = run(c.plan.plan("s"))
    check_stack(p)
    bets = [s for s in p.steps if s.kind == "bet"]
    assert bets and bets[0].market_id == recession and bets[0].quote.side == "yes"
    assert bets[0].expected_gain_usd > 0 and bets[0].cost_usd <= 0.3 * 20_000
    # no protect step on the market the bet uses (one step per market)
    assert sum(1 for s in p.steps if s.market_id == recession) == 1


# ------------------------------------------------------------------------------------------------ plug-in hook
def test_plugin_bet_clears_by_certainty_equivalent():
    src = lambda c: bet_candidates([SWIFT], c, fair=lambda _m: 0.50)
    p = run(container(portfolio=spy_usdc(2_000), sources=[src]).plan.plan("s"))
    check_stack(p)
    [s] = [s for s in p.steps if s.kind == "bet"]
    assert s.id == f"bet:{SWIFT.id}:yes" and s.title.startswith("YES on ") and s.market_id == SWIFT.id
    assert s.expected_gain_usd > 0 and s.cost_usd == pytest.approx(s.quote.cost_usd, abs=0.01)
    assert s.cost_usd <= 0.3 * 2_000 and s.why.startswith("Adds about $")
    assert p.headline.endswith("more on average") and p.verdict == "act"


def test_the_same_risky_bet_clears_for_growth_not_for_protect(monkeypatch):
    """A fixed 6.5%-of-portfolio stake at 40c on a 50% outcome no holding moves with: CE ~ +0.5% of the portfolio
    at gamma 3.3 ($20k), ~ -0.1% at gamma 5.3 ($2M)."""
    def src(c):
        return [GainCandidate(id="bet:risky", kind="bet", title="Risky", caption="C", group=f"market:{SWIFT.id}",
                              bets=[BetLeg(SWIFT, "yes", 0.065 * c.wealth / 0.40, 0.40, 0.50)])]

    from app.core import cache

    small = run(container(portfolio=spy_usdc(20_000), sources=[src]).plan.plan("s"))
    monkeypatch.setattr(cache, "_cache", MemoryCache())  # the analysis key sees quantities (1 each here), not values
    big = run(container(portfolio=spy_usdc(2_000_000), sources=[src]).plan.plan("s"))
    assert "bet:risky" in [s.id for s in small.steps]
    assert "bet:risky" not in [s.id for s in big.steps] and big.steps  # big still gets its protection
    check_stack(small)
    check_stack(big)


def test_locked_leg_is_a_sure_gain_and_cash_limits_gain_steps():
    def src(c):
        return [GainCandidate(id="arb:ok", title="Lock a sure $30", caption="C", locked=[LockedLeg(1000, 1030)]),
                GainCandidate(id="arb:too-big", title="Too big", caption="C",
                              locked=[LockedLeg(c.cash_usd + 1, c.cash_usd + 500)])]

    p = run(container(portfolio=spy_usdc(20_000), sources=[src]).plan.plan("s"))
    check_stack(p)
    ids = [s.id for s in p.steps]
    assert "arb:ok" in ids and "arb:too-big" not in ids
    s = next(s for s in p.steps if s.id == "arb:ok")
    assert s.kind == "gain" and s.cost_usd == 1000 and s.expected_gain_usd == pytest.approx(30, abs=0.5)
    assert s.marginal_ce_gain_usd == pytest.approx(30, abs=0.5)  # riskless: the certainty equivalent is the gain


def test_plugins_that_fail_or_are_missing_never_break_the_plan(monkeypatch):
    from app.services import plan as plan_mod

    def boom(c):
        raise RuntimeError("source down")

    async def slow(c):
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(plan_mod, "SOURCE_WAIT", 0.05)
    p = run(container(sources=[boom, slow]).plan.plan("s"))
    assert p.steps and all(s.kind in ("protect", "rebalance") for s in p.steps)
    monkeypatch.setattr(plan_mod, "GAIN_SOURCES", ("app.services.not_written_yet:gain_candidates",))
    monkeypatch.setattr(plan_mod, "FAIR_PROB", "app.services.not_written_yet:fair_prob")
    svc = PlanServiceImpl(FakeContainer())
    assert svc.gain_sources() == [] and svc.fair_yes(SWIFT) == SWIFT.prob_adj


def test_invalid_plugin_candidates_are_dropped():
    def src(c):
        return [GainCandidate(id="bad:holding", title="x", caption="x", moves=[MoveLeg("nope", "acc1:SPY", 100)]),
                GainCandidate(id="bad:empty", title="x", caption="x"),
                GainCandidate(id="bad:price", title="x", caption="x", bets=[BetLeg(SWIFT, "yes", 10, 1.5)])]

    p = run(container(portfolio=spy_usdc(20_000), sources=[src]).plan.plan("s"))
    assert not [s for s in p.steps if s.id.startswith("bad:")]


# ------------------------------------------------------------------------------------------------ adds
def test_add_candidates_buy_from_cash_only_within_the_caps():
    total = 20_000
    rows = [("VWRL", "Vanguard FTSE All-World UCITS ETF", "etf", 0.25 * total), ("AAPL", "Apple", "equity", 0.05 * total),
            ("USD", "US Dollar cash", "cash", 0.70 * total)]
    port = Portfolio(accounts=[], holdings=[holding(s, n, k, v, total) for s, n, k, v in rows], total_value_usd=total)
    c = container(portfolio=port)
    a = run(c.risk.analysis("s"))
    adds = c.plan._add_candidates(a, c.plan._scenarios(a, 90), 90)
    assert adds and len(adds) <= 6
    cash = a.holdings[2]
    for g in adds:
        assert g.kind == "add" and g.moves and all(m.from_id == cash.id for m in g.moves)
        target = next(h for h in a.holdings if h.id == g.moves[0].to_id)
        assert g.id == f"add:{target.symbol}" and g.group == f"holding:{target.id}"
        assert g.spend <= ADD_MAX * cash.value_usd + 0.05
        assert g.trade.symbol == "USD" and g.trade.into == target.symbol and g.trade.to_weight > g.trade.from_weight
        if target.symbol == "AAPL":  # a single stock never past TRIM_TO; the broad index fund may go further
            assert g.trade.to_weight <= TRIM_TO + 1e-3


def test_an_add_clears_when_the_holding_pays_for_its_risk():
    """With a high expected return on the index fund, moving cash into it raises the certainty equivalent."""
    total = 20_000
    c = container(portfolio=spy_usdc(total, cash=0.7))
    a = run(c.risk.analysis("s"))
    spy = a.holdings[0]
    a.profiles[spy.id] = dataclasses.replace(a.profiles[spy.id], premium=0.40)
    p = c.plan._build(a, 90, [], {}, [], 0.7 * total)
    check_stack(p)
    adds = [s for s in p.steps if s.kind == "add"]
    assert len(adds) == 1 and adds[0].symbol == "SPY" and adds[0].trade.into == "SPY"
    assert adds[0].expected_gain_usd > 0 and adds[0].gain_usd < 0  # more on average, a deeper bad case
    assert adds[0].trade.amount_usd <= ADD_MAX * 0.7 * total + 0.05 and adds[0].cta == "Show me"


# ------------------------------------------------------------------------------------------------ stacking
def test_gain_steps_judge_on_ce_only_and_respect_cash_and_groups():
    def out(ce_gain: float, bad: float) -> dict:
        return {"percentiles": {"p50": 100_000.0, "p5": 80_000.0 + bad, "p95": 120_000.0}, "prob_loss_10pct": 0.1,
                "certainty_equivalent": 90_000.0 + ce_gain, "expected": 100_000.0 + ce_gain}

    # gains: 0 = +80 CE, worse bad case (kept: gain steps need only the CE); 1 = same group as 0;
    # 2 = +200 CE but spends more than the cash; protect pair 0 = +60 CE
    effects = {("g", 0): (80.0, -500.0), ("g", 1): (70.0, -100.0), ("g", 2): (200.0, 0.0), ("p", 0): (60.0, 300.0)}

    def vals(prot, trims, gain=()):
        return tuple(sorted([("p", j) for j in prot] + [("g", k) for k in gain]))

    def runner(key):
        return out(sum(effects[k][0] for k in key), sum(effects[k][1] for k in key))

    runs = {"exact": out(0, 0), "base": out(0, 0), "vals": vals, "run": runner, "spend": [1000.0, 900.0, 6000.0],
            "cash": 5000.0}
    cands = [_Cand("gain", gain=0, group="market:a"), _Cand("gain", gain=1, group="market:a"),
             _Cand("gain", gain=2, group="x"), _Cand("protect", pair=0, group="market:b")]
    acc = PlanServiceImpl(FakeContainer())._greedy(SimpleNamespace(total=100_000.0), cands, runs)
    assert [(x.cand.kind, x.cand.gain if x.cand.gain is not None else x.cand.pair) for x in acc] == \
        [("gain", 0), ("protect", 0)]
    assert acc[0].gain < 0 and acc[0].dce == 80.0


def test_protect_style_default_plan_has_no_gain_steps():
    p = run(container(sources=[]).plan.plan("s"))  # $100k, gamma 4: market prices are fair, cash earns its own drift
    assert p.steps and all(s.kind in ("protect", "rebalance") for s in p.steps)
    assert p.headline.endswith("better bad case")
    check_stack(p)


def test_headline_copy():
    assert plan_headline(0, 0.0, 50.0, 0) == "Nothing urgent. Your plan is in good shape."
    assert plan_headline(2, 1200.0) == "2 small steps, $1.2k better bad case"
    assert plan_headline(1, -40.0, 85.0, 1) == "1 small step, $85 more on average"
    assert plan_headline(3, 1200.0, 85.0, 1) == "3 small steps, $1.2k better bad case, $85 more on average"


def test_held_prediction_shares_shrink_the_bet():
    m = SWIFT
    shares = Holding(id="acc2:pos", account_id="acc2", symbol="YES", name=m.question, asset_class="prediction",
                     quantity=100.0, price_usd=0.4, value_usd=40.0, source="polymarket", market_id=m.id)
    base = spy_usdc(2_000)
    port = base.model_copy(update={"holdings": [*base.holdings, shares]})
    c = container(portfolio=port, fair_prob=lambda x: 0.50 if x.id == m.id else None)
    a = run(c.risk.analysis("s"))
    g = run(c.plan._gain_candidates(c.plan._context("s", a, 90)))
    fresh = bet_candidates([m], c.plan._context("s", a, 90))
    assert g and fresh and g[0].id == fresh[0].id
    assert g[0].spend == pytest.approx(fresh[0].spend - 100 * 0.40, abs=0.5)


@pytest.mark.plugins
def test_default_plug_ins_only_add_ce_tested_no_drift_bets():
    p = run(container().plan.plan("s"))  # default GAIN_SOURCES: ladder edges, locked arbs, the NO drift
    gains = [s for s in p.steps if s.kind not in ("protect", "rebalance")]
    assert gains and all(s.kind == "bet" and s.id.endswith(":no") for s in gains)
    check_stack(p)
