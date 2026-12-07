// Demo data used when the backend is unreachable: Maya's portfolio, a curated set of live-looking markets,
// and the per-holding sensitivities that turn them into EventRisk objects (same formulas as the backend:
// impact_yes = (1-p)·Δ, impact_no = -p·Δ).
import type { Account, AssetClass, EventRisk, Exposure, Holding, Market, Materiality, Portfolio, Provider, Severity, Venue } from './types'

const NOW = () => new Date().toISOString()
const inDays = (d: number) => new Date(Date.now() + d * 86400000).toISOString()

export interface KnownAsset {
  name: string
  asset_class: AssetClass
  price: number
  vol: number // annualised volatility
  factor: 'crypto' | 'equity' | 'cash'
  change24h: number
}

// Real prices on 2026-12-06 (CoinGecko; Yahoo, VWRL.L in USD). Crypto refreshes live on load (livePrices.ts).
export const KNOWN_ASSETS: Record<string, KnownAsset> = {
  BTC: { name: 'Bitcoin', asset_class: 'crypto', price: 46534, vol: 0.42, factor: 'crypto', change24h: 0.0498 },
  ETH: { name: 'Ethereum', asset_class: 'crypto', price: 1443.27, vol: 0.7, factor: 'crypto', change24h: 0.0715 },
  SOL: { name: 'Solana', asset_class: 'crypto', price: 61.95, vol: 0.62, factor: 'crypto', change24h: 0.0914 },
  JUP: { name: 'Jupiter', asset_class: 'crypto', price: 0.2141, vol: 1.0, factor: 'crypto', change24h: 0.1449 },
  BONK: { name: 'Bonk', asset_class: 'crypto', price: 1.89e-06, vol: 1.3, factor: 'crypto', change24h: 0.0782 },
  USDC: { name: 'USD Coin', asset_class: 'stablecoin', price: 1, vol: 0.01, factor: 'cash', change24h: 0.0 },
  USDT: { name: 'Tether', asset_class: 'stablecoin', price: 1, vol: 0.01, factor: 'cash', change24h: 0.0 },
  NVDA: { name: 'Nvidia', asset_class: 'equity', price: 138.81, vol: 0.42, factor: 'equity', change24h: -0.0781 },
  TSLA: { name: 'Tesla', asset_class: 'equity', price: 410.65, vol: 0.5, factor: 'equity', change24h: -0.0332 },
  AAPL: { name: 'Apple', asset_class: 'equity', price: 345.87, vol: 0.27, factor: 'equity', change24h: -0.0028 },
  MSFT: { name: 'Microsoft', asset_class: 'equity', price: 450.0, vol: 0.26, factor: 'equity', change24h: -0.0366 },
  AMZN: { name: 'Amazon', asset_class: 'equity', price: 254.52, vol: 0.32, factor: 'equity', change24h: -0.0165 },
  GOOGL: { name: 'Alphabet', asset_class: 'equity', price: 285.39, vol: 0.3, factor: 'equity', change24h: -0.0217 },
  AMD: { name: 'AMD', asset_class: 'equity', price: 451.14, vol: 0.52, factor: 'equity', change24h: -0.0801 },
  COIN: { name: 'Coinbase', asset_class: 'equity', price: 91.32, vol: 0.75, factor: 'crypto', change24h: -0.0622 },
  VWRL: { name: 'FTSE All-World', asset_class: 'etf', price: 176.62, vol: 0.16, factor: 'equity', change24h: -0.0119 },
  SPY: { name: 'S&P 500 ETF', asset_class: 'etf', price: 728.08, vol: 0.17, factor: 'equity', change24h: -0.015 },
  QQQ: { name: 'Nasdaq-100 ETF', asset_class: 'etf', price: 654.41, vol: 0.22, factor: 'equity', change24h: -0.0264 },
  TLT: { name: '20+ Year Treasury ETF', asset_class: 'etf', price: 80.51, vol: 0.15, factor: 'cash', change24h: 0.008 },
  GLD: { name: 'Gold ETF', asset_class: 'etf', price: 346.91, vol: 0.14, factor: 'cash', change24h: 0.0119 },
  JPM: { name: 'JPMorgan Chase', asset_class: 'equity', price: 317.85, vol: 0.25, factor: 'equity', change24h: -0.0095 },
  NVDAX: { name: 'NVIDIA xStock', asset_class: 'equity', price: 138.81, vol: 0.42, factor: 'equity', change24h: -0.0781 },
  CASH: { name: 'Cash', asset_class: 'cash', price: 1, vol: 0, factor: 'cash', change24h: 0 },
}

