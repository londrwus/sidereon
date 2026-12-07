// Mirror of docs/ARCHITECTURE.md "Domain shapes". Keep in sync with backend/app/domain/models.py.

export type AssetClass = 'equity' | 'etf' | 'crypto' | 'stablecoin' | 'cash' | 'prediction' | 'other'
export type Provider =
  | 'solana' | 'trading212' | 'ibkr' | 'csv' | 'coingecko' | 'evm' | 'manual' | 'demo' | 'polymarket'
  | 'alpaca' | 'tradier' | 'etoro' | 'bitcoin' | 'binance' | 'coinbase' | 'kraken' | 'okx' | 'bybit' | 'phoenix'
  | 'jupiter'
export type Venue = 'polymarket' | 'kalshi' | 'dflow' | 'jupiter' | 'phoenix' | 'world'
export type Severity = 'low' | 'moderate' | 'high'

export interface Account {
  id: string
  provider: Provider
  label: string
  address?: string | null
  status: 'ok' | 'error' | 'syncing'
  error?: string | null
  last_synced: string
  holdings_count: number
  value_usd: number
}

export interface Holding {
  id: string
  account_id: string
  symbol: string
  name: string
  asset_class: AssetClass
  quantity: number
  price_usd: number
  value_usd: number
  weight: number
  change_24h_pct?: number | null
  logo_url?: string | null
  source: Provider
  /** prediction positions link to their market */
  market_id?: string | null
  /** What the user owns of it (sums to the portfolio total). Differs from value_usd only for Phoenix perps, whose
   *  value_usd is the signed exposure (negative for a short), and the Phoenix cash leg (only its free collateral). */
  equity_usd?: number | null
  /** average cost per unit, fees included (perps, prediction shares) */
  entry_price_usd?: number | null
  /** quantity x (price - entry) */
  pnl_usd?: number | null
  /** perps: the price that closes it automatically (stop-loss, else liquidation) */
  exit_price_usd?: number | null
  opened_at?: string | null
}

export interface Portfolio {
  accounts: Account[]
  holdings: Holding[]
  total_value_usd: number
  change_24h_usd: number
  change_24h_pct: number
  updated_at: string
}

export interface Market {
  id: string
  venue: Venue
  question: string
  url: string
  image?: string | null
  category?: string | null
  tags: string[]
  description?: string | null
  prob_yes: number
  prob_adj: number
  confidence: number
  volume_usd: number
  volume_24h_usd: number
  liquidity_usd: number
  spread?: number | null
  end_date?: string | null
  start_date?: string | null
  /** YES probability change over 24h, in percentage points (+1.5 = 40% -> 41.5%) */
  change_24h?: number | null
  outcomes: { name: string; price: number }[]
  solana?: { yes_mint?: string | null; no_mint?: string | null; tradable: boolean } | null
  updated_at: string
  /** markets sharing event_id are outcomes of one question; mutually_exclusive = their probabilities add up */
  event_id?: string | null
  event_title?: string | null
  outcome_label?: string | null
  mutually_exclusive?: boolean
}

export interface PricePoint {
  t: number
  p: number
}

export interface Exposure {
  symbol: string
  holding_id: string
  relevance: number
  delta: number
  impact_yes_pct: number
  impact_no_pct: number
  impact_yes_usd: number
  impact_no_usd: number
  confidence: number
  factor?: string | null
  rationale: string
}

export interface EventRisk {
  market: Market
  exposures: Exposure[]
  portfolio_impact_yes_usd: number
  portfolio_impact_no_usd: number
  swing_usd: number
  severity: Severity
  headline: string
  /** v3:intel how much this event matters for this portfolio (backend may omit it: treat as unknown) */
  materiality?: Materiality | null
}

/** act = worth doing something now; watch = Sidereon keeps an eye on it; quiet = small for this portfolio. */
export type MaterialityTier = 'act' | 'watch' | 'quiet'

export interface Materiality {
  tier: MaterialityTier
  /** probability-weighted loss / portfolio value */
  loss_share: number
  /** loss if the bad outcome happens / portfolio value */
  worst_share: number
  /** YES probability at which a watched event would start to matter (null: no level) */
  watch_level: number | null
  /** short reason, <= 8 words */
  note: string
  /** the outcome that hurts the portfolio */
  bad_side?: 'yes' | 'no'
}

