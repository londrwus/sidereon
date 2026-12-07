from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

AssetClass = Literal["equity", "etf", "crypto", "stablecoin", "cash", "prediction", "other"]
Provider = Literal[
    "solana", "trading212", "ibkr", "csv", "coingecko", "evm", "manual", "demo", "polymarket",
    "alpaca", "tradier", "etoro", "bitcoin", "binance", "coinbase", "kraken", "okx", "bybit", "phoenix",
    "jupiter",
]
Venue = Literal["polymarket", "kalshi", "dflow", "jupiter", "phoenix", "world"]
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
    # What you own of it, in USD: value_usd except for perps, whose value_usd is the exposure (negative for a short)
    # while their collateral sits in cash_usd. Weights are shares of the summed equity.
    equity_usd: float | None = None
    entry_price_usd: float | None = None  # average cost per unit, fees included
    pnl_usd: float | None = None  # quantity x (price - entry)
    exit_price_usd: float | None = None  # perps: closes automatically here (stop-loss, else liquidation)
    opened_at: datetime | None = None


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


class Materiality(BaseModel):
    """How much an event matters for this portfolio (services/materiality.py)."""
    tier: Literal["act", "watch", "quiet"]
    loss_share: float  # probability-weighted bad-side loss / portfolio value (q * worst_share)
    worst_share: float  # bad-side loss if it happens / portfolio value
    watch_level: float | None = None  # market probability of YES at which the event becomes 'act' (None: never)
    note: str  # <= 8 words: "Small for you", "Worth a small cover", "Matters if odds pass 45%"
    bad_side: Literal["yes", "no"] = "yes"  # the outcome that hurts the portfolio


class EventRisk(BaseModel):
    market: Market
    exposures: list[Exposure]
    portfolio_impact_yes_usd: float
    portfolio_impact_no_usd: float
    swing_usd: float
    severity: Severity
    headline: str
    materiality: Materiality | None = None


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
    # path risk from the engine (None when it does not report them; names match the engine's keys)
    certainty_equivalent: float | None = None  # USD: a sure amount worth the same as this spread of outcomes (gamma 4)
    prob_drawdown_20: float | None = None  # P(a drop of 20% or more at any point within the horizon)
    drawdown_p95: float | None = None  # 1-in-20 worst dip within the horizon, fraction of today's value
    drawdown_median: float | None = None  # typical worst dip, fraction of today's value
    prob_recover: float | None = None  # P(ending at or above today's value)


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
    instrument: Literal["outcome", "perp", "trim"] = "outcome"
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
    trim_symbol: str | None = None  # trim: the Solana-held token sold into USDC (Jupiter Swap)
    trim_usd: float | None = None  # trim: dollar amount sold
    note: str
    theta: float | None = None  # cost-aware hedge ratio (automatic sizing): share of the swing worth covering
    expected_cost_usd: float | None = None  # premium minus expected payout at the calibrated probability
    phoenix: PhoenixTerms | None = None  # perp protection on Phoenix: funding, margin, auto-close, market hours


class PhoenixTerms(BaseModel):
    """What a Phoenix perp protection costs and how it closes itself (services/venues/phoenix.py)."""

    symbol: str
    side: Literal["long", "short"]
    notional_usd: float
    leverage: float
    margin_usd: float
    fees_usd: float  # taker fee to open and to close
    funding_usd_per_day: float  # + = you pay, - = you earn (7-day average rate)
    funding_usd: float  # over horizon_days
    horizon_days: int
    liquidation_price: float | None = None
    stop_price: float | None = None  # auto-close before liquidation
    take_profit_price: float | None = None  # auto-close once the protected move has happened
    market_open: bool = True
    market_note: str | None = None  # stock/commodity perps outside market hours: price bounds, reopening time
    summary: str = ""


class HedgeQuoteRequest(BaseModel):
    instrument: Literal["outcome", "perp", "trim"] = "outcome"
    market_id: str
    coverage: float | None = None  # None = automatic, cost-aware size (theta*)
    budget_usd: float | None = None


class HedgeTxRequest(BaseModel):
    instrument: Literal["outcome", "perp", "trim"] = "outcome"
    market_id: str
    side: Literal["yes", "no"]
    shares: float
    wallet: str
    venue: Venue | None = None  # the quote's venue: "world" routes the buy through World's order API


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


class WhatIfRequest(BaseModel):
    text: str