export function assetInfo(symbol: string): KnownAsset {
  return (
    KNOWN_ASSETS[symbol.toUpperCase()] ?? {
      name: symbol.toUpperCase(),
      asset_class: 'equity',
      price: 100,
      vol: 0.35,
      factor: 'equity',
      change24h: 0,
    }
  )
}

// ---------------------------------------------------------------------------------------------------------------
// Maya's demo portfolio (a Phantom wallet, Solflare, Trading 212 and IBKR): the same holdings as the backend demo
// (backend/app/providers/portfolio/demo.py), valued at real prices, so offline and live demos agree

export const MAYA_WALLET = '7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU'
const MAYA_SOLFLARE = '9fQ2mN4pW8rT3vYb6KdL1sHc5JxE7aGuZqR2oPiV9fQ2'

interface Seed {
  symbol: string
  qty: number // units held: the value follows the (live) price
  account: string
}

const MAYA_ACCOUNTS: { id: string; provider: Provider; label: string; address?: string }[] = [
  { id: 'acc_phantom', provider: 'solana', label: 'Phantom', address: MAYA_WALLET },
  { id: 'acc_solflare', provider: 'solana', label: 'Solflare', address: MAYA_SOLFLARE },
  { id: 'acc_t212', provider: 'trading212', label: 'Trading 212' },
  { id: 'acc_ibkr', provider: 'ibkr', label: 'IBKR' },
]

const MAYA_SEEDS: Seed[] = [
  { symbol: 'BTC', qty: 0.43, account: 'acc_phantom' },
  { symbol: 'JUP', qty: 2000, account: 'acc_phantom' },
  { symbol: 'NVDAX', qty: 15, account: 'acc_phantom' },
  { symbol: 'SOL', qty: 100, account: 'acc_solflare' },
  { symbol: 'USDC', qty: 11500, account: 'acc_solflare' },
  { symbol: 'NVDA', qty: 70, account: 'acc_t212' },
  { symbol: 'TSLA', qty: 25, account: 'acc_t212' },
  { symbol: 'VWRL', qty: 300, account: 'acc_ibkr' },
  { symbol: 'CASH', qty: 12400, account: 'acc_ibkr' },
]

export function makeHolding(symbol: string, quantity: number, account: { id: string; provider: Provider }, price?: number): Holding {
  const info = assetInfo(symbol)
  const px = price ?? info.price
  const value = quantity * px
  return {
    id: `h_${account.id}_${symbol}`,
    account_id: account.id,
    symbol: symbol.toUpperCase(),
    name: info.name,
    asset_class: info.asset_class,
    quantity,
    price_usd: px,
    value_usd: value,
    weight: 0,
    // percent, like the backend contract (1.66 = +1.66%)
    change_24h_pct: info.change24h * 100,
    logo_url: null,
    source: account.provider,
  }
}

export function buildPortfolio(accounts: Account[], holdings: Holding[]): Portfolio {
  const total = holdings.reduce((s, h) => s + h.value_usd, 0)
  const hs = holdings
    .map((h) => ({ ...h, weight: total > 0 ? h.value_usd / total : 0 }))
    .sort((a, b) => b.value_usd - a.value_usd)
  const accs = accounts.map((a) => {
    const own = hs.filter((h) => h.account_id === a.id)
    return { ...a, holdings_count: own.length, value_usd: own.reduce((s, h) => s + h.value_usd, 0) }
  })
  const change = hs.reduce((s, h) => {
    const r = (h.change_24h_pct ?? 0) / 100
    return r > -1 ? s + h.value_usd - h.value_usd / (1 + r) : s
  }, 0)
  return {
    accounts: accs,
    holdings: hs,
    total_value_usd: total,
    change_24h_usd: change,
    change_24h_pct: total - change > 0 ? (change / (total - change)) * 100 : 0,
    updated_at: NOW(),
  }
}