export interface SimulationRequest {
  horizon_days?: number
  paths?: number
  prob_overrides?: Record<string, number>
  include_hedges?: boolean
}

export type PercentileKey = 'p1' | 'p5' | 'p10' | 'p25' | 'p50' | 'p75' | 'p90' | 'p95' | 'p99'

export interface HistogramBin {
  lo: number
  hi: number
  count: number
}

export interface Simulation {
  horizon_days: number
  paths: number
  start_value_usd: number
  percentiles: Record<PercentileKey, number>
  histogram: HistogramBin[]
  expected_usd: number
  var95_usd: number
  cvar95_usd: number
  prob_loss_10pct: number
  prob_gain: number
  event_contributions: { market_id: string; question: string; cvar_share: number }[]
  /** v3:intel P(a 20% dip at any point within the horizon) */
  prob_drawdown_20?: number | null
  /** 95th percentile of the deepest dip within the horizon, fraction of start */
  drawdown_p95?: number | null
  drawdown_median?: number | null
  /** P(back above the start value by the horizon after a dip) */
  prob_recover?: number | null
  certainty_equivalent?: number | null
  engine: 'rust' | 'numpy' | 'browser' | 'wasm'
  elapsed_ms: number
}

export interface AllocationSuggestion {
  kind: 'trim' | 'add' | 'hedge' | 'diversify'
  symbol?: string | null
  market_id?: string | null
  title: string
  detail: string
  current_weight?: number | null
  target_weight?: number | null
  cvar_improvement_usd?: number | null
}

/** outcome = event token (Jupiter Prediction), perp = Phoenix short, trim = sell part of a Solana wallet position (Jupiter Swap) */
export type Instrument = 'outcome' | 'perp' | 'trim'

export interface HedgeQuote {
  instrument: Instrument
  market_id: string
  question: string
  side: 'yes' | 'no'
  venue: Venue
  shares: number
  price: number
  cost_usd: number
  payout_usd: number
  protected_loss_usd: number
  coverage: number
  unhedged: { yes_usd: number; no_usd: number }
  hedged: { yes_usd: number; no_usd: number }
  executable_on_solana: boolean
  perp_symbol?: string | null
  perp_notional_usd?: number | null
  trim_symbol?: string | null
  trim_usd?: number | null
  note: string
  /** Phoenix perp protection: funding, margin, auto-close, market hours */
  phoenix?: PhoenixTerms | null
}

export interface PhoenixTerms {
  symbol: string
  side: 'long' | 'short'
  notional_usd: number
  leverage: number
  margin_usd: number
  fees_usd: number
  /** + = you pay, - = you earn (7-day average rate) */
  funding_usd_per_day: number
  funding_usd: number
  horizon_days: number
  liquidation_price?: number | null
  stop_price?: number | null
  take_profit_price?: number | null
  market_open: boolean
  market_note?: string | null
  summary: string
}

export interface PhoenixPosition {
  symbol: string
  name: string
  logo?: string | null
  side: 'long' | 'short'
  size: number
  entry_price: number
  mark_price: number
  notional_usd: number
  pnl_usd: number
  liquidation_price?: number | null
  stop_price?: number | null
  take_profit_price?: number | null
  isolated: boolean
  market_open: boolean
}

/** GET /api/phoenix/account */
export interface PhoenixAccount {
  wallet: string
  registered: boolean
  state: string
  equity_usd: number
  /** USDC in the Phoenix account free to back a new position */
  free_usd: number
  risk_tier: string
  wallet_sol?: number | null
  wallet_usdc?: number | null
  register_rent_sol: number
  positions: PhoenixPosition[]
}

export interface HedgeQuoteRequest {
  instrument?: Instrument
  market_id: string
  coverage?: number
  budget_usd?: number | null
}

export interface HedgeTxRequest {
  instrument: Instrument
  market_id: string
  side: 'yes' | 'no'
  shares: number
  wallet: string
  /** the quote's venue: 'world' builds the buy through World's order API */
  venue?: Venue
}

export interface WorldStatus {
  venue: 'world'
  /** false until Sidereon's World API key is live: World rows are hidden and trading shows as "soon" */
  enabled: boolean
  trading: boolean
  builder_fee: boolean
  settlement_mint: string
}

