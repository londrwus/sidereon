from datetime import UTC, datetime, timedelta

import pytest

from app.domain.models import Market, SolanaMarketInfo
from app.services import arbitrage
from app.services.arbitrage import fill, index_ask, order_fee, scan, strict_twins

NOW = datetime(2026, 12, 6, tzinfo=UTC)
END = NOW + timedelta(days=30)
_n = iter(range(1000, 100000))


def mk(question, p, spread=0.02, venue="polymarket", event=None, exclusive=False, label=None, end=END,
       liquidity=100_000.0, solana=False, mid=None):
    mid = mid or (f"{next(_n)}" if venue == "polymarket" else f"T-{next(_n)}")
    return Market(
        id=f"{venue}:{mid}", venue=venue, question=question, url=f"https://example.com/{mid}", prob_yes=p, prob_adj=p,
        confidence=0.5, liquidity_usd=liquidity, spread=spread, end_date=end, event_id=event, event_title=event,
        outcome_label=label, mutually_exclusive=exclusive,
        solana=SolanaMarketInfo(tradable=solana) if venue != "kalshi" else None,
    )


def kinds(opps):
    return sorted(o.kind for o in opps)


# ------------------------------------------------------------------ prices and fees
def test_index_ask_is_top_of_book_and_refuses_wide_or_unknown_books():
    m = mk("x", 0.40, spread=0.02)
    assert index_ask(m, "yes") == pytest.approx(0.41)
    assert index_ask(m, "no") == pytest.approx(0.61)
    assert index_ask(mk("x", 0.40, spread=0.15), "yes") is None  # priced from the last trade: not an ask
    assert index_ask(mk("x", 0.40, spread=None), "yes") is None


def test_fees_per_venue():
    assert order_fee(mk("x", 0.5, venue="kalshi"), 0.5, 1) == 0.02  # 0.0175 rounded up to the cent
    assert order_fee(mk("x", 0.5, venue="kalshi"), 0.5, 100) == 1.75
    assert order_fee(mk("x", 0.5), 0.5, 100) == pytest.approx(1.25)  # Polymarket 0.05 * p(1-p)
    m = mk("x", 0.5)
    assert order_fee(m, 0.5, 100, {m.id: 0.0}) == 0.0
    assert order_fee(m, 0.5, 100, solana=True) == pytest.approx(2.5)  # Jupiter doubles it
    assert order_fee(mk("x", 0.5, venue="world"), 0.5, 100) == 0.0


# ------------------------------------------------------------------ mutually exclusive events
def test_exclusive_no_basket_locks_k_minus_one():
    ms = [mk(f"Winner {c}?", p, event="poly:ev1", exclusive=True, label=c)
          for c, p in (("A", 0.40), ("B", 0.40), ("C", 0.30))]  # YES bids sum to 1.07
    opps = [o for o in scan(ms, now=NOW) if o.kind == "exclusive_no"]
    assert len(opps) == 1
    o = opps[0]
    assert o.locked and len(o.legs) == 3 and all(leg.side == "no" for leg in o.legs)
    assert o.payout_usd == pytest.approx(2 * o.shares, abs=0.01)
    assert o.profit_usd == pytest.approx(o.payout_usd - o.cost_usd, abs=0.02)
    unit = 0.61 + 0.61 + 0.71 + 0.05 * (0.61 * 0.39 * 2 + 0.71 * 0.29)
    assert o.profit_per_dollar == pytest.approx((2 - unit) / 2, abs=1e-4)
    assert o.days_to_resolution == pytest.approx(30)
    assert o.annualised_pct == pytest.approx(o.profit_pct * 365 / 30, rel=1e-3)
    assert "Sidereon never trades" in o.note


def test_fair_exclusive_event_has_no_arb():
    ms = [mk(f"Winner {c}?", p, event="poly:ev2", exclusive=True) for c, p in (("A", 0.5), ("B", 0.3), ("C", 0.2))]
    assert scan(ms, now=NOW) == []