export function mayaState(): { accounts: Account[]; holdings: Holding[] } {
  const accounts: Account[] = MAYA_ACCOUNTS.map((a) => ({
    ...a,
    address: a.address ?? null,
    status: 'ok',
    error: null,
    last_synced: NOW(),
    holdings_count: 0,
    value_usd: 0,
  }))
  const holdings = MAYA_SEEDS.map((s) => {
    const acc = MAYA_ACCOUNTS.find((a) => a.id === s.account)!
    return makeHolding(s.symbol, s.qty, acc)
  })
  return { accounts, holdings }
}

type PersonaKey = 'maya' | 'starter' | 'stocks' | 'predictions'
type SeedAccount = { id: string; provider: Provider; label: string; address?: string }

const PERSONA_SEEDS: Record<Exclude<PersonaKey, 'maya'>, { accounts: SeedAccount[]; seeds: Seed[] }> = {
  starter: {
    accounts: [
      { id: 'acc_phantom', provider: 'solana', label: 'Phantom', address: MAYA_WALLET },
      { id: 'acc_t212', provider: 'trading212', label: 'Trading 212' },
    ],
    seeds: [
      { symbol: 'SOL', qty: 6, account: 'acc_phantom' },
      { symbol: 'JUP', qty: 800, account: 'acc_phantom' },
      { symbol: 'NVDAX', qty: 2, account: 'acc_phantom' },
      { symbol: 'USDC', qty: 120, account: 'acc_phantom' },
      { symbol: 'TSLA', qty: 0.5, account: 'acc_t212' },
    ],
  },
  stocks: {
    accounts: [{ id: 'acc_ibkr', provider: 'ibkr', label: 'IBKR' }],
    seeds: [
      { symbol: 'VWRL', qty: 200, account: 'acc_ibkr' },
      { symbol: 'AAPL', qty: 60, account: 'acc_ibkr' },
      { symbol: 'MSFT', qty: 30, account: 'acc_ibkr' },
      { symbol: 'NVDA', qty: 80, account: 'acc_ibkr' },
      { symbol: 'JPM', qty: 40, account: 'acc_ibkr' },
      { symbol: 'TLT', qty: 100, account: 'acc_ibkr' },
      { symbol: 'CASH', qty: 8000, account: 'acc_ibkr' },
    ],
  },
  predictions: {
    accounts: [{ id: 'acc_poly', provider: 'polymarket', label: 'Polymarket' }],
    seeds: [{ symbol: 'USDC', qty: 400, account: 'acc_poly' }],
  },
}

/** Kai's prediction positions (offline predictions persona): market id, held side, shares. */
const KAI_POSITIONS: [string, 'YES' | 'NO', number][] = [
  ['polymarket:sol-spot-etf-approved-march', 'YES', 2400],
  ['polymarket:fed-cut-january', 'YES', 1800],
  ['polymarket:tesla-robotaxi-delayed-june', 'NO', 1500],
]

