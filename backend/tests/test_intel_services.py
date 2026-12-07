import asyncio

import pytest
from test_intel_support import FakeContainer

from app.domain.models import BeliefRequest, HedgeQuoteRequest, SimulationRequest
from app.services.attest import MEMO_MAX
from app.services.belief import kelly_stake, parse_rules, rule_probability


def run(coro):
    return asyncio.run(coro)


def test_event_risks_link_holdings_to_the_right_markets():
    c = FakeContainer()
    events = run(c.risk.event_risks("s", limit=12))
    assert events, "expected some event risks"
    by_id = {e.market.id: e for e in events}
    assert "polymarket:106" not in by_id  # Taylor Swift is irrelevant
    export = by_id["polymarket:101"]
    nvda = next(x for x in export.exposures if x.symbol == "NVDA")
    assert nvda.delta < 0 and nvda.impact_yes_usd < 0 < nvda.impact_no_usd
    assert all(x.symbol != "USDC" for x in export.exposures)
    btc_mkt = by_id["polymarket:103"]
    assert any(x.symbol == "BTC" and x.delta > 0 for x in btc_mkt.exposures)
    swings = [e.swing_usd for e in events]
    assert swings == sorted(swings, reverse=True)
    for e in events:
        for x in e.exposures:
            p = e.market.prob_yes
            assert x.impact_yes_pct == pytest.approx((1 - p) * x.delta, abs=1e-4)
            assert x.impact_no_pct == pytest.approx(-p * x.delta, abs=1e-4)


def test_holding_events_filters_to_one_holding():
    c = FakeContainer()
    evs = run(c.risk.holding_events("s", "NVDA"))
    assert evs and all(all(x.symbol == "NVDA" for x in e.exposures) for e in evs)


def test_simulate_and_hedged_simulation():
    c = FakeContainer()
    base = run(c.risk.simulate("s", SimulationRequest(paths=20000)))
    assert base.start_value_usd == pytest.approx(100_000)
    assert base.percentiles["p5"] < base.percentiles["p50"] < base.percentiles["p95"]
    assert base.var95_usd > 0 and base.cvar95_usd >= base.var95_usd
    assert len(base.histogram) == 40
    hedged = run(c.risk.simulate("s", SimulationRequest(paths=20000, include_hedges=True)))
    assert hedged.start_value_usd == pytest.approx(base.start_value_usd)
    assert hedged.cvar95_usd <= base.cvar95_usd * 1.02


def test_prob_override_moves_the_distribution():
    c = FakeContainer()
    base = run(c.risk.simulate("s", SimulationRequest()))
    worse = run(c.risk.simulate("s", SimulationRequest(prob_overrides={"polymarket:102": 0.95})))
    assert worse.expected_usd < base.expected_usd


def test_outcome_hedge_full_coverage_locks_pnl():
    c = FakeContainer()
    events = run(c.risk.event_risks("s"))
    top = next(e for e in events if e.market.id.startswith("polymarket:") and e.market.id != "polymarket:103")
    q = run(c.hedge.quote("s", HedgeQuoteRequest(market_id=top.market.id, coverage=1.0, budget_usd=1e9)))
    assert q.instrument == "outcome" and q.shares == pytest.approx(top.swing_usd, abs=0.02)
    assert q.hedged.yes_usd == pytest.approx(q.hedged.no_usd, abs=0.05)  # spread 0 -> locked at today's value
    assert q.hedged.yes_usd == pytest.approx(0.0, abs=0.05)
    assert q.executable_on_solana


def test_outcome_hedge_respects_budget():
    c = FakeContainer()
    q = run(c.hedge.quote("s", HedgeQuoteRequest(market_id="polymarket:102", coverage=1.0, budget_usd=50)))
    assert q.cost_usd <= 50.0 + 1e-6 and q.coverage < 1.0


def test_perp_hedge_offsets_the_event():
    c = FakeContainer()
    q = run(c.hedge.quote("s", HedgeQuoteRequest(instrument="perp", market_id="polymarket:101", coverage=1.0)))
    assert q.instrument == "perp" and q.perp_symbol == "NVDA" and q.perp_notional_usd > 0
    assert abs(q.hedged.yes_usd - q.hedged.no_usd) < abs(q.unhedged.yes_usd - q.unhedged.no_usd) * 0.05
    price = run(c.hedge.quote("s", HedgeQuoteRequest(instrument="perp", market_id="phoenix:SPY")))
    assert price.perp_symbol == "SPY" and price.perp_notional_usd > 0


def test_perp_hedge_pays_the_bad_case_gain_not_the_swing():
    c = FakeContainer()
    q = run(c.hedge.quote("s", HedgeQuoteRequest(instrument="perp", market_id="polymarket:101", coverage=1.0)))
    bad = "yes_usd" if q.side == "yes" else "no_usd"
    gain = getattr(q.hedged, bad) - getattr(q.unhedged, bad)  # net of fees (and funding when known)
    assert gain > 0
    assert q.protected_loss_usd == pytest.approx(gain, abs=0.05)
    assert q.payout_usd == pytest.approx(gain + q.cost_usd, abs=0.05)
    swing = abs((q.hedged.yes_usd - q.unhedged.yes_usd) - (q.hedged.no_usd - q.unhedged.no_usd))
    assert q.payout_usd < swing


def test_kelly_caps_and_signs():
    stake, p_star = kelly_stake(0.9, 0.3, 100_000)
    assert stake == pytest.approx(2000.0)  # capped at 2%
    assert 0.3 < p_star < 0.9
    assert kelly_stake(0.25, 0.3, 100_000)[0] == 0.0
    small, _ = kelly_stake(0.35, 0.3, 100_000)
    assert 0 < small < 2000.0


def test_rule_parsing():
    assert rule_probability("I'm 80% sure the Fed cuts")[0] == pytest.approx(0.8)
    assert rule_probability("Bitcoin will definitely hit 200k")[0] > 0.9
    pb = parse_rules("I think AI chip stocks crash before summer")
    assert pb.direction == -1 and "SOXX" in pb.assets and pb.claim.startswith("AI chip")


def test_belief_end_to_end_offline():
    c = FakeContainer()
    r = run(c.belief.analyze("s", BeliefRequest(text="I think the US bans Nvidia chip exports to China", conviction=0.6)))
    assert r.markets and r.markets[0].market.id == "polymarket:101"
    assert r.markets[0].stance == "agrees" and r.direction == "yes"
    assert r.user_prob == pytest.approx(0.6)
    assert r.kelly_stake_usd <= 0.02 * 100_000 + 1e-6
    assert any(h.symbol == "NVDA" and h.impact_usd < 0 for h in r.holdings_affected)
    assert r.narrative


def test_allocation_and_attestation():
    c = FakeContainer()
    sugg = run(c.risk.allocation("s"))
    assert sugg and {s.kind for s in sugg} <= {"trim", "add", "hedge", "diversify"}
    assert any(s.kind == "hedge" and s.market_id for s in sugg)
    a1 = run(c.attest.attest("s", None))
    a2 = run(c.attest.attest("s", None))
    assert len(a1.memo) <= MEMO_MAX and a1.memo.startswith("sidereon:v1:" + a1.snapshot_hash[:16])
    assert a1.snapshot_hash == a2.snapshot_hash or a1.summary["as_of"] != a2.summary["as_of"]