def yes_basket(opps):
    return [o for o in opps if o.kind == "exclusive_yes"]


def test_exclusive_yes_basket_needs_a_confirmed_complete_outcome_list():
    ms = [mk(f"Fed {c}?", 0.32, event="world:FED", exclusive=True, venue="world") for c in ("cut", "hold", "hike")]
    assert not yes_basket(scan(ms, now=NOW))  # the index keeps only the busiest outcomes: unconfirmed = no basket
    confirmed = yes_basket(scan(ms, event_sizes={"world:FED": 3}, now=NOW))
    assert len(confirmed) == 1 and confirmed[0].locked
    assert confirmed[0].payout_usd == pytest.approx(confirmed[0].shares, abs=0.01)
    assert any("every leg NO" in r for r in confirmed[0].risks)
    assert not yes_basket(scan(ms, event_sizes={"world:FED": 4}, now=NOW))  # the venue lists one more outcome


def test_exclusive_yes_skipped_when_prices_say_an_outcome_is_missing():
    # count confirmed, but the mids sum to 0.74: a draw (or another outcome) is not in the list
    ms = [mk(f"Match {c}?", p, event="world:M", exclusive=True, venue="world") for c, p in (("home", 0.51), ("away", 0.23))]
    assert not yes_basket(scan(ms, event_sizes={"world:M": 2}, now=NOW))


def test_no_basket_drops_legs_that_only_tie_up_money():
    ms = [mk(f"Winner {c}?", p, spread=s, event="poly:ev3", exclusive=True)
          for c, p, s in (("A", 0.55, 0.02), ("B", 0.55, 0.02), ("C", 0.004, 0.002), ("D", 0.004, 0.002))]
    assert index_ask(ms[2], "no") == pytest.approx(0.997)  # buyable, adds +0.3c on 99.7c of capital
    o = next(o for o in scan(ms, now=NOW) if o.kind == "exclusive_no")
    assert {leg.market_id for leg in o.legs} == {ms[0].id, ms[1].id}


# ------------------------------------------------------------------ ladders
def test_ladder_violation_up_and_down():
    up = [mk("Will Bitcoin reach $90,000 by December 31?", 0.30, event="poly:btc", label="↑ 90,000"),
          mk("Will Bitcoin reach $100,000 by December 31?", 0.40, event="poly:btc", label="↑ 100,000")]
    o = scan(up, now=NOW)
    assert kinds(o) == ["ladder"] and o[0].locked
    legs = {(leg.market_id, leg.side) for leg in o[0].legs}
    assert legs == {(up[0].id, "yes"), (up[1].id, "no")}

    down = [mk("Will Bitcoin dip to $80,000 by December 31?", 0.20, event="poly:btcd", label="↓ 80,000"),
            mk("Will Bitcoin dip to $70,000 by December 31?", 0.35, event="poly:btcd", label="↓ 70,000")]
    o = scan(down, now=NOW)
    assert kinds(o) == ["ladder"]
    assert {(leg.market_id, leg.side) for leg in o[0].legs} == {(down[0].id, "yes"), (down[1].id, "no")}


def test_monotone_ladder_and_different_deadlines_are_clean():
    ok = [mk("Will Bitcoin reach $90,000 by December 31?", 0.50, event="poly:b2", label="↑ 90,000"),
          mk("Will Bitcoin reach $100,000 by December 31?", 0.30, event="poly:b2", label="↑ 100,000")]
    assert scan(ok, now=NOW) == []
    apart = [mk("Will Bitcoin reach $90,000 by December 31?", 0.30, event="poly:b3", label="↑ 90,000"),
             mk("Will Bitcoin reach $100,000 by December 31?", 0.40, event="poly:b3", label="↑ 100,000",
                end=END + timedelta(days=5))]
    assert scan(apart, now=NOW) == []


