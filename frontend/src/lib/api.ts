// Typed client for the Sidereon backend (docs/ARCHITECTURE.md). Every call falls back to the in-browser mock
// (lib/mock.ts, loaded on demand) when the backend is unreachable or the endpoint is not implemented yet, so the UI always demos.
import { create } from 'zustand'
import { mirrorLivePortfolio } from './mirror'
import type {
  Account,
  AllocationSuggestion,
  Attestation,
  BeliefRequest,
  BeliefResult,
  WhatIfResult,
  Brief,
  ChatEvent,
  ChatMessage,
  ConnectRequest,
  DemoPersona,
  EventRisk,
  ExploreResult,
  ExploreSort,
  Health,
  HistoryRange,
  HedgeQuote,
  HedgeQuoteRequest,
  HedgeTx,
  HedgeTxRequest,
  ShareLinks,
  ManualAccountRequest,
  Market,
  MarketCategory,
  Portfolio,
  PricePoint,
  Simulation,
  SimulationRequest,
  ValuePoint,
  WorldStatus,
} from './types'

const BASE = '/api'
const SESSION_KEY = 'sidereon.session'

export function getSessionId(): string {
  let id = localStorage.getItem(SESSION_KEY)
  if (!id) {
    id =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
            const r = (Math.random() * 16) | 0
            return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16)
          })
    localStorage.setItem(SESSION_KEY, id)
  }
  // A demo portfolio lives in its own backend session, so it never mixes with the user's own accounts and leaving it
  // brings those back untouched (store/portfolio writes 'sidereon.demo').
  return localStorage.getItem('sidereon.demo') ? `${id}-demo` : id
}

// ------------------------------------------------------------------------------------------- backend status

export type BackendMode = 'checking' | 'live' | 'offline'

interface BackendState {
  mode: BackendMode
  health: Health | null
  fallbacks: string[]
  set: (p: Partial<Omit<BackendState, 'set'>>) => void
}

export const useBackend = create<BackendState>((set) => ({
  mode: 'checking',
  health: null,
  fallbacks: [],
  set: (p) => set(p),
}))

function markFallback(name: string) {
  const { fallbacks, set } = useBackend.getState()
  if (!fallbacks.includes(name)) set({ fallbacks: [...fallbacks, name] })
}

function clearFallback(name: string) {
  const { fallbacks, set } = useBackend.getState()
  if (fallbacks.includes(name)) set({ fallbacks: fallbacks.filter((f) => f !== name) })
}

export class ApiError extends Error {
  status: number
  /** true when the failure means "backend not available" rather than "request rejected" */
  unavailable: boolean
  constructor(message: string, status: number, unavailable: boolean) {
    super(message)
    this.status = status
    this.unavailable = unavailable
  }
}

interface ReqOpts {
  body?: unknown
  form?: FormData
  query?: Record<string, string | number | undefined | null>
  timeout?: number
  signal?: AbortSignal
}

let inflight = 0
const quietListeners = new Set<() => void>()

/**
 * Resolves once no API request has been in flight for `quietMs` (or after `maxMs` at the latest). Background
 * warm-up work (chunk prefetch, wallet runtime) waits on this so it never competes with the first data.
 */
export function whenApiQuiet(quietMs = 400, maxMs = 15000): Promise<void> {
  return new Promise((resolve) => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const done = () => {
      clearTimeout(timer)
      clearTimeout(cap)
      quietListeners.delete(check)
      resolve()
    }
    const check = () => {
      clearTimeout(timer)
      if (inflight === 0) timer = setTimeout(() => inflight === 0 && done(), quietMs)
    }
    const cap = setTimeout(done, maxMs)
    quietListeners.add(check)
    check()
  })
}

function http<T>(method: string, path: string, opts: ReqOpts = {}): Promise<T> {
  inflight++
  return httpInner<T>(method, path, opts).finally(() => {
    inflight--
    if (inflight === 0) for (const l of [...quietListeners]) l()
  })
}

