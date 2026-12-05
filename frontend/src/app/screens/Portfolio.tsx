import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion, useReducedMotion } from 'motion/react'
import { ArrowRightIcon, CaretDownIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { PROVIDER_LABEL, VENUE_LABEL, pct, prob, relativeTime, usd } from '@/lib/format'
import type { Account, EventRisk, HedgeQuote, Holding, HistoryRange, Portfolio as P } from '@/lib/types'
import { cn } from '@/lib/utils'
import { holdingRisks, shortQuestion } from '../derive'
import { BigMoney, EmptyState, GhostButton, GoldButton, PrimaryButton, useNarrow } from '../components/kit'
import { groupOf, type AllocKey } from '../components/v2/alloc'
import { AssetLogo, venueLogo } from '../components/v2/AssetLogo'
import { EventRow, worstOutcome } from '../components/v2/EventRow'
import { MarketCard, type CardImpact } from '../components/v2/MarketCard'
import { marketPath, MarketThumb } from '../components/v2/MarketThumb'
import { Skeleton, SkeletonCard, SkeletonRows, SkeletonText } from '../components/v2/Skeleton'
import { useExplore, useLiveCount } from '../components/v2/TickerTape'
import { usePortfolio } from '../store/portfolio'
import { downside, hedgedShare, useRisk } from '../store/risk'
import { useUi } from '../store/ui'
import { peekQuote, quote } from './quotes'
import { DUR, EASE, Reveal, Stagger, StaggerItem, Ticker, iVar, useFirstVisit, useFlash } from '../motion'

// Charts (recharts) load off the critical path: the hero value, holdings and events paint first.
const loadValueChart = () => import('../components/v2/ValueChart')
const loadDonut = () => import('../components/v2/AllocationDonut')
const ValueChart = lazy(loadValueChart)
const AllocationDonut = lazy(loadDonut)
// Fetch the chart chunks as soon as there is a portfolio with holdings to chart (in parallel with the screen's first
// render), but never for an empty portfolio (onboarding) or while /portfolio is still loading on a slow link.
if (typeof window !== 'undefined') {
  const warm = () => {
    void loadValueChart()
    void loadDonut()
  }
  if (usePortfolio.getState().portfolio?.holdings.length) warm()
  else {
    const off = usePortfolio.subscribe((st) => {
      if (st.portfolio?.holdings.length) {
        off()
        warm()
      }
    })
  }
}

/** One tree per breakpoint instead of CSS-hidden duplicates (Tailwind md = 768px, lg = 1024px). */
const useMd = () => !useNarrow(767)
const useLg = () => !useNarrow(1023)

// Ticker formatters (run per frame while a number counts: keep them cheap, Intl formatters are cached in lib/format)
const fmtSignedCents = (v: number) => usd(v, { sign: true, cents: true })
const fmtNegUsd = (v: number) => usd(-Math.abs(v))
const fmtPctInt = (v: number) => `${Math.round(v)}%`
/** Literal classes so Tailwind emits them: CSS stagger index for components that only take a className. */
const I_VAR = ['[--i:0]', '[--i:1]', '[--i:2]', '[--i:3]'] as const
const RANGES: HistoryRange[] = ['1D', '1W', '1M', '1Y']
const RANGE_WORD: Record<HistoryRange, string> = { '1D': 'today', '1W': 'past week', '1M': 'past month', '1Y': 'past year' }

/** change_24h_pct is in percent (1.66 = +1.66%). */
const chg = (h: Holding) => (h.change_24h_pct ?? 0) / 100

function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <section className={cn('rounded-xl border border-[#2A2724] bg-[#161514]', className)}>{children}</section>
}

function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase', className)}>{children}</div>
}

function Signed({ v, children, className }: { v: number; children: ReactNode; className?: string }) {
  return <span className={cn('tabular', v > 0 ? 'text-up' : v < 0 ? 'text-down' : 'text-text-dim', className)}>{children}</span>
}