export interface HedgeTx {
  transaction_b64?: string | null
  venue: Venue
  note: string
}

/** Blink (Solana Action) and Solana Pay links for one outcome protection (GET /actions/share/{market_id}). */
export interface ShareLinks {
  market_id: string
  side: 'yes' | 'no'
  amount_usd: number
  action_url: string
  blink_url: string
  solana_pay_url: string
  /** false on localhost: wallets and X can only open public https links */
  public: boolean
  note?: string | null
}

export interface BeliefRequest {
  text: string
  conviction?: number
}

export interface BeliefResult {
  interpretation: string
  direction: 'yes' | 'no'
  markets: { market: Market; relevance: number; stance: 'agrees' | 'opposes' }[]
  market_prob: number
  user_prob: number
  gap_pts: number
  holdings_affected: { symbol: string; impact_usd: number }[]
  portfolio_impact_usd: number
  ev_per_dollar: number
  kelly_stake_usd: number
  narrative: string
}

/** POST /api/ask/whatif (Future): the closest live markets for free text and the outcome of each that is the user's world. */
export interface WhatIfResult {
  claim: string
  markets: { market: Market; side: 'yes' | 'no'; relevance: number }[]
  /** false: nothing tests the belief directly, these are only the closest markets */
  close: boolean
}

export interface Attestation {
  snapshot_hash: string
  memo: string
  summary: Record<string, unknown>
  created_at: string
  cluster: 'devnet' | 'mainnet-beta'
}

export interface Brief {
  headline: string
  bullets: string[]
  generated_by: 'llm' | 'rules'
}

export interface Health {
  status: string
  engine: string
  cache: string
  llm: boolean
  markets_indexed: number
}

export interface ConnectRequest {
  provider: Provider
  label?: string
  address?: string
  api_key?: string
  api_secret?: string
}

export interface ManualAccountRequest {
  label?: string
  holdings: { symbol: string; quantity: number }[]
}

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

export type ChatEvent =
  | { type: 'text'; delta: string }
  | { type: 'tool'; name: string; input?: unknown; result_preview?: string }
  | { type: 'error'; message: string }
  | { type: 'done' }

export type CategoryKey = 'politics' | 'economy' | 'crypto' | 'tech' | 'geopolitics' | 'sports' | 'culture' | 'other'
export type ExploreSort = 'trending' | 'movers' | 'ending' | 'new'
export interface MarketCategory {
  key: CategoryKey
  label: string
  count: number
}
export interface ExploreResult {
  markets: Market[]
  total: number
}
export type HistoryRange = '1D' | '1W' | '1M' | '1Y'
export interface ValuePoint {
  t: number
  value_usd: number
}

/** Category art variants: 'sm' 256 px wide (chips, thumbs), 'md' 480 px (cards), 'full' 1200 px (large heroes). */
export type CategoryImageSize = 'sm' | 'md' | 'full'

/** Category fallback art (public-domain paintings) for markets without an image. */
export function categoryImage(category?: string | null, size: CategoryImageSize = 'full'): string {
  const keys: CategoryKey[] = ['politics', 'economy', 'crypto', 'tech', 'geopolitics', 'sports', 'culture', 'other']
  const k = keys.includes(category as CategoryKey) ? (category as CategoryKey) : 'other'
  return size === 'full' ? `/assets/categories/${k}.webp` : `/assets/categories/${size}/${k}.webp`
}

// ------------------------------------------------------------------------------------------- connectors gallery
// GET /api/accounts/providers (backend/app/providers/portfolio/connectors.py ConnectorSpec.as_dict)

/** Declaration merge: last sync's summary of what was hidden ("4 dust, 120 spam tokens hidden"). */
export interface Account {
  note?: string | null
}

/** Declaration merge: the generic connect shape, the connector's form fields by name (never echoed back). */
export interface ConnectRequest {
  credentials?: Record<string, string>
}

export type ConnectorKind = 'broker' | 'wallet' | 'exchange'
export type ConnectorFieldType = 'text' | 'password' | 'textarea' | 'select'

export interface ConnectorField {
  name: string
  label: string
  type: ConnectorFieldType
  secret: boolean
  help: string
  required: boolean
  options?: string[]
  placeholder?: string
  default?: string
}

