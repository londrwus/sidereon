import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { api, fetchOverview, useBackend } from '@/lib/api'
import { engineReadyFor, useEngine } from '@/lib/engine'
import { portfolioKeyNow } from '../hooks/useWhatIf'
import { usePortfolio } from './portfolio'
import type { AllocationSuggestion, Brief, EventRisk, Instrument, Simulation, ValuePoint } from '@/lib/types'

type Status = 'idle' | 'loading' | 'ready' | 'error'

export interface PlacedHedge {
  market_id: string
  question: string
  side: 'yes' | 'no'
  instrument: Instrument
  shares: number
  cost_usd: number
  protected_loss_usd: number
  signature?: string | null
  at: string
}

export interface Receipt {
  hash: string
  signature: string
  cluster: 'devnet' | 'mainnet-beta'
  var95_usd?: number | null
  value_usd?: number | null
  at: string
}

export type Forced = 'yes' | 'no'

interface RiskState {
  events: EventRisk[]
  eventsStatus: Status
  simulation: Simulation | null
  simStatus: Status
  horizon: number
  /** last simulation per horizon, so switching 30D/90D/1Y shows something instantly */
  sims: Record<number, Simulation>
  allocation: AllocationSuggestion[]
  allocStatus: Status
  brief: Brief | null
  briefStatus: Status
  hedges: PlacedHedge[]
  receipts: Receipt[]
  /** Risk screen scenario: market id -> probability of YES (1 = forced YES, 0 = forced NO) */
  scenario: Record<string, number>
  refresh: () => Promise<void>
  /** events + simulation (+ the 1M value history) from GET /overview in one request */
  loadOverview: () => Promise<void>
  loadEvents: () => Promise<void>
  simulate: (horizon?: number) => Promise<void>
  /** switch horizon: computed in the browser when the what-if engine is ready, from the server otherwise */
  setHorizon: (horizon: number) => void
  /** a simulation computed in the browser (WebAssembly) for the current portfolio and `horizon` */
  adoptSimulation: (sim: Simulation) => void
  prefetchHorizons: () => void
  setScenario: (marketId: string, p: number | null) => void
  loadAllocation: () => Promise<void>
  loadBrief: () => Promise<void>
  addHedge: (h: PlacedHedge) => void
  addReceipt: (r: Receipt) => void
  reset: () => void
}

/** One path count for every simulation, so the portfolio and event screens quote the same futures. */
export const SIM_PATHS = 20000
export const HORIZONS = [30, 90, 180, 365] as const

let simSeq = 0
/** horizons with a prefetch in flight or queued, so repeated prefetchHorizons() calls don't duplicate sims */
const prefetching = new Set<number>()
/** what the cached per-horizon sims were computed for; refresh() keeps them while this is unchanged */
let simsKey: string | null = null

function holdingsKey(): string | null {
  const p = usePortfolio.getState().portfolio
  if (!p) return null
  return p.holdings.map((h) => `${h.id}:${h.quantity}`).sort().join('|')
}

type IdleWindow = Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }
function whenIdle(fn: () => void) {
  const w = window as IdleWindow
  if (w.requestIdleCallback) w.requestIdleCallback(fn, { timeout: 2500 })
  else setTimeout(fn, 400)
}

