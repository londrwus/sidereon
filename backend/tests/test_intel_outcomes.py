"""Multi-outcome events, ladders, cross-venue twins: belief pricing, event-risk dedupe, hedge venue choice."""
import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from test_intel_support import FakeContainer, make_market

from app.domain.models import BeliefRequest, SimulationRequest
from app.providers.markets.kalshi import plain_title
from app.providers.markets.polymarket import JupiterTradableIndex
from app.services.belief import Leg, claim_horizon, price_unit
from app.services.outcomes import event_key, is_exclusive, parse_strike, twins


def run(coro):
    return asyncio.run(coro)


def outcome(mid: str, question: str, p: float, event: str, label: str, days: int = 55, exclusive: bool = True,
            tradable: bool = True):
    m = make_market(mid, question, p, days=days, tradable=tradable)
    return m.model_copy(update={"event_id": event, "event_title": "Fed decision in January?", "outcome_label": label,
                                "mutually_exclusive": exclusive, "volume_24h_usd": 50_000})


FED_JAN = [
    outcome("polymarket:310", "Will the Fed decrease interest rates by 50+ bps after the January 2027 meeting?", 0.007,
            "polymarket:770451", "50+ bps decrease"),
    outcome("polymarket:311", "Will the Fed decrease interest rates by 25 bps after the January 2027 meeting?", 0.010,
            "polymarket:770451", "25 bps decrease"),
    outcome("polymarket:312", "Will there be no change in Fed interest rates after the January 2027 meeting?", 0.38,
            "polymarket:770451", "No change"),
    outcome("polymarket:313", "Will the Fed increase interest rates by 25 bps after the January 2027 meeting?", 0.585,
            "polymarket:770451", "25 bps increase"),
    outcome("polymarket:314", "Will the Fed increase interest rates by 50+ bps after the January 2027 meeting?", 0.011,
            "polymarket:770451", "50+ bps increase"),
]


def _year_end_days() -> int:
    now = datetime.now(UTC)
    return max(1, (datetime(now.year, 12, 31, 12, tzinfo=UTC) - now).days)


# ---------------------------------------------------------------- outcomes helpers


def test_strikes_and_twins():
    assert parse_strike("Will Bitcoin reach $150,000 by December 31?") == 150_000
    assert parse_strike("Bitcoin hits 150k this year") == 150_000
    assert parse_strike("Fed cuts 25 bps in January") is None
    k = make_market("kalshi:KXRECSSNBER-27", "Will there be a recession in 2027?", 0.30, days=420)
    p = make_market("polymarket:900", "US recession by end of 2027?", 0.34, days=390)
    other_year = make_market("polymarket:901", "US recession by end of 2026?", 0.02, days=40)
    assert twins(k, p) and not twins(p, other_year)
    jan_k = make_market("kalshi:KXFEDDECISION-27JAN-H25", "Will the Fed hike rates by 25 bp at its January 2027 "
                                                          "meeting?", 0.6, days=54)
    dec = make_market("polymarket:902", "Will the Fed increase interest rates by 25 bps after the December 2026 "
                                        "meeting?", 0.96, days=5)
    assert twins(jan_k, FED_JAN[3]) and not twins(FED_JAN[3], dec)
    btc_k = make_market("kalshi:KXBTCMINY-27-45000", "Will Bitcoin be below $45000.00 by Jan 1, 2027 at 12:00am ET?",
                        0.43, days=28)
    btc_p = make_market("polymarket:903", "Will Bitcoin dip to $45,000 by December 31, 2026?", 0.40, days=27)
    assert twins(btc_k, btc_p)
    assert event_key(jan_k) == "kalshi:KXFEDDECISION-27JAN"
    assert is_exclusive(FED_JAN) and not is_exclusive(FED_JAN[:1])


def test_kalshi_titles_read_plainly():
    assert plain_title("Will the Federal Reserve Hike rates by 0bps at their January 2027 meeting?") == \
        "Will the Fed hold rates at its January 2027 meeting?"
    assert plain_title("Will the Federal Reserve Cut rates by >25bps at their March 2027 meeting?") == \
        "Will the Fed cut rates by more than 25 bp at its March 2027 meeting?"


def test_price_unit_logic():
    m = make_market("polymarket:1", "Will X happen?", 0.3)
    leg = lambda y, n: Leg(m, 0.8, y, n, 0.8, "rules")
    assert price_unit("k", [leg("true", "false")], False).prob == pytest.approx(0.3)
    neg = price_unit("k", [leg("false", "true")], False)
    assert neg.prob == pytest.approx(0.7) and neg.side == "no" and neg.bound == "exact"
    against = price_unit("k", [leg("false", "unclear")], False)
    assert against.bound == "at_most"  # a contradicting market only bounds the claim; it is never read as 1 - p
    assert price_unit("k", [leg("unclear", "unclear")], False) is None


def test_claim_horizon():
    now = datetime(2026, 12, 4, tzinfo=UTC)
    assert claim_horizon("Bitcoin hits 150k this year", now).date().isoformat() == "2026-12-31"
    assert claim_horizon("AI chip stocks crash before summer", now).date().isoformat() == "2027-06-21"
    assert claim_horizon("Fed cuts rates in January", now).date().isoformat() == "2027-01-31"


# ---------------------------------------------------------------- beliefs


