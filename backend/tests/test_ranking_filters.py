"""Ranking, liveness and consistency rules: market quality, factor detection guards, complete exposures, search
filters, the impact blend, hedge/simulation agreement and the odds shown in text."""
from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime, timedelta

import pytest
from test_intel_support import FakeContainer, demo_portfolio, make_market

from app.core.config import Settings
from app.domain.models import EventRisk, HedgeQuoteRequest, Market
from app.providers.llm.anthropic_client import extract_json
from app.services.brief import _context, rules_brief
from app.services.impact import DeltaEstimate, blend
from app.services.market_index import MarketIndexImpl
from app.services.market_quality import (
    is_dead,
    is_decided,
    is_expired,
    is_live,
    liquidity_score,
    odds_label,
    quality,
)
from app.services.matching import get_factor_graph, market_is_live
from app.services.risk import EventRiskBuilder

G = get_factor_graph()


def run(coro):
    return asyncio.run(coro)


def mk(mid: str, q: str, p: float = 0.4, vol: float = 2e6, v24: float = 5e4, liq: float = 2e5, days: float = 60,
       spread: float | None = 0.01, tags: list[str] | None = None) -> Market:
    return Market(id=mid, venue=mid.split(":")[0], question=q, url=f"https://example.test/{mid}", tags=tags or [],
                  prob_yes=p, prob_adj=p, confidence=0.7, volume_usd=vol, volume_24h_usd=v24, liquidity_usd=liq,
                  spread=spread, end_date=datetime.now(UTC) + timedelta(days=days))


# ------------------------------------------------------------------ liveness and quality


def test_liveness_rules():
    assert is_expired(mk("kalshi:A", "x", days=-1)) and not is_expired(mk("kalshi:A", "x", days=1))
    assert is_dead(mk("kalshi:B", "x", vol=2_000, v24=0, liq=300))  # nobody trades, nothing rests
    assert is_dead(mk("kalshi:C", "x", vol=50_000, v24=0, liq=20_000, spread=0.4))  # no real book
    assert not is_dead(mk("kalshi:D", "x", vol=19_000, v24=0, liq=12_000))  # quiet but quoted
    assert is_decided(mk("polymarket:1", "x", p=0.005)) and is_decided(mk("polymarket:1", "x", p=0.99))
    assert not is_decided(mk("polymarket:1", "x", p=0.02))
    assert not is_live(mk("kalshi:A", "x", days=-1)) and not is_live(mk("kalshi:B", "x", vol=2_000, v24=0, liq=300))
    assert not market_is_live(mk("polymarket:1", "x", p=0.004)) and market_is_live(mk("polymarket:1", "x", p=0.3))


def test_quality_orders_deep_above_niche():
    deep = mk("polymarket:1", "x", vol=4e6, v24=3e4, liq=3e4)
    niche = mk("polymarket:2", "x", vol=15e3, v24=200, liq=2e3)
    assert 0 <= liquidity_score(niche) < liquidity_score(deep) <= 1
    assert quality(niche) < 0.5 < quality(deep)


def test_odds_label_matches_the_ui():
    assert odds_label(0.345) == "35%"  # half up, like Math.round (Python's :.0% would say 34%)
    assert odds_label(0.5) == "50%" and odds_label(0.004) == "<1%" and odds_label(0.995) == ">99%"


# ------------------------------------------------------------------ factor detection guards


def factors(q: str, tags: list[str] | None = None) -> dict[str, int]:
    return {h.factor: h.polarity for h in G.detect_text(q, tags)}


def test_product_name_alone_is_not_export_policy():
    assert "ai_chip_export" not in factors("Will the average Ornn H200 rental price in December 2026 be above $6.50?")
    assert factors("Will the US allow Nvidia to sell H200 chips to China?").get("ai_chip_export") == -1
    assert factors("Will Trump approve H20 exports?").get("ai_chip_export") == -1


def test_tag_only_reads_never_override_the_text_and_carry_no_sign():
    hits = factors("Will the US federal government take a stake in NVIDIA Corporation?", ["economy", "recession"])
    assert "recession" not in hits and "nvidia" in hits
    tag_only = factors("Will the SNB make no change to its policy rate?", ["economy", "recession"])
    assert tag_only.get("recession", 0) == 0


def test_place_names_need_conflict_wording():
    assert "middle_east_conflict" not in factors("Next Israeli government formed by December 31, 2026?")
    assert factors("Will Israel strike Iran?").get("middle_east_conflict") == 1
    assert factors("US x Iran Effective Ceasefire by December 31?").get("middle_east_conflict") == -1