export const useRisk = create<RiskState>()(
  persist(
    (set, get) => ({
      events: [],
      eventsStatus: 'idle',
      simulation: null,
      simStatus: 'idle',
      horizon: 90,
      sims: {},
      allocation: [],
      allocStatus: 'idle',
      brief: null,
      briefStatus: 'idle',
      hedges: [],
      receipts: [],
      scenario: {},

      refresh: async () => {
        const key = holdingsKey()
        if (key === null || key !== simsKey) set({ sims: {} })
        simsKey = key
        await Promise.all([get().loadOverview(), get().loadAllocation(), get().loadBrief()])
      },

      loadOverview: async () => {
        const h = get().horizon
        const seq = ++simSeq
        set({ eventsStatus: get().events.length ? 'ready' : 'loading', simStatus: 'loading' })
        // Registered before the first await, so the portfolio store's own 1M history request reuses this one.
        let gotHistory: (pts: ValuePoint[] | null) => void = () => undefined
        usePortfolio.getState().adoptHistory('1M', new Promise<ValuePoint[] | null>((r) => (gotHistory = r)))
        try {
          const o = await fetchOverview({ events: 12, horizon_days: h, range: '1M' })
          gotHistory(o.history)
          usePortfolio.getState().adoptPortfolio(o.portfolio)
          set({ events: o.events, eventsStatus: 'ready' })
          const sim = o.simulation
          if (sim) set((s) => ({ sims: { ...s.sims, [h]: sim } }))
          if (seq === simSeq) set(sim && get().horizon === h ? { simulation: sim, simStatus: 'ready' } : { simStatus: get().simulation ? 'ready' : 'idle' })
        } catch {
          gotHistory(null)
          // Older backend without /overview: the separate calls.
          await Promise.all([get().loadEvents(), seq === simSeq ? get().simulate() : undefined])
        }
      },

      loadEvents: async () => {
        set({ eventsStatus: get().events.length ? 'ready' : 'loading' })
        try {
          const events = await api.riskEvents(12)
          set({ events, eventsStatus: 'ready' })
        } catch {
          set({ eventsStatus: get().events.length ? 'ready' : 'error' })
        }
      },

      simulate: async (horizon) => {
        const h = horizon ?? get().horizon
        const seq = ++simSeq
        const cached = get().sims[h]
        set({ horizon: h, simStatus: 'loading', ...(cached ? { simulation: cached } : {}) })
        try {
          const sim = await api.simulate({ horizon_days: h, paths: SIM_PATHS })
          set((s) => ({ sims: { ...s.sims, [h]: sim } }))
          if (seq === simSeq) set({ simulation: sim, simStatus: 'ready' })
        } catch {
          if (seq === simSeq) set({ simStatus: get().simulation ? 'ready' : 'error' })
        }
      },

      setHorizon: (h) => {
        if (h === get().horizon) return
        const cached = get().sims[h]
        if (engineReadyFor(portfolioKeyNow())) {
          ++simSeq // a server answer for the old horizon must not land on top
          set({ horizon: h, simStatus: 'ready', ...(cached ? { simulation: cached } : {}) })
          return
        }
        void get().simulate(h)
      },

      adoptSimulation: (sim) => {
        if (sim.horizon_days !== get().horizon) return
        const prev = get().sims[sim.horizon_days]
        if (prev === sim) return
        set((s) => ({ simulation: sim, simStatus: 'ready', sims: { ...s.sims, [sim.horizon_days]: sim } }))
      },

      prefetchHorizons: () => {
        // Other horizons are a nicety: fetch them when the main thread is idle, not alongside first paint. Not
        // needed at all when the in-browser engine runs (every horizon is a ~10 ms local simulation then).
        if (useBackend.getState().mode === 'live' && useEngine.getState().status !== 'failed') return
        for (const h of HORIZONS) {
          if (get().sims[h] || h === get().horizon || prefetching.has(h)) continue
          prefetching.add(h)
          whenIdle(() => {
            if (get().sims[h]) {
              prefetching.delete(h)
              return
            }
            api
              .simulate({ horizon_days: h, paths: SIM_PATHS })
              .then((sim) => set((s) => ({ sims: { ...s.sims, [h]: sim } })))
              .catch(() => undefined)
              .finally(() => prefetching.delete(h))
          })
        }
      },

      setScenario: (marketId, p) => {
        const next = { ...get().scenario }
        if (p == null) delete next[marketId]
        else next[marketId] = Math.min(1, Math.max(0, p))
        set({ scenario: next })
      },

      loadAllocation: async () => {
        set({ allocStatus: get().allocation.length ? 'ready' : 'loading' })
        try {
          set({ allocation: await api.allocation(), allocStatus: 'ready' })
        } catch {
          set({ allocStatus: get().allocation.length ? 'ready' : 'error' })
        }
      },

      loadBrief: async () => {
        set({ briefStatus: get().brief ? 'ready' : 'loading' })
        try {
          set({ brief: await api.brief(), briefStatus: 'ready' })
        } catch {
          set({ briefStatus: get().brief ? 'ready' : 'error' })
        }
      },

      addHedge: (h) => set((s) => ({ hedges: [h, ...s.hedges.filter((x) => x.market_id !== h.market_id)] })),

      addReceipt: (r) => set((s) => ({ receipts: [r, ...s.receipts.filter((x) => x.signature !== r.signature)].slice(0, 20) })),

      reset: () => {
        simsKey = null
        set({
          events: [],
          simulation: null,
          sims: {},
          allocation: [],
          brief: null,
          scenario: {},
          eventsStatus: 'idle',
          simStatus: 'idle',
          allocStatus: 'idle',
          briefStatus: 'idle',
        })
      },
    }),
    { name: 'sidereon.risk', partialize: (s) => ({ hedges: s.hedges, horizon: s.horizon, receipts: s.receipts }) },
  ),
)