export interface ConnectorSpec {
  key: Provider
  kind: ConnectorKind
  label: string
  /** remote logo URL from the backend; the UI uses local assets / monograms instead */
  logo?: string | null
  fields: ConnectorField[]
  instructions: string
  docs_url?: string | null
  free: boolean
}

// ------------------------------------------------------------------------------------------- first paint
/** GET /api/overview: portfolio, top events, the simulation and the value history in one round trip. */
export interface Overview {
  portfolio: Portfolio
  events: EventRisk[]
  simulation: Simulation | null
  /** may be empty when the price series was slow: fetch /portfolio/history then */
  history: ValuePoint[]
  elapsed_ms: number
}

// ------------------------------------------------------------------------------------------- platform v3
// docs/PLATFORM_V3.md "API contract". Forecast cone (computed in the browser), Sidereon's plan, Autopilot rules and
// notifications. Every caption field is short UI copy (<= 8 words): the screens lead with numbers and images.

/** One horizon of the portfolio-value cone (portfolio VALUES in USD, not P&L). Built client-side by useForecast. */
export interface ForecastPoint {
  horizon_days: number
  p5: number
  p25: number
  p50: number
  p75: number
  p95: number
  prob_loss_10pct: number
  prob_gain: number
  /** v3:intel P(a 20% dip at any point before this horizon); null/undefined when the engine does not report it */
  prob_drawdown_20?: number | null
  /** average value over all paths (above the median when returns are skewed by volatility) */
  expected?: number | null
}

/** An event pinned on the forecast timeline / "Coming up" row. Derived from Overview.events (lib/forecast.ts). */
export interface TimelineEvent {
  market_id: string
  /** plain short title: "BTC below $45k", "US recession" (no "Will …?") */
  title: string
  venue: Venue
  /** market image or category painting (categoryImage(category, 'md')) */
  image: string
  category?: string | null
  /** ISO date the question is decided (market end_date); null when unknown */
  date: string | null
  days_away: number | null
  /** market probability of YES */
  prob: number
  /** change of YES over 24h in percentage points */
  change_24h?: number | null
  /** portfolio impact of the outcome that hurts most (negative = loss; positive when both outcomes help) */
  impact_usd: number
  /** the outcome whose impact is shown */
  side: 'yes' | 'no'
  /** holdings moved most, biggest first */
  symbols: string[]
  severity: Severity
  /** v3:intel how much the event matters for this portfolio */
  materiality?: Materiality | null
  /** a held bet on this market (the side held): impact_usd is the stake the other outcome loses */
  bet?: 'yes' | 'no'
}

/** The numbers every before/after compares, for one horizon. bad_case_usd = p5 value - start value (negative). */
export interface PlanMetrics {
  p50_usd: number
  p5_usd: number
  bad_case_usd: number
  prob_loss_10pct: number
}

/** protect / rebalance cut the bad case; bet (a positive-EV outcome position), add (cash into a holding) and gain (a
 * locked arbitrage or yield) add expected value, kept only when the certainty equivalent says the risk is worth it */
export type PlanStepKind = 'protect' | 'rebalance' | 'bet' | 'add' | 'gain'

export interface PlanStep {
  /** stable id: "protect:<market_id>" | "rebalance:<symbol>" */
  id: string
  rank: number
  kind: PlanStepKind
  /** <= 5 words: "Cover a 2027 recession", "Trim Nvidia into USDC" */
  title: string
  /** <= 6 words, mono caption: "HITS VWRL · BTC · TSLA", "TRADING 212 · 8% → 5%" */
  caption: string
  /** card image: market image / category painting (protect) */
  image?: string | null
  category?: string | null
  /** protect: YES probability of the event (for "30% LIKELY") */
  prob?: number | null
  market_id?: string | null
  symbol?: string | null
  /** holdings the step is about, biggest first (logos) */
  symbols: string[]
  /** portfolio metrics without and with this step alone (same horizon, same paths) */
  before: PlanMetrics
  after: PlanMetrics
  /** after.bad_case_usd - before.bad_case_usd (>= 0 = better) */
  gain_usd: number
  /** one-time cost (premium for protection, ~0 for a rebalance) */
  cost_usd: number
  /** protection: what it pays if the bad outcome happens */
  payout_usd?: number | null
  /** protection: the quote HedgeTicket opens with */
  quote?: HedgeQuote | null
  /** rebalance: the trade in plain numbers */
  trade?: { symbol: string; into: string; amount_usd: number; from_weight: number; to_weight: number; account_label?: string | null } | null
  venue?: Venue | null
  /** button label: "Review" | "Show me" */
  cta: string
  /** v3:intel certainty-equivalent gain this step adds on top of the steps ranked before it */
  marginal_ce_gain_usd?: number | null
  /** cumulative certainty-equivalent gain of the plan up to and including this step */
  stack_ce_gain_usd?: number | null
  /** the plan's bad case with the steps up to and including this one */
  stack_bad_case_usd?: number | null
  /** one short line, <= 8 words */
  why?: string | null
  /** share of the position (protect: of the cover, rebalance: of the trim) the step suggests, 0..1 */
  theta?: number | null
  /** expected cost (premium minus expected payout), USD */
  expected_cost_usd?: number | null
  /** change in the expected end value this step adds to the steps before it (gain steps: > 0) */
  expected_gain_usd?: number | null
}

