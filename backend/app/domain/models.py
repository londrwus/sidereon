from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

AssetClass = Literal["equity", "etf", "crypto", "stablecoin", "cash", "prediction", "other"]
Provider = Literal[
    "solana", "trading212", "ibkr", "csv", "coingecko", "evm", "manual", "demo", "polymarket",
    "alpaca", "tradier", "etoro", "bitcoin", "binance", "coinbase", "kraken", "okx", "bybit",
]
Venue = Literal["polymarket", "kalshi", "dflow", "jupiter", "phoenix"]
Severity = Literal["low", "moderate", "high"]


def utcnow() -> datetime:
    return datetime.now(UTC)


class Account(BaseModel):
    id: str
    provider: Provider
    label: str
    address: str | None = None
    status: Literal["ok", "error", "syncing"] = "ok"
    error: str | None = None
    last_synced: datetime = Field(default_factory=utcnow)
    holdings_count: int = 0
    value_usd: float = 0.0
    note: str | None = None  # last sync's summary of what was hidden ("4 dust, 120 spam tokens hidden")


class Holding(BaseModel):
    id: str
    account_id: str
    symbol: str
    name: str
    asset_class: AssetClass
    quantity: float
    price_usd: float
    value_usd: float
    weight: float = 0.0
    change_24h_pct: float | None = None
    logo_url: str | None = None
    source: Provider
    market_id: str | None = None  # prediction positions: the indexed market ("polymarket:<id>") the shares belong to


class Portfolio(BaseModel):
    accounts: list[Account]
    holdings: list[Holding]
    total_value_usd: float
    change_24h_usd: float = 0.0
    change_24h_pct: float = 0.0
    updated_at: datetime = Field(default_factory=utcnow)


class PortfolioPoint(BaseModel):
    t: int  # unix seconds
    value_usd: float


class Outcome(BaseModel):
    name: str
    price: float


class SolanaMarketInfo(BaseModel):
    yes_mint: str | None = None
    no_mint: str | None = None
    tradable: bool = False


class Market(BaseModel):
    id: str
    venue: Venue
    question: str
    url: str
    image: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, exclude=False)
    prob_yes: float
    prob_adj: float
    confidence: float
    volume_usd: float = 0.0
    volume_24h_usd: float = 0.0
    liquidity_usd: float = 0.0
    spread: float | None = None
    end_date: datetime | None = None
    outcomes: list[Outcome] = Field(default_factory=list)
    solana: SolanaMarketInfo | None = None
    updated_at: datetime = Field(default_factory=utcnow)
    change_24h: float | None = None  # YES probability change over 24h, percentage points (+1.5 = 40% -> 41.5%)
    start_date: datetime | None = None  # when the market opened for trading (explore sort=new)
    # multi-outcome grouping: markets sharing event_id are outcomes of one question ("Fed decision in January":
    # 25 bp cut / no change / hike). mutually_exclusive (Polymarket negRisk, Kalshi mutually_exclusive) means at most
    # one outcome resolves YES, so their probabilities add up; otherwise (price ladders) they are nested strikes.
    event_id: str | None = None
    event_title: str | None = None
    outcome_label: str | None = None
    mutually_exclusive: bool = False


class MarketCategory(BaseModel):
    key: str
    label: str
    count: int


class PricePoint(BaseModel):
    t: int
    p: float


class Exposure(BaseModel):
    symbol: str
    holding_id: str
    relevance: float
    delta: float
    impact_yes_pct: float
    impact_no_pct: float
    impact_yes_usd: float
    impact_no_usd: float
    confidence: float
    factor: str | None = None
    rationale: str
    logo_url: str | None = None


class EventRisk(BaseModel):
    market: Market
    exposures: list[Exposure]
    portfolio_impact_yes_usd: float
    portfolio_impact_no_usd: float
    swing_usd: float
    severity: Severity
    headline: str


class SimulationRequest(BaseModel):
    horizon_days: int = 90
    paths: int = 20000
    prob_overrides: dict[str, float] = Field(default_factory=dict)
    include_hedges: bool = False


class HistogramBin(BaseModel):
    lo: float
    hi: float
    count: int


class EventContribution(BaseModel):
    market_id: str
    question: str
    cvar_share: float


class Simulation(BaseModel):
    horizon_days: int
    paths: int
    start_value_usd: float
    percentiles: dict[str, float]
    histogram: list[HistogramBin]
    expected_usd: float
    var95_usd: float
    cvar95_usd: float
    prob_loss_10pct: float
    prob_gain: float
    event_contributions: list[EventContribution]
    engine: Literal["rust", "numpy"]
    elapsed_ms: float


class AllocationSuggestion(BaseModel):
    kind: Literal["trim", "add", "hedge", "diversify"]
    symbol: str | None = None
    market_id: str | None = None
    title: str
    detail: str
    current_weight: float | None = None
    target_weight: float | None = None
    cvar_improvement_usd: float | None = None


class ScenarioPnl(BaseModel):
    yes_usd: float
    no_usd: float


class HedgeQuote(BaseModel):
    instrument: Literal["outcome", "perp"] = "outcome"
    market_id: str
    question: str
    side: Literal["yes", "no"]
    venue: Venue
    shares: float
    price: float
    cost_usd: float
    payout_usd: float
    protected_loss_usd: float
    coverage: float
    unhedged: ScenarioPnl
    hedged: ScenarioPnl
    executable_on_solana: bool
    perp_symbol: str | None = None
    perp_notional_usd: float | None = None
    note: str


class HedgeQuoteRequest(BaseModel):
    instrument: Literal["outcome", "perp"] = "outcome"
    market_id: str
    coverage: float = 0.5
    budget_usd: float | None = None


class HedgeTxRequest(BaseModel):
    instrument: Literal["outcome", "perp"] = "outcome"
    market_id: str
    side: Literal["yes", "no"]
    shares: float
    wallet: str


class HedgeTx(BaseModel):
    transaction_b64: str | None = None
    venue: Venue
    note: str


class BeliefRequest(BaseModel):
    text: str
    conviction: float | None = None


class BeliefMarket(BaseModel):
    market: Market
    relevance: float
    stance: Literal["agrees", "opposes"]


class HoldingImpact(BaseModel):
    symbol: str
    impact_usd: float


class BeliefResult(BaseModel):
    interpretation: str
    direction: Literal["yes", "no"]
    markets: list[BeliefMarket]
    market_prob: float
    user_prob: float
    gap_pts: float
    holdings_affected: list[HoldingImpact]
    portfolio_impact_usd: float
    ev_per_dollar: float
    kelly_stake_usd: float
    narrative: str


class Attestation(BaseModel):
    snapshot_hash: str
    memo: str
    summary: dict
    created_at: datetime = Field(default_factory=utcnow)
    cluster: Literal["devnet", "mainnet-beta"] = "devnet"


class Brief(BaseModel):
    headline: str
    bullets: list[str]
    generated_by: Literal["llm", "rules"]


class ConnectRequest(BaseModel):
    provider: Provider
    label: str | None = None
    # generic shape: the connector's form fields (GET /accounts/providers); never echoed back by the API
    credentials: dict[str, str] | None = Field(default=None, repr=False)
    # legacy shape (still accepted): wallets send `address`, Trading 212 sends `api_key` (+ `api_secret`)
    address: str | None = None
    api_key: str | None = Field(default=None, repr=False)
    api_secret: str | None = Field(default=None, repr=False)


class ManualHolding(BaseModel):
    symbol: str
    quantity: float


class ManualAccountRequest(BaseModel):
    label: str | None = None
    holdings: list[ManualHolding]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