def test_belief_sums_exclusive_outcomes_never_one_minus_sibling():
    c = FakeContainer(markets=FED_JAN)
    r = run(c.belief.analyze("s", BeliefRequest(text="The Fed cuts rates in January", conviction=0.3)))
    # P(cut) = 0.007 + 0.010 over a book that sums to 0.993; the old blend of 1 - p(siblings) gave ~0.5
    assert r.market_prob == pytest.approx(0.017 / 0.993, abs=0.002)
    assert r.direction == "yes"
    agreeing = {bm.market.id for bm in r.markets if bm.stance == "agrees"}
    assert agreeing == {"polymarket:310", "polymarket:311"}


def test_belief_uses_one_minus_p_only_for_the_negated_binary():
    rec = make_market("polymarket:102", "US recession in 2027?", 0.30, days=200)
    c = FakeContainer(markets=[rec])
    r = run(c.belief.analyze("s", BeliefRequest(text="No recession in 2027", conviction=0.8)))
    assert r.market_prob == pytest.approx(0.70, abs=1e-3) and r.direction == "no"


def test_belief_price_ladder_is_bounded_by_the_nearest_rung():
    days = _year_end_days()
    ladder = [
        make_market("polymarket:401", "Will Bitcoin reach $90,000 by December 31, 2026?", 0.017, days=days),
        make_market("polymarket:402", "Will Bitcoin dip to $50,000 by December 31, 2026?", 0.78, days=days),
    ]
    c = FakeContainer(markets=ladder)
    r = run(c.belief.analyze("s", BeliefRequest(text="Bitcoin hits $150k this year", conviction=0.2)))
    assert r.market_prob <= 0.02  # hitting $150k implies hitting $90k; "dip to $50k" must not enter as 1 - 0.78
    assert r.markets[0].market.id == "polymarket:401"


# ---------------------------------------------------------------- event risks


def test_event_risks_one_outcome_per_event_and_tradable_twin():
    kalshi_rec = make_market("kalshi:KXRECSSNBER-27", "Will there be a recession in 2027?", 0.30, days=420)
    poly_rec = make_market("polymarket:900", "US recession by end of 2027?", 0.34, days=390)
    decided = make_market("polymarket:950", "Will the Fed increase interest rates by 25 bps after the December "
                                            "meeting?", 0.97, days=5)
    c = FakeContainer(markets=[*FED_JAN, kalshi_rec, poly_rec, decided])
    events = run(c.risk.event_risks("s", limit=12))
    ids = [e.market.id for e in events]
    assert sum(1 for i in ids if i in {m.id for m in FED_JAN}) <= 1  # siblings are one question
    assert "polymarket:900" in ids and "kalshi:KXRECSSNBER-27" not in ids  # Solana-tradable twin wins
    assert "polymarket:950" not in ids  # 97%: decided


def test_price_ladders_are_capped():
    days = 120
    ladder = [make_market(f"polymarket:5{i}", f"Will Bitcoin dip to ${k:,} by December 31?", p, days=days)
              for i, (k, p) in enumerate([(45_000, 0.4), (40_000, 0.2), (35_000, 0.1), (50_000, 0.7)])]
    ladder += [make_market("polymarket:600", "Will Ethereum dip to $1,250 by December 31?", 0.35, days=days),
               make_market("polymarket:601", "Will Solana dip to $50 by December 31?", 0.26, days=days)]
    c = FakeContainer(markets=ladder + [make_market("polymarket:102", "US recession in 2027?", 0.30, days=200)])
    events = run(c.risk.event_risks("s", limit=12))
    btc = [e for e in events if "Bitcoin" in e.market.question]
    assert len(btc) <= 1
    mech = [e for e in events if "dip" in e.market.question]
    assert len(mech) <= 2


def test_what_if_on_a_market_outside_the_top_events_moves_the_simulation():
    march = make_market("kalshi:KXFEDDECISION-27MAR-C26", "Will the Fed cut rates by more than 25 bp at its March "
                                                          "2027 meeting?", 0.015, days=100)
    c = FakeContainer(markets=[make_market("polymarket:102", "US recession in 2027?", 0.30, days=200), march])
    base = run(c.risk.simulate("s", SimulationRequest()))
    a = run(c.risk.analysis("s"))
    assert march.id not in {e.market.id for e in a.events}  # 1.5%: outside the event list
    cut = run(c.risk.simulate("s", SimulationRequest(prob_overrides={march.id: 0.9})))
    assert cut.expected_usd > base.expected_usd  # a surprise cut lifts growth stocks and crypto


def test_allocation_hedges_the_solana_executable_event():
    kalshi_rec = make_market("kalshi:KXRECSSNBER-27", "Will there be a recession in 2027?", 0.30, days=420)
    poly = make_market("polymarket:101", "Will the US ban Nvidia H20 chip exports to China by March 31?", 0.25)
    c = FakeContainer(markets=[kalshi_rec, poly])
    hedge = next(s for s in run(c.risk.allocation("s")) if s.kind == "hedge")
    assert hedge.market_id == "polymarket:101"
    assert "Solana" in hedge.detail


def test_jupiter_index_point_lookups_win():
    idx = JupiterTradableIndex(http=None)  # type: ignore[arg-type]
    assert idx.known("1") is None
    idx.mark("1", True)
    idx.mark("2", False)
    assert idx.known("1") is True and idx.known("2") is False and idx.known("3") is None


def test_twins_respect_horizon():
    soon = make_market("polymarket:1", "Will Bitcoin reach $100,000 by December 31?", 0.02, days=27)
    later = make_market("polymarket:2", "Will Bitcoin reach $100,000 by June 30?", 0.10, days=27 + 180)
    assert not twins(soon, later)
    assert soon.end_date and later.end_date and later.end_date - soon.end_date > timedelta(days=45)
