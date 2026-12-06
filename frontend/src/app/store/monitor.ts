// What changed since yesterday (GET /api/monitor/changes, v3:intel): the forecast vs yesterday and the few things
// that moved it. Cached per portfolio + horizon for 10 minutes: revisiting Today makes no request.
import { useEffect } from 'react'
import { create } from 'zustand'
import { v3Api } from '@/lib/api'
import type { MonitorChanges } from '@/lib/types'
import { portfolioKeyNow, usePortfolioKey } from '../hooks/useWhatIf'

const CHANGES_TTL_MS = 10 * 60_000

interface ChangesState {
  changes: MonitorChanges | null
  status: 'idle' | 'loading' | 'ready' | 'error'
  key: string | null
  at: number
  load: (opts?: { horizon_days?: number; force?: boolean }) => Promise<void>
}

let seq = 0

export const useChanges = create<ChangesState>((set, get) => ({
  changes: null,
  status: 'idle',
  key: null,
  at: 0,
  load: async ({ horizon_days = 90, force = false } = {}) => {
    const pk = portfolioKeyNow()
    if (!pk) return
    const key = `${pk}|${horizon_days}`
    const s = get()
    if (!force && s.key === key && s.changes && Date.now() - s.at < CHANGES_TTL_MS) return
    if (!force && s.key === key && s.status === 'loading') return
    const n = ++seq
    set({ status: s.changes && s.key === key ? 'ready' : 'loading', key, ...(s.key === key ? null : { changes: null }) })
    try {
      const changes = await v3Api.changes({ horizon_days })
      if (n === seq) set({ changes, status: 'ready', at: Date.now() })
    } catch {
      if (n === seq) set({ status: 'error' })
    }
  },
}))

/** The changes for the current portfolio (loads once a portfolio key exists; cached 10 min). */
export function useMonitorChanges(horizon_days = 90) {
  const key = usePortfolioKey()
  const load = useChanges((s) => s.load)
  useEffect(() => {
    if (key) void load({ horizon_days })
  }, [key, horizon_days, load])
  return { changes: useChanges((s) => s.changes), status: useChanges((s) => s.status) }
}