// Wider event list (top 30) for Markets and market pages: one shared request per minute per holdings set and
// backend mode, instead of one per screen visit.
const WIDE_TTL = 60_000
type WideEntry = { key: string; at: number; value?: EventRisk[]; pending?: Promise<EventRisk[]> }
let wide: WideEntry | null = null
const wideKey = () => `${useBackend.getState().mode === 'offline' ? 'offline' : 'live'}|${holdingsKey() ?? ''}`

export function peekWideRiskEvents(): EventRisk[] | undefined {
  return wide && wide.key === wideKey() ? wide.value : undefined
}

export function wideRiskEvents(): Promise<EventRisk[]> {
  const key = wideKey()
  const prev = wide && wide.key === key ? wide : null
  if (prev?.pending) return prev.pending
  if (prev?.value && Date.now() - prev.at < WIDE_TTL) return Promise.resolve(prev.value)
  const pending = api.riskEvents(30).then(
    (value) => {
      if (wide?.pending === pending) wide = { key, at: Date.now(), value }
      return value
    },
    (e: unknown) => {
      if (wide?.pending === pending) wide = prev?.value ? { key, at: prev.at, value: prev.value } : null
      throw e
    },
  )
  wide = { key, at: prev?.at ?? 0, value: prev?.value, pending }
  return pending
}

/** Worst-outcome loss for an event (positive number, 0 if neither outcome hurts). */
export function downside(e: EventRisk): number {
  return Math.max(0, -Math.min(e.portfolio_impact_yes_usd, e.portfolio_impact_no_usd))
}

/** The outcome that hurts the portfolio for this event. */
export function badSide(e: EventRisk): Forced {
  return e.portfolio_impact_yes_usd <= e.portfolio_impact_no_usd ? 'yes' : 'no'
}

export function hedgedShare(events: EventRisk[], hedges: PlacedHedge[]): number {
  const total = events.reduce((s, e) => s + downside(e), 0)
  if (!total) return 0
  return protectedUsd(events, hedges) / total
}

export function protectedUsd(events: EventRisk[], hedges: PlacedHedge[]): number {
  return hedges.reduce((s, h) => {
    const e = events.find((x) => x.market.id === h.market_id)
    return s + (e ? Math.min(downside(e), h.protected_loss_usd) : h.protected_loss_usd)
  }, 0)
}

/** "Will there be a US recession in 2027?" -> "US recession in 2027". */
export function shortQuestion(q: string, max = 40): string {
  let s = q
    .replace(/\?$/, '')
    .replace(/^(will|does|do|is|are|can|has|have)\s+(there\s+be\s+(a|an)\s+)?(the\s+)?/i, '')
    .replace(/^(.{2,40}?)\s+be\s+(above|below|over|under|between|at least|at most)\b/i, '$1 $2')
    .replace(/\$(\d{4,})(?:\.0+)?\b/g, (_, n: string) => `$${Number(n).toLocaleString('en-US')}`)
    .trim()
  s = s.charAt(0).toUpperCase() + s.slice(1)
  return s.length > max ? s.slice(0, max - 1).trimEnd() + '…' : s
}

// ------------------------------------------------------------------------------------------- v3: protect
// Placed (signed or planned) protection feeds the "covered" number on Protect / Today: the share of the biggest
// event losses (top 3 by downside, same basis as PlanResponse.coverage_now) the user's hedges pay back.

/** Share (0..1) of the top-`top` event losses covered by the hedges placed in this browser. */
export function placedCoverage(events: EventRisk[], hedges: PlacedHedge[], top = 3): number {
  if (!hedges.length) return 0
  const worst = [...events].sort((a, b) => downside(b) - downside(a)).slice(0, top)
  const total = worst.reduce((s, e) => s + downside(e), 0)
  if (total <= 0) return 0
  const ids = new Set(worst.map((e) => e.market.id))
  return Math.min(1, protectedUsd(worst, hedges.filter((h) => ids.has(h.market_id))) / total)
}

/** The covered share to show: the server's reading of held positions or the client-placed hedges, whichever is bigger. */
export const coveredNow = (serverCoverage: number | null | undefined, events: EventRisk[], hedges: PlacedHedge[]) =>
  Math.max(serverCoverage ?? 0, placedCoverage(events, hedges))