/**
 * One point of the plan's stack: the plan up to this step (step_id null = today, no steps). The backend sends
 * PlanStackPoint (bad_case_usd, ce_gain_usd, p5_usd, cost_usd, all cumulative); the mock still sends cumulative_*.
 */
export interface PlanStackItem {
  step_id: string | null
  label: string
  bad_case_usd?: number | null
  ce_gain_usd?: number | null
  p5_usd?: number | null
  cost_usd?: number | null
  cumulative_ce_gain_usd?: number | null
  cumulative_bad_case_usd?: number | null
}

/** GET /api/plan?horizon_days=90&coverage=0.5 */
export interface PlanResponse {
  horizon_days: number
  start_value_usd: number
  baseline: PlanMetrics
  /** all steps together */
  with_plan: PlanMetrics
  /** with_plan.bad_case_usd - baseline.bad_case_usd */
  gain_usd: number
  /** sum of step costs */
  cost_usd: number
  /** sum of protection payouts */
  payout_usd: number
  /** share of the biggest event losses (top 3) paid back by protection already held (0..1) */
  coverage_now: number
  coverage_with_plan: number
  /** share of the upside (p95 - start) kept with the plan (0..1) */
  upside_kept: number
  steps: PlanStep[]
  generated_at: string
  /** v3:intel 'fine' = the deals are improvements; 'act' = one of them is worth a look now */
  verdict?: 'act' | 'fine' | null
  /** <= 8 words: "3 deals: +$5.0k bad case", "Recession cover is the best deal today" */
  headline?: string | null
  /** today, then the plan one step at a time (cumulative) */
  stack?: PlanStackItem[] | null
  /** change in the expected end value of all steps together */
  expected_gain_usd?: number | null
}

export type RuleAction = 'notify' | 'prepare_protection'

export type RuleTrigger =
  | { type: 'odds_above'; market_id: string; threshold: number; market_title?: string | null }
  | { type: 'odds_below'; market_id: string; threshold: number; market_title?: string | null }
  | { type: 'odds_move'; market_id: string; points: number; window_hours: number; market_title?: string | null }
  | { type: 'bad_case_below'; usd: number; horizon_days: number }
  | { type: 'schedule'; every: 'day' | 'week'; weekday?: number | null; hour: number }

export interface AutopilotRuleInput {
  trigger: RuleTrigger
  actions: RuleAction[]
  enabled?: boolean
}

export interface AutopilotRule {
  id: string
  enabled: boolean
  trigger: RuleTrigger
  actions: RuleAction[]
  /** <= 6 words: "Recession odds > 40%", "Every Monday 08:00" */
  label: string
  /** mono caption: "PREPARE COVER · NOTIFY" */
  action_label: string
  /** live reading chip: "NOW 30%", "MON 8 DEC", "−$20.6K" */
  status: string
  /** phosphor icon name for the row: bell-ringing | trend-down | calendar-check | shield-warning */
  icon: string
  /** event image for odds rules (thumb in the builder) */
  image?: string | null
  created_at: string
  last_checked_at?: string | null
  last_fired_at?: string | null
  /** v3:intel 'auto' = created by Sidereon from a Watch event's watch_level; 'user' (default) = made by the user */
  source?: 'auto' | 'user' | null
}

