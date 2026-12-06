import { createContext, lazy, memo, startTransition, Suspense, useCallback, useContext, useDeferredValue, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { motion } from 'motion/react'
import { ArrowRightIcon, LightningIcon, MagnifyingGlassIcon } from '@phosphor-icons/react'
import { Switch } from '@/components/ui/switch'
import { api, searchMarketsBatch, useBackend } from '@/lib/api'
import { compactUsd, pct, prob, VENUE_LABEL } from '@/lib/format'
import type { EventRisk, ExploreResult, ExploreSort, Market, MarketCategory, PricePoint } from '@/lib/types'
import { categoryImage } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useWorldStatus } from '@/lib/world'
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
import { DUR, EASE, iVar, Orbit, Ticker, useFirstVisit } from '../motion'
import { usePortfolio } from '../store/portfolio'
import { peekWideRiskEvents, useRisk, wideRiskEvents } from '../store/risk'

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
type VenueFilter = 'all' | 'polymarket' | 'kalshi' | 'world'

type ExposureWithLogo = EventRisk['exposures'][number] & { logo_url?: string | null }

function catLabel(c: MarketCategory) {
  return c.key === 'tech' ? 'Tech & AI' : c.label
}

function isVenue(m: Market, v: VenueFilter) {
  if (v === 'all') return true
  if (v === 'kalshi') return m.venue === 'kalshi' || m.venue === 'dflow'
  if (v === 'world') return m.venue === 'world'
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
type IdleWindow = Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number; cancelIdleCallback?: (id: number) => void }

/** Turns true (and stays true) at the first idle moment after `armed` is true. */
function useIdleArm(armed: boolean) {
  const [on, setOn] = useState(false)
  useEffect(() => {
    if (on || !armed) return
    const w = window as IdleWindow
    if (w.requestIdleCallback) {
      const id = w.requestIdleCallback(() => setOn(true), { timeout: 2500 })
      return () => w.cancelIdleCallback?.(id)
    }
    const id = window.setTimeout(() => setOn(true), 1200)
    return () => window.clearTimeout(id)
  }, [on, armed])
  return on
}

/**
 * Cross-venue pairs for the table. The search scan is one batched request (POST /markets/search/batch), started only
 * when `enabled`: after the grid has settled and the page is idle, so it never competes with the first screen.
 */
function useCrossVenue(pool: Market[], enabled: boolean): { rows: CrossRow[]; scanning: boolean } {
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
    if (!todoKey || !enabled) return
    const t = setTimeout(() => {
      const s = scanFor(mode)
      const batch = todo.filter((m) => !s.ids.has(m.id))
      if (!batch.length) return
      for (const m of batch) s.ids.add(m.id)
      inflight.current++
      setScanning(true)
      void searchMarketsBatch(batch.map((m) => m.question), 8)
        .then((res) => {
          if (s !== scan) return
          const seen = new Set(s.extra.map((x) => x.id))
          const add: Market[] = []
          res.forEach((found, i) => {
            for (const m of found ?? []) {
              if (isKalshi(m) === isKalshi(batch[i]) || seen.has(m.id)) continue
              seen.add(m.id)
              add.push(m)
            }
          })
          if (add.length) s.extra = [...s.extra, ...add]
        })
        .catch(() => {
          // let a later mount retry these seeds
          for (const m of batch) s.ids.delete(m.id)
        })
        .finally(() => {
          inflight.current--
          if (!mounted.current) return
          startTransition(() => {
            if (s === scan) setExtra(s.extra)
            setScanning(inflight.current > 0)
          })
        })
    }, 350)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [todoKey, mode, enabled])

  const rows = useMemo(() => {
    if (!enabled) return []
    const all = new Map<string, Market>()
    for (const m of [...pool, ...extra]) all.set(m.id, m)
    const polys = [...all.values()].filter((m) => !isKalshi(m) && m.venue !== 'world')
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
  }, [pool, extra, enabled])

  return { rows, scanning: scanning || todo.length > 0 }
}

// ------------------------------------------------------------------------------------------- motion

/**
 * Screen choreography (Pen "App motion v1", rows 02 + 07): header -> chips -> featured + movers -> sort bar -> grid,
 * CSS only (.m-enter: transform + opacity). `first` = first visit this session; `t0` = screen mount.
 */
