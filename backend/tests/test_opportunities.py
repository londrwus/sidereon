from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import opportunities as O


def opp(kind: str, gain: float, risk: str, id_: str | None = None) -> O.Opportunity:
    return O.Opportunity(id=id_ or f"{kind}:{gain}", kind=kind, title=kind, line="", expected_gain_usd=gain, risk=risk)


def test_ranking_weights_risk_and_drops_duplicates_and_losers():
    items = [opp("near", 100, "high"), opp("carry", 60, "low"), opp("arb", 55, "locked"), opp("edge", -5, "medium"),
             opp("carry", 60, "low")]
    out = O.assemble(items, wealth=10_000, cash=1_000, gamma=3.0, sources={})
    assert [o.kind for o in out.items] == ["arb", "carry", "near"]  # 55 > 54 > 50 after risk weights
    assert out.yearly_usd == 60 and out.one_off_usd == 155
    assert out.headline.startswith("3 ideas")


def test_empty_feed_is_calm():
    out = O.assemble([], wealth=1_000, cash=0, gamma=2.0, sources={})
    assert out.items == [] and out.headline == "No trade clears the bar today."


def _edge(fair: float, ask: float, liq: float = 50_000, band: float = 0.01):
    m = SimpleNamespace(id="m1", question="Will ETH be above $1,500?", liquidity_usd=liq, solana=None, image=None,
                        venue="polymarket", url="u")
    return SimpleNamespace(market=m, side="no", ask=ask, fee=0.0, fair=fair, band=band, ev_per_dollar=fair / ask - 1,
                           days=10.0, asset="ETH", note="One option is ...")


def test_edge_cards_are_kelly_sized_and_scale_with_gamma():
    small = O.edge_cards([_edge(0.70, 0.60)], wealth=10_000, gamma=2.0)
    large = O.edge_cards([_edge(0.70, 0.60)], wealth=10_000, gamma=5.0)
    assert small and large and small[0].stake_usd > large[0].stake_usd
    assert small[0].expected_gain_usd == pytest.approx(small[0].stake_usd * (0.70 / 0.60 - 1), abs=0.01)
    assert small[0].worst_case_usd == small[0].stake_usd


def test_edge_cards_respect_liquidity_and_venue_minimum():
    (c,) = O.edge_cards([_edge(0.70, 0.60, liq=1_000)], wealth=1_000_000, gamma=2.0)
    assert c.stake_usd <= 20.0
    assert O.edge_cards([_edge(0.70, 0.60, liq=100)], wealth=1_000_000, gamma=2.0) == []


def test_arb_cards_scale_to_cash_and_label_lock():
    a = SimpleNamespace(id="x", title="t", note="n", profit_usd=20.0, cost_usd=1_000.0, profit_pct=0.02,
                        annualised_pct=0.3, days_to_resolution=20.0, locked=True, risks=[], executable_on_solana=False,
                        legs=[SimpleNamespace(market_id="m", url="u", venue="kalshi")])
    (c,) = O.arb_cards([a], cash=500.0)
    assert c.stake_usd == 500.0 and c.expected_gain_usd == 10.0 and c.risk == "locked" and c.worst_case_usd == 0.0
    assert O.arb_cards([a], cash=1.0) == []


def _mkt(id_: str, p: float, days: float, liq: float = 50_000, cat: str = "economy", event: str | None = None,
         venue: str = "polymarket", q: str = "Will the Fed cut rates in March?"):
    from datetime import UTC, datetime, timedelta

    from app.domain.models import Market

    now = datetime(2026, 12, 6, tzinfo=UTC)
    return Market(id=id_, venue=venue, question=q, url="u", prob_yes=p, prob_adj=p, confidence=1.0,
                  liquidity_usd=liq, volume_usd=1e6, spread=0.02, end_date=now + timedelta(days=days), category=cat,
                  event_id=event), now


def test_drift_picks_mid_priced_no_a_month_out_one_per_event():
    ms, now = zip(*[_mkt("a", 0.50, 40, event="e1"), _mkt("b", 0.45, 40, liq=20_000, event="e1"),
                    _mkt("c", 0.20, 40), _mkt("d", 0.50, 5), _mkt("e", 0.50, 40, cat="crypto"),
                    _mkt("f", 0.50, 40, venue="world"), _mkt("g", 0.55, 60, liq=2_000)])
    picks = O.drift_markets(list(ms), now[0])
    assert [m.id for m, _, _ in picks] == ["a"]
    (card,) = O.drift_cards(list(ms), wealth=100_000, gamma=4.0, now=now[0])
    assert card.kind == "drift" and card.risk == "high" and 0 < card.return_pct < O.DRIFT_EDGE
    assert card.stake_usd <= 0.02 * 100_000 and card.expected_gain_usd > 0


def test_theme_strips_numbers_and_months():
    a = O.theme("Will the average Ornn H100 rental price in December 2026 be above $2.95?")
    b = O.theme("Will the average Ornn B300 rental price in January 2027 be above $11.00?")
    assert a == b and O.theme("Will the Fed cut in March?") != a


def _growth_setup(n=12, cash=300.0, stock=700.0):
    from app.domain.models import Holding, Portfolio

    ms, now = zip(*[_mkt(f"m{i}", 0.5, 40, q=f"Will event {chr(97 + i)}{chr(98 + i)} happen in {i}?", event=f"e{i}")
                    for i in range(n)])
    hs = [Holding(id="usdc", account_id="a", symbol="USDC", name="USDC", asset_class="stablecoin", quantity=cash,
                  price_usd=1.0, value_usd=cash, source="manual"),
          Holding(id="spy", account_id="a", symbol="SPY", name="SPY", asset_class="etf", quantity=1.0,
                  price_usd=stock, value_usd=stock, source="manual")]
    return list(ms), now[0], Portfolio(accounts=[], holdings=hs, total_value_usd=cash + stock)


def test_growth_basket_aims_for_the_target_within_its_limits():
    ms, now, port = _growth_setup()
    b = O.growth_basket(ms, port, gamma=2.0, premiums={"spy": 0.06}, idle_usd_per_year=10.0, now=now)
    assert b is not None and len(b.bets) == O.DRIFT_MAX
    assert 0.052 < b.total_pct <= O.BASKET_AIM + 1e-6  # above holdings + idle alone (5.2%); limits may bind first
    assert b.stake_usd <= min(300 + O.BASKET_TRIM * 700, O.BASKET_MAX_SHARE * 1000) + 0.05
    assert b.bad_year_usd >= -O.BASKET_BAD_YEAR * 1000 - 1.0
    assert b.measured_edge_usd_per_year > b.bets_usd_per_year > 0 and b.total_pct_measured > b.total_pct
    assert 0 < b.p_losing_year < 0.5


def test_growth_basket_still_adds_on_top_when_holdings_reach_the_aim():
    ms, now, port = _growth_setup()
    b = O.growth_basket(ms, port, gamma=2.0, premiums={"spy": 0.30}, idle_usd_per_year=0.0, now=now)
    assert b is not None and 0 < b.bets_usd_per_year <= O.BASKET_MIN_ADD * 1000 + 1.0
