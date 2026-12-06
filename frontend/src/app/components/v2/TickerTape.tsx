import { memo, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { useReducedMotion } from 'motion/react'
import { api, useBackend } from '@/lib/api'
import { prob } from '@/lib/format'
import type { ExploreResult, ExploreSort } from '@/lib/types'
import { cn } from '@/lib/utils'
import { deltaLabel, deltaTone, marketPath, MarketThumb } from './MarketThumb'
import { usePauseOffscreen } from '../../motion/Loader'
import { useRisk } from '../../store/risk'

// ------------------------------------------------------------------------------------------------ cached explore

type Query = { category?: string; sort?: ExploreSort; limit?: number }
const cache = new Map<string, { at: number; value?: ExploreResult; pending?: Promise<ExploreResult> }>()
const TTL = 60_000

export function fetchExplore(q: Query, force = false): Promise<ExploreResult> {
  const key = JSON.stringify(q)
  const hit = cache.get(key)
  if (hit?.pending) return hit.pending
  if (!force && hit?.value && Date.now() - hit.at < TTL) return Promise.resolve(hit.value)
  const pending = api.explore(q).then(
    (value) => {
      cache.set(key, { at: Date.now(), value })
      return value
    },
    (e) => {
      cache.delete(key)
      throw e
    },
  )
  cache.set(key, { at: hit?.at ?? 0, value: hit?.value, pending })
  return pending
}

/** Synchronous read of the explore cache (any age), for first renders. */
export function peekExplore(q: Query): ExploreResult | undefined {
  return cache.get(JSON.stringify(q))?.value
}

/** Shared, cached /markets/explore read (Home, ticker tape, live count); refreshes every minute while mounted. */
export function useExplore(q: Query) {
  const key = JSON.stringify(q)
  const mode = useBackend((s) => s.mode)
  // Keyed state: when the query changes, the new key's cached result shows in the same render (not the old key's
  // data until the next microtask).
  const [state, setState] = useState<{ key: string; data: ExploreResult | null }>(() => ({ key, data: cache.get(key)?.value ?? null }))
  const data = state.key === key ? state.data : (cache.get(key)?.value ?? null)
  const [error, setError] = useState(false)
  useEffect(() => {
    let alive = true
    const run = (force = false) =>
      fetchExplore(JSON.parse(key) as Query, force)
        .then((r) => {
          if (alive) {
            setState({ key, data: r })
            setError(false)
          }
        })
        .catch(() => alive && setError(true))
    void run()
    const t = setInterval(() => !document.hidden && void run(true), TTL)
    return () => {
      alive = false
      clearInterval(t)
    }
  }, [key, mode])
  return { data, loading: !data && !error, error }
}

/** Live market count = what Explore actually lists (open, undecided, no duplicate twins, two outcomes per event),
 * not the raw index size (which also holds decided markets and every rung of a ladder). */
export function useLiveCount(): number | null {
  const { data } = useExplore({ sort: 'trending', limit: 4 })
  return data?.total || null
}

// ------------------------------------------------------------------------------------------------ tape

function shortTitle(q: string, max = 34) {
  const s = q.replace(/^Will (the )?/i, '').replace(/\?$/, '')
  const t = s.charAt(0).toUpperCase() + s.slice(1)
  return t.length > max ? `${t.slice(0, max - 1).trimEnd()}…` : t
}

/**
 * Scrolling strip of the biggest 24h movers (CSS .m-tape: composited transform, paused on hover, offscreen and on a
 * hidden tab). Static, scrollable row under reduced motion. The first data fades in over the static placeholder.
 */
export const TickerTape = memo(function TickerTape({ className }: { className?: string }) {
  const { data } = useExplore({ sort: 'movers', limit: 16 })
  const reduce = useReducedMotion()
  const ref = useRef<HTMLDivElement>(null)
  usePauseOffscreen(ref)
  // The events that move the user's money lead the tape (gold dot); the day's movers fill the rest.
  const mine = useRisk((s) => s.events)
  const items = useMemo(() => {
    const own = mine.slice(0, 8).map((e) => e.market)
    const ids = new Set(own.map((m) => m.id))
    return [...own, ...(data?.markets ?? []).filter((m) => !ids.has(m.id))].slice(0, 16)
  }, [mine, data])
  const ownIds = useMemo(() => new Set(mine.slice(0, 8).map((e) => e.market.id)), [mine])
  // Fade only when the placeholder was on screen first; a cached tape renders straight away.
  const [placeholderShown] = useState(() => items.length === 0)
  const row = (dup: boolean) => (
    <ul className="flex shrink-0 items-center gap-8 pr-8" aria-hidden={dup || undefined}>
      {items.map((m) => (
        <li key={m.id}>
          <Link
            to={marketPath(m.id)}
            tabIndex={dup ? -1 : undefined}
            className="flex items-center gap-2 text-[12px] whitespace-nowrap text-[#A9A49B] transition-colors hover:text-text-light"
          >
            {ownIds.has(m.id) && <span aria-label="Moves your portfolio" className="size-1.5 rounded-full bg-gold" />}
            <MarketThumb market={m} size={18} className="rounded" priority={dup ? 'low' : 'auto'} />
            <span>{shortTitle(m.event_title && m.outcome_label && !m.event_title.includes('__') ? `${m.event_title} · ${m.outcome_label}` : m.question)}</span>
            <span className="font-mono text-text-light tabular">{prob(m.prob_yes)}</span>
            <span className={cn('font-mono text-[11px] tabular', deltaTone(m.change_24h))}>{deltaLabel(m.change_24h, 'short').replace(' ', '')}</span>
          </Link>
        </li>
      ))}
    </ul>
  )
  return (
    <div ref={ref} className={cn('relative h-9 overflow-hidden border-b border-[#2A2724] bg-[#0B0A09]', className)} aria-label="Biggest 24h movers">
      {items.length === 0 ? (
        <div className="flex h-full items-center gap-8 px-6">
          {Array.from({ length: 6 }, (_, i) => (
            <span key={i} className="h-2.5 w-40 rounded bg-[#1C1B19]" />
          ))}
        </div>
      ) : reduce ? (
        <div className="flex h-full items-center overflow-x-auto px-6 [scrollbar-width:none]">{row(false)}</div>
      ) : (
        <div className={cn('h-full', placeholderShown && 'm-fade-in')}>
          <div className="m-tape flex h-full items-center" style={{ ['--m-tape-dur' as string]: `${Math.max(40, items.length * 6)}s` } as CSSProperties}>
            {row(false)}
            {row(true)}
          </div>
        </div>
      )}
      <div className="pointer-events-none absolute inset-y-0 left-0 w-10 bg-gradient-to-r from-[#0B0A09] to-transparent" />
      <div className="pointer-events-none absolute inset-y-0 right-0 w-10 bg-gradient-to-l from-[#0B0A09] to-transparent" />
    </div>
  )
})

export default TickerTape
