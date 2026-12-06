"""Fake container for AI-layer tests (no network). Imported by the other test_ai_* modules."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domain.models import (
    Account,
    AllocationSuggestion,
    BeliefMarket,
    BeliefResult,
    EventContribution,
    EventRisk,
    Exposure,
    HedgeQuote,
    HistogramBin,
    Holding,
    HoldingImpact,
    Market,
    Portfolio,
    PricePoint,
    ScenarioPnl,
    Simulation,
)

FED = Market(
    id="kalshi:FED-MAR-CUT",
    venue="kalshi",
    question="Will the Fed cut rates in March?",
    url="https://kalshi.com/markets/fed",
    prob_yes=0.38,
    prob_adj=0.37,
    confidence=0.9,
    volume_usd=4_200_000,
    volume_24h_usd=210_000,
    liquidity_usd=800_000,
    end_date=datetime(2027, 3, 18, tzinfo=UTC),
)
BTC = Market(
    id="polymarket:btc-150k",
    venue="polymarket",
    question="Will Bitcoin reach $150k in 2027?",
    url="https://polymarket.com/event/btc",
    prob_yes=0.22,
    prob_adj=0.21,
    confidence=0.8,
    volume_usd=9_100_000,
)
MARKETS = {m.id: m for m in (FED, BTC)}


def _holding(symbol: str, value: float, weight: float, cls: str = "equity") -> Holding:
    return Holding(
        id=f"h-{symbol}",
        account_id="a1",
        symbol=symbol,
        name=symbol,
        asset_class=cls,  # type: ignore[arg-type]
        quantity=10,
        price_usd=value / 10,
        value_usd=value,
        weight=weight,
        source="demo",
    )


def _risk(m: Market, yes: float, no: float) -> EventRisk:
    exp = Exposure(
        symbol="NVDA",
        holding_id="h-NVDA",
        relevance=0.8,
        delta=-0.1,
        impact_yes_pct=-0.06,
        impact_no_pct=0.04,
        impact_yes_usd=yes,
        impact_no_usd=no,
        confidence=0.7,
        factor="rates",
        rationale="Rate-sensitive growth stock.",
    )
    return EventRisk(
        market=m,
        exposures=[exp],
        portfolio_impact_yes_usd=yes,
        portfolio_impact_no_usd=no,
        swing_usd=abs(yes - no),
        severity="high",
        headline=f"{m.question} could swing ${abs(yes - no):,.0f}",
    )


class FakePortfolio:
    def __init__(self) -> None:
        self.loaded: set[str] = set()

    async def get_portfolio(self, session: str) -> Portfolio:
        if session not in self.loaded and session != "test":
            return Portfolio(accounts=[], holdings=[], total_value_usd=0)
        return Portfolio(
            accounts=[
                Account(
                    id="a1",
                    provider="demo",
                    label="Demo",
                    holdings_count=2,
                    value_usd=100_000,
                )
            ],
            holdings=[
                _holding("NVDA", 60_000, 0.6),
                _holding("BTC", 40_000, 0.4, "crypto"),
            ],
            total_value_usd=100_000,
            change_24h_usd=500,
            change_24h_pct=0.5,
        )

    async def load_demo(self, session: str, persona: str = "maya") -> Portfolio:
        self.loaded.add(session)
        return await self.get_portfolio(session)


class FakeIndex:
    async def search(self, q: str, limit: int = 20) -> list[Market]:
        ql = q.lower()
        hits = [
            m
            for m in MARKETS.values()
            if any(w in m.question.lower() for w in ql.split() if len(w) > 2)
        ]
        return hits[:limit]

    async def get(self, market_id: str) -> Market | None:
        return MARKETS.get(market_id)

    async def history(self, market_id: str, interval: str = "1w") -> list[PricePoint]:
        return [
            PricePoint(t=1_764_000_000 + i * 86400, p=0.30 + i * 0.01) for i in range(8)
        ]

    async def trending(
        self, limit: int = 20, category: str | None = None
    ) -> list[Market]:
        return list(MARKETS.values())[:limit]

    async def all_markets(self) -> list[Market]:
        return list(MARKETS.values())

    async def refresh(self) -> int:
        return len(MARKETS)


class FakeRisk:
    def __init__(self) -> None:
        self.sim_requests: list = []

    async def event_risks(self, session: str, limit: int = 12) -> list[EventRisk]:
        return [_risk(FED, -3100, 1900), _risk(BTC, 4000, -1100)][:limit]

    async def holding_events(self, session: str, symbol: str) -> list[EventRisk]:
        return [_risk(FED, -3100, 1900)]

    async def simulate(self, session: str, req) -> Simulation:
        self.sim_requests.append(req)
        shift = -2000 * sum(req.prob_overrides.values())
        return Simulation(
            horizon_days=req.horizon_days,
            paths=req.paths,
            start_value_usd=100_000,
            percentiles={
                "p5": 85_000 + shift,
                "p50": 101_000 + shift,
                "p95": 118_000 + shift,
            },
            histogram=[HistogramBin(lo=80_000, hi=120_000, count=req.paths)],
            expected_usd=101_500 + shift,
            var95_usd=15_000 - shift,
            cvar95_usd=19_000 - shift,
            prob_loss_10pct=0.08,
            prob_gain=0.55,
            event_contributions=[
                EventContribution(
                    market_id=FED.id, question=FED.question, cvar_share=0.4
                )
            ],
            engine="numpy",
            elapsed_ms=12.0,
        )

    async def allocation(self, session: str) -> list[AllocationSuggestion]:
        return [
            AllocationSuggestion(
                kind="trim",
                symbol="NVDA",
                title="Trim NVDA",
                detail="Concentrated.",
                current_weight=0.6,
                target_weight=0.45,
                cvar_improvement_usd=2100,
            )
        ]


class FakeHedge:
    async def quote(self, session: str, req) -> HedgeQuote:
        return HedgeQuote(
            market_id=req.market_id,
            question=MARKETS[req.market_id].question,
            side="yes",
            venue="kalshi",
            shares=3000,
            price=0.38,
            cost_usd=1140,
            payout_usd=3000,
            protected_loss_usd=1550,
            coverage=req.coverage if req.coverage is not None else 0.5,
            unhedged=ScenarioPnl(yes_usd=-3100, no_usd=1900),
            hedged=ScenarioPnl(yes_usd=-1240, no_usd=760),
            executable_on_solana=False,
            note="Kalshi-backed; quote only.",
        )


class FakeBelief:
    async def analyze(self, session: str, req) -> BeliefResult:
        return BeliefResult(
            interpretation="The Fed will not cut in March.",
            direction="no",
            markets=[BeliefMarket(market=FED, relevance=0.9, stance="opposes")],
            market_prob=0.62,
            user_prob=0.8,
            gap_pts=18,
            holdings_affected=[HoldingImpact(symbol="NVDA", impact_usd=1900)],
            portfolio_impact_usd=1900,
            ev_per_dollar=0.29,
            kelly_stake_usd=410,
            narrative="Markets give 62%; you say 80%.",
        )


class NoLLM:
    available = False
    client = None
    model = "none"

    async def complete_text(self, system: str, user: str, max_tokens: int = 800):
        return None

    async def complete_json(self, system: str, user: str, max_tokens: int = 1200):
        return None


class FakeForYou:
    def __init__(self, portfolio: FakePortfolio) -> None:
        self.portfolio = portfolio

    async def foryou(self, session: str):
        from app.domain.models import ForYou
        from app.services.profile import build_profile

        p = build_profile(await self.portfolio.get_portfolio(session))
        return ForYou(profile=p, headline="Nothing urgent for you today", upside=[], idle=[])


class FakeContainer:
    def __init__(self) -> None:
        self.portfolio = FakePortfolio()
        self.foryou = FakeForYou(self.portfolio)
        self.market_index = FakeIndex()
        self.risk = FakeRisk()
        self.hedge = FakeHedge()
        self.belief = FakeBelief()
        self.llm = NoLLM()