class WhatIfMarket(BaseModel):
    market: Market
    side: Literal["yes", "no"]  # the outcome that is the user's world
    relevance: float


class WhatIfResult(BaseModel):
    claim: str
    markets: list[WhatIfMarket]
    close: bool  # False: nothing tests the belief directly, these are only the closest markets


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


# ------------------------------------------------------------------------------------------------ platform v3
# Mirrors frontend/src/lib/types.ts "platform v3" (docs/PLATFORM_V3.md "API contract"): Sidereon's plan, Autopilot
# rules and notifications. Caption fields are short UI copy (labels and numbers, <= 8 words).


class PlanMetrics(BaseModel):
    p50_usd: float
    p5_usd: float
    bad_case_usd: float  # p5 value - start value (negative = loss)
    prob_loss_10pct: float


class PlanTrade(BaseModel):
    symbol: str
    into: str
    amount_usd: float
    from_weight: float
    to_weight: float
    account_label: str | None = None


class PlanStep(BaseModel):
    id: str  # "protect:<market_id>" | "rebalance:<symbol>" | "bet:<market_id>:<side>" | "add:<symbol>" | plug-in ids
    rank: int
    # protect / rebalance cut the bad case; bet (a positive-EV outcome position), add (cash into a holding) and gain
    # (a plug-in's step: locked arbitrage, yield) raise expected value and are kept only when the certainty
    # equivalent says the extra risk is worth it at this portfolio's size
    kind: Literal["protect", "rebalance", "bet", "add", "gain"]
    title: str
    caption: str
    image: str | None = None
    category: str | None = None
    prob: float | None = None
    market_id: str | None = None
    symbol: str | None = None
    symbols: list[str] = Field(default_factory=list)
    before: PlanMetrics
    after: PlanMetrics
    gain_usd: float
    cost_usd: float
    payout_usd: float | None = None
    quote: HedgeQuote | None = None
    trade: PlanTrade | None = None
    venue: Venue | None = None
    cta: str
    ce_gain_usd: float | None = None  # certainty-equivalent gain at gamma 4 (the ranking key)
    theta: float | None = None  # protect steps: cost-aware share of the event's swing covered
    expected_cost_usd: float | None = None  # premium minus expected payout, or expected return a trim gives up
    why: str | None = None  # one plain line: "Cuts your bad case by $X for $Y expected cost."
    # stacking: steps are accepted greedily, each judged ON TOP of the steps before it (before/after are cumulative)
    marginal_ce_gain_usd: float | None = None  # certainty-equivalent gain this step adds to the stack before it
    stack_ce_gain_usd: float | None = None  # certainty-equivalent gain of the stack up to and including this step
    stack_bad_case_usd: float | None = None  # bad case (p5 - start) with the stack up to and including this step
    materiality: Materiality | None = None  # protect steps: how much the covered event matters
    expected_gain_usd: float | None = None  # change in the expected end value this step adds to the stack before it


class PlanStackPoint(BaseModel):
    step_id: str | None = None  # None = the start (no steps)
    label: str  # "Now" | the step's title
    ce_gain_usd: float | None = None  # cumulative certainty-equivalent gain vs the start
    bad_case_usd: float  # p5 - start with the steps so far
    p5_usd: float
    cost_usd: float = 0.0  # cumulative premium paid


class PlanResponse(BaseModel):
    horizon_days: int
    start_value_usd: float
    baseline: PlanMetrics
    with_plan: PlanMetrics
    gain_usd: float
    cost_usd: float
    payout_usd: float
    coverage_now: float
    coverage_with_plan: float
    upside_kept: float
    steps: list[PlanStep]
    generated_at: datetime = Field(default_factory=utcnow)
    ce_gain_usd: float | None = None  # certainty-equivalent gain of all steps together
    gamma: float | None = None  # relative risk aversion behind the ranking (the same for everyone)
    stack: list[PlanStackPoint] = Field(default_factory=list)  # cumulative points: the start, then after each step
    verdict: Literal["act", "fine"] = "fine"  # 'act' when any step clears the bar
    headline: str = ""  # "Your mix beats every deal today." | "3 deals: $1.2k better bad case"
    expected_gain_usd: float | None = None  # change in the expected end value of all steps together


RuleAction = Literal["notify", "prepare_protection"]


class OddsLevelTrigger(BaseModel):
    type: Literal["odds_above", "odds_below"]
    market_id: str
    threshold: float = Field(ge=0.0, le=1.0)
    market_title: str | None = None


