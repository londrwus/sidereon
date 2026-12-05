import { lazy, memo, startTransition, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { ArrowRightIcon, CircleNotchIcon, LightningIcon, MagnifyingGlassIcon } from '@phosphor-icons/react'
import { Switch } from '@/components/ui/switch'
import { api, useBackend } from '@/lib/api'
import { compactUsd, pct, prob, VENUE_LABEL } from '@/lib/format'
import type { EventRisk, ExploreResult, ExploreSort, Market, MarketCategory, PricePoint } from '@/lib/types'
import { categoryImage } from '@/lib/types'
import { cn } from '@/lib/utils'
import { AssetLogo } from '../components/v2/AssetLogo'
import { MarketCard, type CardImpact } from '../components/v2/MarketCard'
import {
  cents,
  cleanQuestion,
  deltaLabel,
  deltaTone,
  endsLabel,
  flashClass,
  marketPath,
  MarketArt,
  MarketThumb,
  noPrice,
  useFlash,
  VenueMark,
  yesPrice,
} from '../components/v2/MarketThumb'
import { useExplore } from '../components/v2/TickerTape'
import { usePortfolio } from '../store/portfolio'
import { peekWideRiskEvents, wideRiskEvents } from '../store/risk'

// recharts only feeds the featured sparkline: load it beside the grid instead of in front of it
const OddsChart = lazy(() => import('../components/v2/OddsChart'))

const PAGE = 24
const POLL_MS = 15000
const SORTS: { key: ExploreSort; label: string }[] = [
  { key: 'trending', label: 'Trending' },
  { key: 'movers', label: 'Movers' },
  { key: 'ending', label: 'Ending soon' },
  { key: 'new', label: 'New' },
]
type Tab = ExploreSort | 'holdings'
type VenueFilter = 'all' | 'polymarket' | 'kalshi'

type ExposureWithLogo = EventRisk['exposures'][number] & { logo_url?: string | null }

function catLabel(c: MarketCategory) {
  return c.key === 'tech' ? 'Tech & AI' : c.label
}

function isVenue(m: Market, v: VenueFilter) {
  if (v === 'all') return true
  if (v === 'kalshi') return m.venue === 'kalshi' || m.venue === 'dflow'
  return m.venue === 'polymarket' || m.venue === 'jupiter'
}

function mergeLive(prev: Market[], fresh: Market[]): Market[] {
  const byId = new Map(fresh.map((m) => [m.id, m]))
  let changed = false
  const out = prev.map((m) => {
    const f = byId.get(m.id)
    if (!f) return m
    if (f.prob_yes === m.prob_yes && f.change_24h === m.change_24h && f.volume_usd === m.volume_usd) return m
    changed = true
    return { ...m, ...f }
  })
  return changed ? out : prev
}

/** Background refresh of a list already on screen: keep card identities (and loaded-more pages) when the order holds. */
function revalidate(prev: Market[], fresh: Market[]): Market[] {
  if (prev.length >= fresh.length && fresh.every((m, i) => prev[i]?.id === m.id)) return mergeLive(prev, fresh)
  return fresh
}

// ------------------------------------------------------------------------------- session cache

/**
 * Stale-while-revalidate reads that outlive the screen: a revisit paints the last data at once and refreshes
 * in the background; concurrent reads of one key share a request.
 */
type Entry<T> = { at: number; value?: T; pending?: Promise<T> }
const store = new Map<string, Entry<unknown>>()
const PAGE_TTL = 30_000
const RISK_TTL = 60_000
const CATS_TTL = 5 * 60_000

const peek = <T,>(key: string) => store.get(key)?.value as T | undefined
const isFresh = (key: string, ttl: number) => {
  const e = store.get(key)
  return e?.value !== undefined && Date.now() - e.at < ttl
}
const put = <T,>(key: string, value: T) => void store.set(key, { at: Date.now(), value })

function read<T>(key: string, ttl: number, fetch: () => Promise<T>): Promise<T> {
  const e = store.get(key) as Entry<T> | undefined
  if (e?.pending) return e.pending
  if (e?.value !== undefined && Date.now() - e.at < ttl) return Promise.resolve(e.value)
  const pending = fetch().then(
    (value) => {
      put(key, value)
      return value
    },
    (err) => {
      if (e?.value !== undefined) store.set(key, { at: e.at, value: e.value })
      else store.delete(key)
      throw err
    },
  )
  store.set(key, { at: e?.at ?? 0, value: e?.value, pending })
  return pending
}

/** 'checking' resolves to live data (api.run waits for the health check), so it shares the live keys. */
const modeKey = (mode: string) => (mode === 'offline' ? 'offline' : 'live')
const pageKey = (mode: string, category: string, sort: ExploreSort) => `page|${modeKey(mode)}|${category}|${sort}`
/** First page per (category, sort). The trending one doubles as the featured pool, so it is one request, not two. */
const readPage = (mode: string, category: string, sort: ExploreSort) =>
  read<ExploreResult>(pageKey(mode, category, sort), PAGE_TTL, () => api.explore({ category: category || undefined, sort, limit: PAGE, offset: 0 }))

// ------------------------------------------------------------------------------- cross-venue matching

const STOP = new Set(
  'will the a an be by in on of to for at before after end than more less any is are does do this that 2025 2026 2027 2028 market price yes no what who which happen'.split(' '),
)

const tokenCache = new Map<string, Set<string>>()

/** Memoised per question: the pairwise match below calls this for every poly x kalshi pair on each list update. */
function tokens(q: string): Set<string> {
  let t = tokenCache.get(q)
  if (t) return t
  t = new Set(
    q
      .toLowerCase()
      .replace(/\*\*/g, '')
      .replace(/[^a-z0-9$%. ]+/g, ' ')
      .split(/\s+/)
      .map((w) => w.replace(/\.$/, ''))
      .filter((w) => w.length > 1 && !STOP.has(w)),
  )
  if (tokenCache.size > 5000) tokenCache.clear()
  tokenCache.set(q, t)
  return t
}

function similarity(a: string, b: string): number {
  const A = tokens(a)
  const B = tokens(b)
  if (!A.size || !B.size) return 0
  let inter = 0
  for (const t of A) if (B.has(t)) inter++
  return inter / (A.size + B.size - inter)
}

const isKalshi = (m: Market) => m.venue === 'kalshi' || m.venue === 'dflow'

interface CrossRow {
  key: string
  title: string
  poly: Market
  kalshi: Market
  gap: number
}

/** Cross-venue search results for the session: each seed is searched once, whichever mount asked for it. */
let scan = { mode: '', ids: new Set<string>(), extra: [] as Market[] }
const scanFor = (mode: string) => {
  const k = modeKey(mode)
  if (scan.mode !== k) scan = { mode: k, ids: new Set(), extra: [] }
  return scan
}
const SEEDS = 12

function useCrossVenue(pool: Market[]): { rows: CrossRow[]; scanning: boolean } {
  const mode = useBackend((s) => s.mode)
  const [extra, setExtra] = useState<Market[]>(() => scanFor(mode).extra)
  const [scanning, setScanning] = useState(false)
  const mounted = useRef(true)
  const inflight = useRef(0)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  useEffect(() => setExtra(scanFor(mode).extra), [mode])

  // Seeds come from the head of the first page only: loading more pages or a live re-price never starts new searches.
  const seeds = useMemo(() => pool.slice(0, PAGE).filter((m) => m.category !== 'sports' && m.prob_yes > 0.03 && m.prob_yes < 0.97).slice(0, SEEDS), [pool])
  const todo = seeds.filter((m) => !scanFor(mode).ids.has(m.id))
  const todoKey = todo.map((m) => m.id).join('|')

  useEffect(() => {
    if (!todoKey) return
    const t = setTimeout(() => {
      const s = scanFor(mode)
      const batch = todo.filter((m) => !s.ids.has(m.id))
      if (!batch.length) return
      for (const m of batch) s.ids.add(m.id)
      inflight.current++
      setScanning(true)
      void Promise.allSettled(batch.map((m) => api.searchMarkets(m.question, 8))).then((res) => {
        inflight.current--
        if (s === scan) {
          const seen = new Set(s.extra.map((x) => x.id))
          const add: Market[] = []
          res.forEach((r, i) => {
            if (r.status !== 'fulfilled') return
            for (const m of r.value) {
              if (isKalshi(m) === isKalshi(batch[i]) || seen.has(m.id)) continue
              seen.add(m.id)
              add.push(m)
            }
          })
          if (add.length) s.extra = [...s.extra, ...add]
        }
        if (!mounted.current) return
        startTransition(() => {
          if (s === scan) setExtra(s.extra)
          setScanning(inflight.current > 0)
        })
      })
    }, 350)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [todoKey, mode])

  const rows = useMemo(() => {
    const all = new Map<string, Market>()
    for (const m of [...pool, ...extra]) all.set(m.id, m)
    const polys = [...all.values()].filter((m) => !isKalshi(m))
    const kalshis = [...all.values()].filter(isKalshi)
    const out: CrossRow[] = []
    const used = new Set<string>()
    for (const k of kalshis) {
      let best: Market | null = null
      let bestS = 0
      for (const p of polys) {
        if (used.has(p.id)) continue
        const s = similarity(p.question, k.question)
        if (s > bestS) {
          bestS = s
          best = p
        }
      }
      if (best && bestS >= 0.5) {
        used.add(best.id)
        const title = cleanQuestion(best.question.length <= k.question.length ? best.question : k.question)
        out.push({ key: `${best.id}|${k.id}`, title, poly: best, kalshi: k, gap: Math.abs(best.prob_yes - k.prob_yes) })
      }
    }
    return out.sort((a, b) => b.gap - a.gap)
  }, [pool, extra])

  return { rows, scanning: scanning || todo.length > 0 }
}

// ------------------------------------------------------------------------------------------- pieces

function CategoryChips({ cats, active, onPick }: { cats: MarketCategory[] | null; active: string; onPick: (k: string) => void }) {
  const total = cats?.reduce((s, c) => s + c.count, 0) ?? 0
  const chip = (on: boolean) =>
    cn(
      'inline-flex h-10 shrink-0 items-center gap-2 rounded-lg border pr-3 text-[13px] font-medium transition-colors',
      on ? 'border-transparent bg-[#F4F2EE] text-[#121110]' : 'border-[#2A2724] bg-[#161514] text-text-light hover:border-[#3A3632] hover:bg-[#1C1B19]',
    )
  return (
    <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0">
      <button className={cn(chip(active === ''), 'pl-3.5')} onClick={() => onPick('')}>
        All <span className={cn('font-mono text-[10.5px]', active === '' ? 'text-[#6B6862]' : 'text-text-dim')}>{total ? total.toLocaleString('en-US') : ''}</span>
      </button>
      {cats === null
        ? Array.from({ length: 6 }, (_, i) => <div key={i} className="h-10 w-28 shrink-0 animate-pulse rounded-lg bg-[#1A1918]" />)
        : cats
            .filter((c) => c.count > 0)
            .map((c) => (
              <button key={c.key} className={cn(chip(active === c.key), 'pl-1')} onClick={() => onPick(active === c.key ? '' : c.key)}>
                <img src={categoryImage(c.key)} alt="" width={32} height={32} decoding="async" fetchPriority="low" className="size-8 rounded-md object-cover" />
                {catLabel(c)}
                <span className={cn('font-mono text-[10.5px]', active === c.key ? 'text-[#6B6862]' : 'text-text-dim')}>{c.count.toLocaleString('en-US')}</span>
              </button>
            ))}
    </div>
  )
}

const SparkFallback = () => <div className="h-[64px] animate-pulse rounded bg-white/[0.03]" />

function Featured({ market: m, exposures }: { market: Market; exposures: ExposureWithLogo[] }) {
  const [hist, setHist] = useState<PricePoint[] | null>(() => peek<PricePoint[]>(`hist|${m.id}`) ?? null)
  const flash = useFlash(m.prob_yes)
  useEffect(() => {
    let alive = true
    read(`hist|${m.id}`, RISK_TTL, () => api.history(m.id, '1w', m.prob_yes))
      .then((d) => alive && setHist(d))
      .catch(() => alive && setHist([]))
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.id])
  const top = [...exposures].sort((a, b) => Math.abs(b.impact_yes_usd) - Math.abs(a.impact_yes_usd)).slice(0, 4)
  const ends = endsLabel(m.end_date)
  const href = marketPath(m.id)
  const tagCls = 'inline-flex h-[22px] items-center rounded-[5px] border border-[#2E2B28] px-2 font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase'
  return (
    <div className="grid overflow-hidden rounded-xl border border-[#2A2724] bg-[#161514] md:grid-cols-[minmax(0,340px)_minmax(0,1fr)]">
      <Link to={href} className="relative block h-[200px] md:h-auto">
        <MarketArt market={m} className="absolute inset-0 transition-transform duration-700 hover:scale-[1.03]" />
        <div className="absolute inset-0 bg-gradient-to-b from-transparent to-[#161514] md:bg-gradient-to-r md:from-transparent md:from-55%" />
      </Link>
      <div className="flex min-w-0 flex-col gap-4 p-5 md:p-7 md:pl-4">
        <div className="flex flex-wrap gap-1.5">
          <span className={cn(tagCls, 'border-[#5A4128] text-gold-light')}>Featured</span>
          {m.category && <span className={tagCls}>{m.category === 'tech' ? 'Tech & AI' : m.category}</span>}
          <span className={tagCls}>{VENUE_LABEL[m.venue] ?? m.venue}</span>
          {ends && <span className={tagCls}>Ends {ends}</span>}
        </div>
        <Link to={href} className="font-display text-[26px] leading-[1.15] text-text-light hover:text-white md:text-[32px]">
          {cleanQuestion(m.question)}
        </Link>
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
          <div className="shrink-0">
            <div className={cn('font-display text-[52px] leading-none text-gold-light tabular md:text-[56px]', flashClass(flash))}>{prob(m.prob_yes)}</div>
            <div className="mt-2 font-mono text-[11px] text-text-dim">
              <span className={deltaTone(m.change_24h)}>{deltaLabel(m.change_24h)}</span> today · {compactUsd(m.volume_24h_usd || m.volume_usd)} volume
            </div>
          </div>
          <div className="min-w-0 flex-1">
            {hist === null ? (
              <SparkFallback />
            ) : (
              <Suspense fallback={<SparkFallback />}>
                <OddsChart data={hist} variant="spark" height={64} tone={(m.change_24h ?? 0) < 0 ? 'down' : 'up'} />
              </Suspense>
            )}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:flex">
          <Link to={`${href}?side=yes`} className="grid h-11 place-items-center rounded-lg bg-up/10 px-8 text-[14px] font-medium text-up transition-colors hover:bg-up/18 sm:min-w-[180px]">
            Buy Yes {cents(yesPrice(m))}
          </Link>
          <Link to={`${href}?side=no`} className="grid h-11 place-items-center rounded-lg bg-down/10 px-8 text-[14px] font-medium text-down transition-colors hover:bg-down/18 sm:min-w-[180px]">
            Buy No {cents(noPrice(m))}
          </Link>
        </div>
        {top.length > 0 && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-[#2A2724] pt-4">
            <span className="font-mono text-[10px] tracking-[0.1em] text-text-dim">IF YES, YOUR HOLDINGS</span>
            {top.map((x) => (
              <span key={x.holding_id} className="flex items-center gap-1.5 font-mono text-[11.5px]">
                <AssetLogo symbol={x.symbol} logoUrl={x.logo_url} size={18} />
                <span className="text-text-light">{x.symbol}</span>
                <span className={x.impact_yes_pct < 0 ? 'text-down' : 'text-up'}>{pct(x.impact_yes_pct, { sign: true })}</span>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function MoverRow({ m }: { m: Market }) {
  const flash = useFlash(m.prob_yes)
  return (
    <Link to={marketPath(m.id)} className="group flex items-center gap-3 border-b border-[#2A2724] py-3 last:border-0">
      <MarketThumb market={m} size={44} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13.5px] font-medium text-text-light group-hover:text-white">{cleanQuestion(m.question)}</div>
        <div className="mt-1 truncate font-mono text-[10px] tracking-[0.06em] text-text-dim uppercase">
          {VENUE_LABEL[m.venue]} · {compactUsd(m.volume_usd)} vol
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-0.5">
        <span className={cn('font-display text-[22px] leading-none text-text-light tabular', flashClass(flash))}>{prob(m.prob_yes)}</span>
        <span className={cn('font-mono text-[10px]', deltaTone(m.change_24h))}>{deltaLabel(m.change_24h)}</span>
      </div>
    </Link>
  )
}

function CardSkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border border-[#2A2724] bg-[#161514]">
      <div className="h-[120px] animate-pulse bg-[#1C1B19]" />
      <div className="space-y-3 p-4">
        <div className="h-4 w-4/5 animate-pulse rounded bg-[#232220]" />
        <div className="h-8 w-20 animate-pulse rounded bg-[#232220]" />
        <div className="h-1 animate-pulse rounded bg-[#232220]" />
        <div className="grid grid-cols-2 gap-2">
          <div className="h-[34px] animate-pulse rounded-md bg-[#1E1D1B]" />
          <div className="h-[34px] animate-pulse rounded-md bg-[#1E1D1B]" />
        </div>
      </div>
    </div>
  )
}

function CrossVenueTable({ rows, scanning }: { rows: CrossRow[]; scanning: boolean }) {
  const [all, setAll] = useState(false)
  const shown = all ? rows : rows.slice(0, 5)
  return (
    <section className="rounded-xl border border-[#2A2724] bg-[#161514] p-5 md:p-6">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="font-display text-[24px] leading-tight text-text-light">Same event, different odds</h2>
          <p className="mt-1 text-[13px] text-text-dim">Where Polymarket and Kalshi disagree right now</p>
        </div>
        {rows.length > 5 && (
          <button className="btn btn-sm btn-secondary-dark" onClick={() => setAll((a) => !a)}>
            {all ? 'Show top 5' : `See all ${rows.length} gaps`} <ArrowRightIcon className={cn('size-3.5 transition-transform', all && '-rotate-90')} />
          </button>
        )}
      </div>
      {rows.length === 0 ? (
        <div className="flex items-center gap-3 border-t border-[#2A2724] pt-4 text-[13px] text-text-dim">
          {scanning ? <CircleNotchIcon className="size-4 animate-spin text-gold" /> : <MagnifyingGlassIcon className="size-4 text-gold" />}
          {scanning ? 'Matching the same questions across venues…' : 'Every question on screen trades on one venue only right now. Load more markets or switch category to widen the scan.'}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] text-[13px]">
            <thead>
              <tr className="border-b border-[#2A2724] font-mono text-[10px] tracking-[0.1em] text-text-dim">
                <th className="py-2 text-left font-normal">EVENT</th>
                <th className="w-[110px] py-2 text-right font-normal">POLYMARKET</th>
                <th className="w-[90px] py-2 text-right font-normal">KALSHI</th>
                <th className="w-[80px] py-2 text-right font-normal">GAP</th>
                <th className="w-[90px] py-2 text-right font-normal">VOLUME</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => {
                const cheapYes = r.poly.prob_yes < r.kalshi.prob_yes ? 'poly' : 'kalshi'
                return (
                  <tr key={r.key} className="group border-b border-[#232120] last:border-0">
                    <td className="py-2.5 pr-4">
                      <Link to={marketPath(r.poly.id)} className="flex items-center gap-3 text-text-light group-hover:text-white">
                        <MarketThumb market={r.poly} size={28} />
                        <span className="truncate">{r.title}</span>
                      </Link>
                    </td>
                    <td className="py-2.5 text-right font-mono tabular">
                      <Link to={marketPath(r.poly.id)} className={cn('hover:underline', cheapYes === 'poly' ? 'text-up' : 'text-text-light')}>
                        {prob(r.poly.prob_yes)}
                      </Link>
                    </td>
                    <td className="py-2.5 text-right font-mono tabular">
                      <Link to={marketPath(r.kalshi.id)} className={cn('hover:underline', cheapYes === 'kalshi' ? 'text-up' : 'text-text-light')}>
                        {prob(r.kalshi.prob_yes)}
                      </Link>
                    </td>
                    <td className="py-2.5 text-right font-mono text-gold-light tabular">{Math.round(r.gap * 100)} pts</td>
                    <td className="py-2.5 text-right font-mono text-text-dim tabular">{compactUsd(r.poly.volume_usd + r.kalshi.volume_usd)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="mt-3 font-mono text-[10px] tracking-[0.06em] text-[#6B6862]">GREEN = CHEAPER YES · GAPS CAN REFLECT DIFFERENT RESOLUTION RULES</p>
        </div>
      )}
    </section>
  )
}

const EASE = [0.16, 1, 0.3, 1] as const

/**
 * Grid cell: fade-and-rise on enter, fade on exit. No layout projection: with up to 100 cards, motion's `layout`
 * measured every card (forced sync layout) on each page append, live re-price and filter click.
 */
const GridItem = memo(function GridItem({ m, impact, i, reduce }: { m: Market; impact?: CardImpact; i: number; reduce: boolean }) {
  return (
    <motion.div
      data-mid={m.id}
      initial={reduce ? false : { opacity: 0, y: 18 }}
      animate={{ opacity: 1, y: 0 }}
      exit={reduce ? undefined : { opacity: 0, scale: 0.98, transition: { duration: 0.15 } }}
      transition={{ duration: 0.45, ease: EASE, delay: reduce ? 0 : (i % PAGE) * 0.06 }}
    >
      <MarketCard market={m} impact={impact} />
    </motion.div>
  )
})

/** Price-tick pub/sub so only the tiny live dot re-renders when a poll lands. */
const tickListeners = new Set<() => void>()

/** The "live" dot: one short pulse after each price refresh instead of an infinite animation. */
function LiveDot({ live }: { live: boolean }) {
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!live) return
    const on = () => setN((x) => x + 1)
    tickListeners.add(on)
    return () => void tickListeners.delete(on)
  }, [live])
  return <span key={n} className={cn('size-1.5 rounded-full', live ? 'live-blip bg-up' : 'bg-[#6B6862]')} />
}

/** No pointer/key/scroll input for this long: stop polling (resumes on the next input). */
const IDLE_STOP_MS = 5 * 60_000
let lastInput = Date.now()
if (typeof window !== 'undefined') {
  const mark = () => void (lastInput = Date.now())
  for (const ev of ['pointerdown', 'keydown', 'wheel', 'touchstart', 'scroll'] as const) window.addEventListener(ev, mark, { passive: true, capture: true })
}

// ------------------------------------------------------------------------------------------- screen

export default function Markets() {
  const [params, setParams] = useSearchParams()
  const category = params.get('category') ?? ''
  const tab = (params.get('sort') as Tab | null) ?? 'trending'
  const [venue, setVenue] = useState<VenueFilter>('all')
  const [tradable, setTradable] = useState(false)
  const reduce = useReducedMotion()
  const mode = useBackend((s) => s.mode)
  const portfolio = usePortfolio((s) => s.portfolio)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)

  const exploreSort: ExploreSort = tab === 'holdings' ? 'trending' : tab
  const holdingsCount = portfolio?.holdings.length ?? 0
  const catsKey = `cats|${modeKey(mode)}`
  const risksKey = `risks|${modeKey(mode)}|${holdingsCount}`

  // Everything below starts from the session cache, so a revisit paints instantly and revalidates in the background.
  const [cats, setCats] = useState<MarketCategory[] | null>(() => peek<MarketCategory[]>(catsKey) ?? null)
  const [items, setItems] = useState<Market[]>(() => peek<ExploreResult>(pageKey(mode, category, exploreSort))?.markets ?? [])
  const [total, setTotal] = useState(() => peek<ExploreResult>(pageKey(mode, category, exploreSort))?.total ?? 0)
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>(() => (peek(pageKey(mode, category, exploreSort)) ? 'ready' : 'loading'))
  const [loadingMore, setLoadingMore] = useState(false)
  const [featPool, setFeatPool] = useState<Market[] | null>(() => peek<ExploreResult>(pageKey(mode, category, 'trending'))?.markets ?? null)
  const [risks, setRisks] = useState<EventRisk[] | null>(() => peekWideRiskEvents() ?? null)
  const reqSeq = useRef(0)
  const sentinel = useRef<HTMLDivElement>(null)
  // shared with Home's "Moving now" and the ticker through TickerTape's cached explore (refreshes every minute)
  const moversQ = useExplore({ category: category || undefined, sort: 'movers', limit: 4 })
  const movers = moversQ.data?.markets ?? (moversQ.error ? [] : null)

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params)
    if (v) next.set(k, v)
    else next.delete(k)
    setParams(next, { replace: true })
  }

  useEffect(() => {
    read(catsKey, CATS_TTL, () => api.categories())
      .then(setCats)
      .catch(() => setCats((c) => c ?? []))
  }, [catsKey])

  useEffect(() => {
    let alive = true
    wideRiskEvents()
      .then((r) => alive && setRisks(r))
      .catch(() => alive && setRisks((r) => r ?? []))
    return () => {
      alive = false
    }
  }, [risksKey])

  // first page whenever the query changes: cached page at once, network only when it is stale or missing
  useEffect(() => {
    const my = ++reqSeq.current
    const key = pageKey(mode, category, exploreSort)
    const hit = peek<ExploreResult>(key)
    if (hit) {
      setItems((prev) => revalidate(prev, hit.markets))
      setTotal(hit.total)
      setStatus('ready')
      if (isFresh(key, PAGE_TTL)) return
    } else {
      setStatus('loading')
      setItems([])
    }
    readPage(mode, category, exploreSort)
      .then((r) => {
        if (my !== reqSeq.current) return
        startTransition(() => {
          setItems((prev) => (hit ? revalidate(prev, r.markets) : r.markets))
          setTotal(r.total)
          setStatus('ready')
        })
      })
      .catch(() => my === reqSeq.current && !hit && setStatus('error'))
  }, [category, exploreSort, mode])

  // featured follows the category; when the tab is Trending this is the same cached request as the grid's first page
  useEffect(() => {
    let alive = true
    const key = pageKey(mode, category, 'trending')
    const hit = peek<ExploreResult>(key)
    if (hit) setFeatPool((prev) => (prev ? revalidate(prev, hit.markets) : hit.markets))
    if (hit && isFresh(key, PAGE_TTL)) return
    readPage(mode, category, 'trending')
      .then((r) => alive && setFeatPool((prev) => (prev && hit ? revalidate(prev, r.markets) : r.markets)))
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [category, mode])

  const loadMore = useCallback(() => {
    if (loadingMore || status !== 'ready' || items.length >= total || tab === 'holdings') return
    const my = reqSeq.current
    setLoadingMore(true)
    api
      .explore({ category: category || undefined, sort: exploreSort, limit: PAGE, offset: items.length })
      .then((r) => {
        if (my !== reqSeq.current) return
        setItems((prev) => [...prev, ...r.markets.filter((m) => !prev.some((p) => p.id === m.id))])
        setTotal(r.total)
      })
      .catch(() => undefined)
      .finally(() => setLoadingMore(false))
  }, [loadingMore, status, items.length, total, tab, category, exploreSort])

  useEffect(() => {
    const el = sentinel.current
    if (!el) return
    const io = new IntersectionObserver((e) => e[0]?.isIntersecting && loadMore(), { rootMargin: '600px 0px' })
    io.observe(el)
    return () => io.disconnect()
  }, [loadMore])

  // live: re-price the cards actually on screen every 15 s (one request for that window, not every loaded card;
  // movers refresh through the shared explore cache). Stops while the tab is hidden or after 5 min without input.
  const live = useRef({ category, exploreSort, items, mode })
  useEffect(() => {
    live.current = { category, exploreSort, items, mode }
  })
  const gridRef = useRef<HTMLDivElement>(null)
  const onScreen = useRef(new Set<string>())
  useEffect(() => {
    const tick = async () => {
      if (document.hidden || Date.now() - lastInput > IDLE_STOP_MS) return
      const { category: c, exploreSort: s, items: its, mode: md } = live.current
      let offset = 0
      let limit = PAGE
      const idx: number[] = []
      its.forEach((m, i) => onScreen.current.has(m.id) && idx.push(i))
      if (idx.length) {
        offset = Math.max(0, idx[0] - 4)
        limit = Math.min(48, idx[idx.length - 1] + 1 + 4 - offset)
        if (offset === 0) limit = Math.max(limit, PAGE)
      }
      const my = reqSeq.current
      try {
        const page = await api.explore({ category: c || undefined, sort: s, limit, offset })
        if (offset === 0) put(pageKey(md, c, s), { ...page, markets: page.markets.slice(0, PAGE) })
        if (my !== reqSeq.current) return
        for (const l of tickListeners) l()
        // one low-priority commit; mergeLive keeps unchanged cards' identity so their memo bails out
        startTransition(() => {
          setItems((prev) => mergeLive(prev, page.markets))
          setTotal(page.total)
          setFeatPool((f) => (f ? mergeLive(f, page.markets) : f))
        })
      } catch {
        /* keep last prices */
      }
    }
    const t = setInterval(() => void tick(), POLL_MS)
    return () => clearInterval(t)
  }, [])

  const impactById = useMemo(() => {
    const map = new Map<string, CardImpact>()
    for (const r of risks ?? []) {
      const x = [...(r.exposures as ExposureWithLogo[])].sort((a, b) => Math.abs(b.impact_yes_usd) - Math.abs(a.impact_yes_usd))[0]
      if (x && Math.abs(x.impact_yes_usd) >= 1) map.set(r.market.id, { symbol: x.symbol, usd: x.impact_yes_usd, logoUrl: x.logo_url, outcome: 'YES' })
    }
    return map
  }, [risks])

  const holdingMarkets = useMemo(
    () =>
      (risks ?? [])
        .filter((r) => r.swing_usd > 0 || r.exposures.some((x) => Math.abs(x.impact_yes_usd) + Math.abs(x.impact_no_usd) > 0))
        .filter((r) => !category || r.market.category === category)
        .map((r) => r.market),
    [risks, category],
  )

  const featured = useMemo(() => {
    if (!featPool?.length) return null
    const touches = new Set((risks ?? []).filter((r) => r.swing_usd > 0).map((r) => r.market.id))
    const contested = (m: Market) => m.prob_yes > 0.08 && m.prob_yes < 0.92
    const nonSport = (m: Market) => category === 'sports' || m.category !== 'sports'
    return (
      featPool.find((m) => touches.has(m.id) && contested(m) && nonSport(m)) ??
      featPool.find((m) => contested(m) && nonSport(m) && m.image) ??
      featPool.find((m) => contested(m) && nonSport(m)) ??
      featPool[0]
    )
  }, [featPool, risks, category])
  const source = tab === 'holdings' ? holdingMarkets : items
  const visible = useMemo(() => source.filter((m) => isVenue(m, venue) && (!tradable || m.solana?.tradable)), [source, venue, tradable])
  useEffect(() => {
    const grid = gridRef.current
    onScreen.current.clear()
    if (!grid) return
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const id = (e.target as HTMLElement).dataset.mid
          if (!id) continue
          if (e.isIntersecting) onScreen.current.add(id)
          else onScreen.current.delete(id)
        }
      },
      { rootMargin: '200px 0px' },
    )
    grid.querySelectorAll<HTMLElement>('[data-mid]').forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [visible])
  const featuredExposures = useMemo(() => ((risks ?? []).find((r) => r.market.id === featured?.id)?.exposures ?? []) as ExposureWithLogo[], [risks, featured])
  const { rows: crossRows, scanning } = useCrossVenue(items)
  const tradableCount = items.filter((m) => m.solana?.tradable).length
  const allTotal = cats?.reduce((s, c) => s + c.count, 0) ?? total
  const hasMore = tab !== 'holdings' && items.length < total
  const loading = tab === 'holdings' ? risks === null : status === 'loading'

  return (
    <div className="space-y-6 pb-10 md:space-y-8">
      <header className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div className="space-y-2">
          <h1 className="font-display text-[36px] leading-none text-text-light md:text-[40px]">Markets</h1>
          <p className="flex flex-wrap items-center gap-x-2 text-[13.5px] text-text-dim">
            <span className="inline-flex items-center gap-1.5">
              <LiveDot live={mode === 'live'} />
              {allTotal ? `${allTotal.toLocaleString('en-US')} live markets` : 'Live markets'} from Polymarket and Kalshi
            </span>
            {items.length > 0 && (
              <span>
                · {tradableCount} of the {items.length} shown tradable on Solana via Jupiter
              </span>
            )}
          </p>
        </div>
        <label className="inline-flex h-10 cursor-pointer items-center gap-2.5 self-start rounded-lg border border-[#2A2724] bg-[#161514] px-3 text-[13px] text-text-light md:self-auto">
          <Switch checked={tradable} onCheckedChange={setTradable} aria-label="Tradable on Solana only" />
          Tradable on Solana
        </label>
      </header>

      <CategoryChips cats={cats} active={category} onPick={(k) => setParam('category', k)} />

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_440px]">
        {featured && risks !== null ? (
          <motion.div initial={reduce ? false : { opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}>
            <Featured market={featured} exposures={featuredExposures} />
          </motion.div>
        ) : (
          <div className="h-[340px] animate-pulse rounded-xl border border-[#2A2724] bg-[#161514]" />
        )}
        <section className="rounded-xl border border-[#2A2724] bg-[#161514] px-5 pt-5 pb-2">
          <div className="mb-1 flex items-baseline justify-between">
            <h2 className="font-display text-[24px] text-text-light">Biggest movers</h2>
            <span className="font-mono text-[10px] tracking-[0.1em] text-text-dim">24H</span>
          </div>
          {movers === null ? (
            <div className="space-y-3 py-2">
              {Array.from({ length: 4 }, (_, i) => (
                <div key={i} className="h-[56px] animate-pulse rounded-lg bg-white/[0.03]" />
              ))}
            </div>
          ) : movers.length ? (
            movers.map((m) => <MoverRow key={m.id} m={m} />)
          ) : (
            <p className="py-6 text-[13px] text-text-dim">Nothing moved much in the last day.</p>
          )}
        </section>
      </div>

      <div className="sticky top-0 z-20 -mx-4 flex flex-col gap-3 border-b border-[#2A2724] bg-[#121110]/97 px-4 pt-2 md:static md:mx-0 md:flex-row md:items-center md:justify-between md:bg-transparent md:px-0">
        <nav className="-mb-px flex gap-1 overflow-x-auto [scrollbar-width:none]" aria-label="Sort markets">
          {[...SORTS, { key: 'holdings' as const, label: 'For your holdings' }].map((s) => {
            const on = tab === s.key
            return (
              <button
                key={s.key}
                onClick={() => setParam('sort', s.key === 'trending' ? '' : s.key)}
                className={cn('relative shrink-0 px-3 pt-1 pb-3 text-[14px] transition-colors', on ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
              >
                {s.key === 'holdings' && <LightningIcon weight="fill" className="mr-1 inline size-3.5 text-gold" />}
                {s.label}
                {s.key === 'holdings' && risks && holdingMarkets.length > 0 && <span className="text-text-dim"> · {holdingMarkets.length}</span>}
                {on && <motion.span layoutId="mk-tab" layoutDependency={tab} className="absolute inset-x-3 bottom-0 h-0.5 rounded bg-gold-light" />}
              </button>
            )
          })}
        </nav>
        <div className="flex gap-1 pb-2 md:pb-3">
          {(['all', 'polymarket', 'kalshi'] as const).map((v) => (
            <button
              key={v}
              onClick={() => setVenue(v)}
              className={cn('inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[13px] transition-colors', venue === v ? 'bg-[#2A2724] text-text-light' : 'text-text-dim hover:text-text-light')}
            >
              {v !== 'all' && <VenueMark venue={v} size={16} />}
              {v === 'all' ? 'All venues' : VENUE_LABEL[v]}
            </button>
          ))}
        </div>
      </div>

      {tab === 'holdings' && !holdingsCount ? (
        <div className="flex flex-col items-center gap-4 rounded-xl border border-[#2A2724] bg-[#161514] px-6 py-14 text-center">
          <img src="/assets/objects/compass.webp" alt="" width={96} height={96} loading="lazy" decoding="async" className="h-24 w-24 object-contain" />
          <div className="font-display text-[26px] text-text-light">See the markets that move your money</div>
          <p className="max-w-md text-[13.5px] text-text-dim">Connect an account, or load the demo portfolio, and this tab lists every market with a dollar impact on what you hold.</p>
          <div className="flex gap-2">
            <button className="btn btn-md btn-primary" onClick={() => void loadDemo()} disabled={demoLoading}>
              {demoLoading && <CircleNotchIcon className="animate-spin" />} Load the demo portfolio
            </button>
            <Link to="/app/accounts" className="btn btn-md btn-secondary">
              Connect accounts
            </Link>
          </div>
        </div>
      ) : loading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {Array.from({ length: 8 }, (_, i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      ) : status === 'error' && tab !== 'holdings' ? (
        <div className="rounded-xl border border-[#2A2724] bg-[#161514] px-6 py-12 text-center text-[13.5px] text-text-dim">
          Markets did not load.{' '}
          <button className="text-gold-light hover:underline" onClick={() => setParam('category', category)}>
            Try again
          </button>
        </div>
      ) : visible.length === 0 ? (
        <div className="rounded-xl border border-[#2A2724] bg-[#161514] px-6 py-12 text-center text-[13.5px] text-text-dim">
          No markets match these filters{hasMore ? ' in what is loaded yet' : ''}.{' '}
          {hasMore ? (
            <button className="text-gold-light hover:underline" onClick={loadMore}>
              Load more
            </button>
          ) : (
            <button
              className="text-gold-light hover:underline"
              onClick={() => {
                setVenue('all')
                setTradable(false)
              }}
            >
              Clear filters
            </button>
          )}
        </div>
      ) : (
        <div ref={gridRef} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          <AnimatePresence initial={!reduce}>
            {visible.map((m, i) => (
              <GridItem key={m.id} m={m} impact={impactById.get(m.id)} i={i} reduce={!!reduce} />
            ))}
          </AnimatePresence>
        </div>
      )}

      {hasMore && status === 'ready' && (
        <div ref={sentinel} className="flex justify-center pt-2">
          <button className="btn btn-md btn-secondary" onClick={loadMore} disabled={loadingMore}>
            {loadingMore ? <CircleNotchIcon className="animate-spin" /> : null}
            {loadingMore ? 'Loading' : `Load more · ${(total - items.length).toLocaleString('en-US')} left`}
          </button>
        </div>
      )}

      <CrossVenueTable rows={crossRows} scanning={scanning} />

    </div>
  )
}
