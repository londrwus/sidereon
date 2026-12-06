// "For you" (docs/ARCHITECTURE.md): the portfolio's own lens, cached per portfolio like the plan.
import { useEffect } from 'react'
import { create } from 'zustand'
import { getForYou } from '@/lib/api'
import type { ForYou } from '@/lib/types'
import { portfolioKeyNow, usePortfolioKey } from '../hooks/useWhatIf'

type Status = 'idle' | 'loading' | 'ready' | 'error'

/** The server caches it 5 min per portfolio; refetch in the background after that. */
const TTL_MS = 5 * 60_000

interface ForYouState {
  data: ForYou | null
  status: Status
  key: string | null
  at: number
  load: (opts?: { force?: boolean }) => Promise<void>
}

let seq = 0

export const useForYou = create<ForYouState>((set, get) => ({
  data: null,
  status: 'idle',
  key: null,
  at: 0,
  load: async ({ force = false } = {}) => {
    const key = portfolioKeyNow()
    if (!key) return
    const s = get()
    if (!force && s.key === key && (s.status === 'loading' || (s.data && Date.now() - s.at < TTL_MS))) return
    const my = ++seq
    // a different portfolio (demo switch) drops the old lens at once instead of showing it under new numbers
    set({ status: s.data && s.key === key ? 'ready' : 'loading', key, data: s.key === key ? s.data : null })
    try {
      const data = await getForYou()
      if (my === seq) set({ data, status: 'ready', at: Date.now() })
    } catch {
      if (my === seq) set({ status: 'error' })
    }
  },
}))

/** Loads the lens once a portfolio key exists (cached per portfolio: revisits make no request). */
export function useForYouData() {
  const key = usePortfolioKey()
  const load = useForYou((s) => s.load)
  useEffect(() => {
    if (key) void load()
  }, [key, load])
  return { data: useForYou((s) => s.data), status: useForYou((s) => s.status) }
}

/** true when protection leads (Today then shows the plan row before the For-you card). */
export const protectFirst = (d: ForYou | null) => !!d && (d.profile.style === 'protect' || d.profile.focus[0] === 'protect')
