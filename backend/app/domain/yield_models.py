"""Yield / carry ideas for the user's own holdings (services/yield_ideas.py). Informational: the user signs any trade."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.models import Venue, utcnow

FlipRisk = Literal["low", "medium", "high"]
YieldRisk = Literal["low", "medium", "high"]


class FundingStats(BaseModel):
    """Phoenix funding history for one perp. Rates are annualised shares (0.12 = 12%/yr); positive = longs pay shorts."""
    symbol: str
    hours: int
    funding_apy: float  # mean of the history, annualised
    forward_apy: float  # shrunk toward 0 by how noisy the history is (what we plan with)
    daily_vol_apy: float  # standard deviation of daily averages, annualised units
    same_sign_share: float  # share of hours paying in the direction of the mean
    worst_day_apy: float  # the daily average furthest against the mean's direction
    t_stat: float
    flip_risk: FlipRisk


class CarryIdea(BaseModel):
    kind: Literal["funding_carry"] = "funding_carry"
    holding_id: str
    symbol: str  # the holding's symbol
    perp_symbol: str
    side: Literal["short", "long"]  # the perp leg
    notional_usd: float
    hedge_share: float  # share of the holding the idea covers (proportionate to the portfolio)
    funding_apy: float
    forward_apy: float
    fees_apy: float
    margin_usd: float
    margin_cost_apy: float  # margin parked on Phoenix instead of earning the stablecoin rate (per $ of notional)
    net_apy: float
    yearly_usd: float
    flip_risk: FlipRisk
    same_sign_share: float
    worst_day_apy: float
    capped_by_liquidity: bool = False
    market_open: bool = True
    line: str
    detail: str
    risks: list[str] = Field(default_factory=list)


class YieldOption(BaseModel):
    protocol: Literal["kamino", "jupiter_lend", "liquid_staking"]
    asset: str  # what you deposit (USDC, SOL, ...)
    apy: float  # total now (base + rewards)
    base_apy: float
    reward_apy: float = 0.0
    planning_apy: float  # base + half the rewards, minus a risk haircut: what the ranking uses
    tvl_usd: float | None = None
    utilization: float | None = None
    risk: YieldRisk
    risk_note: str
    url: str | None = None


class IdleYieldIdea(BaseModel):
    holding_id: str
    symbol: str
    value_usd: float
    best: YieldOption
    alternatives: list[YieldOption] = Field(default_factory=list)
    yearly_usd: float
    needs_move: bool = False  # cash outside Solana: would first become USDC in a Solana wallet
    line: str


class NearCertainIdea(BaseModel):
    market_id: str
    question: str
    venue: Venue
    image: str | None = None
    category: str | None = None
    end_date: datetime | None = None
    side: Literal["yes", "no"]
    ask: float
    market_chance: float  # the market's mid for this side
    fair_chance: float  # calibrated chance after the confidence shrink and the resolution-risk floor
    days: float  # to the end date, plus settlement time
    return_if_right: float  # per $1, after execution cost
    expected_return: float
    expected_apy: float  # simple annualisation of the expected return
    benchmark_apy: float  # what the same dollars earn parked in USDC
    stake_usd: float
    worst_case_usd: float
    on_solana: bool
    line: str
    tail_note: str


class YieldIdeas(BaseModel):
    style: str
    gamma: float
    benchmark_apy: float
    benchmark_label: str
    carry: list[CarryIdea] = Field(default_factory=list)
    idle: list[IdleYieldIdea] = Field(default_factory=list)
    near_certain: list[NearCertainIdea] = Field(default_factory=list)
    headline: str
    sources: dict[str, bool] = Field(default_factory=dict)  # which live feeds answered
    as_of: datetime = Field(default_factory=utcnow)
