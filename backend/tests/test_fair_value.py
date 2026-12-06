"""Fair value of price-threshold markets (services/fair_value.py). Offline: fixed pack, spots and clock."""
from __future__ import annotations

import asyncio
import itertools
import math
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.models import Market
from app.providers.prices.base import Quote
from app.services import fair_value as fv
from app.services import quant

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)  # a Sunday
BTC = 52_000.0


def pack_raw() -> dict:
    return {
        "factors": ["SPY", "BTC"],
        "factor_cov_annual": [[0.18**2, 0.0], [0.0, 0.60**2]],
        "factor_garch": {"SPY": {"alpha": 0.01, "gamma": 0.4, "beta": 0.7, "long_run_vol": 0.18},
                         "BTC": {"alpha": 0.023, "gamma": 0.0, "beta": 0.975, "long_run_vol": 0.60}},
        "class_garch": {"equity_single": {"alpha": 0.046, "gamma": 0.071, "beta": 0.897, "long_run_vol": 0.37}},
        "t_df_by_horizon_days": [[7, 6.0], [365, 6.0]],
    }


@pytest.fixture(autouse=True)
def _pack():
    quant.set_pack(pack_raw())
    fv._own.clear()
    fv._recent.clear()
    yield
    quant.clear_pack_override()
    fv._own.clear()
    fv._recent.clear()


def mk(q: str, p: float, *, end: datetime | None = None, venue: str = "polymarket", spread: float | None = 0.01,
       liq: float = 50_000.0, event: str | None = "ev:btc", mid: str | None = None, **kw) -> Market:
    return Market(id=mid or f"{venue}:{q}", venue=venue, question=q, url="https://x", prob_yes=p, prob_adj=p,
                  confidence=0.5, liquidity_usd=liq, spread=spread, end_date=end or NOW + timedelta(days=1),
                  event_id=event, **kw)


VOL = {"BTC": fv.VolQuote(0.60, 0.15, "override")}


# ----------------------------------------------------------------------------------------------- pricing
def test_terminal_price_is_monotone_and_centred():
    s = 0.6 * math.sqrt(7 / 365)
    ps = [fv.prob_above(BTC, k, s, 6.0) for k in (40_000, 48_000, 52_000, 56_000, 64_000)]
    assert all(a > b for a, b in itertools.pairwise(ps))
    assert 0.45 < ps[2] < 0.5  # at the money, a hair under 1/2 (no drift in price -> median below spot)


def test_student_t_has_fatter_far_tails_than_normal():
    from scipy.stats import norm

    s = 0.6 * math.sqrt(7 / 365)
    k = BTC * math.exp(4 * s)  # 4 sigma
    p_t = fv.prob_above(BTC, k, s, 4.0)
    p_n = float(norm.sf((math.log(k / BTC) + 0.5 * s * s) / s))
    assert p_t > 3 * p_n


def test_touch_is_twice_terminal_and_none_once_crossed():
    s = 0.3
    assert fv.model_prob("touch_up", BTC, 60_000, s, 6.0) == pytest.approx(2 * fv.prob_above(BTC, 60_000, s, 6.0))
    assert fv.model_prob("touch_down", BTC, 45_000, s, 6.0) == pytest.approx(
        2 * (1 - fv.prob_above(BTC, 45_000, s, 6.0)))
    assert fv.model_prob("touch_up", BTC, 50_000, s, 6.0) is None
    assert fv.model_prob("below", BTC, 50_000, s, 6.0) == pytest.approx(1 - fv.prob_above(BTC, 50_000, s, 6.0))


def test_band_grows_with_vol_uncertainty():
    tight = fv.price_with_band("above", BTC, 56_000, fv.VolQuote(0.6, 0.1, "x"), 7 / 365, 6.0)
    loose = fv.price_with_band("above", BTC, 56_000, fv.VolQuote(0.6, 0.3, "x"), 7 / 365, 6.0)
    assert tight and loose and tight[0] == pytest.approx(loose[0]) and loose[1] > tight[1] > 0


def test_trading_clock_skips_the_weekend():
    fri = datetime(2026, 12, 4, 21, tzinfo=UTC)
    mon = datetime(2026, 12, 7, 21, tzinfo=UTC)
    assert fv.year_fraction(fri, mon, "trading") == pytest.approx(1 / 252, rel=1e-6)
    assert fv.year_fraction(fri, mon, "calendar") == pytest.approx(3 / 365.25)