/** A number that tints up/down for 600 ms when `value` changes after mount (live refresh); no re-render per frame. */
function FlashNum({ value, children, className }: { value: number; children: ReactNode; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  useFlash(ref, value)
  return (
    <span ref={ref} className={className}>
      {children}
    </span>
  )
}

function greeting() {
  const h = new Date().getHours()
  return h < 5 ? 'Good evening' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

function usMarketOpen(now = new Date()) {
  const ny = new Date(now.toLocaleString('en-US', { timeZone: 'America/New_York' }))
  const d = ny.getDay()
  const m = ny.getHours() * 60 + ny.getMinutes()
  return d > 0 && d < 6 && m >= 570 && m < 960
}

function accountKind(a: Account): string {
  if (a.provider === 'solana') return `Solana wallet · ${a.address ? 'live' : 'synced'}`
  if (a.provider === 'polymarket') return 'Prediction market · live'
  if (a.provider === 'trading212') return 'Broker · API key'
  if (a.provider === 'ibkr') return 'Broker · CSV import'
  if (a.provider === 'evm') return 'EVM wallet · live'
  return PROVIDER_LABEL[a.provider] ?? a.provider
}

function AccountLogo({ a, size = 32 }: { a: Account; size?: number }) {
  const src = venueLogo(a.label.split(' ')[0]) ?? venueLogo(a.provider)
  return <AssetLogo symbol={a.label} logoUrl={src} assetClass="other" size={size} square />
}

// ------------------------------------------------------------------------------------------------ header

function Header({ p }: { p: P }) {
  const isDemo = usePortfolio((s) => s.isDemo)
  const events = useRisk((s) => s.events)
  const openHedge = useUi((s) => s.openHedge)
  const navigate = useNavigate()
  const last = p.accounts.reduce((m, a) => (a.last_synced > m ? a.last_synced : m), '')
  const top = [...events].sort((a, b) => downside(b) - downside(a))[0]
  const date = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })
  return (
    <StaggerItem i={0} className="hidden items-end justify-between gap-4 md:flex">
      <div className="flex flex-col gap-1.5">
        <h1 className="font-display text-[36px] leading-[1.05] text-text-light">
          {greeting()}
          {isDemo ? ', Maya' : ''}
        </h1>
        <p className="text-[13px] text-text-dim">
          {date} · {p.accounts.length} account{p.accounts.length === 1 ? '' : 's'} synced {relativeTime(last)} · US markets {usMarketOpen() ? 'open' : 'closed'}
        </p>
      </div>
      <div className="flex gap-2.5">
        <GhostButton onClick={() => navigate('/app/connect')}>Add account</GhostButton>
        <GoldButton onClick={() => (top ? openHedge(top.market.id) : navigate('/app/hedges'))}>Protect portfolio</GoldButton>
      </div>
    </StaggerItem>
  )
}

// ------------------------------------------------------------------------------------------------ net worth

