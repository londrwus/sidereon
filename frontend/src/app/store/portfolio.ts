import { create } from 'zustand'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import type { Account, ConnectRequest, HistoryRange, ManualAccountRequest, Portfolio, ValuePoint } from '@/lib/types'
import { useRisk } from './risk'

type Status = 'idle' | 'loading' | 'ready' | 'error'

const DEMO_KEY = 'sidereon.demo'
function readDemo() {
  try {
    return localStorage.getItem(DEMO_KEY) === '1'
  } catch {
    return false
  }
}
function writeDemo(on: boolean) {
  try {
    if (on) localStorage.setItem(DEMO_KEY, '1')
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
  /** true while the loaded portfolio is Maya's demo (greeting, demo hints) */
  isDemo: boolean
  /** value history per range; `at` = fetch time (ms) */
  history: Partial<Record<HistoryRange, { points: ValuePoint[]; at: number }>>
  historyLoading: Partial<Record<HistoryRange, boolean>>
  loadHistory: (range: HistoryRange, opts?: { force?: boolean }) => Promise<ValuePoint[]>
  load: (opts?: { silent?: boolean }) => Promise<Portfolio | null>
  loadDemo: () => Promise<boolean>
  connect: (req: ConnectRequest) => Promise<Account | null>
  importCsv: (file: File, label?: string) => Promise<Account | null>
  manual: (req: ManualAccountRequest) => Promise<Account | null>
  remove: (id: string) => Promise<void>
  sync: (id: string) => Promise<void>
}

const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.')

export const usePortfolio = create<PortfolioState>((set, get) => {
  async function afterChange(account?: Account) {
    const p = await get().load({ silent: true })
    if (p?.holdings.length) void useRisk.getState().refresh()
    return account ?? null
  }

  async function mutate<T extends Account>(key: string, fn: () => Promise<T>, success: (a: T) => string) {
    set((s) => ({ busy: { ...s.busy, [key]: true } }))
    try {
      const acc = await fn()
      toast.success(success(acc))
      return await afterChange(acc)
    } catch (e) {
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
    isDemo: readDemo(),
    history: {},
    historyLoading: {},

    loadHistory: async (range, opts) => {
      const cached = get().history[range]
      if (cached && !opts?.force && Date.now() - cached.at < 60_000) return cached.points
      set((s) => ({ historyLoading: { ...s.historyLoading, [range]: true } }))
      try {
        const points = await api.portfolioHistory(range)
        set((s) => ({ history: { ...s.history, [range]: { points, at: Date.now() } } }))
        return points
      } catch {
        return cached?.points ?? []
      } finally {
        set((s) => ({ historyLoading: { ...s.historyLoading, [range]: false } }))
      }
    },

    load: async (opts) => {
      if (!opts?.silent) set({ status: get().portfolio ? 'ready' : 'loading', error: null })
      try {
        const p = await api.portfolio()
        const empty = !p.accounts.length
        if (empty) writeDemo(false)
        set((s) => ({ portfolio: p, status: 'ready', error: null, history: {}, isDemo: empty ? false : s.isDemo }))
        return p
      } catch (e) {
        set({ status: get().portfolio ? 'ready' : 'error', error: message(e) })
        return null
      }
    },

    loadDemo: async () => {
      set({ demoLoading: true })
      try {
        const p = await api.loadDemo()
        writeDemo(true)
        set({ portfolio: p, status: 'ready', error: null, history: {}, isDemo: true })
        void useRisk.getState().refresh()
        toast.success('Maya’s demo portfolio loaded', { description: `${p.holdings.length} holdings across ${p.accounts.length} accounts.` })
        return true
      } catch (e) {
        toast.error(message(e))
        return false
      } finally {
        set({ demoLoading: false })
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