def test_isotonic_pools_violators():
    assert fv.isotonic([0.9, 0.6, 0.7, 0.2]) == pytest.approx([0.9, 0.65, 0.65, 0.2])
    assert fv.isotonic([0.1, 0.3, 0.2], increasing=True) == pytest.approx([0.1, 0.25, 0.25])
    assert fv.isotonic([0.9, 0.6, 0.7], weights=[1, 3, 1]) == pytest.approx([0.9, 0.625, 0.625])


def test_kalshi_fee_is_largest_at_even_odds():
    assert fv.venue_fee("kalshi", 0.5) == pytest.approx(0.0175)
    assert fv.venue_fee("kalshi", 0.9) == pytest.approx(0.0063)
    assert fv.venue_fee("polymarket", 0.5) == 0.0


# ----------------------------------------------------------------------------------------------- parsing
@pytest.mark.parametrize("q,kind,strike", [
    ("Will the price of Bitcoin be above $56,000 on December 7?", "above", 56_000),
    ("Will the price of Bitcoin be less than $50,000 on December 7?", "below", 50_000),
    ("Will Bitcoin reach $70,000 by December 31, 2026?", "touch_up", 70_000),
    ("Will Bitcoin dip to $45,000 by December 31, 2026?", "touch_down", 45_000),
    ("Will Bitcoin dip to $48,000 November 30-December 6?", "touch_down", 48_000),
    ("Will Bitcoin reach $65,000 in December?", "touch_up", 65_000),
])
def test_parse_reads_kind_and_strike(q, kind, strike):
    p = fv.parse(mk(q, 0.3), NOW)
    assert p is not None and p.asset.id == "BTC" and p.kind == kind and p.strike == strike


def test_parse_reads_kalshi_style_outcome_labels():
    m = mk("Bitcoin price on Dec 7, 2026 at 5pm EST?", 0.4, venue="kalshi", outcome_label="$54,000 or above")
    p = fv.parse(m, NOW)
    assert p is not None and (p.kind, p.strike) == ("above", 54_000)
    high = mk("How high will Bitcoin get this year?", 0.1, venue="kalshi", outcome_label="Above $90,000")
    assert fv.parse(high, NOW).kind == "touch_up"


@pytest.mark.parametrize("q,kw", [
    ("Will Bitcoin be between $50,000 and $52,000 on December 7?", {}),
    ("Will MicroStrategy's market cap be above $100B on December 31?", {}),
    ("Will Bitcoin hit $60k or $45k first?", {}),
    ("Bitcoin ETF inflows above $1B this week?", {}),
    ("Will Bitcoin outperform gold above $5,000 in 2026?", {}),  # two assets
    ("Will the price of Bitcoin be above $56,000 on December 7?", {"mutually_exclusive": True}),
    ("Will Bitcoin reach $65,000 in January?", {"end": datetime(2027, 2, 1, 5, tzinfo=UTC)}),  # window not open
    ("Will Taylor Swift release an album above $5?", {}),
])
def test_parse_skips_what_it_cannot_price(q, kw):
    assert fv.parse(mk(q, 0.3, **kw), NOW) is None


def test_window_start():
    end = datetime(2027, 1, 1, 5, tzinfo=UTC)
    assert fv.window_start("Will Bitcoin reach $65,000 in December?", end) == datetime(2026, 12, 1, 5, tzinfo=UTC)
    assert fv.window_start("dip to $48,000 November 30-December 6?", datetime(2026, 12, 7, 5, tzinfo=UTC)) \
        == datetime(2026, 11, 30, 5, tzinfo=UTC)
    assert fv.window_start("Will Bitcoin reach $90,000 by December 31, 2026?", end) is None


# ----------------------------------------------------------------------------------------------- ladders
def ladder(p54: float, venue: str = "polymarket", **kw) -> list[Market]:
    """Daily 'above' ladder, one day out, priced at our model (53k: 24%, 54k: 9%) except the $54k rung."""
    out = []
    s = fv.sigma_horizon(0.60, 1 / 365.25)
    for k in (50_000, 51_000, 52_000, 53_000, 54_000):
        p = round(fv.prob_above(BTC, k, s, 6.0), 3) if k != 54_000 else p54
        out.append(mk(f"Will the price of Bitcoin be above ${k:,} on December 7?", p, venue=venue, **kw))
    return out


def test_fair_values_are_monotone_and_shrunk_toward_market():
    rows = fv.fair_values(ladder(0.15), {"BTC": BTC}, now=NOW, vols=VOL, w=0.5)
    assert len(rows) == 5
    fair = [r.fair_prob for _, r in rows]
    model = [r.model_prob for _, r in rows]
    assert all(a > b for a, b in itertools.pairwise(fair)) and all(a > b for a, b in itertools.pairwise(model))
    top = rows[-1][1]
    assert top.market_prob == pytest.approx(0.15)
    assert top.model_prob < top.fair_prob < top.market_prob


