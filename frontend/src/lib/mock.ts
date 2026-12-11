// Offline stand-in for every backend endpoint, so the app always demos. State lives in localStorage per browser.
import {
  EVENT_DEFS,
  FIXTURE_MARKETS,
  KNOWN_ASSETS,
  MAYA_WALLET,
  assetInfo,
  buildEventRisks,
  buildPortfolio,
  fixtureHistory,
  makeHolding,
  personaState,
} from './fixtures'
import { refreshLivePrices, reprice } from './livePrices'
import { simulateLocal } from './sim'
import { MIRROR_KEY, mirrorLivePortfolio } from './mirror'
import type {
  Account,
  AllocationSuggestion,
  AppNotification,
  AutopilotRule,
  AutopilotRuleInput,
  AutopilotRunResult,
  Attestation,
  BeliefRequest,
  BeliefResult,
  WhatIfResult,
  Brief,
  ChatEvent,
  ChatMessage,
  ConnectRequest,
  EventRisk,
  HedgeQuote,
  HedgeQuoteRequest,
  HedgeTx,
  HedgeTxRequest,
  Holding,
  ManualAccountRequest,
  ChangeDriver,
  BookPosition,
  CategoryKey,
  DemoPersona,
  FocusKey,
  ForYou,
  IdleMoney,
  Market,
  MonitorChanges,
  PlanMetrics,
  PlanResponse,
  PlanStackItem,
  PlanStep,
  Portfolio,
  PortfolioProfile,
  PredictionBook,
  PricePoint,
  RuleTrigger,
  Simulation,
  SimulationRequest,
  StakeRequest,
  StakeTx,
  UpsideIdea,
} from './types'

const KEY = 'sidereon.offline'
const MIRROR = MIRROR_KEY

interface State {
  accounts: Account[]
  holdings: Holding[]
}

function load(): State {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw) return JSON.parse(raw) as State
  } catch {
    /* ignore */
  }
  return { accounts: [], holdings: [] }
}

function save(s: State) {
  try {
    localStorage.setItem(KEY, JSON.stringify(s))
  } catch {
    /* ignore */
  }
}

export { mirrorLivePortfolio }

function state(): State {
  const own = load()
  // demo holdings keep their quantities; values follow today's prices (the mirror below is real data: as stored)
  if (own.accounts.length) return { ...own, holdings: reprice(own.holdings) }
  try {
    const raw = localStorage.getItem(MIRROR)
    if (raw) return JSON.parse(raw) as State
  } catch {
    /* ignore */
  }
  return own
}

const delay = (ms: number) => new Promise((r) => setTimeout(r, ms))
const uid = () => Math.random().toString(36).slice(2, 10)

function hash(s: string) {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619)
  return h >>> 0
}

export function resetOffline() {
  localStorage.removeItem(KEY)
  localStorage.removeItem(MIRROR)
}

// --------------------------------------------------------------------------------------------- portfolio/accounts

export async function getPortfolio(): Promise<Portfolio> {
  await Promise.all([delay(120), refreshLivePrices()])
  const s = state()
  return buildPortfolio(s.accounts, s.holdings)
}

export async function loadDemo(persona: DemoPersona = 'maya'): Promise<Portfolio> {
  await Promise.all([delay(450), refreshLivePrices()])
  const s = personaState(persona)
  save(s)
  return buildPortfolio(s.accounts, s.holdings)
}

export async function clearDemo(): Promise<Portfolio> {
  resetOffline()
  return getPortfolio()
}

function newAccount(provider: Account['provider'], label: string, address?: string): Account {
  return {
    id: `acc_${uid()}`,
    provider,
    label,
    address: address ?? null,
    status: 'ok',
    error: null,
    last_synced: new Date().toISOString(),
    holdings_count: 0,
    value_usd: 0,
  }
}

function addAccount(acc: Account, holdings: Holding[]): Account {
  const s = load()
  if (!s.accounts.length) {
    const mirrored = state()
    s.accounts = mirrored.accounts
    s.holdings = mirrored.holdings
  }
  s.accounts.push(acc)
  s.holdings.push(...holdings)
  save(s)
  return {
    ...acc,
    holdings_count: holdings.length,
    value_usd: holdings.reduce((t, h) => t + h.value_usd, 0),
  }
}

export async function connect(req: ConnectRequest): Promise<Account> {
  await delay(700)
  if (req.provider === 'trading212') {
    if (!req.api_key || req.api_key.trim().length < 8) throw new Error('That API key looks too short. Copy it from Trading 212 → Settings → API.')
    const acc = newAccount('trading212', req.label || 'Trading 212')
    return addAccount(acc, [makeHolding('AAPL', 24, acc), makeHolding('MSFT', 11, acc), makeHolding('NVDA', 30, acc)])
  }
  const address = (req.address ?? '').trim()
  if (req.provider === 'polymarket') {
    if (!/^0x[0-9a-fA-F]{40}$/.test(address)) throw new Error('That does not look like a Polymarket (Polygon) address: 0x + 40 hex characters.')
    const h = hash(address)
    const acc = newAccount('polymarket', req.label || `Polymarket ${address.slice(0, 6)}…${address.slice(-4)}`, address)
    const picks = [...FIXTURE_MARKETS].filter((m) => m.venue === 'polymarket').slice(0, 3)
    return addAccount(
      acc,
      picks.map((m, i) => {
        const yes = (h + i) % 2 === 0
        const price = yes ? m.prob_yes : 1 - m.prob_yes
        const shares = Math.round((150 + ((h >> (i * 3)) % 400)) / Math.max(price, 0.05))
        return {
          id: `h_${acc.id}_${m.id}`,
          account_id: acc.id,
          symbol: yes ? 'YES' : 'NO',
          name: m.question,
          asset_class: 'prediction' as const,
          quantity: shares,
          price_usd: price,
          value_usd: shares * price,
          weight: 0,
          change_24h_pct: price > 0 ? (((yes ? 1 : -1) * (m.change_24h ?? 0)) / 100 / price) * 100 : 0,
          logo_url: m.image ?? null,
          source: 'polymarket' as const,
          market_id: m.id,
        }
      }),
    )
  }
  if (req.provider === 'evm') {
    if (!/^0x[0-9a-fA-F]{40}$/.test(address)) throw new Error('That does not look like an EVM address (0x + 40 hex characters).')
    const h = hash(address)
    const acc = newAccount('evm', req.label || 'EVM wallet', address)
    return addAccount(acc, [makeHolding('ETH', 1 + (h % 700) / 100, acc), makeHolding('USDC', 500 + (h % 5000), acc)])
  }
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(address)) throw new Error('That does not look like a Solana address.')
  if (address === MAYA_WALLET) return (await loadDemo()).accounts[0]
  const h = hash(address)
  const acc = newAccount('solana', req.label || 'Solana wallet', address)
  return addAccount(acc, [
    makeHolding('SOL', 4 + (h % 4000) / 100, acc),
    makeHolding('USDC', 200 + (h % 3000), acc),
    makeHolding('JUP', 100 + (h % 900), acc),
  ])
}