async function httpInner<T>(method: string, path: string, opts: ReqOpts = {}): Promise<T> {
  const url = new URL(BASE + path, window.location.origin)
  for (const [k, v] of Object.entries(opts.query ?? {})) if (v != null) url.searchParams.set(k, String(v))
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(new DOMException('timeout', 'TimeoutError')), opts.timeout ?? 12000)
  opts.signal?.addEventListener('abort', () => ctrl.abort(opts.signal?.reason))
  const headers: Record<string, string> = { 'X-Sidereon-Session': getSessionId(), Accept: 'application/json' }
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(url, {
      method,
      headers,
      body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      signal: ctrl.signal,
    })
  } catch (e) {
    if (opts.signal?.aborted) throw e
    throw new ApiError(ctrl.signal.aborted ? 'The backend took too long to answer.' : 'Backend unreachable.', 0, true)
  } finally {
    clearTimeout(timer)
  }
  const type = res.headers.get('content-type') ?? ''
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    if (type.includes('json')) {
      try {
        const j = await res.json()
        const d = j?.detail
        detail = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x: { msg?: string }) => x.msg).join('; ') : (j?.message ?? detail)
      } catch {
        /* ignore */
      }
    }
    // a 404 with its own detail is an answer ("no trim for this event"); FastAPI's bare "Not Found" means the route is missing
    const missingRoute = res.status === 404 && (detail === 'Not Found' || detail === `${res.status} ${res.statusText}`)
    const unavailable = res.status >= 500 || missingRoute || res.status === 405 || !type.includes('json')
    throw new ApiError(detail, res.status, unavailable)
  }
  if (!type.includes('json')) throw new ApiError('Unexpected response from backend.', res.status, true)
  return (await res.json()) as T
}

type Mock = typeof import('./mock')
let mockModule: Promise<Mock> | null = null
/** The offline demo (fixtures + Monte Carlo) is only downloaded once the backend is actually unreachable. */
export const loadMock = () => (mockModule ??= import('./mock'))

let recheck: ReturnType<typeof setTimeout> | null = null
let healthInflight: Promise<Health | null> | null = null

async function probeHealth(): Promise<Health | null> {
  const { set } = useBackend.getState()
  try {
    const h = await http<Health>('GET', '/health', { timeout: 2500 })
    set({ mode: 'live', health: h })
    return h
  } catch {
    set({ mode: 'offline', health: null })
    void loadMock()
    if (recheck) clearTimeout(recheck)
    recheck = setTimeout(() => void checkHealth(), 6000)
    return null
  }
}

/** Concurrent callers share one in-flight /health request. */
export function checkHealth(): Promise<Health | null> {
  return (healthInflight ??= probeHealth().finally(() => {
    healthInflight = null
  }))
}

let bootPortfolio: { promise: Promise<Portfolio>; at: number } | null = null

/**
 * Start the first /app requests as early as possible: /health and /portfolio go out in parallel, and the
 * store's first load() picks up the in-flight portfolio instead of waiting for the health round trip.
 */
export function prefetchBoot() {
  if (bootPortfolio || useBackend.getState().mode !== 'checking') return
  void checkHealth()
  const promise = http<Portfolio>('GET', '/portfolio')
  promise.catch(() => undefined)
  bootPortfolio = { promise, at: Date.now() }
}

function takeBootPortfolio(): Promise<Portfolio> | null {
  const b = bootPortfolio
  bootPortfolio = null
  return b && Date.now() - b.at < 15000 ? b.promise : null
}

async function run<T>(name: string, live: () => Promise<T>, offline: (m: Mock) => Promise<T>): Promise<T> {
  const st = useBackend.getState()
  if (st.mode === 'checking') await checkHealth()
  if (useBackend.getState().mode === 'offline') {
    markFallback(name)
    return offline(await loadMock())
  }
  try {
    const out = await live()
    clearFallback(name)
    return out
  } catch (e) {
    if (e instanceof ApiError && e.unavailable) {
      if (e.status === 0) void checkHealth()
      markFallback(name)
      return offline(await loadMock())
    }
    throw e
  }
}

// ------------------------------------------------------------------------------------------------- endpoints