def test_overpriced_rung_shows_a_no_edge_and_fair_rungs_none():
    edges = fv.ladder_edges(ladder(0.20), {"BTC": BTC}, now=NOW, vols=VOL, w=0.5)
    assert [(e.strike, e.side) for e in edges] == [(54_000, "no")]
    e = edges[0]
    assert e.edge >= max(fv.EDGE_MIN, 2 * e.band)
    assert e.ev_per_dollar == pytest.approx(e.fair / (e.ask + e.fee) - 1, abs=1e-3)
    assert e.model_prob > e.fair  # shrunk toward the market's NO price
    assert "One option is" in e.note and "should" not in e.note.lower()


def test_small_mispricing_does_not_clear_the_bar():
    s = fv.sigma_horizon(0.60, 1 / 365.25)
    near = fv.prob_above(BTC, 54_000, s, 6.0) + 0.02
    assert fv.ladder_edges(ladder(round(near, 3)), {"BTC": BTC}, now=NOW, vols=VOL, w=0.5) == []


def test_fees_spread_and_liquidity_gate_edges():
    def edges(**kw):
        return fv.ladder_edges(ladder(0.20, **kw), {"BTC": BTC}, now=NOW, vols=VOL, w=0.5)

    base = edges()[0]
    kal = edges(venue="kalshi")
    assert not kal or kal[0].edge < base.edge
    assert edges(liq=500.0) == []
    assert edges(spread=0.2) == []


def test_default_weight_leans_on_the_market():
    # at the shipped weight the same 11-point gap shrinks below the bar: the market is the anchor
    assert fv.MODEL_WEIGHT <= 0.3
    assert fv.ladder_edges(ladder(0.20), {"BTC": BTC}, now=NOW, vols=VOL) == []
    (_, row), = [r for r in fv.fair_values(ladder(0.20), {"BTC": BTC}, now=NOW, vols=VOL) if r[1].strike == 54_000]
    assert abs(row.fair_prob - row.market_prob) < abs(row.fair_prob - row.model_prob)


def test_non_monotone_ladder_is_repaired_before_comparing():
    ms = ladder(0.15)
    ms[3] = mk("Will the price of Bitcoin be above $53,000 on December 7?", 0.10)  # below the $54k rung
    rows = {m.question: r for m, r in fv.fair_values(ms, {"BTC": BTC}, now=NOW, vols=VOL)}
    a53 = rows["Will the price of Bitcoin be above $53,000 on December 7?"]
    a54 = rows["Will the price of Bitcoin be above $54,000 on December 7?"]
    assert a53.market_prob == pytest.approx(a54.market_prob) == pytest.approx(0.125)


def test_below_rungs_join_the_above_curve():
    q = "Will the price of Bitcoin be less than $53,500 on December 7?"
    ms = ladder(0.05) + [mk(q, 0.85)]
    rows = {m.question: r for m, r in fv.fair_values(ms, {"BTC": BTC}, now=NOW, vols=VOL)}
    # P(above 53.5k) = 0.15 sits between P(above 53k) = 0.24 and P(above 54k) = 0.05: no pooling needed
    assert rows[q].market_prob == pytest.approx(0.85)
    assert rows[q].model_prob == pytest.approx(1 - fv.prob_above(BTC, 53_500, fv.sigma_horizon(0.6, 1 / 365.25), 6.0),
                                               abs=1e-3)
    ms[-1] = mk(q, 0.60)  # P(above 53.5k) = 0.40 > P(above 53k): pooled with the 53k rung
    rows = {m.question: r for m, r in fv.fair_values(ms, {"BTC": BTC}, now=NOW, vols=VOL)}
    assert rows[q].market_prob > 0.60


def test_touch_ladder_and_far_strikes():
    end = NOW + timedelta(days=25)
    ms = [mk(f"Will Bitcoin reach ${k:,} by December 31, 2026?", p, end=end, event="ev:reach")
          for k, p in ((56_000, 0.55), (60_000, 0.30), (500_000, 0.01))]
    rows = fv.fair_values(ms, {"BTC": BTC}, now=NOW, vols=VOL)
    assert [r.strike for _, r in rows] == [56_000, 60_000]  # $500k is ~10x spot: skipped
    assert rows[0][1].model_prob > rows[1][1].model_prob