def test_ai_bubble_is_a_large_negative_for_ai_chips():
    from app.services.impact import PriorModel

    prior = PriorModel(G)
    market = make_market("polymarket:9", "AI bubble burst in 2026?", 0.22, days=30)
    nvda = prior.estimate(market, G.profile_for_symbol("NVDA"), None)
    spy = prior.estimate(market, G.profile_for_symbol("SPY"), None)
    assert nvda.factor == "ai_bubble" and nvda.delta < -0.2
    assert -0.15 < spy.delta < 0 and abs(spy.delta) < abs(nvda.delta)


# ------------------------------------------------------------------ portfolio events


def test_every_affected_holding_gets_an_exposure():
    c = FakeContainer()
    events = {e.market.id: e for e in run(c.risk.event_risks("s", limit=12))}
    recession = events["polymarket:102"]
    symbols = {x.symbol for x in recession.exposures}
    assert {"NVDA", "BTC", "SPY"} <= symbols and "USDC" not in symbols


def test_ranking_penalises_thin_niche_markets():
    builder = EventRiskBuilder(None)  # type: ignore[arg-type]
    p = demo_portfolio()
    hs = p.holdings
    profiles = {h.id: G.profile(h) for h in hs}
    est = {h.id: DeltaEstimate(-0.05, 0.6, "recession", "r", "factor") for h in hs if h.symbol != "USDC"}
    rel = {h.id: 0.7 for h in hs}
    deep = builder.build_event(mk("polymarket:1", "US recession in 2027?", 0.3), hs, profiles, est, rel)
    thin = builder.build_event(mk("polymarket:2", "US recession in 2027 (thin)?", 0.3, vol=8e3, v24=50, liq=1.5e3),
                               hs, profiles, est, rel)
    assert deep.swing == pytest.approx(thin.swing)
    assert thin.risk_score < 0.75 * deep.risk_score


def test_select_drops_dead_expired_and_prefers_polymarket_twin():
    builder = EventRiskBuilder(None)  # type: ignore[arg-type]
    p = demo_portfolio()
    hs = p.holdings
    profiles = {h.id: G.profile(h) for h in hs}
    est = {h.id: DeltaEstimate(-0.05, 0.6, "recession", "r", "factor") for h in hs if h.symbol != "USDC"}
    rel = {h.id: 0.7 for h in hs}
    kalshi = mk("kalshi:KXREC-27", "Will there be a recession in 2027?", 0.3, vol=3e6, v24=1e5, liq=5e5, days=400)
    poly = mk("polymarket:5", "US recession by end of 2027?", 0.31, vol=2e5, v24=5e3, liq=4e4, days=380)
    dead = mk("kalshi:KXGDP", "Will real GDP shrink in Q2 2027?", 0.4, vol=500, v24=0, liq=0)
    events = [builder.build_event(m, hs, profiles, est, rel) for m in (kalshi, poly, dead)]
    chosen = [e.market.id for e in builder.select(events, 10)]
    assert chosen == ["polymarket:5"]


# ------------------------------------------------------------------ search


class _Container:
    def __init__(self, tmp_path):
        self.settings = Settings(database_path=tmp_path / "t.db", market_ingest_limit=100)

    @property
    def embedder(self):
        raise AttributeError("none")

    @property
    def reranker(self):
        raise AttributeError("none")


def test_search_filters_dead_expired_resolved_and_kalshi_twins(tmp_path):
    markets = [
        mk("polymarket:1", "Will the Fed decrease interest rates by 25 bps after the March 2027 meeting?", 0.04,
           vol=1.2e5, v24=1.3e4, liq=8e4, days=100),
        mk("kalshi:KXFED-27MAR-C25", "Will the Fed cut rates by 25 bp at its March 2027 meeting?", 0.05,
           vol=1.9e4, v24=0, liq=1.2e4, days=100),
        mk("kalshi:KXFED-26NOV", "Will the Fed cut rates at its November 2026 meeting?", 0.3, days=-20),
        mk("kalshi:KXFEDN", "Will the Fed cut rates 12 times?", 0.001, vol=3e5, v24=6e3, liq=2.8e5),
        mk("kalshi:KXFEDQ", "Will the Fed cut rates in March 2027 by 75 bp?", 0.2, vol=0, v24=0, liq=0),
        mk("polymarket:2", "Will the Fed hike rates in March 2027?", 0.5, vol=2e5, v24=1e4, liq=5e4, days=100),
    ]
    idx = MarketIndexImpl(_Container(tmp_path))
    idx._install(markets)
    ids = [m.id for m in run(idx.search("fed cut march", 10))]
    assert "polymarket:1" in ids
    assert "kalshi:KXFED-27MAR-C25" not in ids  # Polymarket twin wins
    assert not {"kalshi:KXFED-26NOV", "kalshi:KXFEDN", "kalshi:KXFEDQ"} & set(ids)
    trending = [m.id for m in run(idx.trending(10))]
    assert "kalshi:KXFED-26NOV" not in trending and "kalshi:KXFEDQ" not in trending