/** The demo portfolios behind POST /portfolio/demo?persona= (offline copies; Maya is the default). */
export function personaState(persona: PersonaKey = 'maya'): { accounts: Account[]; holdings: Holding[] } {
  if (persona === 'maya') return mayaState()
  const def = PERSONA_SEEDS[persona]
  const accounts: Account[] = def.accounts.map((a) => ({ ...a, address: a.address ?? null, status: 'ok', error: null, last_synced: NOW(), holdings_count: 0, value_usd: 0 }))
  const holdings = def.seeds.map((s) => makeHolding(s.symbol, s.qty, def.accounts.find((a) => a.id === s.account)!))
  if (persona === 'predictions') {
    for (const [id, side, qty] of KAI_POSITIONS) {
      const d = EVENT_DEFS.find((e) => e.id === id)
      if (!d) continue
      const px = side === 'YES' ? d.p : 1 - d.p
      holdings.push({
        id: `h_acc_poly_${d.id}`,
        account_id: 'acc_poly',
        symbol: `${d.short.slice(0, 18)} · ${side}`,
        name: d.question,
        asset_class: 'prediction',
        quantity: qty,
        price_usd: px,
        value_usd: qty * px,
        weight: 0,
        change_24h_pct: 0,
        logo_url: null,
        source: 'polymarket',
        market_id: d.id,
      })
    }
  }
  return { accounts, holdings }
}

// ---------------------------------------------------------------------------------------------------------------
// Markets and how they move holdings. Keys are symbols, or "class:<asset_class>" / "factor:<factor>" fallbacks.

interface EventDef {
  id: string
  venue: Venue
  question: string
  short: string
  category: string
  tags: string[]
  p: number
  volume: number
  volume24h: number
  liquidity: number
  spread: number
  endsInDays: number
  tradable: boolean
  deltas: Record<string, number>
  factor: string
  why: Record<string, string>
  description: string
}

