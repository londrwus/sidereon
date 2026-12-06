import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from test_intel_support import FakeContainer, holding, make_market

from app.core.cache import MemoryCache
from app.domain.models import Account, Holding, Outcome, Portfolio
from app.providers.portfolio.demo import demo_accounts
from app.services import materiality, quant
from app.services.profile import (
    ForYouService,
    build_profile,
    idle_money,
    prediction_book,
)


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


def portfolio(rows, accounts=None) -> Portfolio:
    total = sum(r[3] for r in rows)
    return Portfolio(accounts=accounts or [], holdings=[holding(s, n, c, v, total) for s, n, c, v in rows],
                     total_value_usd=total)


def scaled(k: float) -> Portfolio:
    rows = [("NVDA", "NVIDIA", "equity", 30_000), ("BTC", "Bitcoin", "crypto", 25_000),
            ("SPY", "SPDR S&P 500", "etf", 35_000), ("USDC", "USD Coin", "stablecoin", 10_000)]
    return portfolio([(s, n, c, v * k) for s, n, c, v in rows])


# ------------------------------------------------------------------------------------------- risk gamma
def test_risk_gamma_follows_portfolio_size():
    assert quant.risk_gamma(1_000) == pytest.approx(2.0)
    assert quant.risk_gamma(10_000) == pytest.approx(3.0)
    assert quant.risk_gamma(100_000) == pytest.approx(quant.GAMMA)  # unchanged where the old fixed value applied
    assert quant.risk_gamma(1_000_000) == pytest.approx(5.0)
    assert quant.risk_gamma(10) == quant.GAMMA_MIN and quant.risk_gamma(1e12) == quant.GAMMA_MAX
    assert quant.risk_gamma(0) == quant.GAMMA and quant.risk_gamma(None) == quant.GAMMA
    assert [quant.risk_style(quant.risk_gamma(w)) for w in (1_200, 30_000, 2_000_000)] == \
        ["growth", "balanced", "protect"]


def test_small_portfolios_buy_less_insurance_for_the_same_relative_risk():
    # the same event moving 6% of the portfolio, protection priced 3 points over the fair odds
    def theta(w):
        return quant.hedge_theta(w, price=0.33, q=0.30, dollar_move=0.06 * w)

    assert theta(1_000) < theta(100_000) < theta(2_000_000)
    small = materiality.cover_value(1_000, 0.03, 0.3, 60.0)[1] / 1_000
    big = materiality.cover_value(1_000_000, 0.03, 0.3, 60_000.0)[1] / 1_000_000
    assert small < big


def test_bet_size_scales_with_risk_style():
    f_small, cap_small = quant.kelly_scale(quant.risk_gamma(1_000))
    f_mid, cap_mid = quant.kelly_scale(quant.risk_gamma(100_000))
    assert (f_mid, cap_mid) == pytest.approx((0.25, 0.02))  # quarter-Kelly, 2% cap as before at $100k
    assert f_small > f_mid and cap_small == pytest.approx(0.04)


# ------------------------------------------------------------------------------------------- profile
def test_profiles_for_different_portfolios():
    starter = build_profile(portfolio([("SOL", "Solana", "crypto", 700), ("JUP", "Jupiter", "crypto", 300),
                                       ("USDC", "USD Coin", "stablecoin", 150)]))
    assert (starter.size_tier, starter.mix, starter.style) == ("starter", "crypto", "growth")
    assert starter.focus[0] == "upside" and starter.stake_cap_share > 0.03
    assert starter.label.startswith("Growth · $1.1k")

    stocks = build_profile(portfolio([("VWRL", "All-World", "etf", 60_000), ("AAPL", "Apple", "equity", 40_000),
                                      ("USD", "Cash", "cash", 8_000)]))
    assert (stocks.size_tier, stocks.mix, stocks.style) == ("established", "stocks", "balanced")
    assert stocks.focus[0] == "protect"

    big = build_profile(scaled(30))
    assert big.style == "protect" and big.size_tier == "large" and big.mix == "stocks"  # 65% NVDA + SPY

    bets = build_profile(portfolio([("YES", "Fed cuts?", "prediction", 1_500), ("NO", "BTC 150k?", "prediction", 600),
                                    ("USDC", "USD Coin", "stablecoin", 400)]))
    assert bets.mix == "predictions" and bets.focus[0] == "book"