type Choreo = { first: boolean; t0: number }
const ChoreoCtx = createContext<Choreo>({ first: false, t0: 0 })
/** Content that lands this long after the screen mounted (data, a filter switch) rises in at once, without the
 * screen's choreography delay. */
const LATE_MS = 300
type Arrival = { cls: string; delay: number }
const STATIC: Arrival = { cls: '', delay: 0 }

/**
 * A block's entrance, decided once when the calling component mounts (mount it when its data lands) and frozen, so a
 * background refresh or re-render never restarts it. First visit: plays with the choreography `delay` (ms).
 * Revisit: content already cached at mount paints static; content that lands later still rises in, at once.
 */
function useArrival(delay = 0): Arrival {
  const ch = useContext(ChoreoCtx)
  const [a] = useState(() => {
    const late = performance.now() - ch.t0 > LATE_MS
    return ch.first || late ? { cls: 'm-enter', delay: late ? 0 : delay } : STATIC
  })
  return a
}

/** Style for an arrival: the choreography delay plus the item's stagger index (motion.css caps it at 12). */
const arrStyle = (a: Arrival, i = 0, style?: CSSProperties) => iVar(i, { ...style, ['--m-delay' as string]: `${a.delay}ms` })

/** One block that enters with the choreography (see useArrival). Key it to replay on a content swap. */
function Arrive({ as: C = 'div', delay = 0, className, children }: { as?: 'div' | 'header'; delay?: number; className?: string; children: ReactNode }) {
  const a = useArrival(delay)
  return (
    <C className={cn(a.cls, className)} style={arrStyle(a)}>
      {children}
    </C>
  )
}

/** Indicator slide for the small tab bars (shared layout on one element, never on a list). */
const PILL = { duration: DUR.ui, ease: EASE }

// ------------------------------------------------------------------------------------------- pieces

/**
 * Chips sit in a horizontal scroller that clips vertically, so they fade in (opacity only, 40 ms steps, capped)
 * instead of rising.
 */
function chipIn(a: Arrival, i = 0): { cls: string; style?: CSSProperties } {
  if (!a.cls) return { cls: '' }
  return { cls: 'm-fade-in', style: { ['--m-delay' as string]: `${a.delay + Math.min(i, 12) * 40}ms` } as CSSProperties }
}

/** The category chips, mounted when the list lands: they stagger in after "All" (40 ms steps). */
function CatChips({ cats, active, onPick, chip }: { cats: MarketCategory[]; active: string; onPick: (k: string) => void; chip: (on: boolean) => string }) {
  const rest = useArrival(60)
  return cats
    .filter((c) => c.count > 0)
    .map((c, i) => (
      <button key={c.key} className={cn(chip(active === c.key), 'pl-1', chipIn(rest, i + 1).cls)} style={chipIn(rest, i + 1).style} onClick={() => onPick(active === c.key ? '' : c.key)}>
        <img src={categoryImage(c.key, 'sm')} alt="" width={32} height={32} decoding="async" fetchPriority="low" className="size-8 rounded-md object-cover" />
        {catLabel(c)}
        <span className={cn('font-mono text-[10.5px]', active === c.key ? 'text-[#6B6862]' : 'text-text-dim')}>{c.count.toLocaleString('en-US')}</span>
      </button>
    ))
}

function CategoryChips({ cats, active, onPick }: { cats: MarketCategory[] | null; active: string; onPick: (k: string) => void }) {
  const total = cats?.reduce((s, c) => s + c.count, 0) ?? 0
  const lead = useArrival(60)
  const chip = (on: boolean) =>
    cn(
      'm-press inline-flex h-10 shrink-0 items-center gap-2 rounded-lg border pr-3 text-[13px] font-medium transition-colors duration-200',
      on ? 'border-transparent bg-[#F4F2EE] text-[#121110]' : 'border-[#2A2724] bg-[#161514] text-text-light hover:border-[#3A3632] hover:bg-[#1C1B19]',
    )
  return (
    <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0">
      <button className={cn(chip(active === ''), 'pl-3.5', chipIn(lead).cls)} style={chipIn(lead).style} onClick={() => onPick('')}>
        All <span className={cn('font-mono text-[10.5px]', active === '' ? 'text-[#6B6862]' : 'text-text-dim')}>{total ? total.toLocaleString('en-US') : ''}</span>
      </button>
      {cats === null
        ? Array.from({ length: 6 }, (_, i) => <div key={i} className="h-10 w-28 shrink-0 rounded-lg bg-[#1A1918]" />)
        : <CatChips cats={cats} active={active} onPick={onPick} chip={chip} />}
    </div>
  )
}

