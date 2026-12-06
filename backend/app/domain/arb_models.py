"""Locked-gain opportunities found by services/arbitrage.py (informational: the user signs every trade)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ArbKind = Literal["exclusive_yes", "exclusive_no", "ladder", "twin", "complement"]


class ArbLeg(BaseModel):
    market_id: str
    venue: str
    question: str
    url: str
    side: Literal["yes", "no"]
    ask: float  # best ask per share when the scan ran
    avg_price: float  # average fill price over `shares` (= ask unless the order walks the book)
    shares: float
    cost_usd: float  # shares x avg_price, fees excluded
    fee_usd: float  # venue taker fee for this leg at `shares`
    solana_executable: bool


class ArbOpportunity(BaseModel):
    id: str
    kind: ArbKind
    title: str  # one plain sentence
    event_title: str | None = None
    legs: list[ArbLeg]
    shares: float  # shares bought on every leg
    cost_usd: float  # all legs incl. fees
    payout_usd: float  # paid in every outcome (the worst case)
    profit_usd: float  # payout - cost, locked at this size
    profit_pct: float  # profit / cost
    profit_per_dollar: float  # top-of-book profit per $1 of payout, before sizing
    resolves_by: datetime | None = None  # latest leg end date
    days_to_resolution: float | None = None
    annualised_pct: float | None = None  # simple (profit_pct x 365 / days)
    max_size_usd: float  # = cost_usd: the most you can put in before the edge is gone
    size_basis: Literal["orderbook", "estimate"]
    locked: bool  # True: guaranteed by the venues' own rules; False: depends on an assumption in `risks`
    executable_on_solana: bool
    profit_on_solana_usd: float | None = None  # same size routed through Solana (Jupiter adds its own fee)
    risks: list[str]
    note: str
