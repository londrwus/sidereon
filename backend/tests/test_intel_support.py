"""Offline fakes for the intelligence-layer tests (no network, no LLM)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import cached_property
from types import SimpleNamespace

from app.domain.models import Holding, Market, Portfolio, SolanaMarketInfo


def make_market(mid: str, question: str, p: float, days: int = 60, spread: float | None = 0.0,
                tags: list[str] | None = None, tradable: bool = True) -> Market:
    return Market(id=mid, venue=mid.split(":")[0], question=question, url="https://example.test", tags=tags or [],
                  prob_yes=p, prob_adj=p, confidence=0.8, volume_usd=2_000_000, liquidity_usd=200_000, spread=spread,
                  end_date=datetime.now(UTC) + timedelta(days=days),
                  solana=SolanaMarketInfo(tradable=tradable) if mid.startswith("polymarket:") else None)


MARKETS = [
    make_market("polymarket:101", "Will the US ban Nvidia H20 chip exports to China by March 31?", 0.25),
    make_market("polymarket:102", "US recession in 2027?", 0.30, days=200),
    make_market("polymarket:103", "Will Bitcoin hit $150,000 by December 31?", 0.20, days=120),
    make_market("polymarket:104", "Fed decision in January? 25 bps decrease", 0.60, days=40),
    make_market("polymarket:105", "Will China invade Taiwan in 2027?", 0.06, days=300),
    make_market("kalshi:KXHACK", "Will a crypto exchange be hacked for over $100M in 2027?", 0.35, days=200),
    make_market("polymarket:106", "Will Taylor Swift release a new album?", 0.40),
]


def holding(symbol: str, name: str, cls: str, value: float, total: float) -> Holding:
    return Holding(id=f"acc1:{symbol}", account_id="acc1", symbol=symbol, name=name, asset_class=cls,  # type: ignore[arg-type]
                   quantity=1.0, price_usd=value, value_usd=value, weight=value / total, source="demo")


def demo_portfolio() -> Portfolio:
    rows = [("NVDA", "NVIDIA", "equity", 30_000), ("BTC", "Bitcoin", "crypto", 25_000),
            ("SPY", "SPDR S&P 500", "etf", 35_000), ("USDC", "USD Coin", "stablecoin", 10_000)]
    total = sum(r[3] for r in rows)
    return Portfolio(accounts=[], holdings=[holding(s, n, c, v, total) for s, n, c, v in rows], total_value_usd=total)


class FakeIndex:
    def __init__(self, markets: list[Market]) -> None:
        self.markets = markets

    async def all_markets(self) -> list[Market]:
        return list(self.markets)

    async def search(self, q: str, limit: int = 20) -> list[Market]:
        words = {w for w in q.lower().split() if len(w) > 2}
        scored = [(sum(w in m.question.lower() for w in words), m) for m in self.markets]
        return [m for s, m in sorted(scored, key=lambda x: -x[0]) if s > 0][:limit]

    async def get(self, market_id: str) -> Market | None:
        return next((m for m in self.markets if m.id == market_id), None)


class FakePortfolio:
    def __init__(self, portfolio: Portfolio) -> None:
        self.p = portfolio

    async def get_portfolio(self, session: str) -> Portfolio:
        return self.p


class Unavailable:
    available = False


class FakeVenues:
    """Stands in for hedge.VenueClient."""

    async def jupiter_market(self, jup_id):
        return {"status": "open"}

    async def phoenix_markets(self):
        return {s: {"status": "active", "taker_fee": 0.0005} for s in ("NVDA", "SPY", "QQQ", "BTC", "ETH", "SOL")}

    async def phoenix_mark(self, symbol):
        return {"NVDA": 150.0, "SPY": 600.0, "BTC": 90_000.0}.get(symbol, 100.0)


class FakeContainer:
    def __init__(self, markets: list[Market] | None = None, portfolio: Portfolio | None = None) -> None:
        self.settings = SimpleNamespace(solana_cluster="devnet", solana_rpc_url="http://localhost", helius_api_key=None)
        self.market_index = FakeIndex(markets if markets is not None else MARKETS)
        self.portfolio = FakePortfolio(portfolio or demo_portfolio())
        self.llm = Unavailable()
        self.embedder = Unavailable()
        self.reranker = Unavailable()

    @cached_property
    def risk(self):
        from app.services.risk import RiskServiceImpl

        return RiskServiceImpl(self)

    @cached_property
    def hedge(self):
        from app.services.hedge import HedgeServiceImpl

        return HedgeServiceImpl(self, venues=FakeVenues())

    @cached_property
    def belief(self):
        from app.services.belief import BeliefServiceImpl

        return BeliefServiceImpl(self)

    @cached_property
    def attest(self):
        from app.services.attest import AttestServiceImpl

        return AttestServiceImpl(self)
