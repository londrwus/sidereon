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
  mayaState,
} from './fixtures'
import { simulateLocal } from './sim'
import { MIRROR_KEY, mirrorLivePortfolio } from './mirror'
import type {
  Account,
  AllocationSuggestion,
  Attestation,
  BeliefRequest,
  BeliefResult,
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
  Market,
  Portfolio,
  PricePoint,
  Simulation,
  SimulationRequest,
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
  if (own.accounts.length) return own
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
  await delay(120)
  const s = state()
  return buildPortfolio(s.accounts, s.holdings)
}

export async function loadDemo(): Promise<Portfolio> {
  await delay(450)
  const s = mayaState()
  save(s)
  return buildPortfolio(s.accounts, s.holdings)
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
    text = `I ran **${s.paths.toLocaleString()} futures** over the next 90 days.\n\n- Most likely you end around **${fmt(s.percentiles.p50)}**\n- In a bad case (1 in 20) you'd be at **${fmt(s.percentiles.p5)}**, a loss of ${fmt(s.var95_usd)}\n- Chance of losing 10% or more: **${Math.round(s.prob_loss_10pct * 100)}%**\n\nThe events that drive the bad tail most: ${s.event_contributions.slice(0, 2).map((c) => `*${c.question}*`).join(' and ')}.`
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