export type NotificationKind = 'trigger' | 'checkup' | 'prepared' | 'info'

export interface AppNotification {
  id: string
  kind: NotificationKind
  rule_id?: string | null
  /** <= 7 words: "AI-crash cover is ready" */
  title: string
  /** mono caption: "PAY $460 → GET $2,000" */
  caption: string
  /** thumbnail: event image / category painting; null = gold object by kind */
  image?: string | null
  created_at: string
  read: boolean
  /** where the notification's button goes */
  action?: { type: 'open_plan' | 'open_step' | 'open_market'; step_id?: string | null; market_id?: string | null; label: string } | null
}

/** POST /api/autopilot/run: evaluate every enabled rule now. */
export interface AutopilotRunResult {
  checked_at: string
  checked: number
  fired: AppNotification[]
}

// ------------------------------------------------------------------------------------------- monitor (v3:intel)
// GET /api/monitor/changes: what changed since yesterday in the portfolio's forecast and why, in one line.

export interface ForecastSnapshot {
  expected_usd: number
  /** p5 value - start (negative) */
  bad_case_usd: number
  prob_dip_20: number
  prob_recover: number
}

export interface ChangeSource {
  title: string
  url: string
  domain: string
}

export interface ChangeDriver {
  kind: 'odds' | 'price' | 'vol'
  /** <= 4 words: "Recession odds +3 pts", "BTC −3.1%" */
  label: string
  market_id?: string | null
  symbol?: string | null
  /** effect on the forecast (expected value), USD; negative = worse */
  effect_usd: number
  /** news reason for an odds move, <= 12 words */
  why?: string | null
  sources?: ChangeSource[] | null
}

export interface MonitorChanges {
  as_of: string
  horizon_days: number
  forecast: ForecastSnapshot
  yesterday: ForecastSnapshot
  drivers: ChangeDriver[]
  /** <= 8 words: "Bad case $310 better since yesterday" */
  headline: string
  tier: MaterialityTier
}

// ------------------------------------------------------------------------------------------------ for you
// docs/ARCHITECTURE.md "For you: every portfolio gets its own lens" (GET /profile, GET /foryou, POST /foryou/stake).

/** < $5k, < $50k, < $500k, above */
export type SizeTier = 'starter' | 'growing' | 'established' | 'large'
/** >= 60% of value in one bucket, else mixed */
export type PortfolioMix = 'stocks' | 'crypto' | 'predictions' | 'cash' | 'mixed'
export type RiskStyle = 'growth' | 'balanced' | 'protect'
export type FocusKey = 'upside' | 'protect' | 'book' | 'idle'

export interface PortfolioProfile {
  total_value_usd: number
  size_tier: SizeTier
  mix: PortfolioMix
  style: RiskStyle
  gamma: number
  /** max share of the portfolio for one bet or boost */
  stake_cap_share: number
  /** 0..1 of value */
  shares: { stocks: number; crypto: number; predictions: number; cash: number; other: number }
  /** 0..1 held in Solana wallets */
  on_solana_share: number
  /** "Growth · $1.2k · mostly crypto" */
  label: string
  /** one short line, <= 12 words */
  why: string
  /** the order the app leads with; only keys that have content */
  focus: FocusKey[]
}

export interface Boost {
  side: 'yes' | 'no'
  /** ask incl. half spread */
  price: number
  stake_usd: number
  shares: number
  /** shares x $1 */
  payout_usd: number
  /** payout / stake */
  multiple: number
  /** stake - calibrated chance x payout: what it costs on average (the spread), >= 0 usually */
  expected_cost_usd: number
  executable_on_solana: boolean
  /** "/api/actions/protect/{id}?side=yes&amount=25" (Blink) */
  action_path?: string | null
}

export interface UpsideIdea {
  market_id: string
  question: string
  /** <= 30 chars */
  short: string
  image?: string | null
  venue: Venue
  category?: CategoryKey | null
  end_date?: string | null
  /** the outcome that lifts the holdings */
  side: 'yes' | 'no'
  /** market chance of that outcome */
  prob: number
  /** what the holdings gain if it happens, vs today's expected value */
  gain_usd: number
  symbols: string[]
  logos: (string | null)[]
  /** growth/balanced only, null when not tradable */
  boost?: Boost | null
}