export const EVENT_DEFS: EventDef[] = [
  {
    id: 'polymarket:us-ai-chip-export-limits-june',
    venue: 'polymarket',
    question: 'Will the US add new export limits on AI chips by June 30?',
    short: 'AI chip export limits',
    category: 'AI chips',
    tags: ['ai', 'semiconductors', 'trade', 'china'],
    p: 0.31,
    volume: 4_200_000,
    volume24h: 186_000,
    liquidity: 412_000,
    spread: 0.01,
    endsInDays: 208,
    tradable: true,
    deltas: { NVDA: -0.165, AMD: -0.14, TSLA: -0.0286, VWRL: -0.0129, QQQ: -0.035, SPY: -0.015 },
    factor: 'export controls',
    why: {
      NVDA: 'About a fifth of data-centre revenue comes from the affected regions.',
      AMD: 'Same export bucket as Nvidia, smaller China share.',
      TSLA: 'Dojo and FSD training rely on the same accelerators.',
      VWRL: 'Large-cap tech is ~25% of the index.',
    },
    description: 'Resolves YES if the US Commerce Department publishes new rules restricting exports of advanced AI accelerators before June 30.',
  },
  {
    id: 'kalshi:KXRECSSNBER-27',
    venue: 'kalshi',
    question: 'Will the US enter a recession in 2027?',
    short: 'US recession in 2027',
    category: 'Economy',
    tags: ['macro', 'recession', 'economy'],
    p: 0.22,
    volume: 9_800_000,
    volume24h: 240_000,
    liquidity: 880_000,
    spread: 0.02,
    endsInDays: 420,
    tradable: false,
    deltas: { BTC: -0.12, SOL: -0.15, ETH: -0.14, NVDA: -0.15, TSLA: -0.18, VWRL: -0.078, SPY: -0.09, QQQ: -0.12, 'class:equity': -0.11, TLT: 0.06, GLD: 0.04 },
    factor: 'growth',
    why: {
      VWRL: 'Global equities fell 15–30% in past recessions; markets price some of it already.',
      BTC: 'Risk-off selling hits crypto hard in the first months of a downturn.',
      SOL: 'Higher beta to risk appetite than Bitcoin.',
      NVDA: 'Capex budgets are the first thing companies cut.',
      TSLA: 'Car sales are among the most cyclical spending.',
    },
    description: 'Resolves YES if the NBER declares a US recession beginning in 2027.',
  },
  {
    id: 'polymarket:sol-spot-etf-approved-march',
    venue: 'polymarket',
    question: 'Will a SOL spot ETF be approved by March 31?',
    short: 'SOL ETF approved',
    category: 'Crypto',
    tags: ['solana', 'etf', 'sec', 'crypto'],
    p: 0.71,
    volume: 6_100_000,
    volume24h: 310_000,
    liquidity: 520_000,
    spread: 0.01,
    endsInDays: 117,
    tradable: true,
    deltas: { SOL: 0.49, JUP: 0.3, BONK: 0.35, BTC: 0.02, ETH: 0.04, COIN: 0.05 },
    factor: 'crypto regulation',
    why: {
      SOL: 'Approval opens SOL to retirement and advisor money; denial would unwind the run-up.',
      BTC: 'A small read-through for crypto as an asset class.',
    },
    description: 'Resolves YES if the SEC approves at least one spot Solana ETF before March 31.',
  },
  {
    id: 'polymarket:crypto-exchange-hack-100m-q1',
    venue: 'polymarket',
    question: 'Crypto exchange hack over $100M by March 31?',
    short: 'Exchange hack > $100M',
    category: 'Crypto',
    tags: ['crypto', 'security', 'hack'],
    p: 0.12,
    volume: 1_300_000,
    volume24h: 42_000,
    liquidity: 96_000,
    spread: 0.02,
    endsInDays: 117,
    tradable: true,
    deltas: { BTC: -0.089, SOL: -0.12, ETH: -0.11, JUP: -0.15, BONK: -0.18, COIN: -0.09 },
    factor: 'crypto contagion',
    why: {
      BTC: 'Past nine-figure hacks knocked 6–12% off BTC within a week.',
      SOL: 'Smaller, more retail-held: falls harder on contagion.',
    },
    description: 'Resolves YES if a centralised exchange reports losses above $100M from a single security incident before March 31.',
  },
  {
    id: 'polymarket:fed-cut-january',
    venue: 'polymarket',
    question: 'Will the Fed cut rates at the January meeting?',
    short: 'Fed cuts in January',
    category: 'Rates',
    tags: ['fed', 'rates', 'macro'],
    p: 0.64,
    volume: 12_400_000,
    volume24h: 920_000,
    liquidity: 1_400_000,
    spread: 0.01,
    endsInDays: 54,
    tradable: true,
    deltas: { BTC: 0.045, SOL: 0.06, ETH: 0.055, NVDA: 0.035, TSLA: 0.05, VWRL: 0.018, SPY: 0.02, QQQ: 0.03, TLT: 0.03, 'class:equity': 0.025 },
    factor: 'rates',
    why: {
      BTC: 'Cheaper money tends to lift speculative assets.',
      SOL: 'Rate cuts have been a tailwind for high-beta crypto.',
      TSLA: 'Lower rates cut the cost of car loans.',
    },
    description: 'Resolves YES if the FOMC lowers the target range at its January meeting.',
  },
  {
    id: 'polymarket:tesla-robotaxi-delayed-june',
    venue: 'polymarket',
    question: 'Will Tesla delay its robotaxi expansion past June?',
    short: 'Robotaxi launch delayed',
    category: 'Tech',
    tags: ['tesla', 'autonomy'],
    p: 0.58,
    volume: 2_700_000,
    volume24h: 64_000,
    liquidity: 180_000,
    spread: 0.02,
    endsInDays: 208,
    tradable: true,
    deltas: { TSLA: -0.214 },
    factor: 'autonomy',
    why: { TSLA: 'Around a third of the valuation is priced on autonomy.' },
    description: 'Resolves YES if Tesla has not launched paid robotaxi service in at least three new US cities by June 30.',
  },
  {
    id: 'kalshi:NVDA-BEAT-Q4',
    venue: 'kalshi',
    question: 'Will Nvidia beat its Q4 revenue guidance by more than 5%?',
    short: 'Nvidia beats guidance',
    category: 'Earnings',
    tags: ['nvidia', 'earnings', 'ai'],
    p: 0.78,
    volume: 1_900_000,
    volume24h: 88_000,
    liquidity: 140_000,
    spread: 0.02,
    endsInDays: 80,
    tradable: false,
    deltas: { NVDA: 0.11, AMD: 0.03, QQQ: 0.01 },
    factor: 'earnings',
    why: { NVDA: 'A clean beat is mostly expected; a miss would sting more than a beat helps.' },
    description: 'Resolves YES if reported Q4 revenue exceeds the company guidance midpoint by more than 5%.',
  },
  {
    id: 'polymarket:usdc-depeg-2027',
    venue: 'polymarket',
    question: 'Will USDC trade below $0.98 in 2027?',
    short: 'USDC depeg',
    category: 'Crypto',
    tags: ['stablecoin', 'usdc'],
    p: 0.02,
    volume: 640_000,
    volume24h: 9_000,
    liquidity: 54_000,
    spread: 0.01,
    endsInDays: 392,
    tradable: true,
    deltas: { USDC: -0.035, BTC: -0.03, SOL: -0.05 },
    factor: 'stablecoin risk',
    why: { USDC: 'A brief depeg would mark your cash down a few cents on the dollar.' },
    description: 'Resolves YES if USDC trades below $0.98 on a major venue for more than one hour during 2027.',
  },
]