function RangeTabs({ value, onChange, className }: { value: HistoryRange; onChange: (r: HistoryRange) => void; className?: string }) {
  const at = Math.max(0, RANGES.indexOf(value))
  return (
    <div role="tablist" aria-label="Chart range" className={cn('relative flex rounded-lg border border-[#2A2724] bg-[#121110] p-[3px]', className)}>
      {/* equal-width tabs: the pill slides by its own width (transform only) */}
      <span
        aria-hidden
        className="pointer-events-none absolute inset-y-[3px] left-[3px] rounded-md bg-[#2A2826] transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none"
        style={{ width: `calc((100% - 6px) / ${RANGES.length})`, transform: `translate3d(${at * 100}%, 0, 0)` }}
      />
      {RANGES.map((r) => (
        <button
          key={r}
          role="tab"
          aria-selected={value === r}
          onClick={() => onChange(r)}
          className={cn('relative h-7 flex-1 rounded-md px-3 font-mono text-[11px] transition-colors', value === r ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
        >
          {r}
        </button>
      ))}
    </div>
  )
}

function useHistory(range: HistoryRange) {
  const entry = usePortfolio((s) => s.history[range])
  const loading = usePortfolio((s) => !!s.historyLoading[range])
  const loadHistory = usePortfolio((s) => s.loadHistory)
  useEffect(() => {
    if (!entry) void loadHistory(range)
  }, [entry, range, loadHistory])
  return { points: entry?.points ?? [], loading: loading || !entry }
}

function StatsStrip({ p }: { p: P }) {
  const sim = useRisk((s) => s.simulation)
  const simStatus = useRisk((s) => s.simStatus)
  const horizon = useRisk((s) => s.horizon)
  const events = useRisk((s) => s.events)
  const hedges = useRisk((s) => s.hedges)
  const movers = p.holdings.filter((h) => h.change_24h_pct != null && !['cash', 'prediction'].includes(groupOf(h.asset_class)))
  const best = [...movers].sort((a, b) => chg(b) - chg(a))[0]
  const worst = [...movers].sort((a, b) => chg(a) - chg(b))[0]
  const share = hedgedShare(events, hedges)
  const cell = (label: string, body: ReactNode) => (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Eyebrow>{label}</Eyebrow>
      <div className="truncate font-mono text-[13px]">{body}</div>
    </div>
  )
  return (
    <div className="grid grid-cols-2 gap-x-6 gap-y-4 border-t border-[#2A2724] pt-5 sm:grid-cols-4">
      {cell(
        'Best today',
        best ? (
          <>
            <span className="text-up">{best.symbol}</span>&nbsp;&nbsp;<Signed v={chg(best)}>{pct(chg(best), { sign: true })}</Signed>
          </>
        ) : (
          <span className="text-text-dim">—</span>
        ),
      )}
      {cell(
        'Worst today',
        worst && chg(worst) < 0 ? (
          <>
            <span className="text-down">{worst.symbol}</span>&nbsp;&nbsp;<Signed v={chg(worst)}>{pct(chg(worst), { sign: true })}</Signed>
          </>
        ) : (
          <span className="text-text-dim">Nothing down</span>
        ),
      )}
      {cell(
        `${sim?.horizon_days ?? horizon}D value at risk`,
        <Reveal ready={!!sim || (simStatus !== 'loading' && simStatus !== 'idle')} skeleton={<Skeleton className="mt-0.5 h-3.5 w-20" />}>
          {sim ? (
            <Link to="/app/risk" className="text-down hover:underline" title="95% value at risk: the loss you would exceed in 1 of 20 simulated paths">
              <Ticker value={Math.abs(sim.var95_usd)} format={fmtNegUsd} from={false} />
            </Link>
          ) : (
            <span className="text-text-dim">—</span>
          )}
        </Reveal>,
      )}
      {cell(
        'Hedged',
        <>
          <Ticker value={Math.round(share * 100)} format={fmtPctInt} from={false} flash className="text-gold-light" />
          <span className="text-text-dim">&nbsp;&nbsp;·&nbsp;&nbsp;</span>
          <Link to="/app/hedges" className="text-gold-light hover:underline">
            Protect →
          </Link>
        </>,
      )}
    </div>
  )
}

function ChartFallback({ height, className }: { height: number; className?: string }) {
  return <Skeleton className={cn('w-full', className)} style={{ height }} />
}

/** Owns the range so a 1D/1W/1M/1Y click re-renders this card only; one chart for the current breakpoint. */
function NetWorth({ p }: { p: P }) {
  const [range, setRange] = useState<HistoryRange>('1M')
  const md = useMd()
  const { points, loading } = useHistory(range)
  const first = points[0]?.value_usd
  const rangeCh = first != null ? p.total_value_usd - first : null
  const rangePct = first ? (rangeCh ?? 0) / first : 0
  const todayPct = p.change_24h_pct / 100
  // count the hero in on the first visit of the session only; revisits show the value at once (live changes flash)
  const firstVisit = useFirstVisit('home-money')
  const countFrom = firstVisit ? undefined : false
  if (md)
    return (
      <Card className="flex flex-col gap-5 p-6">
        <div className="flex items-start justify-between gap-4">
          <Eyebrow>Net worth · all accounts</Eyebrow>
          <RangeTabs value={range} onChange={setRange} className="w-[240px]" />
        </div>
        <div className="-mt-1 flex flex-wrap items-end gap-x-6 gap-y-2">
          <BigMoney value={p.total_value_usd} animateIn={firstVisit} className="text-[60px] tracking-[-0.01em]" decimalsClassName="text-[#5E5A54]" />
          <div className="mb-2 flex flex-col gap-1 font-mono text-[13px] tabular">
            <Signed v={p.change_24h_usd}>
              <Ticker value={p.change_24h_usd} format={fmtSignedCents} from={countFrom} flash />
              &nbsp;&nbsp;({pct(todayPct, { sign: true, digits: 2 })})&nbsp;&nbsp;today
            </Signed>
            {range !== '1D' && (
              <Reveal ready={rangeCh != null} skeleton={<Skeleton className="h-3.5 w-52" />}>
                {rangeCh != null && (
                  <Signed v={rangeCh}>
                    {/* memoryKey: a range switch counts from the previous range's change to the new one */}
                    <Ticker value={rangeCh} format={fmtSignedCents} memoryKey="home-range-ch" duration={DUR.data * 0.7} />
                    &nbsp;&nbsp;({pct(rangePct, { sign: true, digits: 2 })})&nbsp;&nbsp;{RANGE_WORD[range]}
                  </Signed>
                )}
              </Reveal>
            )}
          </div>
        </div>
        <Suspense fallback={<ChartFallback height={232} />}>
          <ValueChart data={points} range={range} loading={loading} height={232} />
        </Suspense>
        <StatsStrip p={p} />
      </Card>
    )

  // mobile hero (afCan)
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <Eyebrow>
          Net worth · {p.accounts.length} account{p.accounts.length === 1 ? '' : 's'}
        </Eyebrow>
        <BigMoney value={p.total_value_usd} animateIn={firstVisit} className="text-[44px]" decimalsClassName="text-[#5E5A54]" />
        <Signed v={p.change_24h_usd} className="font-mono text-[12.5px]">
          <Ticker value={p.change_24h_usd} format={fmtSignedCents} from={countFrom} flash /> ({pct(todayPct, { sign: true, digits: 2 })}) today
        </Signed>
      </div>
      <Suspense fallback={<ChartFallback height={120} className="-mx-1" />}>
        <ValueChart data={points} range={range} loading={loading} height={120} axis={false} className="-mx-1" />
      </Suspense>
      <RangeTabs value={range} onChange={setRange} />
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ right column

function Allocation({ p }: { p: P }) {
  return (
    <Card className="flex flex-col gap-4 p-5">
      <Eyebrow>Allocation</Eyebrow>
      <Suspense
        fallback={
          <div className="flex items-center gap-6">
            <Skeleton className="shrink-0 rounded-full" style={{ width: 124, height: 124 }} />
            <SkeletonText lines={4} className="flex-1" />
          </div>
        }
      >
        <AllocationDonut holdings={p.holdings} size={124} />
      </Suspense>
    </Card>
  )
}

function Accounts({ p }: { p: P }) {
  const list = [...p.accounts].sort((a, b) => b.value_usd - a.value_usd)
  return (
    <Card className="flex flex-1 flex-col p-5">
      <div className="mb-2 flex items-center justify-between">
        <Eyebrow>Accounts · {p.accounts.length}</Eyebrow>
        <Link to="/app/accounts" className="text-[12px] text-gold-light hover:underline">
          Manage
        </Link>
      </div>
      <ul className="flex flex-col">
        {list.slice(0, 5).map((a) => (
          <li key={a.id}>
            <Link to="/app/accounts" className="m-press flex items-center gap-3 py-2.5 transition-opacity hover:opacity-90">
              <AccountLogo a={a} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13px] font-medium text-text-light">{a.label}</span>
                <span className={cn('block truncate text-[11.5px]', a.status === 'error' ? 'text-down' : 'text-text-dim')}>
                  {a.status === 'error' ? 'Needs attention' : accountKind(a)}
                </span>
              </span>
              <FlashNum value={a.value_usd} className="font-mono text-[13px] text-text-light tabular">
                {usd(a.value_usd)}
              </FlashNum>
            </Link>
          </li>
        ))}
      </ul>
      {list.length > 5 && (
        <Link to="/app/accounts" className="mt-1 text-[12px] text-text-dim hover:text-text-light">
          +{list.length - 5} more
        </Link>
      )}
    </Card>
  )
}

// ------------------------------------------------------------------------------------------------ holdings

type Tab = 'all' | AllocKey
const TAB_LABEL: Record<Tab, string> = { all: 'All', stocks: 'Stocks', crypto: 'Crypto', cash: 'Cash', prediction: 'Predictions', other: 'Other' }

/** Day move bar: a half-track that scales out from the centre tick (transform only; grows in with its row). */
function DayBar({ v, i, anim }: { v: number; i: number; anim: boolean }) {
  const f = Math.min(1, Math.abs(v) / 0.06)
  const style = iVar(i, {
    scale: `${f} 1`,
    transformOrigin: v >= 0 ? 'left center' : 'right center',
    ['--m-delay' as string]: '180ms',
    ...(anim ? null : { animation: 'none' }),
  } as CSSProperties)
  return (
    <div className="relative h-[3px] w-16 rounded-full bg-[#24221F]" aria-hidden>
      <span className="absolute top-[-2px] left-1/2 h-[7px] w-px bg-[#3A3835]" />
      <span className={cn('m-grow-x absolute top-0 h-full w-1/2 rounded-full', v >= 0 ? 'left-1/2 bg-up' : 'right-1/2 bg-down')} style={style} />
    </div>
  )
}

function priceLabel(h: Holding) {
  if (h.asset_class === 'prediction') return `${Math.round(h.price_usd * 100)}¢`
  if (h.price_usd < 0.01) return `$${h.price_usd.toPrecision(2)}`
  return usd(h.price_usd, { cents: h.price_usd < 1000 })
}

function Holdings({ p }: { p: P }) {
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const persona = useUi((s) => s.persona)
  const navigate = useNavigate()
  const md = useMd()
  const risks = useMemo(() => holdingRisks(p.holdings, events), [p.holdings, events])
  const counts = useMemo(() => {
    const c: Partial<Record<Tab, number>> = { all: p.holdings.length }
    for (const h of p.holdings) c[groupOf(h.asset_class)] = (c[groupOf(h.asset_class)] ?? 0) + 1
    return c
  }, [p.holdings])
  const tabs = (['all', 'stocks', 'crypto', 'cash', 'prediction', 'other'] as Tab[]).filter((t) => counts[t])
  const [tab, setTab] = useState<Tab>(persona === 'predictions' && counts.prediction ? 'prediction' : 'all')
  const [all, setAll] = useState(false)
  const pill = useId()
  // Rows stagger in on the first visit (after the card's own rise) and when the user picks a tab (the list is keyed
  // by tab, so it remounts). A background refresh keeps the same keys: nothing replays.
  const first = useFirstVisit('home-holdings')
  const [rowMode, setRowMode] = useState<'enter' | 'tab' | null>(first ? 'enter' : null)
  const pick = (t: Tab) => {
    if (t === tab) return
    setTab(t)
    setRowMode('tab')
  }
  /** First 8 rows: staggered when rowMode is set. Rows past 8 ("Show all"): staggered from 0 as they appear. */
  const rowAnim = (i: number) => {
    const extra = i >= 8
    const on = extra || rowMode !== null
    return {
      className: on ? 'm-enter' : '',
      style: iVar(extra ? i - 8 : i, rowMode === 'enter' && !extra ? ({ ['--m-delay' as string]: '160ms' } as CSSProperties) : undefined),
      bar: on,
    }
  }
  const rows = p.holdings.filter((h) => tab === 'all' || groupOf(h.asset_class) === tab).sort((a, b) => b.value_usd - a.value_usd)
  const shown = all ? rows : rows.slice(0, 8)
  const accountName = (id: string) => p.accounts.find((a) => a.id === id)?.label ?? ''

  const open = (h: Holding) => {
    if (h.market_id) navigate(marketPath(h.market_id))
    else {
      const top = risks.get(h.id)?.top
      if (top) navigate(marketPath(top.event.market.id))
    }
  }

  if (!p.holdings.length)
    return (
      <Card className="p-6">
        <EmptyState title="No holdings yet" body="Your accounts are connected but hold nothing we can price yet. Sync them, or add another." />
      </Card>
    )

  return (
    <Card className="flex flex-col px-5 pt-5 pb-2">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <h2 className="font-display text-[22px] leading-none text-text-light">Holdings</h2>
        <span className="ml-auto font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase md:hidden">{p.holdings.length} assets</span>
        <div role="tablist" className="-mx-1 hidden gap-1 overflow-x-auto md:flex">
          {tabs.map((t) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              onClick={() => pick(t)}
              className={cn('relative h-7 rounded-md px-2 text-[13px] whitespace-nowrap transition-colors', tab === t ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
            >
              {tab === t && <motion.span layoutId={`hold-tab${pill}`} className="absolute inset-0 rounded-md bg-[#232120]" transition={{ duration: DUR.ui, ease: EASE }} />}
              <span className="relative">
                {TAB_LABEL[t]} <span className="text-text-dim">{counts[t]}</span>
              </span>
            </button>
          ))}
        </div>
        <span className="ml-auto hidden text-[12px] text-text-dim sm:inline">Sorted by value</span>
      </div>

      {md ? (
        <div className="mt-4">
          <table className="w-full table-fixed border-collapse text-left">
            <colgroup>
              <col className="w-[27%]" />
              <col className="w-[10%]" />
              <col className="w-[8%]" />
              <col className="w-[8%]" />
              <col className="w-[11%]" />
              <col className="w-[7%]" />
              <col />
            </colgroup>
            <thead>
              <tr className="border-b border-[#2A2724] font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
                <th className="pb-2.5 font-normal">Asset</th>
                <th className="pb-2.5 text-right font-normal">Price</th>
                <th className="pb-2.5 text-right font-normal">24h</th>
                <th className="pb-2.5 pl-4 font-normal">Day</th>
                <th className="pb-2.5 text-right font-normal">Value</th>
                <th className="pb-2.5 text-right font-normal">Weight</th>
                <th className="pb-2.5 pl-5 font-normal">Event that moves it</th>
              </tr>
            </thead>
            <tbody key={tab}>
              {shown.map((h, i) => {
                const r = risks.get(h.id)
                const ra = rowAnim(i)
                const pred = h.asset_class === 'prediction'
                const top = r?.top?.event.market
                const clickable = !!(h.market_id || top)
                return (
                  <tr
                    key={h.id}
                    onClick={() => clickable && open(h)}
                    style={ra.style}
                    className={cn('group border-b border-[#211F1D] transition-colors last:border-0', ra.className, clickable && 'cursor-pointer hover:bg-white/[0.02]')}
                  >
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-3">
                        <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={32} square={pred} />
                        <div className="min-w-0">
                          <div className="truncate text-[13.5px] font-semibold text-text-light" title={pred ? h.name : undefined}>
                            {pred ? (
                              <>
                                <span className={cn('mr-1.5 font-mono text-[11px]', h.symbol === 'NO' ? 'text-down' : 'text-up')}>{h.symbol}</span>
                                <span className="font-medium">{h.name}</span>
                              </>
                            ) : (
                              h.symbol
                            )}
                          </div>
                          <div className="truncate text-[12px] text-text-dim">
                            {pred ? `${Math.round(h.quantity).toLocaleString('en-US')} shares` : h.name} · {accountName(h.account_id)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px] text-[#D6D1C9] tabular">
                      <FlashNum value={h.price_usd}>{priceLabel(h)}</FlashNum>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px]">
                      {h.change_24h_pct == null ? <span className="text-text-dim">—</span> : <Signed v={Math.round(chg(h) * 1000)}>{pct(chg(h), { sign: true })}</Signed>}
                    </td>
                    <td className="py-2.5 pl-4">
                      <DayBar v={chg(h)} i={i >= 8 ? i - 8 : i} anim={ra.bar} />
                    </td>
                    <td className="py-2.5 text-right font-mono text-[13px] text-text-light tabular">
                      <FlashNum value={h.value_usd}>{usd(h.value_usd)}</FlashNum>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px] text-text-dim tabular">{h.weight < 0.01 ? '<1%' : `${Math.round(h.weight * 100)}%`}</td>
                    <td className="py-2.5 pl-5">
                      {pred && h.market_id ? (
                        <span className="text-[12.5px] text-[#D6D1C9]">Your bet · resolves the market</span>
                      ) : top ? (
                        <span className="flex min-w-0 items-center gap-2 text-[12.5px] text-[#D6D1C9]">
                          <MarketThumb market={top} size={20} className="rounded" />
                          <span className="truncate group-hover:text-text-light" title={top.question}>
                            {shortQuestion(top.event_title || top.question, 40)}
                          </span>
                          <span className="shrink-0 font-mono text-text-dim">{prob(top.prob_yes)}</span>
                        </span>
                      ) : eventsStatus === 'loading' && !events.length ? (
                        <Skeleton className="h-3 w-36" />
                      ) : (
                        <span className="text-[12.5px] text-[#5E5A54]">No mapped events</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <ul key={tab} className="mt-3 flex flex-col">
          {rows.slice(0, all ? rows.length : 5).map((h, i) => (
            <li
              key={h.id}
              onClick={() => open(h)}
              style={iVar(i >= 5 ? i - 5 : i, rowMode === 'enter' && i < 5 ? ({ ['--m-delay' as string]: '160ms' } as CSSProperties) : undefined)}
              className={cn('m-press flex items-center gap-3 border-b border-[#211F1D] py-3 last:border-0', (i >= 5 || rowMode !== null) && 'm-enter')}
            >
              <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={32} square={h.asset_class === 'prediction'} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13.5px] font-semibold text-text-light">{h.asset_class === 'prediction' ? h.name : h.symbol}</div>
                <div className="truncate text-[12px] text-text-dim">{h.asset_class === 'prediction' ? `${h.symbol} · ${accountName(h.account_id)}` : h.name}</div>
              </div>
              <div className="text-right">
                <FlashNum value={h.value_usd} className="block font-mono text-[13px] text-text-light tabular">
                  {usd(h.value_usd)}
                </FlashNum>
                <Signed v={Math.round(chg(h) * 1000)} className="font-mono text-[11.5px]">
                  {h.change_24h_pct == null ? '—' : pct(chg(h), { sign: true })}
                </Signed>
              </div>
            </li>
          ))}
        </ul>
      )}

      {rows.length > 5 && (
        <button
          onClick={() => setAll((v) => !v)}
          className={cn(
            'items-center justify-center gap-1.5 border-t border-[#211F1D] py-3 text-[12.5px] text-text-dim transition-colors hover:text-text-light',
            rows.length > 8 ? 'flex' : 'flex md:hidden',
          )}
        >
          {all ? 'Show fewer' : `Show all ${rows.length}`}
          <CaretDownIcon className={cn('size-3.5 transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)]', all && 'rotate-180')} />
        </button>
      )}
    </Card>
  )
}

// ------------------------------------------------------------------------------------------------ events rail

function EventsRail({ mobile }: { mobile?: boolean }) {
  const events = useRisk((s) => s.events)
  const status = useRisk((s) => s.eventsStatus)
  const top = [...events].sort((a, b) => b.swing_usd - a.swing_usd).slice(0, mobile ? 3 : 5)
  const pending = status === 'loading' && !events.length
  // rows stagger in on the first visit, or when they arrive after the skeleton; a cached revisit renders static
  const first = useFirstVisit('home-events')
  const [anim] = useState(() => first || pending)
  return (
    <Card className="flex flex-col p-5">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-display text-[22px] leading-none text-text-light">Events to watch</h2>
        {mobile && events.length > 0 && (
          <Link to="/app/risk" className="text-[12.5px] text-gold-light">
            All {events.length}
          </Link>
        )}
      </div>
      {!mobile && <p className="mt-2 text-[12.5px] text-text-dim">What prediction markets say could move your money</p>}
      <div className="mt-3 flex flex-col">
        <Reveal ready={!pending} skeleton={<SkeletonRows rows={mobile ? 3 : 5} logo={44} />}>
          {top.length ? (
            top.map((e, i) => <EventRow key={e.market.id} risk={e} compact={mobile} className={anim ? 'm-enter' : undefined} style={anim ? iVar(i, { ['--m-delay' as string]: '200ms' } as CSSProperties) : undefined} />)
          ) : (
            <p className="py-6 text-center text-[13px] text-text-dim">No live market maps to your holdings right now. We re-check every few minutes.</p>
          )}
        </Reveal>
      </div>
      {!mobile && events.length > 0 && (
        <div className="mt-auto flex items-center justify-between border-t border-[#2A2724] pt-3.5">
          <span className="text-[12px] text-text-dim">
            {events.length} event{events.length === 1 ? '' : 's'} mapped to your holdings
          </span>
          <Link to="/app/risk" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-gold-light hover:underline">
            Open Risk <ArrowRightIcon className="size-3.5" />
          </Link>
        </div>
      )}
    </Card>
  )
}

// ------------------------------------------------------------------------------------------------ protect banner

function useTopRisk() {
  const events = useRisk((s) => s.events)
  const hedges = useRisk((s) => s.hedges)
  return useMemo(() => {
    const covered = new Set(hedges.map((h) => h.market_id))
    return [...events].filter((e) => downside(e) > 0 && !covered.has(e.market.id)).sort((a, b) => downside(b) - downside(a))[0] ?? null
  }, [events, hedges])
}

/** Half-coverage quote for the top risk, through the shared quote cache (deduped with Hedges). */
function useHalfQuote(e: EventRisk | null) {
  const id = e?.market.id
  const [q, setQ] = useState<HedgeQuote | null>(() => (id ? (peekQuote(id, 0.5) ?? null) : null))
  useEffect(() => {
    const hit = id ? peekQuote(id, 0.5) : undefined
    setQ(hit ?? null)
    if (!id || hit) return
    let alive = true
    quote(id, 0.5)
      .then((r) => alive && setQ(r))
      .catch(() => undefined)
    return () => {
      alive = false
    }
  }, [id])
  return q
}

function ProtectBanner({ mobile }: { mobile?: boolean }) {
  const e = useTopRisk()
  const q = useHalfQuote(e)
  const openHedge = useUi((s) => s.openHedge)
  const navigate = useNavigate()
  const events = useRisk((s) => s.events)
  const hedges = useRisk((s) => s.hedges)
  const reduceMotion = useReducedMotion()
  const firstCoins = useFirstVisit('home-coins') && !reduceMotion
  if (!e) {
    if (!hedges.length || !events.length) return null
    return (
      <Card className="relative flex items-center gap-4 overflow-hidden p-6">
        <ShieldCheckIcon className="size-6 text-up" />
        <div className="text-[14px] text-text-light">Your biggest event risks are covered. {Math.round(hedgedShare(events, hedges) * 100)}% of mapped downside is hedged.</div>
        <Link to="/app/hedges" className="ml-auto text-[12.5px] text-gold-light hover:underline">
          Your hedges →
        </Link>
      </Card>
    )
  }
  const leg = worstOutcome(e)
  const loss = downside(e)
  const title = `A “${leg?.outcome === 'NO' ? 'No' : 'Yes'}” on “${shortQuestion(e.market.question, 52)}” would cost you about ${usd(loss)}.`
  const where = q?.executable_on_solana ? 'on Solana. Settles in under a second, signed in your wallet.' : `on ${VENUE_LABEL[q?.venue ?? e.market.venue] ?? 'the venue'}.`
  const bg = 'radial-gradient(70% 140% at 85% 50%, rgba(198,154,91,0.16), rgba(14,13,12,0) 60%), #0E0D0C'

  if (mobile)
    return (
      <section className="relative overflow-hidden rounded-xl border border-[#3A3229] p-5" style={{ background: bg }}>
        <img src="/assets/objects/coins.webp" alt="" width={170} height={93} loading="lazy" decoding="async" className="pointer-events-none absolute top-1/2 -right-8 h-auto w-[170px] -translate-y-1/2 opacity-95" />
        <div className="relative max-w-[62%]">
          <div className="font-display text-[19px] leading-[1.2] text-text-light">{shortQuestion(e.market.question, 40)} could cost you about {usd(loss)}.</div>
          <button onClick={() => openHedge(e.market.id)} className="mt-2.5 text-[13px] font-medium text-gold-light">
            {q ? `Protect for ${usd(q.cost_usd)} →` : 'Protect →'}
          </button>
        </div>
      </section>
    )

  return (
    <section className="relative overflow-hidden rounded-xl border border-[#3A3229]" style={{ background: bg }}>
      <motion.img
        src="/assets/objects/coins.webp"
        alt=""
        initial={firstCoins ? { opacity: 0, x: 24, rotate: -4 } : false}
        animate={{ opacity: 1, x: 0, rotate: 0 }}
        transition={{ duration: DUR.data, delay: 0.3, ease: EASE }}
        width={400}
        height={218}
        loading="lazy"
        decoding="async"
        className="pointer-events-none absolute top-1/2 right-6 hidden h-auto w-[400px] -translate-y-1/2 lg:block"
      />
      <div className="relative flex max-w-[760px] flex-col gap-3 p-8">
        <Eyebrow className="text-gold-light">Your biggest risk right now</Eyebrow>
        <h3 className="font-display text-[28px] leading-[1.15] text-text-light lg:text-[30px]">{title}</h3>
        <Reveal ready={!!q} skeleton={<Skeleton className="h-3.5 w-80" />} className="min-h-[22px] max-w-[600px] text-[13.5px] leading-relaxed text-[#A9A49B]">
          {q && (
            <>
              Cover half of it for {usd(q.cost_usd)} with {q.side.toUpperCase()} tokens {where}
            </>
          )}
        </Reveal>
        <div className="mt-2 flex flex-wrap gap-2.5">
          <PrimaryButton onClick={() => openHedge(e.market.id)}>{q ? `Protect for ${usd(q.cost_usd)}` : 'Protect'}</PrimaryButton>
          <GhostButton onClick={() => navigate('/app/risk')}>See it in Risk</GhostButton>
        </div>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------------------------------------ moving now

function MovingNow() {
  const { data, loading } = useExplore({ sort: 'movers', limit: 4 })
  const live = useLiveCount()
  // cards stagger in when they replace the skeleton or on the first visit; a cached revisit renders static
  const first = useFirstVisit('home-movers')
  const [anim] = useState(() => first || loading)
  const events = useRisk((s) => s.events)
  const impact = (id: string): CardImpact | null => {
    const e = events.find((x) => x.market.id === id)
    const leg = e && worstOutcome(e)
    const x = e?.exposures[0]
    return e && leg && x ? { symbol: x.symbol, usd: leg.usd, outcome: leg.outcome } : null
  }
  return (
    <section className="flex flex-col gap-4">
      <div className="flex items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="font-display text-[22px] leading-none text-text-light md:text-[24px]">Moving now</h2>
          <p className="hidden text-[12.5px] text-text-dim sm:block">Biggest 24h odds swings across {live ? live.toLocaleString('en-US') : 'all'} live markets</p>
        </div>
        <Link to="/app/markets" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-gold-light hover:underline">
          <span className="hidden sm:inline">Explore markets</span>
          <span className="sm:hidden">Markets</span>
          <ArrowRightIcon className="hidden size-3.5 sm:inline" />
        </Link>
      </div>
      <div className="-mx-4 flex snap-x snap-mandatory scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:grid sm:grid-cols-2 sm:gap-4 sm:overflow-visible sm:px-0 xl:grid-cols-4">
        {loading
          ? Array.from({ length: 4 }, (_, i) => <SkeletonCard key={i} className="w-[260px] shrink-0 snap-start sm:w-auto" />)
          : (data?.markets ?? []).map((m, i) => (
              <MarketCard key={m.id} market={m} impact={impact(m.id)} className={cn('w-[260px] shrink-0 snap-start sm:w-auto', anim && i < I_VAR.length && ['m-enter', I_VAR[i]])} />
            ))}
      </div>
    </section>
  )
}

// ------------------------------------------------------------------------------------------------ screen

export default function Portfolio() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const persona = useUi((s) => s.persona)
  const openHedge = useUi((s) => s.openHedge)
  const navigate = useNavigate()
  const top = useTopRisk()
  const md = useMd()
  const lg = useLg()

  if (!p)
    return status === 'error' ? (
      <EmptyState title="We couldn’t read your portfolio" body="The connection dropped. Your data is safe; try again in a moment." action={<GhostButton onClick={() => void usePortfolio.getState().load()}>Try again</GhostButton>} />
    ) : (
      <div className="flex flex-col gap-6">
        <Skeleton className="h-10 w-72" />
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
          <Skeleton className="h-[480px] rounded-xl" />
          <Skeleton className="h-[480px] rounded-xl" />
        </div>
      </div>
    )

  const moversFirst = persona === 'predictions'

  return (
    // header -> net worth -> right column -> holdings / events -> banner -> movers (40 ms steps, first visit only)
    <Stagger once="home" className="flex flex-col gap-6">
      <Header p={p} />

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <StaggerItem i={1} className="grid">
          <NetWorth p={p} />
        </StaggerItem>
        <StaggerItem i={2} className="grid grid-cols-2 gap-3 md:hidden">
          <GhostButton size="lg" onClick={() => navigate('/app/connect')}>
            Add account
          </GhostButton>
          <GoldButton size="lg" onClick={() => (top ? openHedge(top.market.id) : navigate('/app/hedges'))}>
            Protect
          </GoldButton>
        </StaggerItem>
        {md && (
          <div className="flex flex-col gap-6">
            <StaggerItem i={2}>
              <Allocation p={p} />
            </StaggerItem>
            <StaggerItem i={3} className="flex flex-1 flex-col">
              <Accounts p={p} />
            </StaggerItem>
          </div>
        )}
      </div>

      {moversFirst && (
        <StaggerItem i={4}>
          <MovingNow />
        </StaggerItem>
      )}

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <StaggerItem i={4}>
          <Holdings p={p} />
        </StaggerItem>
        <StaggerItem i={5}>{lg ? <EventsRail /> : <EventsRail mobile />}</StaggerItem>
      </div>

      <StaggerItem i={6}>{md ? <ProtectBanner /> : <ProtectBanner mobile />}</StaggerItem>

      {!moversFirst && (
        <StaggerItem i={7}>
          <MovingNow />
        </StaggerItem>
      )}

      {!md && (
        <StaggerItem i={8}>
          <Allocation p={p} />
        </StaggerItem>
      )}
    </Stagger>
  )
}