# ------------------------------------------------------------------ cross-venue twins
def test_twin_across_venues_is_near_locked_with_rule_risk():
    p = mk("Will Bitcoin reach $150,000 by December 31, 2026?", 0.20, event="poly:t1")
    k = mk("Will Bitcoin be above $150,000 by Dec 31, 2026?", 0.30, venue="kalshi", event="kalshi:T1",
           end=END + timedelta(hours=12))
    assert strict_twins(p, k)
    o = scan([p, k], now=NOW)
    assert kinds(o) == ["twin"]
    o = o[0]
    assert not o.locked and not o.executable_on_solana
    assert {(leg.venue, leg.side) for leg in o.legs} == {("polymarket", "yes"), ("kalshi", "no")}
    assert any("write their own rules" in r for r in o.risks)
    assert any("US dollars" in r for r in o.risks)


@pytest.mark.parametrize("other", [
    "Will Bitcoin be above $140,000 by Dec 31, 2026?",  # different strike
    "Will Bitcoin be below $150,000 by Dec 31, 2026?",  # opposite direction
    "Will Bitcoin not be above $150,000 by Dec 31, 2026?",  # negated
])
def test_false_twins_are_rejected(other):
    p = mk("Will Bitcoin reach $150,000 by December 31, 2026?", 0.20, event="poly:t2")
    assert not strict_twins(p, mk(other, 0.30, venue="kalshi", event="kalshi:T2"))


def test_twin_deadlines_far_apart_are_rejected():
    p = mk("Will the US enter a recession in 2027?", 0.20, event="poly:r")
    k = mk("Will the US enter a recession in 2027?", 0.30, venue="kalshi", event="kalshi:R",
           end=END + timedelta(days=10))
    assert not strict_twins(p, k)
    assert scan([p, k], now=NOW) == []


def test_same_venue_never_twins():
    a = mk("Will the US enter a recession in 2027?", 0.20, event="poly:r1")
    b = mk("Will the US enter a recession in 2027?", 0.30, event="poly:r2")
    assert not strict_twins(a, b)


# ------------------------------------------------------------------ books, sizing, Solana
def test_complement_needs_two_sided_books():
    m = mk("Will it snow?", 0.47, venue="world", solana=True)
    assert scan([m], now=NOW) == []
    books = {(m.id, "yes"): [(0.45, 100.0)], (m.id, "no"): [(0.50, 60.0), (0.53, 100.0)]}
    o = scan([m], books=books, now=NOW)
    assert kinds(o) == ["complement"]
    o = o[0]
    assert o.size_basis == "orderbook" and o.executable_on_solana
    assert o.shares == pytest.approx(100.0)  # 60 at 0.50 + 40 at 0.53 still clears the edge
    assert o.cost_usd == pytest.approx(45 + 30 + 21.2, abs=0.01)
    assert o.profit_usd == pytest.approx(100 - 96.2, abs=0.01)


def test_fill_stops_when_the_edge_is_gone():
    a, b = mk("a", 0.5, venue="world"), mk("b", 0.5, venue="world")
    legs = [arbitrage._Leg(a, "yes", [(0.40, 10.0), (0.50, 100.0)], True),
            arbitrage._Leg(b, "no", [(0.50, 50.0)], True)]
    shares, spent = fill(legs, 1.0)
    assert shares == pytest.approx(10.0)  # the second YES level costs 1.00 for the pair
    assert spent == pytest.approx([4.0, 5.0])


def test_book_depth_caps_size_and_estimate_is_labelled():
    ms = [mk(f"Winner {c}?", p, event="poly:ev4", exclusive=True, liquidity=10_000)
          for c, p in (("A", 0.40), ("B", 0.40), ("C", 0.30))]
    est = next(o for o in scan(ms, now=NOW) if o.kind == "exclusive_no")
    assert est.size_basis == "estimate" and any("estimated" in r for r in est.risks)
    books = {(m.id, "no"): [(index_ask(m, "no"), 20.0)] for m in ms}
    real = next(o for o in scan(ms, books=books, now=NOW) if o.kind == "exclusive_no")
    assert real.size_basis == "orderbook" and real.shares == pytest.approx(20.0)