export function marketFromDef(d: EventDef): Market {
  const p = d.p
  return {
    id: d.id,
    venue: d.venue,
    question: d.question,
    url:
      d.venue === 'kalshi'
        ? `https://kalshi.com/markets/${d.id.split(':')[1].toLowerCase()}`
        : `https://polymarket.com/event/${d.id.split(':')[1]}`,
    image: null,
    category: d.category,
    tags: d.tags,
    description: d.description,
    prob_yes: p,
    prob_adj: Math.min(0.99, Math.max(0.01, p + (p < 0.15 ? -0.01 : p > 0.85 ? 0.01 : 0))),
    confidence: Math.min(0.95, 0.35 + Math.log10(d.volume) / 14 - d.spread * 4),
    volume_usd: d.volume,
    volume_24h_usd: d.volume24h,
    liquidity_usd: d.liquidity,
    spread: d.spread,
    end_date: inDays(d.endsInDays),
    outcomes: [
      { name: 'Yes', price: p },
      { name: 'No', price: 1 - p },
    ],
    solana: { yes_mint: null, no_mint: null, tradable: d.tradable },
    updated_at: NOW(),
  }
}

export const FIXTURE_MARKETS: Market[] = EVENT_DEFS.map(marketFromDef)

function deltaFor(def: EventDef, h: Holding): number {
  return def.deltas[h.symbol] ?? def.deltas[`class:${h.asset_class}`] ?? def.deltas[`factor:${assetInfo(h.symbol).factor}`] ?? 0
}

export function severityFor(swing: number, total: number): Severity {
  const r = total > 0 ? swing / total : 0
  return r > 0.04 ? 'high' : r > 0.015 ? 'moderate' : 'low'
}

/** Expected hit (probability x loss) at which an event is worth acting on, as a share of the portfolio. */
const ACT_LOSS_SHARE = 0.02
/** Loss if it happens below which an event is quiet for this portfolio. */
const QUIET_WORST_SHARE = 0.015

/** How much an event matters for this portfolio (offline stand-in for the backend's materiality). */
export function materialityFor(yesUsd: number, noUsd: number, p: number, total: number): Materiality {
  const worst = Math.min(yesUsd, noUsd)
  const badYes = yesUsd <= noUsd
  const pBad = badYes ? p : 1 - p
  const worst_share = total > 0 ? Math.max(0, -worst) / total : 0
  const loss_share = pBad * worst_share
  if (loss_share >= ACT_LOSS_SHARE) return { tier: 'act', loss_share, worst_share, watch_level: null, note: 'Big enough to act on' }
  if (worst_share < QUIET_WORST_SHARE) return { tier: 'quiet', loss_share, worst_share, watch_level: null, note: 'Small for your portfolio' }
  const pAct = ACT_LOSS_SHARE / worst_share
  if (pAct >= 0.95) return { tier: 'quiet', loss_share, worst_share, watch_level: null, note: 'Unlikely to matter' }
  const level = Math.round((badYes ? pAct : 1 - pAct) * 20) / 20
  return { tier: 'watch', loss_share, worst_share, watch_level: level, note: `Matters ${badYes ? 'above' : 'below'} ${Math.round(level * 100)}%` }
}