class OddsMoveTrigger(BaseModel):
    type: Literal["odds_move"]
    market_id: str
    points: float = Field(gt=0.0, le=100.0)
    window_hours: int = Field(default=24, ge=1, le=24 * 30)
    market_title: str | None = None


class BadCaseTrigger(BaseModel):
    type: Literal["bad_case_below"]
    usd: float = Field(lt=0.0)
    horizon_days: int = Field(default=90, ge=1, le=365)


class ScheduleTrigger(BaseModel):
    type: Literal["schedule"]
    every: Literal["day", "week"]
    weekday: int | None = Field(default=None, ge=0, le=6)  # 0 = Sunday (JS Date.getDay)
    hour: int = Field(default=8, ge=0, le=23)  # UTC


RuleTrigger = Annotated[
    OddsLevelTrigger | OddsMoveTrigger | BadCaseTrigger | ScheduleTrigger, Field(discriminator="type")
]


class AutopilotRuleInput(BaseModel):
    trigger: RuleTrigger
    actions: list[RuleAction] = Field(default_factory=lambda: ["notify"])
    enabled: bool = True


class AutopilotRulePatch(BaseModel):
    trigger: RuleTrigger | None = None
    actions: list[RuleAction] | None = None
    enabled: bool | None = None


class AutopilotRule(BaseModel):
    id: str
    enabled: bool
    trigger: RuleTrigger
    actions: list[RuleAction]
    label: str
    action_label: str
    status: str
    icon: str
    image: str | None = None
    created_at: datetime
    last_checked_at: datetime | None = None
    last_fired_at: datetime | None = None
    source: Literal["user", "auto"] = "user"  # auto: kept in sync with the analysis (materiality watch levels)


class NotificationAction(BaseModel):
    type: Literal["open_plan", "open_step", "open_market"]
    step_id: str | None = None
    market_id: str | None = None
    label: str


class AppNotification(BaseModel):
    id: str
    kind: Literal["trigger", "checkup", "prepared", "info"]
    rule_id: str | None = None
    title: str
    caption: str
    image: str | None = None
    created_at: datetime
    read: bool = False
    action: NotificationAction | None = None


class AutopilotRunResult(BaseModel):
    checked_at: datetime
    checked: int
    fired: list[AppNotification]


class NotificationsReadRequest(BaseModel):
    ids: list[str] | None = None


MonitorTier = Literal["act", "watch", "quiet"]


class MonitorForecast(BaseModel):
    value_usd: float  # portfolio value that day (simulated holdings)
    expected_usd: float  # expected value in `horizon_days`
    bad_case_usd: float  # 1-in-20 value in `horizon_days` (p5, absolute)
    prob_dip_20: float | None = None  # chance of a 20% dip at some point
    prob_recover: float | None = None  # chance of ending at or above that day's value


class NewsSource(BaseModel):
    title: str
    url: str
    domain: str | None = None


class MonitorDriver(BaseModel):
    kind: Literal["odds", "price", "vol"]
    label: str  # <= 8 words
    market_id: str | None = None
    symbol: str | None = None
    effect_usd: float  # change of the 90-day bad case this driver explains
    effect_expected_usd: float = 0.0  # change of the expected value it explains
    why: str | None = None  # <= 12 words from recent headlines (odds drivers that moved >= 5 pts)
    sources: list[NewsSource] = Field(default_factory=list)


class MonitorChanges(BaseModel):
    as_of: datetime
    horizon_days: int
    forecast: MonitorForecast
    yesterday: MonitorForecast
    drivers: list[MonitorDriver]
    headline: str  # <= 90 chars
    tier: MonitorTier


# --------------------------------------------------------------------------- for you (services/profile.py)
SizeTier = Literal["starter", "growing", "established", "large"]
PortfolioMix = Literal["stocks", "crypto", "predictions", "cash", "mixed"]
RiskStyle = Literal["growth", "balanced", "protect"]
FocusKey = Literal["upside", "protect", "book", "idle"]


class MixShares(BaseModel):
    stocks: float = 0.0
    crypto: float = 0.0
    predictions: float = 0.0
    cash: float = 0.0
    other: float = 0.0