def test_pack_vols_drive_pricing_without_override():
    rows = fv.fair_values(ladder(0.1), {"BTC": BTC}, now=NOW)
    assert rows and rows[0][1].vol_source == "long_run" and rows[0][1].vol_annual == pytest.approx(0.60, rel=0.02)
    assert rows[0][1].dof == pytest.approx(6.0)


def test_single_stock_needs_its_own_series():
    m = mk("Will NVIDIA (NVDA) close above $200 on December 11?", 0.3, end=NOW + timedelta(days=5), event="ev:nv")
    assert fv.fair_values([m], {"NVDA": 180.0}, now=NOW) == []
    series = [(int((NOW - timedelta(days=i)).timestamp()), 180.0 * math.exp(0.03 * math.sin(i)))
              for i in range(400, 0, -1)]
    assert fv.set_own_series("NVDA", series)
    rows = fv.fair_values([m], {"NVDA": 180.0}, now=NOW)
    assert rows and rows[0][1].vol_source == "own" and 0.0 < rows[0][1].model_prob < 0.5


def test_no_pack_means_no_prices():
    quant.set_pack(None)
    assert fv.fair_values(ladder(0.2), {"BTC": BTC}, now=NOW) == []


def test_fetch_spots_uses_the_price_book():
    class Book:
        async def quotes(self, keys):
            return {"cg:bitcoin": Quote(price_usd=BTC), "yahoo:^GSPC": Quote(price_usd=6500.0)}

    class Portfolio:
        prices = Book()

    class Container:
        portfolio = Portfolio()

    got = asyncio.run(fv.fetch_spots(Container(), ["BTC", "SPX", "ETH", "nope"]))
    assert got == {"BTC": BTC, "SPX": 6500.0}


# ----------------------------------------------------------------------------------------------- regime + dedup
def test_recent_vol_annualises_daily_returns():
    day = 86400
    series = [(i * day, 100.0 * math.exp(0.02 * (i % 2))) for i in range(30)]  # +-2% every day
    assert fv.recent_vol(series, "calendar") == pytest.approx(0.02 * math.sqrt(365), rel=1e-6)
    assert fv.recent_vol(series[:3], "calendar") is None


def test_regime_gap_moves_the_centre_and_widens_the_band():
    calm = fv.VolQuote(0.60, 0.15, "garch", recent=0.62)
    storm = fv.VolQuote(0.60, 0.15, "garch", recent=1.20)
    assert calm.band_log_se() == pytest.approx(0.15)
    assert storm.centre() == pytest.approx(math.sqrt(0.6 * 1.2))
    assert storm.band_log_se() == pytest.approx(math.log(2.0))
    # a far "dip" rung the market prices at 8%: an edge on the calm forecast, none once BTC realises 120%
    q = "Will Bitcoin dip to $46,000 on December 6?"
    m = [mk(q, 0.08, end=NOW + timedelta(hours=14), mid="dip")]
    now = NOW.replace(hour=10)
    assert fv.ladder_edges(m, {"BTC": BTC}, now=now, vols={"BTC": fv.VolQuote(0.60, 0.15, "garch")}, w=0.5)
    assert fv.ladder_edges(m, {"BTC": BTC}, now=now, vols={"BTC": storm}, w=0.5) == []


def test_one_edge_per_ladder():
    ms = ladder(0.20)
    ms[3] = mk("Will the price of Bitcoin be above $53,000 on December 7?", 0.36)
    every = fv.ladder_edges(ms, {"BTC": BTC}, now=NOW, vols=VOL, w=0.5, per_ladder=5)
    best = fv.ladder_edges(ms, {"BTC": BTC}, now=NOW, vols=VOL, w=0.5)
    assert len(every) == 2 and len(best) == 1 and best[0].edge == max(e.edge for e in every)


def test_warm_fills_recent_vol_from_cached_series(monkeypatch):
    day = 86400
    series = [(int(NOW.timestamp()) - (40 - i) * day, BTC * math.exp(0.03 * (i % 2))) for i in range(40)]

    class Store:
        factors = None

        def ensure_factors(self, *a):
            pass

        async def series(self, container, key, wait):
            return series if key == "yahoo:BTC-USD" else None

    monkeypatch.setattr(quant, "store", lambda: Store())

    async def spots(container, ids):
        return {"BTC": BTC}

    monkeypatch.setattr(fv, "fetch_spots", spots)
    fv._recent.clear()
    got = asyncio.run(fv.warm(object(), ladder(0.2)))
    assert got == {"BTC": BTC} and fv._recent_state("BTC") == pytest.approx(0.03 * math.sqrt(365), rel=1e-6)
    fv._recent.clear()