export function buildEventRisks(holdings: Holding[], overrides: Record<string, number> = {}): EventRisk[] {
  const total = holdings.reduce((s, h) => s + h.value_usd, 0)
  const out: EventRisk[] = []
  for (const def of EVENT_DEFS) {
    const market = marketFromDef(def)
    const p = overrides[def.id] ?? market.prob_yes
    const exposures: Exposure[] = []
    for (const h of holdings) {
      const delta = deltaFor(def, h)
      if (!delta) continue
      exposures.push({
        symbol: h.symbol,
        holding_id: h.id,
        relevance: Math.min(1, 0.45 + Math.abs(delta) * 3),
        delta,
        impact_yes_pct: (1 - p) * delta,
        impact_no_pct: -p * delta,
        impact_yes_usd: (1 - p) * delta * h.value_usd,
        impact_no_usd: -p * delta * h.value_usd,
        confidence: Math.min(0.9, market.confidence * 0.9 + 0.05),
        factor: def.factor,
        rationale: def.why[h.symbol] ?? `${h.name} is sensitive to ${def.factor}.`,
      })
    }
    if (!exposures.length) continue
    exposures.sort((a, b) => Math.abs(b.impact_yes_usd - b.impact_no_usd) - Math.abs(a.impact_yes_usd - a.impact_no_usd))
    const yes = exposures.reduce((s, e) => s + e.impact_yes_usd, 0)
    const no = exposures.reduce((s, e) => s + e.impact_no_usd, 0)
    const swing = Math.abs(yes - no)
    const top = exposures[0]
    const bad = yes < no ? 'YES' : 'NO'
    out.push({
      market,
      exposures,
      portfolio_impact_yes_usd: yes,
      portfolio_impact_no_usd: no,
      swing_usd: swing,
      severity: severityFor(swing, total),
      materiality: materialityFor(yes, no, p, total),
      headline:
        bad === 'YES'
          ? `If this happens (${Math.round(p * 100)}%), you'd lose about $${fmt(Math.abs(yes))}, mostly through ${top.symbol}.`
          : `If this doesn't happen (${Math.round((1 - p) * 100)}%), you'd give back about $${fmt(Math.abs(no))}, mostly through ${top.symbol}.`,
    })
  }
  return out.sort((a, b) => b.swing_usd - a.swing_usd)
}

function fmt(n: number) {
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(n)
}

export function fixtureHistory(id: string, current: number, points = 120): { t: number; p: number }[] {
  let seed = 0
  for (let i = 0; i < id.length; i++) seed = (seed * 31 + id.charCodeAt(i)) >>> 0
  const rnd = () => {
    seed = (seed + 0x6d2b79f5) >>> 0
    let t = seed
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  const now = Math.floor(Date.now() / 1000)
  const step = (30 * 86400) / points
  const series: number[] = []
  let p = current
  for (let i = 0; i < points; i++) {
    series.push(p)
    const shock = (rnd() - 0.5) * 0.035 + (rnd() < 0.03 ? (rnd() - 0.5) * 0.12 : 0)
    p = Math.min(0.97, Math.max(0.03, p - shock))
  }
  series.reverse()
  series[series.length - 1] = current
  return series.map((v, i) => ({ t: Math.round(now - (points - 1 - i) * step), p: Math.round(v * 1000) / 1000 }))
}

export const EXAMPLE_BELIEFS = [
  'I think AI chip stocks crash before summer',
  'The Fed will cut in January',
  'A SOL ETF gets approved this quarter',
  'We get a recession next year',
  'Tesla misses its robotaxi timeline',
]

export { SUGGESTED_QUESTIONS } from './suggested'