export const api = {
  health: checkHealth,

  portfolio: () =>
    run(
      'portfolio',
      async () => {
        const p = await (takeBootPortfolio() ?? http<Portfolio>('GET', '/portfolio'))
        mirrorLivePortfolio(p)
        return p
      },
      (m) => m.getPortfolio(),
    ),

  loadDemo: (persona: DemoPersona = 'maya') =>
    run(
      'portfolio',
      async () => {
        const p = await http<Portfolio>('POST', '/portfolio/demo', { query: { persona }, timeout: 30000 })
        mirrorLivePortfolio(p)
        return p
      },
      (m) => m.loadDemo(persona),
    ),

  /** DELETE /portfolio/demo: drops this session's demo accounts (older builds kept demos in the user's session). */
  clearDemo: () =>
    run(
      'portfolio',
      async () => {
        const p = await http<Portfolio>('DELETE', '/portfolio/demo')
        mirrorLivePortfolio(p)
        return p
      },
      (m) => m.clearDemo(),
    ),

  connect: (req: ConnectRequest) =>
    run('accounts', () => http<Account>('POST', '/accounts/connect', { body: req, timeout: 30000 }), (m) => m.connect(req)),

  importCsv: (file: File, label?: string) =>
    run(
      'accounts',
      () => {
        const form = new FormData()
        form.append('file', file)
        if (label) form.append('label', label)
        return http<Account>('POST', '/accounts/import-csv', { form, timeout: 30000 })
      },
      (m) => m.importCsv(file, label),
    ),

  manual: (req: ManualAccountRequest) =>
    run('accounts', () => http<Account>('POST', '/accounts/manual', { body: req, timeout: 30000 }), (m) => m.manual(req)),

  deleteAccount: (id: string) =>
    run('accounts', () => http<{ ok: true }>('DELETE', `/accounts/${encodeURIComponent(id)}`), (m) => m.deleteAccount(id)),

  syncAccount: (id: string) =>
    run('accounts', () => http<Account>('POST', `/accounts/${encodeURIComponent(id)}/sync`, { timeout: 30000 }), (m) => m.syncAccount(id)),

  searchMarkets: (q: string, limit = 20) =>
    run('markets', () => http<Market[]>('GET', '/markets/search', { query: { q, limit } }), (m) => m.searchMarkets(q, limit)),

  trending: (limit = 20, category?: string) =>
    run('markets', () => http<Market[]>('GET', '/markets/trending', { query: { limit, category } }), (m) => m.trending(limit)),

  explore: (q: { category?: string; sort?: ExploreSort; limit?: number; offset?: number } = {}) =>
    run(
      'markets',
      async () => {
        const res = await fetch(
          `${BASE}/markets/explore?${new URLSearchParams(
            Object.entries(q).filter(([, v]) => v != null && v !== '').map(([k, v]) => [k, String(v)]),
          )}`,
          { headers: { 'X-Sidereon-Session': getSessionId() } },
        )
        if (!res.ok) throw new ApiError(`explore ${res.status}`, res.status, res.status === 404 || res.status >= 500)
        const markets = (await res.json()) as Market[]
        return { markets, total: Number(res.headers.get('X-Total-Count') ?? markets.length) } satisfies ExploreResult
      },
      (m) => m.explore(q),
    ),
  categories: () => run('markets', () => http<MarketCategory[]>('GET', '/markets/categories'), (m) => m.categories()),
  portfolioHistory: (range: HistoryRange) =>
    run('portfolio', () => http<ValuePoint[]>('GET', '/portfolio/history', { query: { range } }), (m) => m.portfolioHistory(range)),
  market: (id: string) => run('markets', () => http<Market>('GET', `/markets/${encodeURIComponent(id)}`), (m) => m.market(id)),

  history: (id: string, interval = '1m', current?: number) =>
    run(
      'markets',
      () => http<PricePoint[]>('GET', `/markets/${encodeURIComponent(id)}/history`, { query: { interval } }),
      (m) => m.history(id, current),
    ),

  /** GET /api/risk/event: what any market does to the portfolio (null: it moves none of the holdings). */
  riskEvent: (marketId: string) =>
    run('risk', () => http<EventRisk | null>('GET', '/risk/event', { query: { market_id: marketId }, timeout: 30000 }), (m) => m.riskEvent(marketId)),

  riskEvents: (limit = 12) =>
    run('risk', () => http<EventRisk[]>('GET', '/risk/events', { query: { limit }, timeout: 30000 }), (m) => m.riskEvents(limit)),

  holdingEvents: (symbol: string) =>
    run('risk', () => http<EventRisk[]>('GET', `/holdings/${encodeURIComponent(symbol)}/events`), (m) => m.holdingEvents(symbol)),

  simulate: (req: SimulationRequest, signal?: AbortSignal) =>
    run('simulate', () => http<Simulation>('POST', '/risk/simulate', { body: req, timeout: 20000, signal }), (m) => m.simulate(req)),

  allocation: () =>
    run('allocation', () => http<AllocationSuggestion[]>('GET', '/risk/allocation', { timeout: 30000 }), (m) => m.allocation()),

  // a quote leads to a real signature: mock numbers only when the whole backend is offline, never for one slow call
  hedgeQuote: async (req: HedgeQuoteRequest) => {
    if (useBackend.getState().mode === 'checking') await checkHealth()
    if (useBackend.getState().mode === 'offline') return (await loadMock()).hedgeQuote(req)
    // A quote is read-only, so a gateway error or dropped connection (the API restarting on a deploy) is retried
    // for ~25 s before the ticket shows an error; a rejection (4xx) or a 30 s timeout is not.
    const waits = [1500, 3000, 6000, 8000, 8000]
    for (let i = 0; ; i++) {
      try {
        return await http<HedgeQuote>('POST', '/hedge/quote', { body: req, timeout: 30000 })
      } catch (e) {
        const transient = e instanceof ApiError && ([502, 503, 504].includes(e.status) || (e.status === 0 && e.message === 'Backend unreachable.'))
        if (!transient) throw e
        if (i >= waits.length) throw new ApiError('Sidereon is restarting. Try again in a few seconds.', e.status, true)
        await new Promise((r) => setTimeout(r, waits[i]))
      }
    }
  },

  hedgeTransaction: (req: HedgeTxRequest) =>
    run('hedge', () => http<HedgeTx>('POST', '/hedge/transaction', { body: req, timeout: 30000 }), (m) => m.hedgeTransaction(req)),

  worldStatus: () =>
    run(
      'world',
      () => http<WorldStatus>('GET', '/world/status'),
      async (): Promise<WorldStatus> => ({ venue: 'world', enabled: false, trading: false, builder_fee: false, settlement_mint: '' }),
    ),

  /** Hands a wallet-signed World order to World's Lander (the API key stays on the server). */
  worldSend: (transaction: string) => http<{ signature: string }>('POST', '/world/send', { body: { transaction }, timeout: 30000 }),

  belief: (req: BeliefRequest) =>
    run('ask', () => http<BeliefResult>('POST', '/ask/belief', { body: req, timeout: 30000 }), (m) => m.belief(req)),

  /** Future's "what if": fast (no bet sizing), always the closest markets, each with the side that is the user's world. */
  whatif: (text: string) =>
    run('whatif', () => http<WhatIfResult>('POST', '/ask/whatif', { body: { text }, timeout: 15000 }), (m) => m.whatif(text)),

  attest: (wallet?: string) => run('attest', () => http<Attestation>('POST', '/attest', { body: { wallet } }), (m) => m.attest(wallet)),

  brief: () => run('brief', () => http<Brief>('GET', '/brief', { timeout: 30000 }), (m) => m.brief()),

  shareLinks: (marketId: string, side: 'yes' | 'no', amountUsd: number) =>
    http<ShareLinks>('GET', `/actions/share/${encodeURIComponent(marketId)}?side=${side}&amount=${Math.max(5, Math.round(amountUsd))}`),
}