class PortfolioProfile(BaseModel):
    total_value_usd: float
    size_tier: SizeTier
    mix: PortfolioMix
    style: RiskStyle
    gamma: float  # relative risk aversion every model uses for this portfolio (quant.risk_gamma)
    stake_cap_share: float  # max share of the portfolio for one bet or boost
    shares: MixShares
    on_solana_share: float
    label: str
    why: str
    focus: list[FocusKey]


class Boost(BaseModel):
    side: Literal["yes", "no"]
    price: float
    stake_usd: float
    shares: float
    payout_usd: float
    multiple: float
    expected_cost_usd: float
    executable_on_solana: bool
    action_path: str | None = None


class UpsideIdea(BaseModel):
    market_id: str
    question: str
    short: str
    image: str | None = None
    venue: Venue
    category: str | None = None
    end_date: datetime | None = None
    side: Literal["yes", "no"]
    prob: float
    gain_usd: float
    symbols: list[str]
    logos: list[str | None]
    boost: Boost | None = None


class BookPosition(BaseModel):
    holding_id: str
    market_id: str | None = None
    question: str
    image: str | None = None
    outcome: str
    shares: float
    value_usd: float
    price: float
    payout_usd: float
    profit_if_right_usd: float
    chance: float
    fair_chance: float | None = None
    expected_usd: float
    ends_in_days: float | None = None
    category: str | None = None
    read: Literal["hold", "even", "sell"]
    read_line: str


class PredictionBook(BaseModel):
    positions: list[BookPosition]
    value_usd: float
    max_payout_usd: float
    expected_usd: float
    settling_7d: int
    settling_7d_usd: float
    top_category: str | None = None
    top_category_share: float
    headline: str


class IdleMoney(BaseModel):
    holding_id: str
    symbol: str
    value_usd: float
    kind: Literal["stake_sol"]
    apy: float
    yearly_usd: float
    line: str
    amount: float
    output_symbol: str
    wallet: str | None = None


class ForYou(BaseModel):
    profile: PortfolioProfile
    headline: str
    upside: list[UpsideIdea]
    book: PredictionBook | None = None
    idle: list[IdleMoney]
    good_case_usd: float | None = None
    bad_case_usd: float | None = None


class StakeRequest(BaseModel):
    holding_id: str
    wallet: str
    amount: float | None = None


# ----------------------------------------------------------------------------------------- best mix (services/best_mix)
class BestMixMetrics(BaseModel):
    """One year ahead, as changes from today's value (USD): the forecast's numbers for a given mix."""
    expected_usd: float
    good_case_usd: float  # 1 in 20 good year (95th percentile)
    bad_case_usd: float  # 1 in 20 bad year (5th percentile)
    prob_loss: float  # chance of ending the year below today's value
    certainty_equivalent_usd: float | None = None  # the sure change this risky year is worth at the investor's gamma
    worst_avg_usd: float | None = None  # average of the worst 5% of years (minus CVaR95)


class BestMixHolding(BaseModel):
    symbol: str
    name: str
    asset_class: str
    logo_url: str | None = None
    current_usd: float
    target_usd: float
    current_weight: float
    target_weight: float
    fixed: bool = False
    fixed_reason: str | None = None


class BestMixTrade(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    usd: float
    from_weight: float
    to_weight: float
    why: str
    account_label: str | None = None


class BestMixStep(BaseModel):
    rank: int
    sell: str
    buy: str
    usd: float
    why: str
    gain_usd: float  # expected 1y gain this move adds (model expected returns, net of costs), on top of earlier ones
    cumulative: BestMixMetrics  # the year with this move and every earlier one done


class BestMix(BaseModel):
    status: Literal["ok", "close", "none"]
    headline: str
    explanation: str
    horizon_days: int = 365
    total_usd: float
    gamma: float
    style: str
    before: BestMixMetrics | None = None
    after: BestMixMetrics | None = None
    expected_gain_usd: float = 0.0  # expected 1y gain of the round, net of estimated trading costs
    ce_gain_usd: float = 0.0
    turnover_usd: float = 0.0
    turnover_share: float = 0.0
    turnover_cap_share: float = 0.0
    turnover_note: str = ""
    captured_share: float | None = None  # share of the full way's gain this round gets
    cost_usd: float = 0.0
    holdings: list[BestMixHolding] = Field(default_factory=list)
    trades: list[BestMixTrade] = Field(default_factory=list)
    steps: list[BestMixStep] = Field(default_factory=list)
    method: str = ""
    notes: list[str] = Field(default_factory=list)
