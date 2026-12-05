import pytest
from test_intel_support import make_market

from app.services.impact import PriorModel, impact_identity, price_level_gap
from app.services.matching import get_factor_graph

G = get_factor_graph()
PRIOR = PriorModel(G)


def delta(symbol: str, question: str, p: float = 0.3, days: int = 90) -> float:
    return PRIOR.estimate(make_market("polymarket:1", question, p, days=days), G.profile_for_symbol(symbol), None).delta


def test_impact_identity_is_centred():
    p, d = 0.2, -0.10
    yes, no = impact_identity(p, d)
    assert yes == pytest.approx(-0.08) and no == pytest.approx(0.02)
    assert p * yes + (1 - p) * no == pytest.approx(0.0)


def test_price_level_gap_properties():
    assert price_level_gap(0.5, 0.3) > 0
    assert price_level_gap(0.5, 0.4) > price_level_gap(0.5, 0.2)
    assert 0.3 < price_level_gap(0.5, 0.3) < 0.6


@pytest.mark.parametrize(
    ("symbol", "question", "sign"),
    [
        ("NVDA", "Will the US ban Nvidia H20 chip exports to China by March?", -1),
        ("NVDA", "Will the US allow Nvidia H200 sales to China?", 1),
        ("SPY", "US recession in 2027?", -1),
        ("TLT", "US recession in 2027?", 1),
        ("QQQ", "Fed decision in January? 25 bps decrease", 1),
        ("QQQ", "Will the Fed hike rates in 2027?", -1),
        ("TSM", "Will China invade Taiwan in 2027?", -1),
        ("BTC", "Will Bitcoin hit $150,000 by December 31?", 1),
        ("BTC", "What price will Bitcoin hit in 2026? ↓ 50,000", -1),
        ("ETH", "Will a crypto exchange be hacked for over $100M?", -1),
        ("XOM", "Will Israel strike Iran's oil facilities?", 1),
    ],
)
def test_direction_inference(symbol, question, sign):
    d = delta(symbol, question)
    assert d * sign > 0, (symbol, question, d)


def test_magnitudes_are_sane():
    assert abs(delta("SPY", "Fed decision in January? 25 bps decrease")) < 0.05
    assert 0.08 <= abs(delta("SPY", "US recession in 2027?")) <= 0.25
    assert abs(delta("TSM", "Will China invade Taiwan in 2027?")) > abs(delta("SPY", "Will China invade Taiwan in 2027?"))
    assert delta("USDC", "US recession in 2027?") == 0.0
    assert abs(delta("BTC", "Will Bitcoin hit $150,000 by December 31?", p=0.2)) <= 0.9


def test_unrelated_market_has_no_impact():
    assert delta("NVDA", "Will Taylor Swift release a new album?") == 0.0


def test_etf_look_through_inherits_sector_exposure():
    soxx = delta("SOXX", "Will China invade Taiwan in 2027?")
    spy = delta("SPY", "Will China invade Taiwan in 2027?")
    assert soxx < spy < 0