// ------------------------------------------------------------------------------------------------- chat (SSE)

export async function* chatStream(messages: ChatMessage[], signal?: AbortSignal): AsyncGenerator<ChatEvent> {
  if (useBackend.getState().mode === 'checking') await checkHealth()
  if (useBackend.getState().mode === 'offline') {
    markFallback('chat')
    yield* (await loadMock()).chat(messages)
    return
  }
  let res: Response
  try {
    res = await fetch(`${BASE}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Sidereon-Session': getSessionId() },
      body: JSON.stringify({ messages }),
      signal,
    })
  } catch (e) {
    if (signal?.aborted) return
    void e
    markFallback('chat')
    yield* (await loadMock()).chat(messages)
    return
  }
  if (!res.ok || !res.body) {
    if (res.status >= 500 || res.status === 404 || res.status === 405) {
      markFallback('chat')
      yield* (await loadMock()).chat(messages)
      return
    }
    yield { type: 'error', message: `Chat failed (${res.status}).` }
    return
  }
  clearFallback('chat')
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let i: number
      while ((i = buf.search(/\r?\n\r?\n/)) >= 0) {
        const frame = buf.slice(0, i)
        buf = buf.slice(i).replace(/^\r?\n\r?\n/, '')
        const data = frame
          .split(/\r?\n/)
          .filter((l) => l.startsWith('data:'))
          .map((l) => l.slice(5).trimStart())
          .join('\n')
        if (!data) continue
        if (data === '[DONE]') {
          yield { type: 'done' }
          return
        }
        try {
          const ev = JSON.parse(data) as ChatEvent
          yield ev
          if (ev.type === 'done') return
        } catch {
          /* ignore malformed frame */
        }
      }
    }
  } catch (e) {
    if (!signal?.aborted) yield { type: 'error', message: 'The connection dropped mid-answer.' }
    void e
  }
  yield { type: 'done' }
}

// ------------------------------------------------------------------------------------------- connectors gallery

type ConnectorSpec = import('./types').ConnectorSpec

/**
 * Connectors gallery: the catalog (GET /accounts/providers) and the generic connect ({provider, credentials}).
 * Offline they fall back to the static mock catalog. A connector failing server-side (5xx) is reported as an error
 * instead of silently switching to demo data, since the user just entered real credentials.
 */
export const connectorsApi = {
  providers: () => run('accounts', () => http<ConnectorSpec[]>('GET', '/accounts/providers'), (m) => m.providers()),

  connect: (req: ConnectRequest) =>
    run(
      'accounts',
      async () => {
        try {
          return await http<Account>('POST', '/accounts/connect', { body: req, timeout: 60000 })
        } catch (e) {
          if (e instanceof ApiError && e.status >= 500) throw new ApiError('The connector failed on our side. Try again in a minute.', e.status, false)
          throw e
        }
      },
      (m) => m.connectCatalog(req),
    ),
}

// ------------------------------------------------------------------------------------------- first paint + what-if

type Overview = import('./types').Overview

/** GET /api/overview (first paint in one request); offline, the same bundle from the in-browser demo. */
export function fetchOverview(q: { events?: number; horizon_days?: number; range?: HistoryRange } = {}): Promise<Overview> {
  return run(
    'overview',
    async () => {
      const o = await http<Overview>('GET', '/overview', { query: { events: q.events, horizon_days: q.horizon_days, range: q.range }, timeout: 30000 })
      mirrorLivePortfolio(o.portfolio)
      return o
    },
    (m) => m.overview(q),
  )
}

/**
 * GET /api/risk/model: inputs for the in-browser WebAssembly engine (lib/engine.ts). Live backend only: offline the
 * what-ifs run on the demo's own Monte Carlo (lib/sim.ts). `marketIds`: extra markets modelled as events.
 */
export async function fetchRiskModel<T = unknown>(opts: { horizon_days?: number; marketIds?: string[]; signal?: AbortSignal } = {}): Promise<T> {
  const st = useBackend.getState()
  if (st.mode === 'checking') await checkHealth()
  if (useBackend.getState().mode !== 'live') throw new ApiError('Backend offline.', 0, true)
  return http<T>('GET', '/risk/model', {
    query: { horizon_days: opts.horizon_days, market_ids: opts.marketIds?.length ? opts.marketIds.join(',') : undefined },
    timeout: 30000,
    signal: opts.signal,
  })
}

/**
 * POST /api/markets/search/batch: several searches in one request (the Markets cross-venue scan), results in query
 * order. Against a backend without the batch route it falls back to single searches, at most 3 in flight.
 */
export function searchMarketsBatch(queries: string[], limit = 8): Promise<Market[][]> {
  if (!queries.length) return Promise.resolve([])
  return run(
    'markets',
    async () => {
      try {
        return await http<Market[][]>('POST', '/markets/search/batch', { body: { queries, limit } })
      } catch (e) {
        if (!(e instanceof ApiError) || (e.status !== 404 && e.status !== 405)) throw e
        const out: Market[][] = new Array(queries.length)
        let next = 0
        const worker = async () => {
          while (next < queries.length) {
            const i = next++
            out[i] = await http<Market[]>('GET', '/markets/search', { query: { q: queries[i], limit } }).catch(() => [])
          }
        }
        await Promise.all([worker(), worker(), worker()])
        return out
      }
    },
    (m) => Promise.all(queries.map((q) => m.searchMarkets(q, limit))),
  )
}

// ------------------------------------------------------------------------------------------- platform v3
// docs/PLATFORM_V3.md "API contract". Offline (or against a backend without these routes) they fall back to the
// in-browser mock, like every other endpoint. The forecast cone has no endpoint: app/hooks/useForecast.ts.

type PlanResponse = import('./types').PlanResponse
type AutopilotRule = import('./types').AutopilotRule
type AutopilotRuleInput = import('./types').AutopilotRuleInput
type AutopilotRunResult = import('./types').AutopilotRunResult
type AppNotification = import('./types').AppNotification
type MonitorChanges = import('./types').MonitorChanges

export const v3Api = {
  /** GET /api/plan: Sidereon's plan, 2-4 ranked steps with before/after metrics. */
  plan: (q: { horizon_days?: number; coverage?: number } = {}) =>
    run('plan', () => http<PlanResponse>('GET', '/plan', { query: q, timeout: 30000 }), (m) => m.plan(q)),

  rules: () => run('autopilot', () => http<AutopilotRule[]>('GET', '/autopilot/rules'), (m) => m.listRules()),

  createRule: (input: AutopilotRuleInput) =>
    run('autopilot', () => http<AutopilotRule>('POST', '/autopilot/rules', { body: input }), (m) => m.createRule(input)),

  updateRule: (id: string, patch: Partial<AutopilotRuleInput>) =>
    run(
      'autopilot',
      () => http<AutopilotRule>('PATCH', `/autopilot/rules/${encodeURIComponent(id)}`, { body: patch }),
      (m) => m.updateRule(id, patch),
    ),

  deleteRule: (id: string) =>
    run('autopilot', () => http<{ ok: true }>('DELETE', `/autopilot/rules/${encodeURIComponent(id)}`), (m) => m.deleteRule(id)),

  /** POST /api/autopilot/run: evaluate the enabled rules now (also done server-side on GET /notifications). */
  runAutopilot: () =>
    run('autopilot', () => http<AutopilotRunResult>('POST', '/autopilot/run', { timeout: 30000 }), (m) => m.runAutopilot()),

  notifications: () => run('autopilot', () => http<AppNotification[]>('GET', '/notifications'), (m) => m.notifications()),

  markRead: (ids?: string[]) =>
    run('autopilot', () => http<{ ok: true }>('POST', '/notifications/read', { body: { ids: ids ?? null } }), (m) => m.markNotificationsRead(ids)),

  /** v3:intel GET /api/monitor/changes: the forecast vs yesterday and the few things that moved it. */
  changes: (q: { horizon_days?: number } = {}) =>
    run('monitor', () => http<MonitorChanges>('GET', '/monitor/changes', { query: q, timeout: 30000 }), (m) => m.monitorChanges(q)),
}

// ------------------------------------------------------------------------------------------- on-chain coverage

type CoverageResponse = import('./coverage').CoverageResponse

export const coverageApi = {
  /** GET /api/coverage: Jupiter Prediction + Phoenix positions of the session's Solana wallets (plus `wallet`). */
  get: (q: { wallet?: string | null; fresh?: boolean } = {}) =>
    run(
      'coverage',
      () => http<CoverageResponse>('GET', '/coverage', { query: { wallet: q.wallet ?? undefined, fresh: q.fresh ? 'true' : undefined }, timeout: 30000 }),
      async () => (await import('./coverage')).OFFLINE_COVERAGE,
    ),
}

// ------------------------------------------------------------------------------------------- exit liquidity

type LiquidityResponse = import('./liquidity').LiquidityResponse

export const liquidityApi = {
  /** GET /api/liquidity: exit cost, depth and days to exit of each Solana-held position (CoinGecko + Jupiter). */
  get: () =>
    run(
      'liquidity',
      () => http<LiquidityResponse>('GET', '/liquidity', { timeout: 30000 }),
      async () => (await import('./liquidity')).OFFLINE_LIQUIDITY,
    ),
}

// ------------------------------------------------------------------------------------------- Phoenix perps

type PhoenixAccount = import('./types').PhoenixAccount
type UnsignedTx = { transaction_b64: string; note: string }

export const phoenixApi = {
  /** GET /api/phoenix/account: trader account, free margin, wallet SOL/USDC, open positions (null offline). */
  account: (wallet: string, fresh = false) =>
    run(
      'phoenix',
      () => http<PhoenixAccount>('GET', '/phoenix/account', { query: { wallet, fresh: fresh ? 'true' : undefined }, timeout: 15000 }),
      async () => null,
    ),
  /** Unsigned account-opening transaction; the wallet signs as fee payer, Phoenix co-signs on submit. */
  register: (wallet: string) => http<UnsignedTx & { rent_sol: number }>('POST', '/phoenix/register', { body: { wallet }, timeout: 20000 }),
  submitRegister: (wallet: string, transaction_b64: string) =>
    http<{ signature: string }>('POST', '/phoenix/register/submit', { body: { wallet, transaction_b64 }, timeout: 30000 }),
  deposit: (wallet: string, amount_usd: number) =>
    http<UnsignedTx & { amount_usd: number }>('POST', '/phoenix/deposit', { body: { wallet, amount_usd }, timeout: 20000 }),
  /** Brings the wallet's Phoenix positions into the portfolio (resyncs an already linked account). */
  link: (wallet: string) => http<{ linked: string[] }>('POST', '/phoenix/link', { body: { wallet }, timeout: 30000 }),
}

// ------------------------------------------------------------------------------------------- for you
// docs/ARCHITECTURE.md "For you": the portfolio's own lens (risk style from size, upside, prediction book, idle money).

type ForYou = import('./types').ForYou
type PortfolioProfile = import('./types').PortfolioProfile
type StakeRequest = import('./types').StakeRequest
type StakeTx = import('./types').StakeTx

/** GET /api/foryou (cached 5 min per portfolio server-side). */
export const getForYou = () => run('foryou', () => http<ForYou>('GET', '/foryou', { timeout: 30000 }), (m) => m.forYou())

/** GET /api/profile: the risk style and focus order alone. */
export const getProfile = () => run('foryou', () => http<PortfolioProfile>('GET', '/profile'), (m) => m.profile())

/** POST /api/foryou/stake: an unsigned SOL -> JupSOL swap for the wallet to sign (null + note when it cannot be built). */
export const stakeTx = (req: StakeRequest) =>
  run('foryou', () => http<StakeTx>('POST', '/foryou/stake', { body: req, timeout: 30000 }), (m) => m.stakeTx(req))

// ------------------------------------------------------------------------------------------- best mix

type BestMix = import('./types').BestMix

/** GET /api/risk/best-mix: current vs best-for-gain weights (same bad case), the trades and the year before/after. */
export const getBestMix = () => run('bestmix', () => http<BestMix>('GET', '/risk/best-mix', { timeout: 30000 }), (m) => m.bestMix())