# ------------------------------------------------------------------------------------------- for you
def test_small_portfolio_gets_upside_with_boosts_large_gets_none():
    small = run(ForYouService(FakeContainer(portfolio=scaled(0.012))).foryou("s"))
    assert small.profile.style == "growth" and small.profile.focus[0] == "upside"
    assert small.upside, "the demo events should have a good side for a $1.2k version of the portfolio"
    for idea in small.upside:
        assert idea.gain_usd > 0 and 0 < idea.prob < 1 and idea.symbols
    boosts = [i.boost for i in small.upside if i.boost]
    assert boosts
    for b in boosts:
        assert 5.0 <= b.stake_usd <= 250.0
        assert b.payout_usd == pytest.approx(b.stake_usd / b.price, rel=1e-3)
        assert b.multiple > 1 and b.action_path and "amount=" in b.action_path
    assert small.good_case_usd is not None and small.bad_case_usd is not None

    large = run(ForYouService(FakeContainer(portfolio=scaled(30))).foryou("s"))
    assert large.profile.style == "protect" and all(i.boost is None for i in large.upside)
    assert large.headline.startswith("Bad case")


def test_prediction_book_reads_each_position():
    now = datetime.now(UTC)
    fed = make_market("polymarket:201", "Fed cut in March?", 0.40, days=3, spread=0.01)
    fed.prob_adj = 0.47  # calibrated chance above the price: holding YES has an edge
    btc = make_market("polymarket:202", "Bitcoin above $150k in 2027?", 0.20, days=90, spread=0.01)
    btc.prob_adj = 0.12  # NO is worth 88%, priced at 80%
    meme = make_market("polymarket:203", "Album this year?", 0.60, days=30, spread=0.02)

    def pos(hid, sym, mid, qty, price):
        return Holding(id=hid, account_id="pm", symbol=sym, name="q", asset_class="prediction", quantity=qty,
                       price_usd=price, value_usd=qty * price, weight=0.3, source="polymarket", market_id=mid)

    book = prediction_book([pos("a", "YES", fed.id, 1000, 0.40), pos("b", "NO", btc.id, 500, 0.80),
                            pos("c", "YES", meme.id, 200, 0.60)], {m.id: m for m in (fed, btc, meme)}, now)
    rows = {r.holding_id: r for r in book.positions}
    assert rows["a"].read == "hold" and rows["a"].payout_usd == 1000 and rows["a"].profit_if_right_usd == 600
    assert rows["b"].read == "hold" and rows["b"].fair_chance == pytest.approx(0.88)
    assert rows["c"].read == "even"
    assert book.settling_7d == 1 and book.max_payout_usd == 1700
    assert book.headline.startswith("3 bets · pays up to $1.7k") and "settles this week" in book.headline

    fed.prob_adj = 0.30  # now the price is above the fair chance by more than the spread: selling beats holding
    assert prediction_book([pos("a", "YES", fed.id, 1000, 0.40)], {fed.id: fed}, now).positions[0].read == "sell"


def test_idle_sol_only_in_solana_wallets():
    accts = [Account(id="w", provider="solana", label="Phantom", status="ok", last_synced=datetime.now(UTC),
                     holdings_count=1, value_usd=660),
             Account(id="x", provider="coinbase", label="Coinbase", status="ok", last_synced=datetime.now(UTC),
                     holdings_count=1, value_usd=660)]
    h = [Holding(id="w:SOL", account_id="w", symbol="SOL", name="Solana", asset_class="crypto", quantity=10,
                 price_usd=66, value_usd=660, weight=0.5, source="solana"),
         Holding(id="x:SOL", account_id="x", symbol="SOL", name="Solana", asset_class="crypto", quantity=10,
                 price_usd=66, value_usd=660, weight=0.5, source="coinbase")]
    out = idle_money(Portfolio(accounts=accts, holdings=h, total_value_usd=1320), apy=0.07)
    assert [i.holding_id for i in out] == ["w:SOL"]
    assert out[0].amount == pytest.approx(9.95) and out[0].yearly_usd == pytest.approx(9.95 * 66 * 0.07, abs=0.01)
    assert out[0].wallet is None  # demo account: no address, the stake button asks for a real wallet


def test_demo_personas():
    def total(accs):
        return sum(p.quantity * p.price_usd for a in accs for p in a.positions)

    assert 1_000 < total(demo_accounts(persona="starter")) < 1_500
    stocks = demo_accounts(persona="stocks")
    assert 90_000 < total(stocks) < 110_000
    assert all(p.asset_class in ("equity", "etf", "cash") for a in stocks for p in a.positions)
    future = datetime.now(UTC) + timedelta(days=30)
    markets = [make_market(f"polymarket:{i}", f"Q{i}?", 0.4, days=30) for i in range(3)]
    for m, cat in zip(markets, ("economy", "crypto", "politics")):
        m.category, m.end_date, m.volume_24h_usd = cat, future, 10_000
        m.outcomes = [Outcome(name="Yes", price=0.4), Outcome(name="No", price=0.6)]
    kai = demo_accounts(markets, persona="predictions")
    assert any(a.provider == "polymarket" for a in kai)
    assert total(demo_accounts(persona="maya")) > 100_000