# ------------------------------------------------------------------ impact blend


def test_blend_is_not_biased_toward_the_smaller_estimate():
    prof = G.profile_for_symbol("NVDA")
    market = make_market("polymarket:9", "AI bubble burst in 2026?", 0.22, days=120)
    prior = DeltaEstimate(-0.06, 0.6, "ai_bubble", "prior", "factor", False, 0.8)
    small_first = blend(prior, {"delta": -0.25, "confidence": 0.6, "mechanism": "x"}, prof, market).delta
    prior_big = DeltaEstimate(-0.25, 0.6, "ai_bubble", "prior", "factor", False, 0.8)
    big_first = blend(prior_big, {"delta": -0.06, "confidence": 0.6, "mechanism": "x"}, prof, market).delta
    geo = -math.sqrt(0.06 * 0.25)
    for d in (small_first, big_first):
        assert -0.25 < d < -0.06
        assert d == pytest.approx(geo, rel=0.2)
    # the prior is trusted a little more for size, so the two orders land close but not on the same point
    assert abs(small_first - big_first) < 0.04


def test_blend_rationale_reads_naturally():
    prof = G.profile_for_symbol("SPY")
    market = make_market("polymarket:2", "US recession in 2027?", 0.3)
    prior = DeltaEstimate(-0.1, 0.6, "recession", "SPY loses if YES: a recession hits earnings.", "factor", False, 0.8)
    out = blend(prior, {"delta": -0.08, "confidence": 0.6, "mechanism": "recession lowers earnings"}, prof, market)
    assert out.rationale == "Recession lowers earnings."


def test_truncated_items_wrapper_is_salvaged():
    text = '{"items": [{"i": 0, "if_yes": "down"}, {"i": 1, "if_yes": "up"}, {"i": 2, "if_yes": "do'
    assert extract_json(text) == [{"i": 0, "if_yes": "down"}, {"i": 1, "if_yes": "up"}]


# ------------------------------------------------------------------ hedge / simulation agreement


def test_simulated_default_hedge_is_the_quoted_hedge():
    c = FakeContainer()
    a = run(c.risk.analysis("s"))
    hedges = run(c.risk._default_hedges("s", a))
    assert hedges
    for hg in hedges:
        q = run(c.hedge.quote("s", HedgeQuoteRequest(market_id=hg["market_id"])))  # automatic size, like the sim
        assert q.side == hg["side"]
        assert q.shares == pytest.approx(hg["shares"], abs=0.011)
        assert q.price == pytest.approx(hg["price"], abs=1e-4)


def test_simulated_hedge_pays_exactly_its_payoff_minus_premium():
    c = FakeContainer()
    a = run(c.risk.analysis("s"))
    ev = next(e for e in a.events if not e.mechanical)
    side = "yes" if ev.dollar_delta < 0 else "no"
    shares, price = 1000.0, 0.42
    inp = c.risk.sim_inputs(a, 3650, hedges=[{"market_id": ev.market.id, "side": side, "shares": shares,
                                              "price": price}])
    k = [e.market.id for e in inp["events"]].index(ev.market.id)
    n_h = len(a.holdings)
    token, cash = inp["values"][n_h], inp["values"][n_h + 1]
    q, dk = inp["event_probs"][k], inp["event_deltas"][k][n_h]
    assert cash == pytest.approx(-shares * price)
    # resolution inside a 10-year horizon: the jump is the full payoff, centred on q
    yes_value = token * (1 + dk * (1 - q))
    no_value = token * (1 - dk * q)
    payoffs = sorted([yes_value, no_value])
    assert payoffs[0] == pytest.approx(0.0, abs=1e-6) and payoffs[1] == pytest.approx(shares, rel=1e-6)


# ------------------------------------------------------------------ brief odds


def test_brief_quotes_odds_like_the_cards():
    m = mk("polymarket:7", "US recession by end of 2027?", 0.345)
    risk = EventRisk(market=m, exposures=[], portfolio_impact_yes_usd=-1000.0, portfolio_impact_no_usd=500.0,
                     swing_usd=1500.0, severity="moderate", headline="h")
    p = demo_portfolio()
    ctx = _context(p, [risk])
    market = ctx["event_risks"][0]["market"]
    assert market["odds_yes"] == "35%" and "odds_adjusted_pct" not in market and "odds_yes_pct" not in market
    assert "35% on Polymarket" in rules_brief(p, [risk]).bullets[0]
