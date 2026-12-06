// GET /api/coverage: what the user's on-chain positions (Jupiter Prediction tokens, Phoenix perps) protect against.

export type CoverageStatus = 'protected' | 'partial' | 'open'
export type CoverageVenue = 'jupiter' | 'phoenix'

export interface ProtectionPosition {
  venue: CoverageVenue
  wallet: string
  label: string
  venue_market_id: string
  market_id: string | null
  side: 'yes' | 'no' | 'long' | 'short'
  size: number
  value_usd: number
  cost_usd: number | null
  pays_usd: number | null
  pnl_usd: number | null
  image: string | null
  covers: string[]
}

export interface CoveredRisk {
  market_id: string
  question: string
  title: string
  image: string | null
  category: string | null
  prob_yes: number
  bad_side: 'yes' | 'no'
  loss_usd: number
  covered_usd: number
  share: number
  status: CoverageStatus
  top: boolean
  venues: CoverageVenue[]
}

export interface CoverageResponse {
  state: 'ok' | 'no_wallet' | 'no_portfolio'
  wallets: string[]
  headline: string
  protected_count: number
  top_count: number
  covered_usd: number
  at_risk_usd: number
  share: number
  bad_case_before_usd: number | null
  bad_case_after_usd: number | null
  risks: CoveredRisk[]
  positions: ProtectionPosition[]
  other_positions: number
  sources: Partial<Record<CoverageVenue, boolean>>
  as_of: string
}

export const OFFLINE_COVERAGE: CoverageResponse = {
  state: 'no_wallet',
  wallets: [],
  headline: 'Connect a wallet to see what’s protected.',
  protected_count: 0,
  top_count: 0,
  covered_usd: 0,
  at_risk_usd: 0,
  share: 0,
  bad_case_before_usd: null,
  bad_case_after_usd: null,
  risks: [],
  positions: [],
  other_positions: 0,
  sources: {},
  as_of: new Date(0).toISOString(),
}