def test_solana_route_reports_jupiter_fee():
    ms = [mk(f"Winner {c}?", p, event="poly:ev5", exclusive=True, solana=True)
          for c, p in (("A", 0.40), ("B", 0.40), ("C", 0.30))]
    o = next(o for o in scan(ms, now=NOW) if o.kind == "exclusive_no")
    assert o.executable_on_solana and all(leg.solana_executable for leg in o.legs)
    assert o.profit_on_solana_usd is not None and o.profit_on_solana_usd < o.profit_usd
    kalshi = [mk(f"Fed {c}?", p, event="kalshi:F2", exclusive=True, venue="kalshi")
              for c, p in (("a", 0.4), ("b", 0.4), ("c", 0.3))]
    ko = next(o for o in scan(kalshi, now=NOW) if o.kind == "exclusive_no")
    assert not ko.executable_on_solana and ko.profit_on_solana_usd is None


def test_expired_markets_are_ignored():
    past = NOW - timedelta(days=1)
    ms = [mk(f"Winner {c}?", p, event="poly:old", exclusive=True, end=past)
          for c, p in (("A", 0.40), ("B", 0.40), ("C", 0.30))]
    assert scan(ms, now=NOW) == []


# ------------------------------------------------------------------ regressions from the live scan (2026-12-06)
def test_comparator_mismatch_is_not_a_twin():
    k = mk("Will the Fed hike rates by more than 25 bp at its December 2026 meeting?", 0.02, venue="kalshi",
           event="kalshi:FEDDEC")
    p = mk("Will the Fed increase interest rates by 25 bps after the December 2026 meeting?", 0.03, event="poly:fed")
    assert not strict_twins(k, p)
    assert scan([k, p], now=NOW) == []


def test_negative_strikes_keep_their_sign_in_ladders():
    ms = [mk("Will above 25,000 jobs be added in December 2026?", 0.75, event="kalshi:PAY", venue="kalshi",
             label="Above 25,000"),
          mk("Will above -50,000 jobs be added in December 2026?", 0.89, event="kalshi:PAY", venue="kalshi",
             label="Above -50,000")]
    assert arbitrage.signed_rung(ms[1]) == (1, -50_000)
    assert scan(ms, now=NOW) == []  # -50k is the easier rung and is priced higher: consistent


def test_negative_numbers_split_twins():
    a = mk("Will above -50,000 jobs be added in December 2026?", 0.89, venue="kalshi", event="kalshi:P1")
    b = mk("Will above 50,000 jobs be added in December 2026?", 0.40, event="poly:p1")
    assert not strict_twins(a, b)


def test_an_empty_fetched_book_means_nothing_to_buy():
    ms = [mk(f"Winner {c}?", p, event="poly:ev6", exclusive=True) for c, p in (("A", 0.40), ("B", 0.40), ("C", 0.30))]
    books = {(m.id, "no"): [(index_ask(m, "no"), 50.0)] for m in ms}
    assert [o.kind for o in scan(ms, books=books, now=NOW)] == ["exclusive_no"]
    books[(ms[0].id, "no")] = []  # no asks on A: the index quote must not stand in for it, and B + C alone is no gain
    assert scan(ms, books=books, now=NOW) == []


def test_twin_risks_name_different_sources_and_wide_gaps():
    p = mk("Will Bitcoin dip to $30,000 by December 31, 2026?", 0.10, event="poly:b30")
    p = p.model_copy(update={"description": "Resolves on the Binance BTC/USDT 1 minute candle low."})
    k = mk("Will Bitcoin be below $30000.00 by Jan 1, 2027 at 12:00am ET?", 0.30, venue="kalshi", event="kalshi:B30",
           end=END + timedelta(hours=5))
    k = k.model_copy(update={"description": "If the Bitcoin spot price according to the CF Bitcoin Real-Time Index is below $30000.00 ..."})
    assert strict_twins(p, k)
    o = scan([p, k], now=NOW)[0]
    assert any("(Binance vs CF Benchmarks)" in r for r in o.risks)
    assert any("usually means the two questions differ" in r for r in o.risks)
