import { create } from 'zustand'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import type { Account, ConnectRequest, DemoPersona, HistoryRange, ManualAccountRequest, Portfolio, ValuePoint } from '@/lib/types'
import { useRisk } from './risk'

type Status = 'idle' | 'loading' | 'ready' | 'error'

/** The demo portfolios (POST /portfolio/demo?persona=): who they are, for chips, toasts and the greeting. */
export const DEMO_PERSONAS: { key: DemoPersona; name: string; sub: string; symbols: string[] }[] = [
  { key: 'maya', name: 'Maya', sub: '$128k mixed', symbols: ['BTC', 'SOL', 'NVDA'] },
  { key: 'starter', name: 'Sam', sub: '$1.2k starter', symbols: ['SOL', 'JUP', 'USDC'] },
  { key: 'stocks', name: 'Lena', sub: '$100k stocks', symbols: ['VWRL', 'NVDA', 'TSLA'] },
  { key: 'predictions', name: 'Kai', sub: 'predictions trader', symbols: ['polymarket', 'kalshi'] },
]

export const personaName = (k: DemoPersona | null | undefined) => DEMO_PERSONAS.find((p) => p.key === k)?.name ?? 'Maya'

const DEMO_KEY = 'sidereon.demo'
/** Stored value: the persona key ('1' from older builds = Maya). */
function readDemo(): DemoPersona | null {
  try {
    const v = localStorage.getItem(DEMO_KEY)
    if (!v) return null
    return DEMO_PERSONAS.some((p) => p.key === v) ? (v as DemoPersona) : 'maya'
  } catch {
    return null
  }
}
function writeDemo(persona: DemoPersona | null) {
  try {
    if (persona) localStorage.setItem(DEMO_KEY, persona)
    else localStorage.removeItem(DEMO_KEY)
  } catch {
    /* private mode */
  }
}

interface PortfolioState {
  portfolio: Portfolio | null
  status: Status
  error: string | null
  demoLoading: boolean
  busy: Record<string, boolean>
  /** true while the loaded portfolio is a demo (greeting, demo hints) */
  isDemo: boolean
  /** which demo is loaded (null: the user's own portfolio) */
  demoPersona: DemoPersona | null
  /** value history per range; `at` = fetch time (ms) */
  history: Partial<Record<HistoryRange, { points: ValuePoint[]; at: number }>>
  historyLoading: Partial<Record<HistoryRange, boolean>>
  loadHistory: (range: HistoryRange, opts?: { force?: boolean }) => Promise<ValuePoint[]>
  /**
   * Use a history that arrives with another response (GET /overview) as this range's request; an empty or failed
   * answer falls back to GET /portfolio/history. No-op when the range is cached or already loading.
   */
  adoptHistory: (range: HistoryRange, pending: Promise<ValuePoint[] | null>) => void
  /** The portfolio from another response (GET /overview), used when /portfolio has not answered yet. */
  adoptPortfolio: (p: Portfolio) => void
  load: (opts?: { silent?: boolean }) => Promise<Portfolio | null>
  loadDemo: (persona?: DemoPersona) => Promise<boolean>
  /** Leave the demo for the user's own portfolio (its own backend session); resolves with that portfolio. */
  exitDemo: () => Promise<Portfolio | null>
  connect: (req: ConnectRequest) => Promise<Account | null>
  importCsv: (file: File, label?: string) => Promise<Account | null>
  manual: (req: ManualAccountRequest) => Promise<Account | null>
  remove: (id: string) => Promise<void>
  sync: (id: string) => Promise<void>
}

/** What the value history depends on: the accounts and their holdings. History is kept while this is unchanged. */
const historyKey = (p: Portfolio | null) =>
  p ? p.accounts.map((a) => a.id).sort().join(',') + '#' + p.holdings.map((h) => `${h.id}:${h.quantity}`).sort().join('|') : null

const historyInFlight = new Map<HistoryRange, Promise<ValuePoint[]>>()
const historyToken = new Map<HistoryRange, object>()

const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.')

