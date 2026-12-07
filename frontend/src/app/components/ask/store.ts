// Ask's "What if" answers (POST /ask/belief). Kept in a module store so a revisit shows the same conversation without a
// new request. Each entry remembers how many analyst turns existed when it was asked, so the page can interleave
// What-if answers with the analyst chat (useChat) in the order they were asked.
import { create } from 'zustand'
import { api } from '@/lib/api'
import type { BeliefResult } from '@/lib/types'
import { useChat } from '../../store/chat'

export interface WhatIfEntry {
  id: string
  text: string
  /** analyst turns that existed when this was asked (interleaving key) */
  at: number
  /** "MY PORTFOLIO · NEXT 90 DAYS" under the question */
  meta: string
  status: 'loading' | 'done' | 'error' | 'stopped'
  startedAt: number
  result?: BeliefResult
  /** the user's probability, drives the stake / edge; re-priced after a drag */
  conviction?: number
  /** re-pricing after a conviction change */
  repricing?: boolean
  error?: string
}

interface AskState {
  entries: WhatIfEntry[]
  ask: (text: string, opts: { conviction?: number | null; meta: string }) => void
  setConviction: (id: string, v: number) => void
  stop: () => void
  retry: (id: string) => void
  clear: () => void
}

const uid = () => Math.random().toString(36).slice(2, 10)
/** latest request per entry: a stale answer (stopped, superseded by a drag) is dropped */
const seqs = new Map<string, number>()
const timers = new Map<string, ReturnType<typeof setTimeout>>()
let seq = 0

export const useAsk = create<AskState>((set, get) => {
  const patch = (id: string, p: Partial<WhatIfEntry>) => set((s) => ({ entries: s.entries.map((e) => (e.id === id ? { ...e, ...p } : e)) }))

  const run = async (id: string, text: string, conviction?: number | null, reprice = false) => {
    const my = ++seq
    seqs.set(id, my)
    try {
      const r = await api.belief({ text, conviction: conviction ?? undefined })
      if (seqs.get(id) !== my) return
      patch(id, { status: 'done', result: r, repricing: false, ...(reprice ? null : { conviction: conviction ?? r.user_prob }) })
    } catch (e) {
      if (seqs.get(id) !== my) return
      const msg = e instanceof Error ? e.message : 'Could not price that.'
      // a failed re-price keeps the answer that is already there
      if (reprice) patch(id, { repricing: false })
      else patch(id, { status: 'error', error: msg })
    }
  }

  return {
    entries: [],
    ask: (text, { conviction, meta }) => {
      const t = text.trim()
      if (!t) return
      const id = uid()
      const entry: WhatIfEntry = { id, text: t, at: useChat.getState().turns.length, meta, status: 'loading', startedAt: Date.now() }
      set((s) => ({ entries: [...s.entries, entry] }))
      void run(id, t, conviction)
    },
    setConviction: (id, v) => {
      const e = get().entries.find((x) => x.id === id)
      if (!e?.result) return
      patch(id, { conviction: v })
      clearTimeout(timers.get(id))
      if (Math.abs(v - e.result.user_prob) < 0.005) return
      timers.set(
        id,
        setTimeout(() => {
          patch(id, { repricing: true })
          void run(id, e.text, v, true)
        }, 260),
      )
    },
    stop: () => {
      for (const e of get().entries) if (e.status === 'loading') seqs.delete(e.id)
      set((s) => ({ entries: s.entries.map((e) => (e.status === 'loading' ? { ...e, status: 'stopped' } : e)) }))
    },
    retry: (id) => {
      const e = get().entries.find((x) => x.id === id)
      if (!e) return
      patch(id, { status: 'loading', error: undefined, startedAt: Date.now() })
      void run(id, e.text, e.conviction)
    },
    clear: () => {
      seqs.clear()
      for (const t of timers.values()) clearTimeout(t)
      timers.clear()
      set({ entries: [] })
    },
  }
})

/** Local mirror of the backend's sizing, used optimistically while a new conviction is re-priced. */
export function localSizing(you: number, crowd: number, total: number) {
  const shrunk = 0.5 * you + 0.5 * crowd
  const ev = crowd > 0 ? shrunk / crowd - 1 : 0
  const kelly = crowd < 1 ? Math.max(0, (shrunk - crowd) / (1 - crowd)) / 4 : 0
  return { ev, stake: Math.min(kelly * total, total * 0.02) }
}

/** "You believe: X (about 65% likely)." -> "X"; "Will the Fed cut…?" -> "the Fed cut…" (the mock prefixes "Not: "). */
export function cleanClaim(s: string) {
  let c = s
    .replace(/^you (believe|think)[:,]?\s*/i, '')
    .replace(/\s*\(about \d+% likely\)\.?$/i, '')
    .replace(/^Not:\s*/i, 'not ')
    .replace(/[.?]$/, '')
    .trim()
  c = c.replace(/^(not )?(will|does|do|is|are|can|has|have)\s+(there\s+be\s+)?/i, '$1')
  return /^(not )?[A-Z][a-z]/.test(c) ? c.replace(/^(not )?([A-Z])/, (_, n: string | undefined, ch: string) => `${n ?? ''}${ch.toLowerCase()}`) : c
}