export async function importCsv(file: File, label?: string): Promise<Account> {
  const text = await file.text()
  const lines = text.split(/\r?\n/).filter((l) => l.trim())
  if (lines.length < 2) throw new Error('The file needs a header row and at least one holding.')
  const sep = lines[0].includes(';') ? ';' : lines[0].includes('\t') ? '\t' : ','
  const head = lines[0].split(sep).map((h) => h.trim().toLowerCase().replace(/"/g, ''))
  const col = (names: string[]) => head.findIndex((h) => names.some((n) => h === n || h.includes(n)))
  const iSym = col(['symbol', 'ticker', 'asset', 'instrument', 'coin'])
  const iQty = col(['quantity', 'qty', 'shares', 'amount', 'units', 'position'])
  const iPx = col(['price', 'last', 'mark'])
  if (iSym < 0 || iQty < 0) throw new Error('Could not find a symbol and a quantity column.')
  const acc = newAccount('csv', label || file.name.replace(/\.[^.]+$/, ''))
  const holdings: Holding[] = []
  for (const line of lines.slice(1)) {
    const cells = line.split(sep).map((c) => c.trim().replace(/"/g, ''))
    const sym = cells[iSym]?.toUpperCase()
    const qty = Number(cells[iQty]?.replace(/,/g, ''))
    if (!sym || !Number.isFinite(qty) || qty === 0) continue
    const px = iPx >= 0 ? Number(cells[iPx]?.replace(/[$,]/g, '')) : NaN
    holdings.push(makeHolding(sym, qty, acc, Number.isFinite(px) && px > 0 ? px : undefined))
  }
  if (!holdings.length) throw new Error('No holdings found in that file.')
  await delay(400)
  return addAccount(acc, holdings)
}

export async function manual(req: ManualAccountRequest): Promise<Account> {
  await delay(300)
  const acc = newAccount('manual', req.label || 'Manual')
  const holdings = req.holdings.filter((h) => h.symbol && h.quantity > 0).map((h) => makeHolding(h.symbol, h.quantity, acc))
  if (!holdings.length) throw new Error('Add at least one holding.')
  return addAccount(acc, holdings)
}

export async function deleteAccount(id: string): Promise<{ ok: true }> {
  await delay(200)
  const s = load()
  const base = s.accounts.length ? s : state()
  save({ accounts: base.accounts.filter((a) => a.id !== id), holdings: base.holdings.filter((h) => h.account_id !== id) })
  return { ok: true }
}

export async function syncAccount(id: string): Promise<Account> {
  await delay(600)
  const s = state()
  const acc = s.accounts.find((a) => a.id === id)
  if (!acc) throw new Error('Account not found')
  const own = s.holdings.filter((h) => h.account_id === id)
  return { ...acc, last_synced: new Date().toISOString(), holdings_count: own.length, value_usd: own.reduce((t, h) => t + h.value_usd, 0) }
}

// ------------------------------------------------------------------------------------------------------- markets

export async function searchMarkets(q: string, limit = 20): Promise<Market[]> {
  await delay(80)
  const words = q.toLowerCase().split(/\W+/).filter((w) => w.length > 2)
  return FIXTURE_MARKETS.map((m) => ({ m, s: words.reduce((t, w) => t + (`${m.question} ${m.tags.join(' ')}`.toLowerCase().includes(w) ? 1 : 0), 0) }))
    .filter((x) => x.s > 0 || !words.length)
    .sort((a, b) => b.s - a.s)
    .slice(0, limit)
    .map((x) => x.m)
}

export async function trending(limit = 20): Promise<Market[]> {
  await delay(80)
  return [...FIXTURE_MARKETS].sort((a, b) => b.volume_24h_usd - a.volume_24h_usd).slice(0, limit)
}

export async function market(id: string): Promise<Market> {
  await delay(60)
  const m = FIXTURE_MARKETS.find((x) => x.id === id)
  if (!m) throw new Error('Market not found')
  return m
}

export async function history(id: string, current?: number): Promise<PricePoint[]> {
  await delay(120)
  const m = FIXTURE_MARKETS.find((x) => x.id === id)
  return fixtureHistory(id, current ?? m?.prob_yes ?? 0.5)
}

// ---------------------------------------------------------------------------------------------------------- risk

function risks(): EventRisk[] {
  return buildEventRisks(state().holdings)
}

export async function riskEvents(limit = 12): Promise<EventRisk[]> {
  await delay(200)
  return risks().slice(0, limit)
}

export async function riskEvent(marketId: string): Promise<EventRisk | null> {
  await delay(150)
  return risks().find((e) => e.market.id === marketId) ?? null
}

export async function holdingEvents(symbol: string): Promise<EventRisk[]> {
  await delay(120)
  return risks().filter((e) => e.exposures.some((x) => x.symbol === symbol))
}

export async function simulate(req: SimulationRequest): Promise<Simulation> {
  return simulateSync(req)
}

/** The demo's Monte Carlo without the promise: offline what-if sliders recompute in the same frame. */
export function simulateSync(req: SimulationRequest): Simulation {
  return simulateLocal(state().holdings, risks(), { horizon_days: req.horizon_days, paths: Math.min(req.paths ?? 6000, 8000), prob_overrides: req.prob_overrides })
}

/** GET /overview offline: the same bundle the backend returns, from the demo state. */
export async function overview(q: { events?: number; horizon_days?: number; range?: '1D' | '1W' | '1M' | '1Y' } = {}) {
  const portfolio = await getPortfolio()
  const has = portfolio.holdings.length > 0
  const [events, history] = await Promise.all([has ? riskEvents(q.events ?? 8) : Promise.resolve([]), has ? portfolioHistory(q.range ?? '1M') : Promise.resolve([])])
  return {
    portfolio,
    events,
    simulation: has ? simulateSync({ horizon_days: q.horizon_days ?? 90, paths: 20000 }) : null,
    history,
    elapsed_ms: 0,
  }
}

export async function allocation(): Promise<AllocationSuggestion[]> {
  await delay(220)
  const p = buildPortfolio(state().accounts, state().holdings)
  const ev = risks()
  const out: AllocationSuggestion[] = []
  const worst = [...ev].sort((a, b) => Math.min(a.portfolio_impact_yes_usd, a.portfolio_impact_no_usd) - Math.min(b.portfolio_impact_yes_usd, b.portfolio_impact_no_usd))[0]
  if (worst) {
    const q = quoteFor(worst, 0.5, 'outcome')
    out.push({
      kind: 'hedge',
      market_id: worst.market.id,
      symbol: worst.exposures[0]?.symbol,
      title: `Your biggest single risk is “${shortQ(worst.market.question)}”. A $${Math.round(q.cost_usd).toLocaleString()} ${q.side.toUpperCase()} position would halve the loss in that future.`,
      detail: `Covers $${Math.round(q.protected_loss_usd).toLocaleString()} of the downside for ${Math.round(q.price * 100)}¢ per $1 of protection.`,
      cvar_improvement_usd: q.protected_loss_usd * 0.6,
    })
  }
  const top = p.holdings[0]
  if (top && top.weight > 0.28) {
    out.push({
      kind: 'trim',
      symbol: top.symbol,
      title: `Trim ${top.symbol} from ${Math.round(top.weight * 100)}% to 25%`,
      detail: `One position drives most of your bad-case futures. Moving the excess into cash or bonds lowers 90-day VaR the most per dollar.`,
      current_weight: top.weight,
      target_weight: 0.25,
      cvar_improvement_usd: (top.weight - 0.25) * p.total_value_usd * 0.18,
    })
  }
  const crypto = p.holdings.filter((h) => h.asset_class === 'crypto').reduce((s, h) => s + h.weight, 0)
  if (crypto > 0.4) {
    out.push({
      kind: 'diversify',
      title: `Crypto is ${Math.round(crypto * 100)}% of your money`,
      detail: 'Bitcoin and Solana tend to fall together. Spreading into assets that react differently to the same events cuts tail risk.',
      current_weight: crypto,
      target_weight: 0.35,
      cvar_improvement_usd: (crypto - 0.35) * p.total_value_usd * 0.22,
    })
  }
  if (!p.holdings.some((h) => h.symbol === 'TLT' || h.symbol === 'GLD')) {
    out.push({
      kind: 'add',
      symbol: 'TLT',
      title: 'Add a recession offset',
      detail: 'Long-dated Treasuries usually rise when the recession odds do — the opposite of most of what you hold.',
      current_weight: 0,
      target_weight: 0.05,
      cvar_improvement_usd: p.total_value_usd * 0.006,
    })
  }
  return out
}

function shortQ(q: string) {
  return q.replace(/^Will (the )?/i, '').replace(/\?$/, '')
}

// --------------------------------------------------------------------------------------------------------- hedge

const PERPS = new Set(['NVDA', 'TSLA', 'AAPL', 'MSFT', 'AMZN', 'GOOGL', 'AMD', 'COIN', 'SPY', 'QQQ', 'TLT', 'GLD', 'BTC', 'ETH', 'SOL'])

function quoteFor(e: EventRisk, coverage: number, instrument: 'outcome' | 'perp'): HedgeQuote {
  const p = e.market.prob_yes
  const yes = e.portfolio_impact_yes_usd
  const no = e.portfolio_impact_no_usd
  const badYes = yes < no
  if (instrument === 'perp') {
    const top = e.exposures.find((x) => PERPS.has(x.symbol))
    if (!top) throw new Error('No perp market on Phoenix for the holdings this event moves.')
    const h = state().holdings.find((x) => x.id === top.holding_id || x.symbol === top.symbol)
    const V = h?.value_usd ?? 0
    const short = top.delta < 0 === badYes
    const N = coverage * V
    const sgn = short ? -1 : 1
    const hedgedYes = yes + sgn * N * (1 - p) * top.delta
    const hedgedNo = no - sgn * N * p * top.delta
    const cost = N * 0.011
    return {
      instrument: 'perp',
      market_id: e.market.id,
      question: e.market.question,
      side: badYes ? 'yes' : 'no',
      venue: 'phoenix',
      shares: 0,
      price: 0,
      cost_usd: cost,
      payout_usd: Math.abs(N * top.delta),
      protected_loss_usd: Math.abs((badYes ? hedgedYes - yes : hedgedNo - no)),
      coverage,
      unhedged: { yes_usd: yes, no_usd: no },
      hedged: { yes_usd: hedgedYes - cost, no_usd: hedgedNo - cost },
      executable_on_solana: false,
      perp_symbol: `${top.symbol}-PERP`,
      perp_notional_usd: N,
      note: `${short ? 'Short' : 'Long'} $${Math.round(N).toLocaleString()} of ${top.symbol}-PERP on Phoenix. Cost shown is ~90 days of funding and fees; the perp also hedges ${top.symbol} moves that have nothing to do with this event.`,
    }
  }
  const side: 'yes' | 'no' = badYes ? 'yes' : 'no'
  const price = side === 'yes' ? p : 1 - p
  const shares = Math.round(Math.abs(yes - no) * coverage)
  const cost = shares * price
  const hedgedYes = yes + (side === 'yes' ? shares * (1 - price) : -shares * price)
  const hedgedNo = no + (side === 'no' ? shares * (1 - price) : -shares * price)
  return {
    instrument: 'outcome',
    market_id: e.market.id,
    question: e.market.question,
    side,
    venue: e.market.solana?.tradable ? 'jupiter' : e.market.venue,
    shares,
    price,
    cost_usd: cost,
    payout_usd: shares,
    protected_loss_usd: shares * (1 - price),
    coverage,
    unhedged: { yes_usd: yes, no_usd: no },
    hedged: { yes_usd: hedgedYes, no_usd: hedgedNo },
    executable_on_solana: !!e.market.solana?.tradable,
    note: e.market.solana?.tradable
      ? `Buy ${shares.toLocaleString()} ${side.toUpperCase()} outcome tokens on Solana via Jupiter Prediction. Each pays $1 if the bad outcome happens.`
      : `This market trades on ${e.market.venue === 'kalshi' ? 'Kalshi' : 'Polymarket'}, which is not buyable on Solana yet — open it on the venue to place the hedge.`,
  }
}

export async function hedgeQuote(req: HedgeQuoteRequest): Promise<HedgeQuote> {
  await delay(160)
  const e = risks().find((x) => x.market.id === req.market_id)
  if (!e) throw new Error('No exposure to this event in your portfolio.')
  if (req.instrument === 'trim') throw new Error('Offline demo: trims need the backend.')
  return quoteFor(e, req.coverage ?? 0.5, req.instrument ?? 'outcome')
}

export async function hedgeTransaction(req: HedgeTxRequest): Promise<HedgeTx> {
  await delay(500)
  return {
    transaction_b64: null,
    venue: req.instrument === 'perp' ? 'phoenix' : 'jupiter',
    note: 'Offline demo: the backend is not reachable, so no order was built. With the backend running, Jupiter Prediction returns an unsigned transaction for your wallet to sign (mainnet, min $5).',
  }
}

// ---------------------------------------------------------------------------------------------------------- ask

const NEG = /\b(crash|fall|falls|drop|dump|tank|collapse|plunge|down|bear|ban|limits?|restrict|hack|recession|delay|miss|misses|fail)\b/i
const NOT = /\b(won't|will not|not|never|no)\b/i
const BELIEF_MAP: { re: RegExp; id: string; yesIfNeg: boolean }[] = [
  { re: /\b(chip|nvidia|nvda|semi|semis|semiconductor|export|ai stocks?)\b/i, id: 'polymarket:us-ai-chip-export-limits-june', yesIfNeg: true },
  { re: /\b(recession|downturn|economy|unemployment|slowdown)\b/i, id: 'kalshi:KXRECSSNBER-27', yesIfNeg: true },
  { re: /\b(sol|solana)\b.*\betf\b|\betf\b.*\b(sol|solana)\b/i, id: 'polymarket:sol-spot-etf-approved-march', yesIfNeg: false },
  { re: /\b(hack|exploit|exchange)\b/i, id: 'polymarket:crypto-exchange-hack-100m-q1', yesIfNeg: true },
  { re: /\b(fed|rate|rates|cut|fomc|powell)\b/i, id: 'polymarket:fed-cut-january', yesIfNeg: false },
  { re: /\b(tesla|tsla|robotaxi|musk)\b/i, id: 'polymarket:tesla-robotaxi-delayed-june', yesIfNeg: true },
  { re: /\b(usdc|stablecoin|depeg|circle)\b/i, id: 'polymarket:usdc-depeg-2027', yesIfNeg: true },
]

export async function whatif(text: string): Promise<WhatIfResult> {
  const hits = BELIEF_MAP.filter((b) => b.re.test(text))
  const r = await belief({ text })
  const side = (id: string, i: number): 'yes' | 'no' => {
    if (i === 0) return r.direction
    const b = hits.find((h) => h.id === id)
    if (!b) return 'yes'
    const negated = NOT.test(text)
    const yes = b.yesIfNeg ? NEG.test(text) !== negated : !negated
    return yes ? 'yes' : 'no'
  }
  return {
    claim: text.replace(/^\s*i\s+(really\s+)?(think|believe|feel|reckon|bet|expect)\s+(that\s+)?/i, ''),
    markets: r.markets.map((x, i) => ({ market: x.market, side: side(x.market.id, i), relevance: x.relevance })),
    close: hits.length > 0,
  }
}

export async function belief(req: BeliefRequest): Promise<BeliefResult> {
  await delay(650)
  const text = req.text.trim()
  const hits = BELIEF_MAP.filter((b) => b.re.test(text))
  const primary = hits[0] ?? BELIEF_MAP[1]
  const def = EVENT_DEFS.find((d) => d.id === primary.id)!
  const negative = NEG.test(text)
  const negated = NOT.test(text)
  let direction: 'yes' | 'no' = primary.yesIfNeg ? (negative ? 'yes' : 'no') : negated ? 'no' : 'yes'
  if (primary.yesIfNeg && negated) direction = direction === 'yes' ? 'no' : 'yes'
  const sure = /\b(sure|certain|definitely|no doubt|100%)\b/i.test(text)
  const unsure = /\b(maybe|might|could|perhaps|possibly)\b/i.test(text)
  const conviction = req.conviction ?? (sure ? 0.9 : unsure ? 0.6 : 0.78)
  const m = FIXTURE_MARKETS.find((x) => x.id === def.id)!
  const pYes = m.prob_yes
  const marketProb = direction === 'yes' ? pYes : 1 - pYes
  const userProb = conviction
  const ev = risks().find((e) => e.market.id === def.id)
  const affected = (ev?.exposures ?? []).map((x) => ({ symbol: x.symbol, impact_usd: direction === 'yes' ? x.impact_yes_usd : x.impact_no_usd }))
  const portfolioImpact = affected.reduce((s, a) => s + a.impact_usd, 0)
  const total = state().holdings.reduce((s, h) => s + h.value_usd, 0)
  const shrunk = 0.5 * userProb + 0.5 * marketProb
  const kelly = Math.max(0, (shrunk - marketProb) / (1 - marketProb)) / 4
  const stake = Math.min(kelly * total, total * 0.02)
  const related = [m, ...hits.slice(1).map((h) => FIXTURE_MARKETS.find((x) => x.id === h.id)!)].slice(0, 3)
  const vol = related.reduce((s, r) => s + r.volume_usd, 0)
  const gap = Math.round((userProb - marketProb) * 100)
  const top = affected.slice().sort((a, b) => a.impact_usd - b.impact_usd)[0]
  const holding = top ? state().holdings.find((h) => h.symbol === top.symbol) : undefined
  const narrative = holding
    ? `You hold $${Math.round(holding.value_usd).toLocaleString()} of ${holding.symbol}. If you're right, it could ${top!.impact_usd < 0 ? 'fall' : 'rise'} about $${Math.abs(Math.round(top!.impact_usd)).toLocaleString()}. ${gap > 0 ? `The crowd disagrees with you by ${gap} points` : gap < 0 ? `You're actually less sure than the crowd by ${-gap} points` : 'You and the crowd agree'} — ${related.length} market${related.length > 1 ? 's' : ''}, $${(vol / 1e6).toFixed(1)}M traded.`
    : `None of your holdings move much on this. The crowd puts it at ${Math.round(marketProb * 100)}% across ${related.length} market${related.length > 1 ? 's' : ''}.`
  return {
    interpretation: `${direction === 'yes' ? '' : 'Not: '}${def.question.replace(/\?$/, '')}`,
    direction,
    markets: related.map((r, i) => ({ market: r, relevance: i === 0 ? 0.92 : 0.6 - i * 0.1, stance: i === 0 ? 'agrees' : 'agrees' })),
    market_prob: marketProb,
    user_prob: userProb,
    gap_pts: gap,
    holdings_affected: affected,
    portfolio_impact_usd: portfolioImpact,
    ev_per_dollar: marketProb > 0 ? shrunk / marketProb - 1 : 0,
    kelly_stake_usd: stake,
    narrative,
  }
}

// --------------------------------------------------------------------------------------------------------- chat

export async function* chat(messages: ChatMessage[]): AsyncGenerator<ChatEvent> {
  const q = (messages.filter((m) => m.role === 'user').at(-1)?.content ?? '').toLowerCase()
  const ev = risks()
  const p = buildPortfolio(state().accounts, state().holdings)
  await delay(350)
  if (!p.holdings.length) {
    yield* stream("I can't see any holdings yet. Connect an account or load Maya's demo portfolio and ask me again.")
    yield { type: 'done' }
    return
  }
  yield { type: 'tool', name: 'get_event_risks', input: { limit: 5 }, result_preview: `${ev.length} events, top: ${ev[0]?.market.question ?? '—'}` }
  await delay(300)
  let text: string
  const fmt = (n: number) => `$${Math.abs(Math.round(n)).toLocaleString()}`
  if (/hedge|protect|insur/.test(q)) {
    const target = ev.find((e) => (/bitcoin|btc|crypto/.test(q) ? e.exposures.some((x) => x.symbol === 'BTC') : true)) ?? ev[0]
    const qt = quoteFor(target, 0.5, 'outcome')
    yield { type: 'tool', name: 'quote_hedge', input: { market_id: target.market.id, coverage: 0.5 }, result_preview: `${qt.shares} ${qt.side.toUpperCase()} @ ${qt.price.toFixed(2)}` }
    await delay(250)
    text = `The cleanest hedge is **${target.market.question}** at ${Math.round(target.market.prob_yes * 100)}%.\n\n- Buy **${qt.shares.toLocaleString()} ${qt.side.toUpperCase()}** at ${Math.round(qt.price * 100)}¢ → costs **${fmt(qt.cost_usd)}**\n- In the bad outcome you'd lose ${fmt(qt.hedged[qt.side === 'yes' ? 'yes_usd' : 'no_usd'])} instead of ${fmt(qt.unhedged[qt.side === 'yes' ? 'yes_usd' : 'no_usd'])}\n- That's about **${Math.round(qt.price * 100)}¢ per $1 of protection**\n\nWant me to open the hedge ticket? You'll sign it in your wallet.`
  } else if (/recession|economy|macro/.test(q)) {
    const r = ev.find((e) => e.market.id.includes('RECSSN')) ?? ev[0]
    text = `Markets put a 2027 US recession at **${Math.round(r.market.prob_yes * 100)}%** — ${r.market.prob_yes < 0.34 ? 'roughly 1 in 4 or 5' : 'a real possibility'}.\n\nIf it happens, your portfolio would lose about **${fmt(r.portfolio_impact_yes_usd)}**. The biggest hits:\n${r.exposures.slice(0, 4).map((x) => `- **${x.symbol}**: ${fmt(x.impact_yes_usd)} — ${x.rationale}`).join('\n')}\n\nLong Treasuries (TLT) are the usual offset; they tend to rise when recession odds do.`
  } else if (/simulat|future|var|worst|bad case|90/.test(q)) {
    const s = simulateLocal(p.holdings, ev, { paths: 4000 })
    yield { type: 'tool', name: 'simulate_portfolio', input: { horizon_days: 90 }, result_preview: `VaR95 ${fmt(s.var95_usd)}` }
    await delay(200)
    text = `I ran **${s.paths.toLocaleString()} futures** over the next 90 days.\n\n- On average you end around **${fmt(s.expected_usd)}**\n- In a bad case (1 in 20) you'd be at **${fmt(s.percentiles.p5)}**, a loss of ${fmt(s.var95_usd)}\n- Chance of losing 10% or more: **${Math.round(s.prob_loss_10pct * 100)}%**\n\nThe events that drive the bad tail most: ${s.event_contributions.slice(0, 2).map((c) => `*${c.question}*`).join(' and ')}.`
  } else {
    const top = ev[0]
    const worst = [...ev].sort((a, b) => Math.min(a.portfolio_impact_yes_usd, a.portfolio_impact_no_usd) - Math.min(b.portfolio_impact_yes_usd, b.portfolio_impact_no_usd))[0]
    text = `Your biggest swing is **${top.market.question}** — markets give it **${Math.round(top.market.prob_yes * 100)}%**. Depending on how it resolves, your portfolio moves by about ${fmt(top.swing_usd)}.\n\nThe event that could *hurt* most is **${worst.market.question}** (${Math.round(worst.market.prob_yes * 100)}%): ${worst.headline}\n\n${worst.exposures.slice(0, 3).map((x) => `- **${x.symbol}** — ${x.rationale}`).join('\n')}\n\nAsk me to hedge it and I'll size a position you can sign on Solana.`
  }
  yield* stream(text)
  yield { type: 'done' }
}

async function* stream(text: string): AsyncGenerator<ChatEvent> {
  const parts = text.match(/\S+\s*/g) ?? [text]
  for (let i = 0; i < parts.length; i += 2) {
    await delay(22)
    yield { type: 'text', delta: parts.slice(i, i + 2).join('') }
  }
}

// --------------------------------------------------------------------------------------------- brief / attest

export async function brief(): Promise<Brief> {
  await delay(260)
  const ev = risks()
  const p = buildPortfolio(state().accounts, state().holdings)
  if (!ev.length) return { headline: 'Nothing on the radar yet.', bullets: [], generated_by: 'rules' }
  const top = ev[0]
  const fed = ev.find((e) => e.market.id.includes('fed'))
  const bullets = [
    `${top.market.question.replace(/\?$/, '')} is your biggest swing: about $${Math.round(top.swing_usd).toLocaleString()} either way.`,
    fed ? `Fed cut odds are ${Math.round(fed.market.prob_yes * 100)}% — a cut lifts your crypto most.` : null,
    `${p.holdings[0]?.symbol} is ${Math.round((p.holdings[0]?.weight ?? 0) * 100)}% of your money; it shows up in ${ev.filter((e) => e.exposures.some((x) => x.symbol === p.holdings[0]?.symbol)).length} of ${ev.length} events.`,
  ].filter(Boolean) as string[]
  return { headline: `${ev.length} events could move your $${Math.round(p.total_value_usd / 1000)}k this quarter.`, bullets, generated_by: 'rules' }
}

export async function attest(wallet?: string): Promise<Attestation> {
  const ev = risks()
  const p = buildPortfolio(state().accounts, state().holdings)
  const s = simulateLocal(p.holdings, ev, { paths: 4000 })
  const summary = {
    total_value_usd: Math.round(p.total_value_usd),
    var95_usd: Math.round(s.var95_usd),
    prob_loss_10pct: Math.round(s.prob_loss_10pct * 1000) / 1000,
    top_events: ev.slice(0, 3).map((e) => ({ id: e.market.id, p: e.market.prob_yes })),
    wallet: wallet ?? null,
    at: new Date().toISOString(),
  }
  const data = new TextEncoder().encode(JSON.stringify(summary))
  const digest = await crypto.subtle.digest('SHA-256', data)
  const hex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('')
  return {
    snapshot_hash: hex,
    memo: `sidereon:risk:v1 ${hex.slice(0, 32)} var95=${summary.var95_usd} n=${ev.length}`,
    summary,
    created_at: summary.at,
    cluster: 'devnet',
  }
}

export const KNOWN_SYMBOLS = Object.keys(KNOWN_ASSETS)
export { assetInfo }

export async function explore(q: { category?: string; sort?: string; limit?: number; offset?: number } = {}) {
  await delay(80)
  let list = [...FIXTURE_MARKETS]
  if (q.category) list = list.filter((m) => m.category === q.category)
  if (q.sort === 'movers') list.sort((a, b) => Math.abs(b.change_24h ?? 0) - Math.abs(a.change_24h ?? 0))
  else if (q.sort === 'ending') list.sort((a, b) => String(a.end_date ?? '9').localeCompare(String(b.end_date ?? '9')))
  else list.sort((a, b) => b.volume_24h_usd - a.volume_24h_usd)
  const off = q.offset ?? 0
  return { markets: list.slice(off, off + (q.limit ?? 24)), total: list.length }
}

export async function categories() {
  await delay(40)
  const keys = ['politics', 'economy', 'crypto', 'tech', 'geopolitics', 'sports', 'culture', 'other'] as const
  return keys.map((key) => ({
    key,
    label: key[0].toUpperCase() + key.slice(1),
    count: FIXTURE_MARKETS.filter((m) => (m.category ?? 'other') === key).length,
  }))
}

export async function portfolioHistory(range: '1D' | '1W' | '1M' | '1Y') {
  await delay(60)
  const p = await getPortfolio()
  const n = { '1D': 96, '1W': 168, '1M': 180, '1Y': 365 }[range]
  const span = { '1D': 86400, '1W': 7 * 86400, '1M': 30 * 86400, '1Y': 365 * 86400 }[range]
  const now = Math.floor(Date.now() / 1000)
  const vol = { '1D': 0.004, '1W': 0.01, '1M': 0.02, '1Y': 0.06 }[range]
  let seed = 7
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) - 0.5
  const pts: { t: number; value_usd: number }[] = []
  let v = p.total_value_usd
  for (let i = n; i >= 0; i--) {
    pts.unshift({ t: now - Math.round((span * (n - i)) / n), value_usd: Math.round(v * 100) / 100 })
    v = v * (1 + rnd() * vol * 0.6)
  }
  pts.sort((a, b) => a.t - b.t)
  pts[pts.length - 1].value_usd = p.total_value_usd
  return pts
}

// ------------------------------------------------------------------------------------------- connectors gallery

type ConnectorSpec = import('./types').ConnectorSpec

/** Static copy of GET /api/accounts/providers (backend connector specs) for offline / demo mode. */
const CONNECTOR_CATALOG: ConnectorSpec[] = [
  {
    "key": "trading212",
    "kind": "broker",
    "label": "Trading 212",
    "logo": null,
    "fields": [
      {
        "name": "api_key",
        "label": "API key",
        "type": "password",
        "secret": true,
        "help": "Settings > API (Beta) > Generate API key",
        "required": true
      },
      {
        "name": "api_secret",
        "label": "API secret",
        "type": "password",
        "secret": true,
        "help": "Shown once next to the key (keys created before 2025 have no secret: leave empty)",
        "required": false
      },
      {
        "name": "env",
        "label": "Account",
        "type": "select",
        "secret": false,
        "help": "Live (real money) or Practice; auto tries both",
        "required": false,
        "options": [
          "auto",
          "live",
          "demo"
        ]
      }
    ],
    "instructions": "In the Trading 212 app or web: Settings > API (Beta) > Generate API key. Enable only the read permissions 'Account data' and 'Portfolio' (no order placement needed), optionally restrict it to an IP address, then copy the key and the secret (the secret is shown once). Invest and ISA accounts are supported; CFD accounts have no public API. Free, no usage caps beyond Trading 212's per-endpoint rate limits.",
    "docs_url": "https://docs.trading212.com/api",
    "free": true
  },
  {
    "key": "ibkr",
    "kind": "broker",
    "label": "Interactive Brokers",
    "logo": null,
    "fields": [
      {
        "name": "token",
        "label": "Flex Web Service token",
        "type": "password",
        "secret": true,
        "help": "Settings > Account Settings > Reporting > Flex Web Service Configuration",
        "required": true
      },
      {
        "name": "query_id",
        "label": "Flex Query ID",
        "type": "text",
        "secret": false,
        "help": "The numeric id of your Activity Flex Query (Performance & Reports > Flex Queries)",
        "required": true,
        "placeholder": "123456"
      }
    ],
    "instructions": "Free, read-only access through IBKR's Flex Web Service (no trading permissions).\n1. In Client Portal open Performance & Reports > Flex Queries and create an Activity Flex Query.\n2. Add the sections 'Open Positions' (Options: Summary) and 'Cash Report'; set Format = XML and Period = Last Business Day. Save it and copy its Query ID.\n3. Open Settings > Account Settings > Reporting > Flex Web Service Configuration, enable the Flex Web Service and generate a token (choose a validity of up to 1 year; an IP restriction is optional).\n4. Paste the token and the Query ID here. The token can only download your reports: it cannot trade or move money. Positions refresh with each sync (IBKR statements are end-of-day).",
    "docs_url": "https://www.interactivebrokers.com/campus/ibkr-api-page/flex-web-service/",
    "free": true
  },
  {
    "key": "alpaca",
    "kind": "broker",
    "label": "Alpaca",
    "logo": null,
    "fields": [
      {
        "name": "api_key_id",
        "label": "API Key ID",
        "type": "text",
        "secret": false,
        "help": "Starts with AK (live) or PK (paper)",
        "required": true
      },
      {
        "name": "api_secret_key",
        "label": "API Secret Key",
        "type": "password",
        "secret": true,
        "help": "",
        "required": true
      },
      {
        "name": "env",
        "label": "Environment",
        "type": "select",
        "secret": false,
        "help": "'paper' for a paper-trading account",
        "required": true,
        "options": [
          "live",
          "paper"
        ],
        "default": "live"
      }
    ],
    "instructions": "Free with any Alpaca account (live or paper).\n1. Sign in at app.alpaca.markets and pick the live or paper account.\n2. On the dashboard's 'API Keys' panel click 'Generate New Keys' (regenerating invalidates old keys).\n3. Paste the Key ID and Secret here and choose the matching environment.\nSidereon only reads positions and cash. Alpaca keys can also place orders, so keep them private and regenerate them if you stop using Sidereon.",
    "docs_url": "https://docs.alpaca.markets/reference/getallopenpositions",
    "free": true
  },
  {
    "key": "tradier",
    "kind": "broker",
    "label": "Tradier",
    "logo": null,
    "fields": [
      {
        "name": "access_token",
        "label": "Access token",
        "type": "password",
        "secret": true,
        "help": "",
        "required": true
      },
      {
        "name": "env",
        "label": "Environment",
        "type": "select",
        "secret": false,
        "help": "'sandbox' for a Tradier developer sandbox token",
        "required": true,
        "options": [
          "live",
          "sandbox"
        ],
        "default": "live"
      }
    ],
    "instructions": "Free with a Tradier brokerage account.\n1. Sign in at dash.tradier.com and open Settings > API Access.\n2. Copy your Brokerage access token (or the sandbox token for a paper account).\n3. Paste it here and pick the matching environment.\nSidereon only reads balances and positions. Tradier tokens can also trade, so keep the token private and rotate it if you stop using Sidereon.",
    "docs_url": "https://docs.tradier.com/reference/brokerage-api-accounts-get-account-positions",
    "free": true
  },
  {
    "key": "etoro",
    "kind": "broker",
    "label": "eToro",
    "logo": null,
    "fields": [
      {
        "name": "public_api_key",
        "label": "Public API key",
        "type": "password",
        "secret": true,
        "help": "x-api-key",
        "required": true
      },
      {
        "name": "user_key",
        "label": "User key",
        "type": "password",
        "secret": true,
        "help": "x-user-key (shown only once)",
        "required": true
      },
      {
        "name": "env",
        "label": "Environment",
        "type": "select",
        "secret": false,
        "help": "",
        "required": true,
        "options": [
          "real",
          "demo"
        ],
        "default": "real"
      }
    ],
    "instructions": "Uses eToro's official Public API; keys are free to create in your own eToro account.\n1. On etoro.com open Settings > Trading > API Key Management and click 'Create New Key'.\n2. Name it, choose the environment (Real or Demo) and select Read permission only (no Write).\n3. Confirm with the SMS code, then copy the Public API Key and the User Key (the User Key is shown only once).\n4. Paste both here and pick the same environment. Long, unleveraged positions (stocks, ETFs, crypto) are imported; short or leveraged CFD positions are skipped and counted in the sync note.",
    "docs_url": "https://api-portal.etoro.com/",
    "free": true
  },
  {
    "key": "solana",
    "kind": "wallet",
    "label": "Solana wallet",
    "logo": null,
    "fields": [
      {
        "name": "addresses",
        "label": "Wallet addresses",
        "type": "textarea",
        "secret": false,
        "help": "One or more public addresses (Phantom, Solflare, Backpack, Ledger...), comma or newline separated",
        "required": true,
        "placeholder": "7xKX...q9Fz"
      }
    ],
    "instructions": "Paste your public wallet address(es); no keys or signatures are needed and nothing can be moved. Sidereon reads SOL, every SPL / Token-2022 token, native stake accounts and liquid staking tokens (jitoSOL, mSOL, bSOL, INF, JupSOL...). Tokens without a price or not verified by Jupiter and balances under $1 are hidden. Free: public Solana RPC (or your own free Helius key via HELIUS_API_KEY).",
    "docs_url": "https://solana.com/docs/rpc",
    "free": true
  },
  {
    "key": "evm",
    "kind": "wallet",
    "label": "EVM wallet",
    "logo": null,
    "fields": [
      {
        "name": "addresses",
        "label": "Wallet addresses",
        "type": "textarea",
        "secret": false,
        "help": "One or more public 0x addresses (comma or newline separated). Read-only: no keys or seed phrase.",
        "required": true,
        "placeholder": "0x…"
      }
    ],
    "instructions": "Paste the public address of each wallet (MetaMask, Rabby, Coinbase Wallet, Ledger…): 0x followed by 40 hex characters. Sidereon reads balances on Ethereum, Base, Arbitrum, Optimism and Polygon from public block explorers (Blockscout) and public RPC nodes. Never paste a private key or seed phrase. Tokens without a market price, scam-flagged tokens and dust under $1 are hidden.",
    "docs_url": "https://docs.blockscout.com/devs/apis/rest",
    "free": true
  },
  {
    "key": "bitcoin",
    "kind": "wallet",
    "label": "Bitcoin",
    "logo": null,
    "fields": [
      {
        "name": "addresses",
        "label": "Addresses or xpub",
        "type": "textarea",
        "secret": false,
        "help": "Bitcoin addresses (1…, 3…, bc1…) and/or account extended public keys (xpub/ypub/zpub), comma or newline separated. Public data only.",
        "required": true,
        "placeholder": "bc1q… or zpub…"
      }
    ],
    "instructions": "Paste one or more public Bitcoin addresses, or the account extended public key from your wallet (Ledger Live: Account > Edit account > Advanced; Trezor Suite: Account > Details > Show public key; Sparrow/Electrum: Wallet > Information). An xpub/ypub/zpub covers every address of the account (watch-only); it cannot spend. Balances come from mempool.space (free, no key). Never paste a seed phrase or private key (xprv).",
    "docs_url": "https://mempool.space/docs/api/rest",
    "free": true
  },
  {
    "key": "polymarket",
    "kind": "wallet",
    "label": "Polymarket",
    "logo": null,
    "fields": [
      {
        "name": "address",
        "label": "Wallet or proxy address",
        "type": "text",
        "secret": false,
        "help": "Your Polymarket deposit/proxy address (Profile > copy address), 0x followed by 40 hex characters",
        "required": true,
        "placeholder": "0x..."
      }
    ],
    "instructions": "Paste the public address shown on your Polymarket profile. Open prediction-market positions are imported from Polymarket's free public Data API and repriced from live odds. No keys needed.",
    "docs_url": "https://docs.polymarket.com",
    "free": true
  },
  {
    "key": "binance",
    "kind": "exchange",
    "label": "Binance",
    "logo": null,
    "fields": [
      {
        "name": "api_key",
        "label": "API key",
        "type": "password",
        "secret": true,
        "help": "Read-only API key",
        "required": true
      },
      {
        "name": "secret",
        "label": "API secret",
        "type": "password",
        "secret": true,
        "help": "Shown once when the key is created",
        "required": true
      }
    ],
    "instructions": "Binance > Profile > API Management > Create API > System generated. Keep only 'Enable Reading' ticked (leave Spot & Margin trading, Futures and Withdrawals off). Give the key READ permission only: no trading, no withdrawals, no transfers. Optionally restrict it to this server's IP. Keys are stored encrypted and never shown again. Spot and Funding wallets are read; Binance.US accounts are not supported by this connector.",
    "docs_url": "https://www.binance.com/en/support/faq/how-to-create-api-keys-on-binance-360002502072",
    "free": true
  },
  {
    "key": "coinbase",
    "kind": "exchange",
    "label": "Coinbase",
    "logo": null,
    "fields": [
      {
        "name": "api_key",
        "label": "API key name",
        "type": "text",
        "secret": true,
        "help": "Looks like organizations/<org-id>/apiKeys/<key-id>",
        "required": true,
        "placeholder": "organizations/…/apiKeys/…"
      },
      {
        "name": "secret",
        "label": "Private key",
        "type": "textarea",
        "secret": true,
        "help": "The full EC private key, including the BEGIN/END lines",
        "required": true,
        "placeholder": "-----BEGIN EC PRIVATE KEY-----"
      }
    ],
    "instructions": "Coinbase Developer Platform (portal.cdp.coinbase.com) > API keys > Create API key (Secret API key, ECDSA). Select your portfolio and give it 'View' permission only (no Trade, no Transfer). Paste the key name and the whole private key. Give the key READ permission only: no trading, no withdrawals, no transfers. Optionally restrict it to this server's IP. Keys are stored encrypted and never shown again.",
    "docs_url": "https://docs.cdp.coinbase.com/coinbase-app/authentication-authorization/api-key-authentication",
    "free": true
  },
  {
    "key": "kraken",
    "kind": "exchange",
    "label": "Kraken",
    "logo": null,
    "fields": [
      {
        "name": "api_key",
        "label": "API key",
        "type": "password",
        "secret": true,
        "help": "Read-only API key",
        "required": true
      },
      {
        "name": "secret",
        "label": "Private key",
        "type": "password",
        "secret": true,
        "help": "Kraken's private key",
        "required": true
      }
    ],
    "instructions": "Kraken > Settings > Connections & API > Create API key. Tick only 'Query Funds' (and optionally 'Query Open Orders & Trades'); leave deposits, withdrawals and trading unticked. Give the key READ permission only: no trading, no withdrawals, no transfers. Optionally restrict it to this server's IP. Keys are stored encrypted and never shown again. Staked and opt-in rewards balances are counted as the underlying coin.",
    "docs_url": "https://support.kraken.com/articles/360000919966-how-to-create-an-api-key",
    "free": true
  },
  {
    "key": "okx",
    "kind": "exchange",
    "label": "OKX",
    "logo": null,
    "fields": [
      {
        "name": "api_key",
        "label": "API key",
        "type": "password",
        "secret": true,
        "help": "Read-only API key",
        "required": true
      },
      {
        "name": "secret",
        "label": "API secret",
        "type": "password",
        "secret": true,
        "help": "Shown once when the key is created",
        "required": true
      },
      {
        "name": "password",
        "label": "Passphrase",
        "type": "password",
        "secret": true,
        "help": "The passphrase you set for the key",
        "required": true
      }
    ],
    "instructions": "OKX > Profile > API keys > Create API key (API trading). Set a passphrase and choose 'Read' permission only (not Trade, not Withdraw). Give the key READ permission only: no trading, no withdrawals, no transfers. Optionally restrict it to this server's IP. Keys are stored encrypted and never shown again. Trading and Funding accounts are read.",
    "docs_url": "https://www.okx.com/docs-v5/en/#overview-v5-api-key-creation",
    "free": true
  },
  {
    "key": "bybit",
    "kind": "exchange",
    "label": "Bybit",
    "logo": null,
    "fields": [
      {
        "name": "api_key",
        "label": "API key",
        "type": "password",
        "secret": true,
        "help": "Read-only API key",
        "required": true
      },
      {
        "name": "secret",
        "label": "API secret",
        "type": "password",
        "secret": true,
        "help": "Shown once when the key is created",
        "required": true
      }
    ],
    "instructions": "Bybit > Account > API > Create New Key > System-generated API keys > API Transaction. Choose 'Read-Only' permissions. Give the key READ permission only: no trading, no withdrawals, no transfers. Optionally restrict it to this server's IP. Keys are stored encrypted and never shown again. Unified Trading and Funding accounts are read.",
    "docs_url": "https://www.bybit.com/en/help-center/article/How-to-create-your-API-key",
    "free": true
  }
]

export async function providers(): Promise<ConnectorSpec[]> {
  await delay(120)
  return CONNECTOR_CATALOG
}

const MOCK_HOLDINGS: Partial<Record<Account['provider'], [string, number][]>> = {
  ibkr: [['VWRL', 120], ['NVDA', 18], ['QQQ', 9]],
  alpaca: [['AAPL', 14], ['TSLA', 6]],
  tradier: [['QQQ', 12], ['MSFT', 8]],
  etoro: [['NVDA', 10], ['BTC', 0.04]],
  binance: [['BTC', 0.12], ['SOL', 22], ['USDC', 900]],
  coinbase: [['BTC', 0.08], ['ETH', 1.4]],
  kraken: [['BTC', 0.05], ['ETH', 2.1]],
  okx: [['SOL', 30], ['USDC', 450]],
  bybit: [['BTC', 0.03], ['USDC', 1200]],
}

/**
 * Offline connect for the generic `credentials` shape: validates the catalog's required fields like the backend,
 * then adds plausible holdings. Credentials are only checked, never stored.
 */
export async function connectCatalog(req: ConnectRequest): Promise<Account> {
  const spec = CONNECTOR_CATALOG.find((c) => c.key === req.provider)
  if (!spec) return connect(req)
  const values = req.credentials ?? {}
  for (const f of spec.fields) {
    if (f.required && !(values[f.name] ?? '').trim()) throw new Error(`${spec.label} needs ${f.label}`)
  }
  if (spec.kind === 'wallet') {
    const field = spec.fields[0]?.name ?? 'address'
    const first = (values[field] ?? req.address ?? '').split(/[\s,;]+/).find(Boolean) ?? ''
    if (spec.key === 'bitcoin') {
      await delay(600)
      if (!/^(bc1|[13]|[xyz]pub)[0-9A-Za-z]{20,}$/.test(first)) throw new Error('That does not look like a Bitcoin address or xpub.')
      const acc = newAccount('bitcoin', req.label || 'Bitcoin wallet', first)
      return addAccount(acc, [makeHolding('BTC', 0.05 + (hash(first) % 90) / 100, acc)])
    }
    return connect({ provider: spec.key, address: first, label: req.label })
  }
  await delay(800)
  const secrets = spec.fields.filter((f) => f.secret).map((f) => (values[f.name] ?? '').trim())
  if (secrets.some((s) => s && s.length < 12)) throw new Error(`${spec.label} rejected the API key; check key, secret and that it has read permission`)
  const acc = newAccount(spec.key, req.label || spec.label)
  const rows = MOCK_HOLDINGS[spec.key] ?? [['AAPL', 10]]
  return addAccount(acc, rows.map(([sym, qty]) => makeHolding(sym, qty, acc)))
}

// ------------------------------------------------------------------------------------------------ platform v3
// Offline stand-ins for GET /plan, /autopilot/* and /notifications (docs/PLATFORM_V3.md "API contract"). Same
// shapes as the backend; numbers come from the demo Monte Carlo (lib/sim.ts), protection effects are estimated.

const AUTOPILOT_KEY = 'sidereon.autopilot.v2'
const RECESSION_ID = 'kalshi:KXRECSSNBER-27'

const metricsOf = (sim: Simulation): PlanMetrics => ({
  p50_usd: sim.percentiles.p50,
  p5_usd: sim.percentiles.p5,
  bad_case_usd: sim.percentiles.p5 - sim.start_value_usd,
  prob_loss_10pct: sim.prob_loss_10pct,
})

const defShort = (id: string) => EVENT_DEFS.find((d) => d.id === id)?.short ?? shortQ(FIXTURE_MARKETS.find((m) => m.id === id)?.question ?? id)
const kUsd = (v: number) => `${v < 0 ? '−' : ''}$${(Math.abs(v) / 1000).toFixed(1)}k`

/** A protection step: outcome tokens on the side that hurts. The tail gain is estimated from the event's tail share. */
function protectStep(e: EventRisk, base: Simulation, coverage: number, rank: number): PlanStep | null {
  let q: HedgeQuote
  try {
    q = quoteFor(e, coverage, 'outcome')
  } catch {
    return null
  }
  if (q.cost_usd <= 0 || q.payout_usd <= 0) return null
  const before = metricsOf(base)
  const badProb = q.side === 'yes' ? e.market.prob_yes : 1 - e.market.prob_yes
  const share = base.event_contributions.find((c) => c.market_id === e.market.id)?.cvar_share ?? 0.2
  const pTail = Math.min(0.95, badProb + share)
  const gain = Math.max(0, q.payout_usd * pTail - q.cost_usd)
  const after: PlanMetrics = {
    p50_usd: before.p50_usd - q.cost_usd + q.payout_usd * badProb * 0.5,
    p5_usd: before.p5_usd + gain,
    bad_case_usd: before.bad_case_usd + gain,
    prob_loss_10pct: before.prob_loss_10pct * Math.max(0.3, 1 - (gain / Math.max(1, -before.bad_case_usd)) * 1.5),
  }
  const symbols = e.exposures.slice(0, 3).map((x) => x.symbol)
  return {
    id: `protect:${e.market.id}`,
    rank,
    kind: 'protect',
    title: q.side === 'yes' ? `Cover ${defShort(e.market.id)}` : `Cover if no ${defShort(e.market.id).replace(/ (approved|happens)$/i, '')}`,
    caption: `HITS ${symbols.join(' · ')}`,
    image: e.market.image ?? null,
    category: e.market.category ?? null,
    prob: e.market.prob_yes,
    market_id: e.market.id,
    symbol: symbols[0] ?? null,
    symbols,
    before,
    after,
    gain_usd: after.bad_case_usd - before.bad_case_usd,
    cost_usd: q.cost_usd,
    payout_usd: q.payout_usd,
    quote: q,
    trade: null,
    venue: q.venue,
    cta: 'Review',
    why: `Pays ${kUsd(q.payout_usd)} if it happens`,
    theta: coverage,
    expected_cost_usd: Math.max(0, q.cost_usd - q.payout_usd * badProb),
  }
}

/** A rebalance step: trim the biggest risky position to 25% into USDC, simulated on the changed holdings. */
function rebalanceStep(holdings: Holding[], accounts: Account[], base: Simulation, horizon: number, rank: number): PlanStep | null {
  const p = buildPortfolio(accounts, holdings)
  const top = p.holdings.find((h) => h.asset_class !== 'cash' && h.asset_class !== 'stablecoin')
  if (!top || top.weight <= 0.28) return null
  const amount = (top.weight - 0.25) * p.total_value_usd
  const acc = { id: top.account_id, provider: top.source }
  const moved = holdings
    .map((h) => (h.id === top.id ? { ...h, quantity: h.quantity * (1 - amount / h.value_usd), value_usd: h.value_usd - amount } : h))
    .concat([{ ...makeHolding('USDC', amount, acc), id: `h_plan_usdc_${top.account_id}` }])
  const sim = simulateLocal(moved, buildEventRisks(moved), { horizon_days: horizon, paths: 6000 })
  const before = metricsOf(base)
  const after = metricsOf(sim)
  const label = accounts.find((a) => a.id === top.account_id)?.label ?? ''
  return {
    id: `rebalance:${top.symbol}`,
    rank,
    kind: 'rebalance',
    title: `Trim ${top.name} into USDC`,
    caption: `${label ? label.toUpperCase() + ' · ' : ''}${Math.round(top.weight * 100)}% → 25%`,
    image: null,
    category: null,
    prob: null,
    market_id: null,
    symbol: top.symbol,
    symbols: [top.symbol, 'USDC'],
    before,
    after,
    gain_usd: after.bad_case_usd - before.bad_case_usd,
    cost_usd: 0,
    payout_usd: null,
    quote: null,
    trade: { symbol: top.symbol, into: 'USDC', amount_usd: amount, from_weight: top.weight, to_weight: 0.25, account_label: label || null },
    venue: null,
    cta: 'Show me',
    why: `${top.symbol} is ${Math.round(top.weight * 100)}% of your money`,
    theta: (top.weight - 0.25) / top.weight,
    expected_cost_usd: 0,
  }
}

// The backend's NO-drift rule (services/opportunities.py): NO on mid-priced event markets 3 weeks to 4 months out,
// planned at half the out-of-sample edge (+7% per $1), at most 2% of the portfolio, 2% of liquidity, half the cash.
const DRIFT_EDGE = 0.07
const DRIFT_PRICE = [0.35, 0.65] as const
const DRIFT_DAYS = [21, 120] as const
const DRIFT_SKIP = new Set(['crypto', 'sports'])

/** Value bets for the offline plan: the drift deals the backend's plan would test. */
function betSteps(holdings: Holding[], base: Simulation, rank: number): PlanStep[] {
  const total = base.start_value_usd
  let cash = holdings.filter((h) => h.asset_class === 'cash' || h.asset_class === 'stablecoin').reduce((t, h) => t + h.value_usd, 0) * 0.5
  const before = metricsOf(base)
  const out: PlanStep[] = []
  const picks = FIXTURE_MARKETS.filter((m) => {
    const days = m.end_date ? (Date.parse(m.end_date) - Date.now()) / 86_400_000 : -1
    return (
      (m.venue === 'polymarket' || m.venue === 'kalshi') &&
      days >= DRIFT_DAYS[0] && days <= DRIFT_DAYS[1] &&
      m.prob_yes >= DRIFT_PRICE[0] && m.prob_yes <= DRIFT_PRICE[1] &&
      (m.liquidity_usd ?? 0) >= 10_000 && (m.spread ?? 1) <= 0.04 &&
      !DRIFT_SKIP.has((m.category ?? '').toLowerCase())
    )
  }).sort((a, b) => (b.liquidity_usd ?? 0) - (a.liquidity_usd ?? 0))
  for (const m of picks.slice(0, 2)) {
    const ask = Math.min(0.99, 1 - m.prob_yes + (m.spread ?? 0) / 2)
    const fair = Math.min(0.99, ask * (1 + DRIFT_EDGE))
    const stake = Math.min(0.02 * total, 0.02 * (m.liquidity_usd ?? 0), cash)
    if (stake < 5) break
    const shares = Math.floor((stake / ask) * 100) / 100
    const cost = Math.round(shares * ask * 100) / 100
    cash -= cost
    const expected = shares * fair - cost
    // it is a bet: when it loses, the cost is gone, so the bad case takes part of it
    const worse = cost * (1 - fair) * 0.6
    const after: PlanMetrics = {
      p50_usd: before.p50_usd + expected,
      p5_usd: before.p5_usd - worse,
      bad_case_usd: before.bad_case_usd - worse,
      prob_loss_10pct: before.prob_loss_10pct,
    }
    const short = defShort(m.id)
    out.push({
      id: `bet:${m.id}:no`,
      rank: rank + out.length,
      kind: 'bet',
      title: `NO on ${short}`,
      caption: `${Math.round(fair * 100)}% FAIR · ${Math.round(ask * 100)}C PRICE`,
      image: m.image ?? null,
      category: m.category ?? null,
      prob: m.prob_yes,
      market_id: m.id,
      symbol: null,
      symbols: [],
      before,
      after,
      gain_usd: after.bad_case_usd - before.bad_case_usd,
      cost_usd: cost,
      payout_usd: shares,
      quote: {
        instrument: 'outcome', market_id: m.id, question: m.question, side: 'no', venue: m.venue, shares, price: ask,
        cost_usd: cost, payout_usd: shares, protected_loss_usd: 0, coverage: 0,
        unhedged: { yes_usd: 0, no_usd: 0 }, hedged: { yes_usd: -cost, no_usd: shares - cost },
        executable_on_solana: !!m.solana?.tradable,
        note: `Buy ${shares.toFixed(0)} NO shares at ${Math.round(ask * 100)}c: pays ${kUsd(shares)} if it does not happen.`,
      },
      trade: null,
      venue: m.venue,
      cta: 'Review',
      why: `Adds about $${Math.round(expected).toLocaleString('en-US')} on average`,
      theta: null,
      expected_cost_usd: -expected,
      expected_gain_usd: expected,
    })
  }
  return out
}

export async function plan(q: { horizon_days?: number; coverage?: number } = {}): Promise<PlanResponse> {
  await delay(180)
  const horizon = q.horizon_days ?? 90
  const coverage = q.coverage ?? 0.5
  const s = state()
  const ev = risks()
  const base = simulateLocal(s.holdings, ev, { horizon_days: horizon, paths: 6000 })
  const baseline = metricsOf(base)
  const worst = [...ev].sort(
    (a, b) => Math.min(a.portfolio_impact_yes_usd, a.portfolio_impact_no_usd) - Math.min(b.portfolio_impact_yes_usd, b.portfolio_impact_no_usd),
  )
  const steps: PlanStep[] = []
  for (const e of worst.slice(0, 2)) {
    const st = protectStep(e, base, coverage, steps.length + 1)
    if (st && st.gain_usd > 0) steps.push(st)
  }
  const rb = s.holdings.length ? rebalanceStep(s.holdings, s.accounts, base, horizon, steps.length + 1) : null
  if (rb && rb.gain_usd > 0) steps.push(rb)
  steps.sort((a, b) => b.gain_usd - a.gain_usd).forEach((st, i) => (st.rank = i + 1))
  steps.push(...betSteps(s.holdings, base, steps.length + 1))
  const expectedGain = steps.reduce((t, st) => t + (st.expected_gain_usd ?? 0), 0)
  // the steps overlap in the bad tail: together they gain a bit less than the sum
  const gain = steps.reduce((t, st) => t + st.gain_usd, 0) * 0.9
  const cost = steps.reduce((t, st) => t + st.cost_usd, 0)
  const payout = steps.reduce((t, st) => t + (st.payout_usd ?? 0), 0)
  const with_plan: PlanMetrics = {
    p50_usd: baseline.p50_usd - cost * 0.5 + expectedGain,
    p5_usd: baseline.p5_usd + gain,
    bad_case_usd: baseline.bad_case_usd + gain,
    prob_loss_10pct: Math.min(baseline.prob_loss_10pct, ...steps.map((st) => st.after.prob_loss_10pct)) * (steps.length > 1 ? 0.8 : 1),
  }
  // the stack: today, then one step at a time (each step's share of the plan's gain, in rank order)
  const stack: PlanStackItem[] = [{ step_id: null, label: 'Today', cumulative_ce_gain_usd: 0, cumulative_bad_case_usd: baseline.bad_case_usd }]
  let cumBad = baseline.bad_case_usd
  let cumCe = 0
  for (const st of steps) {
    const marginalBad = st.gain_usd * 0.9
    // certainty-equivalent value: the tail gain a cautious investor puts on it, minus what it costs on average
    const marginalCe = Math.max(5, marginalBad * 0.12 - (st.expected_cost_usd ?? 0) * 0.1)
    cumBad += marginalBad
    cumCe += marginalCe
    st.marginal_ce_gain_usd = marginalCe
    st.stack_ce_gain_usd = cumCe
    st.stack_bad_case_usd = cumBad
    stack.push({ step_id: st.id, label: st.title, cumulative_ce_gain_usd: cumCe, cumulative_bad_case_usd: cumBad })
  }
  const urgent = steps.find((st) => st.kind === 'protect' && st.market_id && ev.find((e) => e.market.id === st.market_id)?.materiality?.tier === 'act')
  const verdict: 'act' | 'fine' = urgent ? 'act' : 'fine'
  const n = steps.length
  const headline = urgent
    ? `${urgent.title} is the best deal today`
    : n
      ? `${n} deal${n === 1 ? '' : 's'}: +${kUsd(Math.max(0, gain))} bad case${expectedGain >= 1 ? `, +$${Math.round(expectedGain).toLocaleString('en-US')} on average` : ''}`
      : 'Your mix beats every deal today'
  const top3 = worst.slice(0, 3).reduce((t, e) => t + Math.abs(Math.min(e.portfolio_impact_yes_usd, e.portfolio_impact_no_usd)), 0)
  const protectedLoss = steps.reduce((t, st) => t + (st.quote?.protected_loss_usd ?? 0), 0)
  const upside = base.percentiles.p95 - base.start_value_usd
  return {
    horizon_days: horizon,
    start_value_usd: base.start_value_usd,
    baseline,
    with_plan,
    gain_usd: gain,
    cost_usd: cost,
    payout_usd: payout,
    coverage_now: 0,
    coverage_with_plan: top3 > 0 ? Math.min(1, protectedLoss / top3) : 0,
    upside_kept: upside > 0 ? Math.max(0, Math.min(1, 1 - cost / upside)) : 1,
    steps,
    generated_at: new Date().toISOString(),
    verdict,
    headline,
    stack,
    expected_gain_usd: expectedGain,
  }
}

// -------------------------------------------------------------------------------------------- autopilot (mock)

interface AutopilotState {
  rules: AutopilotRule[]
  notifications: AppNotification[]
}

function apSave(s: AutopilotState) {
  try {
    localStorage.setItem(AUTOPILOT_KEY, JSON.stringify(s))
  } catch {
    /* ignore */
  }
}

function apLoad(): AutopilotState {
  try {
    const raw = localStorage.getItem(AUTOPILOT_KEY)
    if (raw) return JSON.parse(raw) as AutopilotState
  } catch {
    /* ignore */
  }
  const now = new Date().toISOString()
  // Sidereon's own rules: the Watch events, at the level where they start to matter
  const watched = risks()
    .filter((e) => e.materiality?.tier === 'watch' && e.materiality.watch_level != null)
    .sort((a, b) => (b.materiality?.loss_share ?? 0) - (a.materiality?.loss_share ?? 0))
    .slice(0, 2)
  const auto: AutopilotRuleInput[] = watched.length
    ? watched.map((e): AutopilotRuleInput => {
        const level = e.materiality!.watch_level!
        return {
          trigger: { type: level >= e.market.prob_yes ? 'odds_above' : 'odds_below', market_id: e.market.id, threshold: level },
          actions: ['prepare_protection', 'notify'],
        }
      })
    : [{ trigger: { type: 'odds_above', market_id: RECESSION_ID, threshold: 0.4 }, actions: ['prepare_protection', 'notify'] }]
  const inputs: AutopilotRuleInput[] = [
    ...auto,
    { trigger: { type: 'schedule', every: 'week', weekday: 1, hour: 8 }, actions: ['notify'] },
    { trigger: { type: 'bad_case_below', usd: -25000, horizon_days: 90 }, actions: ['notify'] },
  ]
  const rules = inputs.map((r, i) => decorate({ ...blankRule(r, now), source: i < auto.length ? 'auto' : 'user' }))
  const weekly = rules[auto.length]
  // the seeded check-up notification below stands for this week's slot: the first run must not fire it again
  weekly.last_checked_at = now
  weekly.last_fired_at = now
  const seed: AutopilotState = {
    rules,
    notifications: [
      {
        id: uid(),
        kind: 'checkup',
        rule_id: weekly.id,
        title: 'Weekly check-up is ready',
        caption: 'YOUR PLAN · TAP TO REVIEW',
        image: null,
        created_at: now,
        read: false,
        action: { type: 'open_plan', label: 'Open' },
      },
    ],
  }
  apSave(seed)
  return seed
}

function blankRule(input: AutopilotRuleInput, now: string): AutopilotRule {
  return {
    id: uid(),
    enabled: input.enabled ?? true,
    trigger: input.trigger,
    actions: input.actions,
    label: '',
    action_label: '',
    status: '',
    icon: 'bell-ringing',
    image: null,
    created_at: now,
    last_checked_at: null,
    last_fired_at: null,
    source: 'user',
  }
}

const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']

function nextRun(t: Extract<RuleTrigger, { type: 'schedule' }>, from = new Date()): Date {
  const d = new Date(from)
  d.setHours(t.hour, 0, 0, 0)
  if (t.every === 'week') {
    let add = ((t.weekday ?? 1) - d.getDay() + 7) % 7
    if (add === 0 && d <= from) add = 7
    d.setDate(d.getDate() + add)
  } else if (d <= from) d.setDate(d.getDate() + 1)
  return d
}

const marketProb = (id: string): number | null => FIXTURE_MARKETS.find((m) => m.id === id)?.prob_yes ?? null

/** The bad case (p5 - start) a bad_case_below rule watches, on a small fast run. */
function currentBadCase(horizon: number): number | null {
  const s = state()
  if (!s.holdings.length) return null
  const sim = simulateLocal(s.holdings, risks(), { horizon_days: horizon, paths: 3000 })
  return sim.percentiles.p5 - sim.start_value_usd
}

/** label, action_label, status, icon and image from the trigger (the backend fills the same fields). */
function decorate(r: AutopilotRule): AutopilotRule {
  const t = r.trigger
  let label: string
  let status: string
  let icon = 'bell-ringing'
  let image: string | null = null
  if (t.type === 'odds_above' || t.type === 'odds_below') {
    label = `${t.market_title ?? defShort(t.market_id)} ${t.type === 'odds_above' ? '>' : '<'} ${Math.round(t.threshold * 100)}%`
    const p = marketProb(t.market_id)
    status = p == null ? '—' : `NOW ${Math.round(p * 100)}%`
    image = FIXTURE_MARKETS.find((m) => m.id === t.market_id)?.image ?? null
  } else if (t.type === 'odds_move') {
    label = `${t.market_title ?? defShort(t.market_id)} moves ${t.points} pts`
    const p = marketProb(t.market_id)
    status = p == null ? '—' : `NOW ${Math.round(p * 100)}%`
    icon = 'trend-down'
  } else if (t.type === 'bad_case_below') {
    label = `Bad case worse than ${kUsd(t.usd)}`
    const b = currentBadCase(t.horizon_days)
    status = b == null ? '—' : kUsd(b).toUpperCase()
    icon = 'shield-warning'
  } else {
    const hh = String(t.hour).padStart(2, '0')
    label = t.every === 'week' ? `Every ${WEEKDAYS[t.weekday ?? 1]} ${hh}:00` : `Every day ${hh}:00`
    status = nextRun(t).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }).replace(',', '').toUpperCase()
    icon = 'calendar-check'
  }
  const action_label =
    t.type === 'schedule'
      ? t.every === 'week'
        ? 'WEEKLY CHECK-UP'
        : 'DAILY CHECK-UP'
      : r.actions.map((a) => (a === 'prepare_protection' ? 'PREPARE COVER' : 'NOTIFY')).join(' · ') || 'NOTIFY'
  return { ...r, label, action_label, status, icon, image }
}

export async function listRules(): Promise<AutopilotRule[]> {
  await delay(80)
  return apLoad().rules.map(decorate)
}

export async function createRule(input: AutopilotRuleInput): Promise<AutopilotRule> {
  await delay(120)
  const s = apLoad()
  const rule = decorate(blankRule(input, new Date().toISOString()))
  s.rules.push(rule)
  apSave(s)
  return rule
}

export async function updateRule(id: string, patch: Partial<AutopilotRuleInput>): Promise<AutopilotRule> {
  await delay(80)
  const s = apLoad()
  const i = s.rules.findIndex((r) => r.id === id)
  if (i < 0) throw new Error('Rule not found.')
  s.rules[i] = decorate({ ...s.rules[i], ...patch })
  apSave(s)
  return s.rules[i]
}

export async function deleteRule(id: string): Promise<{ ok: true }> {
  await delay(80)
  const s = apLoad()
  s.rules = s.rules.filter((r) => r.id !== id)
  apSave(s)
  return { ok: true }
}

const DAY = 86_400_000

/** Evaluate every enabled rule now. A condition rule fires at most once a day; a schedule once per due slot. */
export async function runAutopilot(): Promise<AutopilotRunResult> {
  await delay(150)
  const s = apLoad()
  const now = new Date()
  const iso = now.toISOString()
  const fired: AppNotification[] = []
  for (const r of s.rules) {
    if (!r.enabled) continue
    const t = r.trigger
    const cooled = now.getTime() - (r.last_fired_at ? Date.parse(r.last_fired_at) : 0) > DAY
    let hit = false
    let title = ''
    let caption = ''
    let marketId: string | null = null
    if (t.type === 'odds_above' || t.type === 'odds_below' || t.type === 'odds_move') {
      const p = marketProb(t.market_id)
      marketId = t.market_id
      if (t.type === 'odds_move') {
        const ch = FIXTURE_MARKETS.find((m) => m.id === t.market_id)?.change_24h ?? 0
        hit = Math.abs(ch) >= t.points && cooled
        caption = `MOVED ${ch > 0 ? '+' : ''}${ch.toFixed(0)} PTS`
      } else {
        hit = p != null && (t.type === 'odds_above' ? p > t.threshold : p < t.threshold) && cooled
        caption = `PASSED YOUR ${Math.round(t.threshold * 100)}% LINE`
      }
      title = `${defShort(t.market_id)} at ${p == null ? '—' : Math.round(p * 100)}%`
    } else if (t.type === 'bad_case_below') {
      const b = currentBadCase(t.horizon_days)
      hit = b != null && b < t.usd && cooled
      title = `Bad case now ${b == null ? '—' : kUsd(b)}`
      caption = 'OPEN YOUR PLAN FOR A FIX'
    } else {
      const prev = r.last_checked_at ? new Date(r.last_checked_at) : new Date(now.getTime() - 8 * DAY)
      hit = nextRun(t, prev) <= now
      title = 'Weekly check-up is ready'
      caption = 'YOUR PLAN · TAP TO REVIEW'
    }
    r.last_checked_at = iso
    if (!hit) continue
    r.last_fired_at = iso
    const prepare = r.actions.includes('prepare_protection') && marketId != null
    fired.push({
      id: uid(),
      kind: prepare ? 'prepared' : t.type === 'schedule' ? 'checkup' : 'trigger',
      rule_id: r.id,
      title: prepare ? `${defShort(marketId!)} cover is ready` : title,
      caption,
      image: null,
      created_at: iso,
      read: false,
      action: prepare
        ? { type: 'open_step', step_id: `protect:${marketId}`, market_id: marketId, label: 'Review' }
        : marketId
          ? { type: 'open_market', market_id: marketId, label: 'Open' }
          : { type: 'open_plan', label: 'Open' },
    })
  }
  s.notifications = [...fired, ...s.notifications].slice(0, 50)
  s.rules = s.rules.map(decorate)
  apSave(s)
  return { checked_at: iso, checked: s.rules.filter((r) => r.enabled).length, fired }
}

export async function notifications(): Promise<AppNotification[]> {
  await delay(60)
  return apLoad().notifications
}

export async function markNotificationsRead(ids?: string[]): Promise<{ ok: true }> {
  await delay(40)
  const s = apLoad()
  s.notifications = s.notifications.map((n) => (!ids || ids.includes(n.id) ? { ...n, read: true } : n))
  apSave(s)
  return { ok: true }
}

// ---------------------------------------------------------------------------------------- monitor (v3:intel)

/** Yesterday's odds for a few demo events (pts moved) and the news behind each move. */
const ODDS_MOVES: { id: string; pts: number; why: string; sources: { title: string; url: string; domain: string }[] }[] = [
  {
    id: RECESSION_ID,
    pts: 2,
    why: 'Weaker jobs report nudged recession odds up',
    sources: [
      { title: 'Payrolls miss forecasts for a second month', url: 'https://www.reuters.com/markets/us/', domain: 'reuters.com' },
      { title: 'Recession odds tick up after jobs data', url: 'https://www.bloomberg.com/markets', domain: 'bloomberg.com' },
    ],
  },
  {
    id: 'polymarket:sol-spot-etf-approved-march',
    pts: -3,
    why: 'SEC asked issuers for another round of edits',
    sources: [{ title: 'SEC sends fresh comments on Solana ETF filings', url: 'https://www.coindesk.com/policy/', domain: 'coindesk.com' }],
  },
]

const snapshot = (sim: Simulation) => ({
  expected_usd: sim.expected_usd,
  bad_case_usd: sim.percentiles.p5 - sim.start_value_usd,
  prob_dip_20: sim.prob_drawdown_20 ?? 0,
  prob_recover: sim.prob_gain,
})

/** GET /monitor/changes offline: today's forecast vs yesterday's odds and prices, and the few things that moved it. */
export async function monitorChanges(q: { horizon_days?: number } = {}): Promise<MonitorChanges> {
  await delay(140)
  const horizon = q.horizon_days ?? 90
  const s = state()
  const ev = risks()
  const today = simulateLocal(s.holdings, ev, { horizon_days: horizon, paths: 6000 })
  const drivers: ChangeDriver[] = []
  const yesterdayOdds: Record<string, number> = {}
  for (const m of ODDS_MOVES) {
    const e = ev.find((x) => x.market.id === m.id)
    if (!e) continue
    yesterdayOdds[m.id] = Math.min(0.99, Math.max(0.01, e.market.prob_yes - m.pts / 100))
    // value of YES minus value of NO, times the move
    const effect = ((e.portfolio_impact_yes_usd - e.portfolio_impact_no_usd) * m.pts) / 100
    drivers.push({ kind: 'odds', label: `${defShort(m.id)} ${m.pts > 0 ? '+' : ''}${m.pts} pts`, market_id: m.id, effect_usd: effect, why: m.why, sources: m.sources })
  }
  const movers = s.holdings
    .map((h) => ({ h, usd: h.value_usd * (1 - 1 / (1 + (h.change_24h_pct ?? 0) / 100)) }))
    .filter((x) => Math.abs(x.usd) >= 1)
    .sort((a, b) => Math.abs(b.usd) - Math.abs(a.usd))
  const mover = movers[0]
  if (mover) {
    const ch = mover.h.change_24h_pct ?? 0
    drivers.push({ kind: 'price', label: `${mover.h.symbol} ${ch >= 0 ? '+' : '−'}${Math.abs(ch).toFixed(1)}%`, symbol: mover.h.symbol, effect_usd: mover.usd })
  }
  drivers.sort((a, b) => Math.abs(b.effect_usd) - Math.abs(a.effect_usd))
  const yesterdayHoldings = s.holdings.map((h) => {
    const r = 1 + (h.change_24h_pct ?? 0) / 100
    return r > 0 ? { ...h, value_usd: h.value_usd / r } : h
  })
  const yesterday = simulateLocal(yesterdayHoldings, buildEventRisks(yesterdayHoldings), { horizon_days: horizon, paths: 6000, prob_overrides: yesterdayOdds })
  const now = snapshot(today)
  const before = snapshot(yesterday)
  const delta = now.bad_case_usd - before.bad_case_usd
  const tier = ev.some((e) => e.materiality?.tier === 'act') ? 'act' : 'quiet'
  const moved = Math.abs(delta) >= 1 ? `bad case $${Math.round(Math.abs(delta)).toLocaleString('en-US')} ${delta >= 0 ? 'better' : 'worse'}` : 'little moved'
  return {
    as_of: new Date().toISOString(),
    horizon_days: horizon,
    forecast: now,
    yesterday: before,
    drivers: drivers.slice(0, 3),
    headline: tier === 'act' ? `One thing to look at · ${moved}` : `${moved.charAt(0).toUpperCase()}${moved.slice(1)} since yesterday`,
    tier,
  }
}

// -------------------------------------------------------------------------------------------- for you (mock)
// Offline stand-in for services/profile.py: the same size -> risk style rule, upside from the demo events.

const SOL_APY = 0.075
const CAT_KEYS: CategoryKey[] = ['politics', 'economy', 'crypto', 'tech', 'geopolitics', 'sports', 'culture', 'other']
const catKey = (c?: string | null): CategoryKey => {
  const k = (c ?? '').toLowerCase()
  if (CAT_KEYS.includes(k as CategoryKey)) return k as CategoryKey
  if (/rate|econom|earn|recession/.test(k)) return 'economy'
  if (/chip|tech|ai/.test(k)) return 'tech'
  return /crypto/.test(k) ? 'crypto' : 'other'
}
const compactK = (v: number) => (v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `$${(v / 1e3).toFixed(v >= 1e4 ? 0 : 1)}k` : `$${Math.round(v)}`)

function profileOf(holdings: Holding[]): PortfolioProfile {
  const total = holdings.reduce((t, h) => t + h.value_usd, 0)
  const share = (f: (h: Holding) => boolean) => (total > 0 ? holdings.filter(f).reduce((t, h) => t + h.value_usd, 0) / total : 0)
  const shares = {
    stocks: share((h) => h.asset_class === 'equity' || h.asset_class === 'etf'),
    crypto: share((h) => h.asset_class === 'crypto'),
    predictions: share((h) => h.asset_class === 'prediction'),
    cash: share((h) => h.asset_class === 'cash' || h.asset_class === 'stablecoin'),
    other: share((h) => h.asset_class === 'other'),
  }
  const gamma = Math.min(5.5, Math.max(1.5, 2 + Math.log10(Math.max(1, total) / 1000)))
  const style = gamma < 2.75 ? 'growth' : gamma < 4.25 ? 'balanced' : 'protect'
  const top = (Object.entries(shares) as [keyof typeof shares, number][]).sort((a, b) => b[1] - a[1])[0]
  const mix = top && top[1] >= 0.6 && top[0] !== 'other' ? top[0] : 'mixed'
  const styleWord = style === 'growth' ? 'Growth' : style === 'balanced' ? 'Balanced' : 'Protect'
  const why = style === 'growth' ? 'Small portfolio: room to aim for gains' : style === 'balanced' ? 'Mid-size: gains and protection, both' : 'Large portfolio: protection comes first'
  return {
    total_value_usd: total,
    size_tier: total < 5e3 ? 'starter' : total < 5e4 ? 'growing' : total < 5e5 ? 'established' : 'large',
    mix,
    style,
    gamma,
    stake_cap_share: 0.08 / gamma,
    shares,
    on_solana_share: share((h) => h.source === 'solana'),
    label: `${styleWord} · ${compactK(total)} · ${mix === 'mixed' ? 'a mix' : `mostly ${mix}`}`,
    why,
    focus: [],
  }
}

export async function profile(): Promise<PortfolioProfile> {
  return (await forYou()).profile
}

function upsideIdeas(prof: PortfolioProfile, ev: EventRisk[]): UpsideIdea[] {
  return ev
    .map((e) => {
      const side: 'yes' | 'no' = e.portfolio_impact_yes_usd >= e.portfolio_impact_no_usd ? 'yes' : 'no'
      const gain = Math.max(e.portfolio_impact_yes_usd, e.portfolio_impact_no_usd)
      const prob = side === 'yes' ? e.market.prob_yes : 1 - e.market.prob_yes
      return { e, gain, side, prob }
    })
    .filter((x) => x.gain > 0 && x.prob > 0.03)
    .sort((a, b) => b.prob * b.gain - a.prob * a.gain)
    .slice(0, 4)
    .map(({ e, gain, side, prob }) => {
      const price = Math.min(0.99, prob + (e.market.spread ?? 0.01) / 2)
      const stake = Math.min(250, Math.max(5, Math.round(prof.stake_cap_share * prof.total_value_usd)))
      const shares = stake / price
      const tradable = prof.style !== 'protect' && !!e.market.solana?.tradable
      return {
        market_id: e.market.id,
        question: e.market.question,
        short: side === 'yes' ? shortQ(e.market.question).slice(0, 30) : `No ${shortQ(e.market.question).slice(0, 27)}`,
        image: e.market.image ?? null,
        venue: e.market.venue,
        category: catKey(e.market.category),
        end_date: e.market.end_date ?? null,
        side,
        prob,
        gain_usd: gain,
        symbols: e.exposures.slice(0, 3).map((x) => x.symbol),
        logos: e.exposures.slice(0, 3).map(() => null),
        boost: tradable
          ? {
              side,
              price,
              stake_usd: stake,
              shares,
              payout_usd: shares,
              multiple: shares / stake,
              expected_cost_usd: Math.max(0, stake - prob * shares),
              executable_on_solana: true,
              action_path: `/api/actions/protect/${encodeURIComponent(e.market.id)}?side=${side}&amount=${stake}`,
            }
          : null,
      }
    })
}

function predictionBook(holdings: Holding[]): PredictionBook | null {
  const markets = new Map(FIXTURE_MARKETS.map((m) => [m.id, m]))
  const positions: BookPosition[] = holdings
    .filter((h) => h.asset_class === 'prediction')
    .map((h) => {
      const m = h.market_id ? markets.get(h.market_id) : undefined
      const yes = !/·\s*NO$/i.test(h.symbol)
      const chance = m ? (yes ? m.prob_yes : 1 - m.prob_yes) : h.price_usd
      const fair = Math.min(0.99, Math.max(0.01, chance + ((hash(h.id) % 7) - 3) / 100))
      const bid = chance - (m?.spread ?? 0.01) / 2
      const read: BookPosition['read'] = fair > bid + 0.02 ? 'hold' : fair < bid - 0.02 ? 'sell' : 'even'
      return {
        holding_id: h.id,
        market_id: h.market_id ?? null,
        question: m?.question ?? h.name,
        image: m?.image ?? null,
        outcome: yes ? 'YES' : 'NO',
        shares: h.quantity,
        value_usd: h.value_usd,
        price: h.price_usd,
        payout_usd: h.quantity,
        profit_if_right_usd: h.quantity - h.value_usd,
        chance,
        fair_chance: fair,
        expected_usd: fair * h.quantity,
        ends_in_days: m?.end_date ? Math.max(0, Math.round((Date.parse(m.end_date) - Date.now()) / 86400000)) : null,
        category: catKey(m?.category),
        read,
        read_line: read === 'hold' ? 'Worth more than the bid' : read === 'sell' ? 'Bid pays more than it’s worth' : 'Fair price: no edge either way',
      }
    })
    .sort((a, b) => b.value_usd - a.value_usd)
  if (!positions.length) return null
  const sum = (xs: BookPosition[], f: (x: BookPosition) => number) => xs.reduce((t, x) => t + f(x), 0)
  const soon = positions.filter((x) => x.ends_in_days != null && x.ends_in_days <= 7)
  return {
    positions,
    value_usd: sum(positions, (x) => x.value_usd),
    max_payout_usd: sum(positions, (x) => x.payout_usd),
    expected_usd: sum(positions, (x) => x.expected_usd),
    settling_7d: soon.length,
    settling_7d_usd: sum(soon, (x) => x.value_usd),
    top_category: positions[0].category ?? null,
    top_category_share: 0,
    headline: `${positions.length} open bets`,
  }
}

export async function forYou(): Promise<ForYou> {
  await delay(160)
  const s = state()
  const prof = profileOf(s.holdings)
  const ev = risks()
  const upside = upsideIdeas(prof, ev)
  const book = predictionBook(s.holdings)
  const idle: IdleMoney[] = s.holdings
    .filter((h) => h.symbol === 'SOL' && h.source === 'solana' && h.value_usd >= 50)
    .map((h) => {
      const amount = Math.max(0, h.quantity - 0.05)
      const yearly = amount * h.price_usd * SOL_APY
      return {
        holding_id: h.id,
        symbol: 'SOL',
        value_usd: h.value_usd,
        kind: 'stake_sol' as const,
        apy: SOL_APY,
        yearly_usd: yearly,
        line: `Idle SOL could earn ~$${Math.round(yearly).toLocaleString('en-US')}/yr staked`,
        amount,
        output_symbol: 'JupSOL',
        wallet: s.accounts.find((a) => a.id === h.account_id)?.address ?? null,
      }
    })
  const base = s.holdings.length ? simulateLocal(s.holdings, ev, { horizon_days: 90, paths: 4000 }) : null
  const has: Record<FocusKey, boolean> = {
    upside: upside.length > 0,
    protect: ev.some((e) => Math.min(e.portfolio_impact_yes_usd, e.portfolio_impact_no_usd) < 0),
    book: !!book,
    idle: idle.length > 0,
  }
  const order: FocusKey[] =
    prof.mix === 'predictions'
      ? ['book', 'upside', 'idle', 'protect']
      : prof.style === 'growth'
        ? ['upside', 'idle', 'book', 'protect']
        : prof.style === 'balanced'
          ? ['upside', 'protect', 'book', 'idle']
          : ['protect', 'book', 'upside', 'idle']
  return {
    profile: { ...prof, focus: order.filter((k) => has[k]) },
    headline: prof.style === 'growth' ? 'Where your money could grow' : prof.style === 'protect' ? 'Protection first' : 'Upside and protection',
    upside,
    book,
    idle,
    good_case_usd: base ? base.percentiles.p90 - base.start_value_usd : null,
    bad_case_usd: base ? base.start_value_usd - base.percentiles.p5 : null,
  }
}

export async function stakeTx(req: StakeRequest): Promise<StakeTx> {
  await delay(300)
  void req
  return { transaction_b64: null, note: 'Offline demo: no staking order was built. With the backend running, Jupiter returns a swap to JupSOL for your wallet to sign.' }
}

// ------------------------------------------------------------------------------------------- best mix (offline)
// GET /risk/best-mix offline: the same answer shape from the demo state. A mean-variance stand-in for the backend's
// mean-CVaR LP: the most expected gain with the portfolio's variance capped at today's (same caps: half a holding at
// most, per-holding ceilings, turnover half the way within 10-25%), read on the local simulation at one year.

type BestMixT = import('./types').BestMix
type BestMixMetricsT = import('./types').BestMixMetrics
type BestMixStepT = import('./types').BestMixStep
type BestMixTradeT = import('./types').BestMixTrade
type BestMixHoldingT = import('./types').BestMixHolding

const BM_COST: Record<string, number> = { crypto: 0.003, equity: 0.001, etf: 0.001, stablecoin: 0, cash: 0 }
const BM_CHUNK = 0.005

const bmGamma = (w: number) => (w > 0 ? Math.round(Math.min(5.5, Math.max(1.5, 2 + Math.log10(w / 1000))) * 1000) / 1000 : 4)
const bmStyle = (g: number) => (g < 2.75 ? 'growth' : g < 4.25 ? 'balanced' : 'protect')
const bmUsd = (v: number) => compactK(Math.abs(v))
const bmSigned = (v: number) => (v >= 0 ? '+' : '−') + bmUsd(v)
const bmPct = (v: number) => `${Math.round(v * 100)}%`

function bmCe(sim: Simulation, gamma: number): number {
  const bins = sim.histogram.filter((b) => b.count > 0)
  const top = Math.max(1e-6, ...bins.map((b) => b.hi))
  let n = 0
  let acc = 0
  for (const b of bins) {
    const v = Math.max((b.lo + b.hi) / 2, 1e-6) / top
    acc += b.count * v ** (1 - gamma)
    n += b.count
  }
  return n ? top * (acc / n) ** (1 / (1 - gamma)) : sim.start_value_usd
}

function bmMetrics(sim: Simulation, gamma: number, expected?: number): BestMixMetricsT {
  const s = sim.start_value_usd
  return {
    expected_usd: expected ?? sim.expected_usd - s,
    good_case_usd: sim.percentiles.p95 - s,
    bad_case_usd: sim.percentiles.p5 - s,
    prob_loss: Math.max(0, 1 - sim.prob_gain),
    certainty_equivalent_usd: bmCe(sim, gamma) - s,
    worst_avg_usd: -sim.cvar95_usd,
  }
}

export async function bestMix(): Promise<BestMixT> {
  await delay(220)
  const holdings = state().holdings
  const total = holdings.reduce((s, h) => s + h.value_usd, 0)
  const gamma = bmGamma(total)
  const style = bmStyle(gamma)
  const base = {
    horizon_days: 365,
    total_usd: total,
    gamma,
    style,
    expected_gain_usd: 0,
    ce_gain_usd: 0,
    turnover_usd: 0,
    turnover_share: 0,
    turnover_cap_share: 0,
    turnover_note: '',
    cost_usd: 0,
    trades: [],
    steps: [],
    notes: [] as string[],
    method: 'Offline demo: the most expected gain over a year with the portfolio’s swings capped at today’s level (a stand-in for the bad-case-capped optimiser).',
  }
  if (!holdings.length || total <= 0)
    return { ...base, status: 'none', headline: 'Nothing to rebalance yet', explanation: 'Add holdings to see the mix with the most expected gain for your bad case.', holdings: [] }

  // movable symbols (ordinary long holdings above 0.5% of the portfolio); the rest stay as they are
  const bySym = new Map<string, Holding[]>()
  for (const h of holdings) bySym.set(h.symbol, [...(bySym.get(h.symbol) ?? []), h])
  const syms = [...bySym.keys()]
  const value = (s: string) => bySym.get(s)!.reduce((a, h) => a + h.value_usd, 0)
  const fixedWhy = (s: string): string | null => {
    const hs = bySym.get(s)!
    if (hs.some((h) => h.source === 'phoenix')) return 'perp position or its margin'
    if (hs.some((h) => h.asset_class === 'prediction' || h.asset_class === 'other')) return 'not an ordinary holding'
    if (value(s) < Math.max(0.005 * total, 5)) return 'too small to matter'
    return null
  }
  const mov = syms.filter((s) => !fixedWhy(s))
  const x0 = mov.map((s) => value(s) / total)
  const info = mov.map((s) => assetInfo(s))
  const risky = info.map((a) => a.factor !== 'cash')
  const n = mov.length
  const single = Math.min(0.35, Math.max(0.15, 2 / Math.max(n, 1)))
  const lo = x0.map((w) => w / 2)
  const hi = x0.map((w, k) => Math.max(w, risky[k] ? single : 0.6))
  const cost = info.map((a) => BM_COST[a.asset_class] ?? 0.003)
  // the local simulation's own drifts: 7% for risky holdings, 4% for cash
  const m = info.map((a) => (a.factor === 'cash' ? 0.04 : 0.07))
  const rho = info.map((a) => (a.factor === 'cash' ? 0 : a.factor === 'crypto' ? 0.8 : 0.75))
  const cov = info.map((a, i) => info.map((b, j) => (i === j ? a.vol * a.vol : a.vol * b.vol * rho[i] * rho[j] * (a.factor === b.factor ? 1 : 0.45))))
  const variance = (x: number[]) => x.reduce((s, xi, i) => s + xi * cov[i].reduce((t, c, j) => t + c * x[j], 0), 0)
  const v0 = variance(x0) + 1e-12

  // greedy half-percent moves: the most expected gain that keeps the variance at today's level; when none fits, a
  // move that frees variance without giving up expected return (so the room-freeing moves come first)
  const walk = (cap: number) => {
    const x = [...x0]
    const moves: [number, number][] = []
    for (let it = 0; it < 200 && (moves.length + 1) * BM_CHUNK <= cap + 1e-9; it++) {
      let fit: [number, number, number] | null = null
      let room: [number, number, number] | null = null
      for (let i = 0; i < n; i++) {
        if (x[i] - BM_CHUNK < lo[i] - 1e-12) continue
        for (let j = 0; j < n; j++) {
          if (i === j || x[j] + BM_CHUNK > hi[j] + 1e-12) continue
          const gain = BM_CHUNK * (m[j] - m[i] - cost[i] - cost[j])
          x[i] -= BM_CHUNK
          x[j] += BM_CHUNK
          const v = variance(x)
          x[i] += BM_CHUNK
          x[j] -= BM_CHUNK
          if (v <= v0 && gain > 0 && (!fit || gain > fit[2])) fit = [i, j, gain]
          if (v < variance(x) - 1e-12 && m[j] >= m[i] && (!room || v < room[2])) room = [i, j, v]
        }
      }
      const pick = fit ?? room
      if (!pick) break
      x[pick[0]] -= BM_CHUNK
      x[pick[1]] += BM_CHUNK
      moves.push([pick[0], pick[1]])
    }
    // drop trailing room-freeing moves that nothing used
    while (moves.length && m[moves[moves.length - 1][1]] <= m[moves[moves.length - 1][0]]) moves.pop()
    return moves
  }
  const gainOf = (x: number[]) => x.reduce((s, w, k) => s + (w - x0[k]) * m[k] - Math.abs(w - x0[k]) * cost[k], 0) * total
  const fullMoves = walk(1)
  const fullWay = fullMoves.length * BM_CHUNK
  const fullX = [...x0]
  for (const [i, j] of fullMoves) {
    fullX[i] -= BM_CHUNK
    fullX[j] += BM_CHUNK
  }
  const cap = Math.min(fullWay, Math.max(0.1, fullWay / 2), 0.25)
  const pairs = new Map<string, { i: number; j: number; w: number }>()
  for (const [i, j] of walk(cap)) {
    const k = `${i}>${j}`
    const p = pairs.get(k) ?? { i, j, w: 0 }
    p.w += BM_CHUNK
    pairs.set(k, p)
  }
  const planned = [...pairs.values()].filter((p) => p.w * total >= Math.max(0.01 * total, 5) / 2)

  const apply = (x: number[]): Holding[] =>
    holdings.map((h) => {
      const k = mov.indexOf(h.symbol)
      if (k < 0) return h
      const f = x[k] / x0[k]
      return { ...h, quantity: h.quantity * f, value_usd: h.value_usd * f }
    })
  const sim = (hs: Holding[]) => simulateLocal(hs, buildEventRisks(hs), { horizon_days: 365, paths: 6000 })
  const before = bmMetrics(sim(holdings), gamma)
  const tol = 0.001 * total
  // back off the whole round until the simulation agrees the bad case is no worse than today's
  let kept: { i: number; j: number; w: number }[] = []
  for (const share of [1, 0.75, 0.5]) {
    const x = [...x0]
    for (const p of planned) {
      x[p.i] -= share * p.w
      x[p.j] += share * p.w
    }
    const s = bmMetrics(sim(apply(x)), gamma)
    if (s.bad_case_usd >= before.bad_case_usd - tol && (s.worst_avg_usd ?? 0) >= (before.worst_avg_usd ?? 0) - tol) {
      kept = planned.map((p) => ({ ...p, w: share * p.w }))
      break
    }
  }
  const x = [...x0]
  const steps: BestMixStepT[] = []
  let prev = 0
  for (const p of kept) {
    x[p.i] -= p.w
    x[p.j] += p.w
    const gain = gainOf(x)
    const cumulative = bmMetrics(sim(apply(x)), gamma, before.expected_usd + gain)
    const why = !risky[p.i]
      ? `Puts idle money to work: ${mov[p.j]} is expected to earn about ${bmPct(m[p.j])} a year against ${bmPct(m[p.i])}, and the other moves keep the bad case where it is.`
      : `${mov[p.j]} swings less (${bmPct(info[p.j].vol)} against ${bmPct(info[p.i].vol)} a year) for the same expected return, which makes room for the higher-return moves.`
    steps.push({ rank: steps.length + 1, sell: mov[p.i], buy: mov[p.j], usd: p.w * total, why, gain_usd: gain - prev, cumulative })
    prev = gain
  }
  const after = steps.length ? steps[steps.length - 1].cumulative : before
  const gain = prev
  const turnover = x.reduce((s, w, k) => s + Math.max(0, w - x0[k]), 0)
  const spent = x.reduce((s, w, k) => s + Math.abs(w - x0[k]) * cost[k], 0) * total
  const rows: BestMixHoldingT[] = syms
    .map((s) => {
      const k = mov.indexOf(s)
      const h = bySym.get(s)![0]
      const cur = value(s)
      const tgt = k < 0 ? cur : x[k] * total
      return { symbol: s, name: h.name, asset_class: h.asset_class, logo_url: h.logo_url, current_usd: cur, target_usd: tgt, current_weight: cur / total, target_weight: tgt / total, fixed: k < 0, fixed_reason: fixedWhy(s) }
    })
    .sort((a, b) => b.current_usd - a.current_usd)
  const reasons = [...new Set(syms.map(fixedWhy).filter((w): w is string => !!w))]
  const notes = reasons.map((w) => `Kept as they are (${w}): ${syms.filter((s) => fixedWhy(s) === w).join(', ')}.`)
  const bar = Math.max(0.001 * total, 10)
  if (!steps.length || gain < bar)
    return {
      ...base,
      status: 'close',
      headline: 'Your mix is already close to the best one for gain',
      explanation: `The best change we find adds about ${bmUsd(Math.max(gain, 0))} a year in expected value without a worse bad case, under the ${bmUsd(bar)} that would make the trades worth doing.`,
      before,
      after: before,
      holdings: rows.map((r) => ({ ...r, target_usd: r.current_usd, target_weight: r.current_weight })),
      notes,
    }
  const trades: BestMixTradeT[] = mov
    .map((s, k) => ({ s, k, d: x[k] - x0[k] }))
    .filter((t) => Math.abs(t.d) * total >= 0.5)
    .map(({ s, k, d }) => ({
      symbol: s,
      side: d > 0 ? ('buy' as const) : ('sell' as const),
      usd: Math.abs(d) * total,
      from_weight: x0[k],
      to_weight: x[k],
      why:
        d < 0
          ? risky[k]
            ? `Swings about ${bmPct(info[k].vol)} a year for the same expected return as steadier holdings: its risk is paid less.`
            : `Earns about ${bmPct(m[k])} a year; part of it can earn more without a worse bad case.`
          : `Expected about ${bmPct(m[k])} a year for ${bmPct(info[k].vol)} swings: more return for its risk than what it replaces.`,
      account_label: null,
    }))
    .sort((a, b) => (a.side === b.side ? b.usd - a.usd : a.side === 'sell' ? -1 : 1))
  const fullGain = gainOf(fullX)
  const captured = fullGain > 0 ? Math.min(1, Math.max(0, gain / fullGain)) : null
  return {
    ...base,
    status: 'ok',
    headline: `One option: about ${bmSigned(gain)} a year expected, same bad case`,
    explanation: `Moving ${bmUsd(turnover * total)} from holdings whose swings are poorly paid to ones where the same risk earns more adds about ${bmSigned(gain)} a year to the expected result, after about ${bmUsd(spent)} of estimated trading costs. The bad case (1 in 20) goes from ${bmSigned(before.bad_case_usd)} to ${bmSigned(after.bad_case_usd)}. Returns are model estimates.`,
    before,
    after,
    expected_gain_usd: gain,
    ce_gain_usd: (after.certainty_equivalent_usd ?? 0) - (before.certainty_equivalent_usd ?? 0),
    turnover_usd: turnover * total,
    turnover_share: turnover,
    turnover_cap_share: cap,
    captured_share: captured,
    turnover_note:
      cap >= fullWay - 1e-9
        ? `The best mix is a small move away (${bmPct(fullWay)} of the portfolio), so one round may take all of it.`
        : `The best mix is ${bmPct(fullWay)} of the portfolio away; one round is capped at ${bmPct(cap)} (half that distance, kept between 10% and 25%).`,
    cost_usd: spent,
    holdings: rows,
    trades,
    steps,
    notes,
  }
}