export const usePortfolio = create<PortfolioState>((set, get) => {
  async function afterChange(account?: Account) {
    const p = await get().load({ silent: true })
    if (p?.holdings.length) void useRisk.getState().refresh()
    return account ?? null
  }

  /** Switch requests to the user's own session (no reload): the next load() shows their portfolio. */
  function leaveDemo() {
    writeDemo(null)
    set({ isDemo: false, demoPersona: null, history: {} })
  }

  /** Adding a real account leaves the demo: the account goes to the user's own portfolio, which then shows. */
  async function mutate<T extends Account>(key: string, fn: () => Promise<T>, success: (a: T) => string) {
    set((s) => ({ busy: { ...s.busy, [key]: true } }))
    const demo = get().isDemo ? get().demoPersona ?? 'maya' : null
    if (demo) leaveDemo()
    try {
      const acc = await fn()
      toast.success(success(acc))
      return await afterChange(acc)
    } catch (e) {
      if (demo) {
        writeDemo(demo)
        set({ isDemo: true, demoPersona: demo })
      }
      toast.error(message(e))
      return null
    } finally {
      set((s) => ({ busy: { ...s.busy, [key]: false } }))
    }
  }

  return {
    portfolio: null,
    status: 'idle',
    error: null,
    demoLoading: false,
    busy: {},
    isDemo: readDemo() != null,
    demoPersona: readDemo(),
    history: {},
    historyLoading: {},

    loadHistory: (range, opts) => {
      const cached = get().history[range]
      if (cached && !opts?.force && Date.now() - cached.at < 60_000) return Promise.resolve(cached.points)
      // One request per range at a time: boot, load() and the chart's own hook all ask for 1M on first paint.
      const pending = historyInFlight.get(range)
      if (pending && !opts?.force) return pending
      set((s) => ({ historyLoading: { ...s.historyLoading, [range]: true } }))
      const token = {}
      historyToken.set(range, token)
      const run = (async () => {
        try {
          const points = await api.portfolioHistory(range)
          set((s) => ({ history: { ...s.history, [range]: { points, at: Date.now() } } }))
          return points
        } catch {
          return cached?.points ?? []
        } finally {
          if (historyToken.get(range) === token) {
            historyInFlight.delete(range)
            historyToken.delete(range)
          }
          set((s) => ({ historyLoading: { ...s.historyLoading, [range]: false } }))
        }
      })()
      historyInFlight.set(range, run)
      return run
    },

    adoptHistory: (range, pending) => {
      const cached = get().history[range]
      if ((cached && Date.now() - cached.at < 60_000) || historyInFlight.has(range)) return
      set((s) => ({ historyLoading: { ...s.historyLoading, [range]: true } }))
      const token = {}
      historyToken.set(range, token)
      const run = (async () => {
        let points: ValuePoint[] | null = null
        try {
          points = await pending
        } catch {
          /* fall back below */
        }
        if (historyToken.get(range) === token) {
          historyInFlight.delete(range)
          historyToken.delete(range)
        }
        if (points?.length) {
          const pts = points
          set((s) => ({ history: { ...s.history, [range]: { points: pts, at: Date.now() } }, historyLoading: { ...s.historyLoading, [range]: false } }))
          return pts
        }
        set((s) => ({ historyLoading: { ...s.historyLoading, [range]: false } }))
        return get().portfolio?.holdings.length ? get().loadHistory(range) : []
      })()
      historyInFlight.set(range, run)
    },

    adoptPortfolio: (p) => {
      if (get().portfolio) return
      set({ portfolio: p, status: 'ready', error: null })
    },

    load: async (opts) => {
      if (!opts?.silent) set({ status: get().portfolio ? 'ready' : 'loading', error: null })
      try {
        let p = await api.portfolio()
        // The demo session came back empty (server data reset): load the persona again instead of an empty demo.
        const persona = readDemo()
        if (!p.accounts.length && persona) p = await api.loadDemo(persona).catch(() => p)
        const empty = !p.accounts.length
        if (empty) writeDemo(null)
        set((s) => ({
          portfolio: p,
          status: 'ready',
          error: null,
          // Keep history fetched for the same holdings (incl. the boot prefetch that races this request); a first
          // load (no previous portfolio) keeps it too, since that prefetch was made for exactly this portfolio.
          history: s.portfolio && historyKey(s.portfolio) !== historyKey(p) ? {} : s.history,
          isDemo: empty ? false : s.isDemo,
          demoPersona: empty ? null : s.demoPersona,
        }))
        if (p.holdings.length) void get().loadHistory('1M')
        return p
      } catch (e) {
        set({ status: get().portfolio ? 'ready' : 'error', error: message(e) })
        return null
      }
    },

    loadDemo: async (persona = 'maya') => {
      set({ demoLoading: true })
      const before = readDemo()
      // The demo request goes to the demo session (lib/api getSessionId), never to the user's own accounts.
      writeDemo(persona)
      try {
        const p = await api.loadDemo(persona)
        set({ portfolio: p, status: 'ready', error: null, history: {}, isDemo: true, demoPersona: persona })
        void useRisk.getState().refresh()
        void get().loadHistory('1M')
        toast.success(`${personaName(persona)}’s demo portfolio loaded`, { description: `${p.holdings.length} holdings across ${p.accounts.length} accounts.` })
        return true
      } catch (e) {
        writeDemo(before)
        toast.error(message(e))
        return false
      } finally {
        set({ demoLoading: false })
      }
    },

    exitDemo: async () => {
      leaveDemo()
      try {
        // Older builds loaded demos into the user's own session: drop those accounts, keep everything real.
        const p = await api.clearDemo()
        set({ portfolio: p, status: 'ready', error: null })
        if (p.holdings.length) {
          void useRisk.getState().refresh()
          void get().loadHistory('1M')
        } else useRisk.getState().reset()
        return p
      } catch {
        set({ portfolio: null })
        const p = await get().load()
        if (p?.holdings.length) void useRisk.getState().refresh()
        else useRisk.getState().reset()
        return p
      }
    },

    connect: (req) => mutate(`connect:${req.provider}`, () => api.connect(req), (a) => `${a.label} connected · ${a.holdings_count} holdings`),
    importCsv: (file, label) => mutate('csv', () => api.importCsv(file, label), (a) => `Imported ${a.holdings_count} holdings from ${file.name}`),
    manual: (req) => mutate('manual', () => api.manual(req), (a) => `${a.label} added · ${a.holdings_count} holdings`),

    remove: async (id) => {
      set((s) => ({ busy: { ...s.busy, [id]: true } }))
      try {
        await api.deleteAccount(id)
        toast.success('Account removed')
        const p = await get().load({ silent: true })
        if (p?.holdings.length) void useRisk.getState().refresh()
        else useRisk.getState().reset()
      } catch (e) {
        toast.error(message(e))
      } finally {
        set((s) => ({ busy: { ...s.busy, [id]: false } }))
      }
    },

    sync: async (id) => {
      set((s) => ({ busy: { ...s.busy, [`sync:${id}`]: true } }))
      try {
        const a = await api.syncAccount(id)
        toast.success(`${a.label} synced`)
        await afterChange()
      } catch (e) {
        toast.error(message(e))
      } finally {
        set((s) => ({ busy: { ...s.busy, [`sync:${id}`]: false } }))
      }
    },
  }
})
