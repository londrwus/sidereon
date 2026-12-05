// Mirror of docs/ARCHITECTURE.md "Domain shapes". Keep in sync with backend/app/domain/models.py.

export type AssetClass = 'equity' | 'etf' | 'crypto' | 'stablecoin' | 'cash' | 'prediction' | 'other'
export type Provider =
  | 'solana' | 'trading212' | 'ibkr' | 'csv' | 'coingecko' | 'evm' | 'manual' | 'demo' | 'polymarket'
  | 'alpaca' | 'tradier' | 'etoro' | 'bitcoin' | 'binance' | 'coinbase' | 'kraken' | 'okx' | 'bybit'
export type Venue = 'polymarket' | 'kalshi' | 'dflow' | 'jupiter' | 'phoenix'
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

export type Instrument = 'outcome' | 'perp'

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
  note: string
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
}

export interface HedgeTx {
  transaction_b64?: string | null
  venue: Venue
  note: string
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
