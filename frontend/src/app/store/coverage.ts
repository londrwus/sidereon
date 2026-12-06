import { create } from 'zustand'
import { coverageApi } from '@/lib/api'
import type { CoverageResponse } from '@/lib/coverage'

const TTL_MS = 30_000
const INDEXER_LAG_MS = 8_000

interface CoverageState {
  data: CoverageResponse | null
  status: 'idle' | 'loading' | 'ready' | 'error'
  wallet: string | null
  at: number
  load: (wallet?: string | null, fresh?: boolean) => Promise<void>
}

let seq = 0

export const useCoverage = create<CoverageState>()((set, get) => ({
  data: null,
  status: 'idle',
  wallet: null,
  at: 0,
  load: async (wallet = get().wallet, fresh = false) => {
    const s = get()
    const same = (wallet ?? null) === s.wallet
    if (!fresh && same && s.data && Date.now() - s.at < TTL_MS) return
    const my = ++seq
    set({ status: s.data && same ? s.status : 'loading', wallet: wallet ?? null })
    try {
      const data = await coverageApi.get({ wallet, fresh })
      if (my === seq) set({ data, status: 'ready', at: Date.now() })
    } catch {
      if (my === seq) set({ status: 'error' })
    }
  },
}))

/** After a protection is signed: read the chain now, and again once the venues' indexers have caught up. */
export function refreshCoverage(wallet?: string | null) {
  const load = useCoverage.getState().load
  void load(wallet ?? undefined, true)
  setTimeout(() => void load(wallet ?? undefined, true), INDEXER_LAG_MS)
}