const SparkFallback = () => <div className="h-[64px] rounded bg-white/[0.03]" />

function Featured({ market: m, exposures }: { market: Market; exposures: ExposureWithLogo[] }) {
  const [hist, setHist] = useState<PricePoint[] | null>(() => peek<PricePoint[]>(`hist|${m.id}`) ?? null)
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
        <MarketArt market={m} priority="high" className="absolute inset-0 transition-transform duration-700 ease-[cubic-bezier(0.16,1,0.3,1)] hover:scale-[1.03] motion-reduce:transition-none" />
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
            <div className="font-display text-[52px] leading-none text-gold-light md:text-[56px]">
              {/* counts in once (a revisit starts from the last shown value), tint flash on a live re-price */}
              <Ticker value={m.prob_yes} format={prob} flash memoryKey={`mk-feat|${m.id}`} />
            </div>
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
          <Link to={`${href}?side=yes`} className="m-press grid h-11 place-items-center rounded-lg bg-up/10 px-8 text-[14px] font-medium text-up transition-colors hover:bg-up/18 sm:min-w-[180px]">
            Buy Yes {cents(yesPrice(m))}
          </Link>
          <Link to={`${href}?side=no`} className="m-press grid h-11 place-items-center rounded-lg bg-down/10 px-8 text-[14px] font-medium text-down transition-colors hover:bg-down/18 sm:min-w-[180px]">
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

function MoverRow({ m, arrival, i }: { m: Market; arrival: Arrival; i: number }) {
  const flash = useFlash(m.prob_yes)
  // class + delay frozen at mount: a refresh that reorders the movers never restarts an entrance
  const [enter] = useState(() => ({ cls: arrival.cls, style: arrStyle(arrival, i) }))
  return (
    <Link to={marketPath(m.id)} className={cn('group flex items-center gap-3 border-b border-[#2A2724] py-3 last:border-0', enter.cls)} style={enter.style}>
      <MarketThumb market={m} size={44} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13.5px] font-medium text-text-light transition-colors duration-200 group-hover:text-white">{cleanQuestion(m.question)}</div>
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

/** Mounted when the movers land: rows stagger in once. */
function MoverRows({ movers }: { movers: Market[] }) {
  const rows = useArrival(220)
  return movers.map((m, i) => <MoverRow key={m.id} m={m} arrival={rows} i={i} />)
}

/** Biggest movers: the panel enters with the featured row, its rows stagger in once they land. */
function MoversPanel({ movers }: { movers: Market[] | null }) {
  const panel = useArrival(160)
  return (
    <section className={cn('rounded-xl border border-[#2A2724] bg-[#161514] px-5 pt-5 pb-2', panel.cls)} style={arrStyle(panel)}>
      <div className="mb-1 flex items-baseline justify-between">
        <h2 className="font-display text-[24px] text-text-light">Biggest movers</h2>
        <span className="font-mono text-[10px] tracking-[0.1em] text-text-dim">24H</span>
      </div>
      {movers === null ? (
        <div className="space-y-3 py-2">
          {Array.from({ length: 4 }, (_, i) => (
            <div key={i} className="h-[56px] rounded-lg bg-white/[0.03]" />
          ))}
        </div>
      ) : movers.length ? (
        <MoverRows movers={movers} />
      ) : (
        <p className="m-fade-in py-6 text-[13px] text-text-dim">Nothing moved much in the last day.</p>
      )}
    </section>
  )
}

function CardSkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border border-[#2A2724] bg-[#161514]">
      <div className="h-[120px] bg-[#1C1B19]" />
      <div className="space-y-3 p-4">
        <div className="h-4 w-4/5 rounded bg-[#232220]" />
        <div className="h-8 w-20 rounded bg-[#232220]" />
        <div className="h-1 rounded bg-[#232220]" />
        <div className="grid grid-cols-2 gap-2">
          <div className="h-[34px] rounded-md bg-[#1E1D1B]" />
          <div className="h-[34px] rounded-md bg-[#1E1D1B]" />
        </div>
      </div>
    </div>
  )
}

/** `armed` once the grid above has settled (first page in, all slices mounted). */
function CrossVenueTable({ pool, armed }: { pool: Market[]; armed: boolean }) {
  const enabled = useIdleArm(armed)
  // pairing every Polymarket x Kalshi question is O(n^2): keep it out of the commit that appends a page
  const deferredPool = useDeferredValue(pool)
  const { rows, scanning } = useCrossVenue(deferredPool, enabled)
  const [all, setAll] = useState(false)
  const shown = all ? rows : rows.slice(0, 5)
  // nothing to compare on screen: no card at all rather than a sentence explaining why
  if (!rows.length && !scanning) return null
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
          {scanning ? <Orbit size={16} label="Matching questions across venues" /> : <MagnifyingGlassIcon className="size-4 text-gold" />}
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
                  <tr key={r.key} className="m-fade-in group border-b border-[#232120] last:border-0">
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

/** Grid filter keys whose entrance already played this session: a revisit (or a filter you come back to) paints static. */
const playedGrids = new Set<string>()

/**
 * Grid cell. Entrance is CSS only (.m-enter on the first 12 cells, 40 ms steps): no motion component per card, no
 * exit animation and no layout projection (with 300+ cards those measured every card on each append / re-price).
 * Whether it plays is frozen at mount, so a re-render or a re-index never restarts it.
 */
const GridItem = memo(function GridItem({ m, impact, i, play }: { m: Market; impact?: CardImpact; i: number; play: boolean }) {
  const ch = useContext(ChoreoCtx)
  const [enter] = useState(() => {
    if (!play || i >= 12) return null
    // on the screen's first paint the cards wait for the blocks above (240 ms); later (data, a filter) they go at once
    const delay = performance.now() - ch.t0 < LATE_MS ? 240 : 0
    return { cls: 'm-enter', style: iVar(i, { ['--m-delay' as string]: `${delay}ms` }) }
  })
  return (
    <div
      data-mid={m.id}
      // offscreen cards skip style, layout and paint; 2px of padding keeps the card's hover lift inside the clip
      className={cn('-mt-0.5 pt-0.5 [contain-intrinsic-size:auto_330px] [content-visibility:auto]', enter?.cls)}
      style={enter?.style}
    >
      <MarketCard market={m} impact={impact} artPriority={i < 8 ? 'auto' : 'low'} grow={!!enter} />
    </div>
  )
})

/**
 * The grid container for one filter set. Its entrance plays once per set per session: the set counts as seen once
 * its grid has stayed up for a moment (a one-commit stale render during a switch does not count).
 */
function CardGrid({ listKey, gridRef, children }: { listKey: string; gridRef: RefObject<HTMLDivElement | null>; children: (play: boolean) => ReactNode }) {
  const [play] = useState(() => !playedGrids.has(listKey))
  useEffect(() => {
    const t = setTimeout(() => playedGrids.add(listKey), 800)
    return () => clearTimeout(t)
  }, [listKey])
  return (
    <div ref={gridRef} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {children(play)}
    </div>
  )
}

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

/** Cards mounted per commit: a loaded page (or a filter switch over 100+ loaded cards) mounts over a few frames. */
const SLICE = 12

/**
 * `list` rendered progressively: the first 2 slices at once, then one more slice per frame in a transition, so
 * appending a page or switching filters never mounts every card in one long frame. Restarts when `resetKey` changes.
 */
function useProgressive<T>(list: T[], resetKey: string): { shown: T[]; filling: boolean } {
  const [st, setSt] = useState({ key: resetKey, n: SLICE * 2 })
  let n = st.n
  if (st.key !== resetKey) {
    n = SLICE * 2
    setSt({ key: resetKey, n })
  }
  const filling = n < list.length
  useEffect(() => {
    if (!filling) return
    const id = requestAnimationFrame(() => startTransition(() => setSt((x) => ({ ...x, n: x.n + SLICE }))))
    return () => cancelAnimationFrame(id)
  }, [filling, n])
  return { shown: filling ? list.slice(0, n) : list, filling }
}

// ------------------------------------------------------------------------------------------- screen

export default function Markets() {
  const [params, setParams] = useSearchParams()
  const category = params.get('category') ?? ''
  const tab = (params.get('sort') as Tab | null) ?? 'trending'
  const [venue, setVenue] = useState<VenueFilter>('all')
  const worldOn = useWorldStatus()?.enabled ?? false
  const [tradable, setTradable] = useState(false)
  const first = useFirstVisit('markets')
  const [t0] = useState(() => performance.now())
  const choreo = useMemo(() => ({ first, t0 }), [first, t0])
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

  // The wide (top 30) event list waits for the store's own top-12 request when that one is in flight: both read the
  // same per-session analysis, so the second answers from it instead of the two racing. No holdings: no request.
  const storeEventsLoading = useRisk((s) => s.eventsStatus === 'loading')
  const portfolioLoaded = portfolio !== null
  useEffect(() => {
    if (portfolioLoaded && !holdingsCount) {
      setRisks((r) => r ?? [])
      return
    }
    if (storeEventsLoading) return
    let alive = true
    wideRiskEvents()
      .then((r) => alive && setRisks(r))
      .catch(() => alive && setRisks((r) => r ?? []))
    return () => {
      alive = false
    }
  }, [risksKey, storeEventsLoading, portfolioLoaded, holdingsCount])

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

  const holdingMarkets = useMemo(
    () =>
      (risks ?? [])
        .filter((r) => r.swing_usd > 0 || r.exposures.some((x) => Math.abs(x.impact_yes_usd) + Math.abs(x.impact_no_usd) > 0))
        .filter((r) => !category || r.market.category === category)
        .map((r) => r.market),
    [risks, category],
  )

  const source = tab === 'holdings' ? holdingMarkets : items
  const visible = useMemo(() => source.filter((m) => isVenue(m, venue) && (!tradable || m.solana?.tradable)), [source, venue, tradable])
  const listKey = `${category}|${tab}|${venue}|${tradable}`
  const { shown, filling } = useProgressive(visible, listKey)


  const loadMore = useCallback(() => {
    if (loadingMore || filling || status !== 'ready' || items.length >= total || tab === 'holdings') return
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
  }, [loadingMore, filling, status, items.length, total, tab, category, exploreSort])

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
  }, [shown])
  const featuredExposures = useMemo(() => ((risks ?? []).find((r) => r.market.id === featured?.id)?.exposures ?? []) as ExposureWithLogo[], [risks, featured])
  const tradableCount = items.filter((m) => m.solana?.tradable).length
  const allTotal = cats?.reduce((s, c) => s + c.count, 0) ?? total
  const hasMore = tab !== 'holdings' && items.length < total
  const loading = tab === 'holdings' ? risks === null : status === 'loading'

  return (
    <ChoreoCtx.Provider value={choreo}>
    <div className="space-y-6 pb-10 md:space-y-8">
      <Arrive as="header" className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div className="space-y-2">
          <h1 className="font-display text-[36px] leading-none text-text-light md:text-[40px]">Explore</h1>
          <p className="flex flex-wrap items-center gap-x-2 text-[13.5px] text-text-dim">
            <span className="inline-flex items-center gap-1.5">
              <LiveDot live={mode === 'live'} />
              {allTotal ? `${allTotal.toLocaleString('en-US')} live markets` : 'Live markets'} from {worldOn ? 'Polymarket, Kalshi and World' : 'Polymarket and Kalshi'}
            </span>
            {items.length > 0 && (
              <span>
                · {tradableCount} of {items.length} tradable on Solana
              </span>
            )}
          </p>
        </div>
        <label className="inline-flex h-10 cursor-pointer items-center gap-2.5 self-start rounded-lg border border-[#2A2724] bg-[#161514] px-3 text-[13px] text-text-light md:self-auto">
          <Switch checked={tradable} onCheckedChange={setTradable} aria-label="Tradable on Solana only" />
          Tradable on Solana
        </label>
      </Arrive>

      <CategoryChips cats={cats} active={category} onPick={(k) => setParam('category', k)} />

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_440px]">
        {featured && risks !== null ? (
          // keyed: a new featured market (category switch) rises in instead of swapping in place
          <Arrive key={featured.id} delay={120}>
            <Featured market={featured} exposures={featuredExposures} />
          </Arrive>
        ) : (
          <div className="h-[340px] rounded-xl border border-[#2A2724] bg-[#161514]" />
        )}
        <MoversPanel movers={movers} />
      </div>

      <Arrive delay={200} className="sticky top-0 z-20 -mx-4 flex flex-col gap-3 border-b border-[#2A2724] bg-[#121110]/97 px-4 pt-2 md:static md:mx-0 md:flex-row md:items-center md:justify-between md:bg-transparent md:px-0">
        <nav className="-mb-px flex gap-1 overflow-x-auto [scrollbar-width:none]" aria-label="Sort markets">
          {[...SORTS, { key: 'holdings' as const, label: 'For your holdings' }].map((s) => {
            const on = tab === s.key
            return (
              <button
                key={s.key}
                onClick={() => setParam('sort', s.key === 'trending' ? '' : s.key)}
                className={cn('relative shrink-0 px-3 pt-1 pb-3 text-[14px] transition-colors duration-200', on ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
              >
                {s.key === 'holdings' && <LightningIcon weight="fill" className="mr-1 inline size-3.5 text-gold" />}
                {s.label}
                {s.key === 'holdings' && risks && holdingMarkets.length > 0 && <span className="text-text-dim"> · {holdingMarkets.length}</span>}
                {on && <motion.span layoutId="mk-tab" layoutDependency={tab} transition={PILL} className="absolute inset-x-3 bottom-0 h-0.5 rounded bg-gold-light" />}
              </button>
            )
          })}
        </nav>
        <div className="flex gap-1 pb-2 md:pb-3">
          {(['all', 'polymarket', 'kalshi', 'world'] as const).map((v) => {
            const soon = v === 'world' && !worldOn
            return (
              <button
                key={v}
                onClick={() => setVenue(v)}
                disabled={soon}
                title={soon ? 'World odds on Solana are connecting soon' : undefined}
                className={cn('m-press relative inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[13px] transition-colors duration-200', venue === v ? 'text-text-light' : 'text-text-dim hover:text-text-light', soon && 'pointer-events-none opacity-55')}
              >
                {venue === v && <motion.span layoutId="mk-venue" layoutDependency={venue} transition={PILL} className="absolute inset-0 rounded-lg bg-[#2A2724]" />}
                {v !== 'all' && <VenueMark venue={v} size={16} className="relative" />}
                <span className="relative">{v === 'all' ? 'All venues' : VENUE_LABEL[v]}</span>
                {soon && <span className="eyebrow relative text-[9px] text-gold">Soon</span>}
              </button>
            )
          })}
        </div>
      </Arrive>

      {tab === 'holdings' && !holdingsCount ? (
        <div className="m-enter flex flex-col items-center gap-4 rounded-xl border border-[#2A2724] bg-[#161514] px-6 py-14 text-center">
          <img src="/assets/objects/compass.webp" alt="" width={96} height={96} loading="lazy" decoding="async" className="h-24 w-24 object-contain" />
          <div className="font-display text-[26px] text-text-light">See the markets that move your money</div>
          <p className="max-w-md text-[13.5px] text-text-dim">Connect an account, or load the demo portfolio, and this tab lists every market with a dollar impact on what you hold.</p>
          <div className="flex gap-2">
            <button className="btn btn-md btn-primary" onClick={() => void loadDemo()} disabled={demoLoading}>
              {demoLoading && <Orbit className="text-current" label="Loading the demo portfolio" />} Load the demo portfolio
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
        <div className="m-fade-in rounded-xl border border-[#2A2724] bg-[#161514] px-6 py-12 text-center text-[13.5px] text-text-dim">
          Markets did not load.{' '}
          <button className="text-gold-light hover:underline" onClick={() => setParam('category', category)}>
            Try again
          </button>
        </div>
      ) : visible.length === 0 ? (
        <div className="m-fade-in rounded-xl border border-[#2A2724] bg-[#161514] px-6 py-12 text-center text-[13.5px] text-text-dim">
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
        // keyed by the filter set: a switch remounts the cells so the new set rises in together (no mix of moved and
        // new cards); a background refresh keeps the key and never replays
        <CardGrid key={listKey} listKey={listKey} gridRef={gridRef}>
          {(play) => shown.map((m, i) => <GridItem key={m.id} m={m} impact={impactById.get(m.id)} i={i} play={play} />)}
        </CardGrid>
      )}

      {hasMore && status === 'ready' && (
        <div ref={sentinel} className="flex justify-center pt-2">
          <button className="btn btn-md btn-secondary m-press" onClick={loadMore} disabled={loadingMore}>
            {loadingMore ? <Orbit className="text-current" label="Loading more markets" /> : null}
            {loadingMore ? 'Loading' : `Load more · ${(total - items.length).toLocaleString('en-US')} left`}
          </button>
        </div>
      )}

      <CrossVenueTable pool={items} armed={status === 'ready' && !filling && !loadingMore} />

    </div>
    </ChoreoCtx.Provider>
  )
}