export interface BookPosition {
  holding_id: string
  market_id?: string | null
  question: string
  image?: string | null
  /** "YES" / "NO" / team */
  outcome: string
  shares: number
  value_usd: number
  price: number
  /** if right */
  payout_usd: number
  /** payout - value */
  profit_if_right_usd: number
  /** market chance of the held outcome */
  chance: number
  /** calibrated (model pack) */
  fair_chance?: number | null
  /** fair_chance (else chance) x payout */
  expected_usd: number
  ends_in_days?: number | null
  category?: CategoryKey | null
  read: 'hold' | 'even' | 'sell'
  /** "Fair price: no edge either way" */
  read_line: string
}

export interface PredictionBook {
  /** biggest first */
  positions: BookPosition[]
  value_usd: number
  max_payout_usd: number
  expected_usd: number
  settling_7d: number
  settling_7d_usd: number
  top_category?: CategoryKey | null
  top_category_share: number
  headline: string
}

export interface IdleMoney {
  holding_id: string
  symbol: string
  value_usd: number
  kind: 'stake_sol'
  apy: number
  yearly_usd: number
  /** "Idle SOL could earn ~$46/yr staked" */
  line: string
  /** SOL to stake */
  amount: number
  /** "JupSOL" */
  output_symbol: string
  wallet?: string | null
}

export interface ForYou {
  profile: PortfolioProfile
  headline: string
  /** <= 4 */
  upside: UpsideIdea[]
  book: PredictionBook | null
  idle: IdleMoney[]
  /** p90 - start, 90 days */
  good_case_usd?: number | null
  /** start - p5, 90 days */
  bad_case_usd?: number | null
}

export type DemoPersona = 'maya' | 'starter' | 'stocks' | 'predictions'

export interface StakeRequest {
  holding_id: string
  wallet: string
  amount?: number | null
}

/** Unsigned Jupiter swap SOL -> JupSOL (liquid staking); null when it cannot be built (note says why). */
export interface StakeTx {
  transaction_b64: string | null
  note: string
}

// ------------------------------------------------------------------------------------------- best mix
/** One year ahead, as changes from today's value (USD), on the forecast's own simulation. */
export interface BestMixMetrics {
  expected_usd: number
  /** 1 in 20 good year (95th percentile) */
  good_case_usd: number
  /** 1 in 20 bad year (5th percentile) */
  bad_case_usd: number
  /** chance of ending the year below today's value */
  prob_loss: number
  /** the sure change this risky year is worth at the investor's risk aversion */
  certainty_equivalent_usd?: number | null
  /** average of the worst 5% of years (minus CVaR95) */
  worst_avg_usd?: number | null
}

export interface BestMixHolding {
  symbol: string
  name: string
  asset_class: string
  logo_url?: string | null
  current_usd: number
  target_usd: number
  current_weight: number
  target_weight: number
  fixed: boolean
  fixed_reason?: string | null
}

export interface BestMixTrade {
  symbol: string
  side: 'buy' | 'sell'
  usd: number
  from_weight: number
  to_weight: number
  why: string
  account_label?: string | null
}

/** A pairwise move, ranked by what it adds on top of the earlier ones. */
export interface BestMixStep {
  rank: number
  sell: string
  buy: string
  usd: number
  why: string
  /** expected 1y gain this move adds on top of the earlier ones (negative: it frees room for the next one) */
  gain_usd: number
  cumulative: BestMixMetrics
}

/** GET /api/risk/best-mix: the mix with the most expected 1y gain at a bad case no worse than today's, as a few trades. */
export interface BestMix {
  status: 'ok' | 'close' | 'none'
  headline: string
  explanation: string
  horizon_days: number
  total_usd: number
  gamma: number
  style: string
  before?: BestMixMetrics | null
  after?: BestMixMetrics | null
  /** expected 1y gain of the round, net of estimated trading costs */
  expected_gain_usd: number
  ce_gain_usd: number
  turnover_usd: number
  turnover_share: number
  turnover_cap_share: number
  turnover_note: string
  captured_share?: number | null
  cost_usd: number
  holdings: BestMixHolding[]
  trades: BestMixTrade[]
  steps: BestMixStep[]
  method: string
  notes: string[]
}
