// Today (/app), platform v3 (docs/PLATFORM_V3.md, Pen XuXcl / nuYfK): the portfolio's next 90 days and what to do
// about it, first. Net worth + forecast cone | Sidereon's plan; the plan's decision cards; coming up | Autopilot;
// then the v2 holdings, allocation and accounts; markets last ("Moving now in Explore").
import { lazy, Suspense, useEffect, useId, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { ArrowRightIcon, CaretDownIcon, ClockCounterClockwiseIcon } from '@phosphor-icons/react'
import { PROVIDER_LABEL, pct, prob, relativeTime, usd, usdAmount } from '@/lib/format'
import type { Account, Holding, HistoryRange, Portfolio as P, PlanStep } from '@/lib/types'
import { cn } from '@/lib/utils'
import { betLine, equityOf, holdingRisks, isPerp, perpLine, pnlShare, shortQuestion, userMove } from '../derive'
import { BigMoney, EmptyState, GhostButton, useNarrow } from '../components/kit'
import { groupOf, type AllocKey } from '../components/v2/alloc'
import { AssetLogo, venueLogo } from '../components/v2/AssetLogo'
import { EventRow, worstOutcome } from '../components/v2/EventRow'
import { MarketCard, type CardImpact } from '../components/v2/MarketCard'
import { MarketThumb } from '../components/v2/MarketThumb'
import { Skeleton, SkeletonCard, SkeletonRows, SkeletonText } from '../components/v2/Skeleton'
import { useExplore, useLiveCount } from '../components/v2/TickerTape'
import { ForecastCone } from '../components/v3/ForecastCone'
import { DecisionCard } from '../components/v3/DecisionCard'
import { RuleRow } from '../components/v3/RuleRow'
import { PlanSummary, pickDeals } from '../components/v3/PlanSummary'
import { ComingUp } from '../components/v3/ComingUp'
import { AccountsStack } from '../components/v3/AccountsStack'
import { WhatChanged } from '../components/v3/WhatChanged'
import { useMonitorChanges } from '../store/monitor'
import { expectedOf, timelineEvents, useForecast, type Horizons } from '../hooks/useForecast'
import { usePortfolioKey } from '../hooks/useWhatIf'
import { personaName, usePortfolio } from '../store/portfolio'
import { ForYouCard } from '../components/ForYou'
import { protectFirst, useForYouData } from '../store/foryou'
import { unreadCount, useAutopilot, usePlan } from '../store/plan'
import { hedgedShare, useRisk } from '../store/risk'
import { explorePath, reviewStep, useUi } from '../store/ui'
import { DUR, EASE, Reveal, Stagger, StaggerItem, Ticker, iVar, useFirstVisit, useFlash } from '../motion'
import { isSolanaStock, OnSolanaChip } from '../components/v2/OnSolanaChip'


// The allocation donut (recharts) loads off the critical path: the hero value, cone and plan paint first.
const loadDonut = () => import('../components/v2/AllocationDonut')
const AllocationDonut = lazy(loadDonut)
// Fetch the chart chunks as soon as there is a portfolio with holdings to chart (in parallel with the screen's first
// render), but never for an empty portfolio (onboarding) or while /portfolio is still loading on a slow link.
if (typeof window !== 'undefined') {
  const warm = () => void loadDonut()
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

// Ticker formatters (run per frame while a number counts: keep them cheap, Intl formatters are cached in lib/format)
const fmtSignedCents = (v: number) => usd(v, { sign: true, cents: true })
const fmtNegUsd = (v: number) => usd(-Math.abs(v))
const fmtSignedUsd = (v: number) => usd(v, { sign: true })
const fmtPctInt = (v: number) => `${Math.round(v)}%`
/** Literal classes so Tailwind emits them: CSS stagger index for components that only take a className. */
const I_VAR = ['[--i:0]', '[--i:1]', '[--i:2]', '[--i:3]'] as const

/** change_24h_pct is in percent (1.66 = +1.66%). */
const chg = (h: Holding) => (h.change_24h_pct ?? 0) / 100

/** "−$2.34 · −42%": gain or loss since the user got in (bets: vs cost; perps: vs the collateral put in). */
function pnlLabel(h: Holding): string | null {
  if (h.pnl_usd == null) return null
  const share = pnlShare(h)
  return usdAmount(h.pnl_usd, { sign: true }) + (share != null ? ` · ${pct(share, { sign: true, digits: 0 })}` : '')
}

/** The 24h cell's hover: for a short, say why a rising price shows red. */
function moveTitle(h: Holding): string | undefined {
  if (!isPerp(h) || h.quantity >= 0 || h.change_24h_pct == null) return undefined
  return `Price ${pct(chg(h), { sign: true })} in 24h. You are short, so a rise costs you and a fall pays you.`
}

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

function accountKind(a: Account): string {
  if (a.provider === 'solana') return `Solana wallet · ${a.address ? 'live' : 'synced'}`
  if (a.provider === 'polymarket' || a.provider === 'jupiter') return 'Prediction market · live'
  if (a.provider === 'phoenix') return 'Perps · live'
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

// ------------------------------------------------------------------------------------------------ header

function Header({ p }: { p: P }) {
  const isDemo = usePortfolio((s) => s.isDemo)
  const demoPersona = usePortfolio((s) => s.demoPersona)
  const navigate = useNavigate()
  const last = p.accounts.reduce((m, a) => (a.last_synced > m ? a.last_synced : m), '')
  const date = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })
  return (
    <StaggerItem i={0} className="hidden items-end justify-between gap-4 md:flex">
      <div className="flex flex-col gap-1.5">
        <h1 className="font-display text-[36px] leading-[1.05] text-text-light">
          {greeting()}
          {isDemo ? `, ${personaName(demoPersona)}` : ''}
        </h1>
        <p className="text-[13px] text-text-dim">
          {date} · {p.accounts.length} account{p.accounts.length === 1 ? '' : 's'} · synced {relativeTime(last)}
        </p>
      </div>
      <div className="flex items-center gap-5">
        <AccountsStack accounts={p.accounts} />
        <button onClick={() => navigate('/app/connect')} className="btn btn-md btn-secondary m-press">
          + Add account
        </button>
      </div>
    </StaggerItem>
  )
}

// ------------------------------------------------------------------------------------------------ net worth + cone

type Horizon = '7D' | '30D' | '60D' | '90D' | '1Y'
const HORIZON_TABS: Horizon[] = ['7D', '30D', '60D', '90D', '1Y']
/** Four ascending horizons per tab: the cone's knots (WASM what-ifs on the cached model, no request). */
const CONE: Record<Horizon, Horizons> = {
  '7D': [1, 3, 5, 7],
  '30D': [7, 14, 21, 30],
  '60D': [15, 30, 45, 60],
  '90D': [7, 30, 60, 90],
  '1Y': [30, 90, 180, 365],
}
/** The value history drawn left of TODAY for each tab. */
const PAST: Record<Horizon, HistoryRange> = { '7D': '1W', '30D': '1M', '60D': '1M', '90D': '1M', '1Y': '1Y' }
const NEXT_WORD: Record<Horizon, string> = { '7D': 'Next 7 days', '30D': 'Next 30 days', '60D': 'Next 60 days', '90D': 'Next 90 days', '1Y': 'Next year' }
const IN_WORD: Record<Horizon, string> = { '7D': 'in 7 days', '30D': 'in 30 days', '60D': 'in 60 days', '90D': 'in 90 days', '1Y': 'in a year' }

const fmtUsd = (v: number) => usd(v)
const fmtCompact = (v: number) => (Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : `$${(v / 1e3).toFixed(1)}k`)
const fmtLossCompact = (v: number) => `−${fmtCompact(Math.abs(v))}`
const oneIn = (p: number) => (p > 0.005 ? `1 in ${Math.max(2, Math.round(1 / p))}` : 'rare')
/** A 20% dip: "1 in 25" while rare, a plain % once it is common. */
const dipLabel = (p: number) => (p < 0.2 ? oneIn(p) : `${Math.round(p * 100)}%`)

function HorizonTabs({ value, onChange, className }: { value: Horizon; onChange: (h: Horizon) => void; className?: string }) {
  const at = Math.max(0, HORIZON_TABS.indexOf(value))
  return (
    <div role="tablist" aria-label="How far ahead" className={cn('relative flex rounded-lg border border-[#2A2724] bg-[#121110] p-[3px]', className)}>
      {/* equal-width tabs: the pill slides by its own width (transform only) */}
      <span
        aria-hidden
        className="pointer-events-none absolute inset-y-[3px] left-[3px] rounded-md bg-[#2A2826] transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none"
        style={{ width: `calc((100% - 6px) / ${HORIZON_TABS.length})`, transform: `translate3d(${at * 100}%, 0, 0)` }}
      />
      {HORIZON_TABS.map((h) => (
        <button
          key={h}
          role="tab"
          aria-selected={value === h}
          onClick={() => onChange(h)}
          className={cn('relative h-7 flex-1 rounded-md px-2 font-mono text-[11px] transition-colors', value === h ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
        >
          {h}
        </button>
      ))}
    </div>
  )
}

function useHistory(range: HistoryRange) {
  const entry = usePortfolio((s) => s.history[range])
  const loadHistory = usePortfolio((s) => s.loadHistory)
  useEffect(() => {
    if (!entry) void loadHistory(range)
  }, [entry, range, loadHistory])
  return entry?.points ?? []
}

/** Share of the biggest event losses already covered: the plan's reading or the hedges placed here, whichever is more. */
function useCoverage() {
  const events = useRisk((s) => s.events)
  const hedges = useRisk((s) => s.hedges)
  const fromPlan = usePlan((s) => s.plan?.coverage_now ?? 0)
  return Math.max(fromPlan, hedgedShare(events, hedges))
}

function StatCell({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <Eyebrow>{label}</Eyebrow>
      <div className="truncate font-mono text-[13px] text-text-light tabular">{children}</div>
    </div>
  )
}

/** Owns the horizon so a tab click re-renders this card only; one layout per breakpoint. */
function NetWorth({ p }: { p: P }) {
  const [h, setH] = useState<Horizon>('90D')
  const md = useMd()
  const navigate = useNavigate()
  const history = useHistory(PAST[h])
  const monthHistory = useHistory('1M')
  const f = useForecast({ horizons: CONE[h] })
  const events = useRisk((s) => s.events)
  const coverage = useCoverage()
  const start = f.start ?? p.total_value_usd
  const last = f.base[f.base.length - 1] ?? null
  // every upcoming event: the cone keeps the biggest ones spread across its width (not just the soonest, which on 1Y
  // all land in the first weeks and stack into one pin) and parks the ones decided after the horizon at its edge
  const pins = useMemo(() => timelineEvents(events, Infinity).filter((e) => e.days_away != null && e.days_away >= 0), [events])
  const first = monthHistory[0]?.value_usd
  const monthCh = first != null ? p.total_value_usd - first : null
  const todayPct = p.change_24h_pct / 100
  // count the hero in on the first visit of the session only; revisits show the value at once (live changes flash)
  const firstVisit = useFirstVisit('today-money')
  const countFrom = firstVisit ? undefined : false
  const ready = !!last
  const expectedPct = last ? expectedOf(last) / start - 1 : 0
  const bad = last ? last.p5 - start : 0
  const good = last ? last.p95 - start : 0
  const cone = (height: number, compact?: boolean) => (
    <Reveal ready={ready} skeleton={<Skeleton className="w-full" style={{ height }} />}>
      <ForecastCone base={f.base} start={start} history={history} events={pins} height={height} compact={compact} onEvent={(e) => navigate(explorePath(e.market_id))} />
    </Reveal>
  )

  if (md)
    return (
      <Card className="flex flex-col gap-5 p-6">
        <div className="flex items-start justify-between gap-4">
          <Eyebrow>Net worth · {NEXT_WORD[h]} from live odds</Eyebrow>
          <HorizonTabs value={h} onChange={setH} className="w-[220px]" />
        </div>
        <div className="-mt-1 flex flex-wrap items-end gap-x-6 gap-y-2">
          <BigMoney value={p.total_value_usd} animateIn={firstVisit} className="text-[60px] tracking-[-0.01em]" decimalsClassName="text-[#5E5A54]" />
          <div className="mb-2 flex flex-col gap-1 font-mono text-[13px] tabular">
            <Signed v={p.change_24h_usd}>
              <Ticker value={p.change_24h_usd} format={fmtSignedCents} from={countFrom} flash />
              &nbsp;&nbsp;({pct(todayPct, { sign: true, digits: 2 })})&nbsp;&nbsp;today
            </Signed>
            <Reveal ready={monthCh != null} skeleton={<Skeleton className="h-3.5 w-52" />}>
              {monthCh != null && (
                <Signed v={monthCh}>
                  {usd(monthCh, { sign: true, cents: true })}&nbsp;&nbsp;({pct(first ? monthCh / first : 0, { sign: true, digits: 2 })})&nbsp;&nbsp;past month
                </Signed>
              )}
            </Reveal>
          </div>
        </div>
        {cone(262)}
        <div className="grid grid-cols-3 gap-x-5 gap-y-4 border-t border-[#2A2724] pt-5 md:grid-cols-6 lg:grid-cols-3 xl:grid-cols-6">
          <StatCell label={`Expected ${IN_WORD[h]}`}>
            {last ? (
              <>
                <Ticker value={expectedOf(last)} format={fmtUsd} memoryKey="today-expected" duration={DUR.data * 0.6} />
                &nbsp;&nbsp;<Signed v={expectedPct}>{`${expectedPct >= 0 ? '▲' : '▼'}${Math.abs(expectedPct * 100).toFixed(1)}%`}</Signed>
              </>
            ) : (
              <Skeleton className="mt-0.5 h-3.5 w-28" />
            )}
          </StatCell>
          <StatCell label="Good case · 1 in 20">
            {last ? <Ticker value={good} format={fmtSignedUsd} memoryKey="today-good" duration={DUR.data * 0.6} className="text-up" /> : <Skeleton className="mt-0.5 h-3.5 w-20" />}
          </StatCell>
          <StatCell label="Bad case · 1 in 20">
            {last ? <Ticker value={Math.abs(bad)} format={fmtNegUsd} memoryKey="today-bad" duration={DUR.data * 0.6} className="text-down" /> : <Skeleton className="mt-0.5 h-3.5 w-20" />}
          </StatCell>
          <StatCell label="Chance of −10%">
            {last ? (
              <>
                {Math.round(last.prob_loss_10pct * 100)}%<span className="text-text-dim">&nbsp;&nbsp;·&nbsp;&nbsp;</span>
                {oneIn(last.prob_loss_10pct)}
              </>
            ) : (
              <Skeleton className="mt-0.5 h-3.5 w-24" />
            )}
          </StatCell>
          <StatCell label="Chance of a 20% dip">
            {last ? last.prob_drawdown_20 != null ? dipLabel(last.prob_drawdown_20) : <span className="text-text-dim">—</span> : <Skeleton className="mt-0.5 h-3.5 w-16" />}
          </StatCell>
          <StatCell label="Protected">
            <Ticker value={Math.round(coverage * 100)} format={fmtPctInt} from={false} flash className="text-gold-light" />
            <span className="text-text-dim">&nbsp;&nbsp;·&nbsp;&nbsp;</span>
            <Link to="/app/protect" className="text-gold-light hover:underline">
              Protect →
            </Link>
          </StatCell>
        </div>
      </Card>
    )

  // mobile hero (nuYfK)
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <Eyebrow>Net worth · {NEXT_WORD[h]}</Eyebrow>
        <BigMoney value={p.total_value_usd} animateIn={firstVisit} className="text-[44px]" decimalsClassName="text-[#5E5A54]" />
        <Signed v={p.change_24h_usd} className="font-mono text-[12.5px]">
          <Ticker value={p.change_24h_usd} format={fmtSignedCents} from={countFrom} flash /> ({pct(todayPct, { sign: true, digits: 2 })}) today
        </Signed>
      </div>
      <div className="-mx-1">{cone(150, true)}</div>
      <HorizonTabs value={h} onChange={setH} />
      <div className="grid grid-cols-4 gap-3 border-y border-[#2A2724] py-4">
        {(
          [
            ['Expected', last ? fmtCompact(expectedOf(last)) : null, 'text-text-light'],
            ['Good case', last ? `+${fmtCompact(Math.max(good, 0))}` : null, 'text-up'],
            ['Bad case', last ? fmtLossCompact(bad) : null, 'text-down'],
            ['−10%', last ? `${Math.round(last.prob_loss_10pct * 100)}%` : null, 'text-text-light'],
          ] as const
        ).map(([label, v, tone]) => (
          <div key={label} className="flex flex-col gap-1.5">
            <Eyebrow>{label}</Eyebrow>
            {v ? <span className={cn('font-display text-[22px] leading-none tabular', tone)}>{v}</span> : <Skeleton className="h-5 w-16" />}
          </div>
        ))}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ plan

/** Loads the plan once a portfolio key exists (cached per portfolio + horizon + coverage: revisits make no request). */
function usePlanData() {
  const key = usePortfolioKey()
  const plan = usePlan((s) => s.plan)
  const status = usePlan((s) => s.status)
  const dismissed = usePlan((s) => s.dismissed)
  const load = usePlan((s) => s.load)
  useEffect(() => {
    if (key) void load({ horizon_days: 90, coverage: 0.5 })
  }, [key, load])
  const steps = useMemo(() => (plan?.steps ?? []).filter((s) => !dismissed.includes(s.id)), [plan, dismissed])
  return { plan, steps, loading: status === 'loading' || status === 'idle' }
}

function useAutopilotData() {
  const key = usePortfolioKey()
  const load = useAutopilot((s) => s.load)
  useEffect(() => {
    if (key) void load()
  }, [key, load])
  return {
    rules: useAutopilot((s) => s.rules),
    notifications: useAutopilot((s) => s.notifications),
    status: useAutopilot((s) => s.status),
    lastRun: useAutopilot((s) => s.lastRun),
  }
}

const hhmm = (t: number | string | null | undefined) => {
  if (!t) return '—'
  const d = new Date(t)
  return Number.isNaN(d.getTime()) ? '—' : d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}

function PlanRow({ steps, scaleUsd, checkedAt, autopilotOn, optional = false }: { steps: PlanStep[]; scaleUsd: number; checkedAt: string; autopilotOn: boolean; optional?: boolean }) {
  const dismiss = usePlan((s) => s.dismiss)
  return (
    <section id="plan" className="flex scroll-mt-28 flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex items-center gap-3">
          <h2 className="font-display text-[24px] leading-none text-text-light">{optional ? 'Best deals for you' : 'Your best deals'}</h2>
          <span className="inline-flex items-center gap-1.5 rounded-md bg-[#1C1B19] px-2 py-1 font-mono text-[9.5px] tracking-[0.08em] text-text-dim uppercase">
            <span className={cn('size-1.5 rounded-full', autopilotOn ? 'bg-up' : 'bg-[#5E5A54]')} />
            Checked {checkedAt} · Autopilot {autopilotOn ? 'on' : 'off'}
          </span>
        </div>
        <Link to="/app/protect" className="inline-flex items-center gap-1 text-[12.5px] text-text-dim hover:text-text-light">
          You sign every trade <ArrowRightIcon className="size-3.5" />
        </Link>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-2 xl:grid-cols-3">
        {pickDeals(steps).map((s, i) => (
          <DecisionCard
            key={s.id}
            step={s}
            scaleUsd={scaleUsd}
            onReview={reviewStep}
            onDismiss={(st) => dismiss(st.id)}
            className={cn('m-enter', I_VAR[i])}
          />
        ))}
      </div>
    </section>
  )
}

function AutopilotCard({ rules, notifications, lastRun }: { rules: ReturnType<typeof useAutopilotData>['rules']; notifications: ReturnType<typeof useAutopilotData>['notifications']; lastRun: number }) {
  const update = useAutopilot((s) => s.update)
  const navigate = useNavigate()
  const on = rules.some((r) => r.enabled)
  const unread = unreadCount(notifications)
  const fresh = notifications.find((n) => !n.read)
  return (
    <Card className="flex flex-col p-6">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <h2 className="font-display text-[22px] leading-none text-text-light">Autopilot</h2>
          <span className={cn('rounded px-1.5 py-0.5 font-mono text-[9.5px] tracking-[0.08em] uppercase', on ? 'bg-up/12 text-up' : 'bg-[#232120] text-text-dim')}>{on ? 'On' : 'Off'}</span>
        </div>
        <Link to="/app/protect/autopilot" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-gold-light hover:underline">
          Manage <ArrowRightIcon className="size-3.5" />
        </Link>
      </div>
      <div className="mt-4 flex flex-col divide-y divide-[#211F1D]">
        {rules.slice(0, 3).map((r) => (
          <RuleRow key={r.id} rule={r} onToggle={(id, enabled) => void update(id, { enabled }).catch(() => undefined)} onOpen={() => navigate('/app/protect/autopilot')} />
        ))}
        {!rules.length && (
          <Link to="/app/protect/autopilot" className="m-press flex items-center gap-3 py-4 text-[13px] text-text-dim hover:text-text-light">
            <img src="/assets/objects/telescope.webp" alt="" width={36} height={36} className="size-9 object-contain" />
            Watch an event for me
          </Link>
        )}
      </div>
      <div className="mt-auto pt-4">
        <div className="flex items-center gap-2 truncate rounded-lg bg-[#121110] px-3 py-2.5 font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
          <ClockCounterClockwiseIcon className="size-3.5 shrink-0" />
          <span className="truncate">
            {hhmm(lastRun)} · {fresh ? fresh.title : `${rules.filter((r) => r.enabled).length} rules on`} · {unread ? `${unread} new` : 'All quiet'}
          </span>
        </div>
      </div>
    </Card>
  )
}

// ------------------------------------------------------------------------------------------------ allocation, accounts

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
                {usdAmount(a.value_usd)}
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
  const rows = p.holdings.filter((h) => tab === 'all' || groupOf(h.asset_class) === tab).sort((a, b) => equityOf(b) - equityOf(a))
  const shown = all ? rows : rows.slice(0, 8)
  const accountName = (id: string) => p.accounts.find((a) => a.id === id)?.label ?? ''

  const open = (h: Holding) => {
    if (h.market_id) navigate(explorePath(h.market_id))
    else {
      const top = risks.get(h.id)?.top
      if (top) navigate(explorePath(top.event.market.id))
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
                const perp = isPerp(h)
                const eq = equityOf(h)
                const pnl = pnlLabel(h)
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
                              <>
                                {h.symbol}
                                {isSolanaStock(h) && <OnSolanaChip />}
                              </>
                            )}
                          </div>
                          <div className="truncate text-[12px] text-text-dim" title={pred || perp ? h.name : undefined}>
                            {pred ? betLine(h) : perp ? perpLine(h) : h.name} · {accountName(h.account_id)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px] text-[#D6D1C9] tabular">
                      <FlashNum value={h.price_usd}>{priceLabel(h)}</FlashNum>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px]" title={moveTitle(h)}>
                      {h.change_24h_pct == null ? <span className="text-text-dim">—</span> : <Signed v={Math.round(userMove(h) * 1000)}>{pct(chg(h), { sign: true })}</Signed>}
                    </td>
                    <td className="py-2.5 pl-4">
                      <DayBar v={userMove(h)} i={i >= 8 ? i - 8 : i} anim={ra.bar} />
                    </td>
                    <td className="py-2.5 text-right font-mono text-[13px] text-text-light tabular">
                      <FlashNum value={eq}>{usdAmount(eq)}</FlashNum>
                      {pnl && (
                        <Signed v={h.pnl_usd ?? 0} className="block text-[11px]">
                          <span title={pred ? 'Gain or loss vs what you paid' : 'Gain or loss since you opened it'}>{pnl}</span>
                        </Signed>
                      )}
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
                <div className="truncate text-[13.5px] font-semibold text-text-light">
                  {h.asset_class === 'prediction' ? h.name : h.symbol}
                  {isSolanaStock(h) && <OnSolanaChip />}
                </div>
                <div className="truncate text-[12px] text-text-dim">{h.asset_class === 'prediction' ? betLine(h) : isPerp(h) ? perpLine(h) : h.name}</div>
              </div>
              <div className="text-right">
                <FlashNum value={equityOf(h)} className="block font-mono text-[13px] text-text-light tabular">
                  {usdAmount(equityOf(h))}
                </FlashNum>
                {pnlLabel(h) ? (
                  <Signed v={h.pnl_usd ?? 0} className="font-mono text-[11.5px]">
                    {pnlLabel(h)}
                  </Signed>
                ) : (
                  <Signed v={Math.round(userMove(h) * 1000)} className="font-mono text-[11.5px]">
                    {h.change_24h_pct == null ? '—' : pct(chg(h), { sign: true })}
                  </Signed>
                )}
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

// ------------------------------------------------------------------------------------------------ moving now (Explore)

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
          <h2 className="font-display text-[22px] leading-none text-text-light md:text-[24px]">
            Moving now<span className="hidden sm:inline"> in Explore</span>
          </h2>
          <p className="hidden text-[12.5px] text-text-dim sm:block">Biggest 24h swings{live ? ` · ${live.toLocaleString('en-US')} live markets` : ''}</p>
        </div>
        <Link to="/app/explore" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-gold-light hover:underline">
          <span className="hidden sm:inline">Open Explore</span>
          <span className="sm:hidden">Explore</span>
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

// ------------------------------------------------------------------------------------------------ coming up (mobile)

function ComingUpList() {
  const events = useRisk((s) => s.events)
  const status = useRisk((s) => s.eventsStatus)
  const rows = useMemo(() => {
    const order = timelineEvents(events, 3).map((t) => t.market_id)
    return order.map((id) => events.find((e) => e.market.id === id)!).filter(Boolean)
  }, [events])
  const pending = status === 'loading' && !events.length
  return (
    <Card className="flex flex-col p-5">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-display text-[22px] leading-none text-text-light">Coming up</h2>
        {events.length > 0 && (
          <Link to="/app/future" className="text-[12.5px] text-gold-light">
            All {events.length}
          </Link>
        )}
      </div>
      <div className="mt-2 flex flex-col">
        <Reveal ready={!pending} skeleton={<SkeletonRows rows={3} logo={36} />}>
          {rows.length ? rows.map((e) => <EventRow key={e.market.id} risk={e} compact />) : <p className="py-5 text-center text-[13px] text-text-dim">Nothing on the horizon</p>}
        </Reveal>
      </div>
    </Card>
  )
}

// ------------------------------------------------------------------------------------------------ screen

export default function Today() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const persona = useUi((s) => s.persona)
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const navigate = useNavigate()
  const { hash } = useLocation()
  const md = useMd()
  const { plan, steps, loading: planLoading } = usePlanData()
  const ap = useAutopilotData()
  const { changes, status: changesStatus } = useMonitorChanges(90)
  const foryou = useForYouData()
  const changed = <WhatChanged changes={changes} loading={changesStatus === 'loading' || changesStatus === 'idle'} />
  const timeline = useMemo(() => timelineEvents(events, 5), [events])
  // the coming-up row plays its entrance on the first visit, or when it replaces its skeleton
  const firstComing = useFirstVisit('today-coming')
  const [comingAnim] = useState(() => firstComing || !events.length)

  // /app#plan (notifications, "Review the plan"): scroll to the plan row once it is there
  useEffect(() => {
    if (hash !== '#plan' || !steps.length) return
    const t = setTimeout(() => document.getElementById('plan')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60)
    return () => clearTimeout(t)
  }, [hash, steps.length])

  if (!p)
    return status === 'error' ? (
      <EmptyState title="We couldn’t read your portfolio" body="The connection dropped. Your data is safe; try again in a moment." action={<GhostButton onClick={() => void usePortfolio.getState().load()}>Try again</GhostButton>} />
    ) : (
      <div className="flex flex-col gap-6">
        <Skeleton className="h-10 w-72" />
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
          <Skeleton className="h-[520px] rounded-xl" />
          <Skeleton className="h-[520px] rounded-xl" />
        </div>
      </div>
    )

  const moversFirst = persona === 'predictions'
  const scaleUsd = Math.max(1, Math.abs(plan?.baseline.bad_case_usd ?? 0))
  const checkedAt = hhmm(plan?.generated_at ?? ap.lastRun)
  const autopilotOn = ap.rules.some((r) => r.enabled)
  const reviewPlan = () => {
    if (!steps.length) return navigate('/app/future')
    if (!md) return navigate('/app/protect')
    document.getElementById('plan')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
  // the portfolio's own lens: high on the page; when protection leads, it follows the plan instead
  const lens = <ForYouCard data={foryou.data} loading={foryou.status === 'loading' || foryou.status === 'idle'} />
  const lensLate = protectFirst(foryou.data)
  const summary = <PlanSummary plan={plan} steps={steps} loading={planLoading} onReview={reviewPlan} onStep={reviewStep} className="h-full" />

  if (!md)
    // mobile Today (nuYfK): net worth + cone, plan summary, coming up, holdings, moving now
    return (
      <Stagger once="today" className="flex flex-col gap-6">
        <StaggerItem i={0}>
          <NetWorth p={p} />
        </StaggerItem>
        {!lensLate && <StaggerItem i={1}>{lens}</StaggerItem>}
        <StaggerItem i={1}>{changed}</StaggerItem>
        <StaggerItem i={1}>{summary}</StaggerItem>
        {lensLate && <StaggerItem i={2}>{lens}</StaggerItem>}
        <StaggerItem i={2}>
          <ComingUpList />
        </StaggerItem>
        <StaggerItem i={3}>
          <Holdings p={p} />
        </StaggerItem>
        <StaggerItem i={4}>
          <MovingNow />
        </StaggerItem>
      </Stagger>
    )

  return (
    // header -> net worth | plan -> plan cards -> coming up | autopilot -> holdings | allocation + accounts -> movers
    <Stagger once="today" className="flex flex-col gap-6">
      <Header p={p} />
      <StaggerItem i={1}>{changed}</StaggerItem>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <StaggerItem i={1} className="grid">
          <NetWorth p={p} />
        </StaggerItem>
        <StaggerItem i={2} className="grid">
          {summary}
        </StaggerItem>
      </div>

      {!lensLate && <StaggerItem i={3}>{lens}</StaggerItem>}

      {moversFirst && (
        <StaggerItem i={3}>
          <MovingNow />
        </StaggerItem>
      )}

      {steps.length > 0 && (
        <StaggerItem i={3}>
          <PlanRow steps={steps} scaleUsd={scaleUsd} checkedAt={checkedAt} autopilotOn={autopilotOn} optional={plan?.verdict === 'fine'} />
        </StaggerItem>
      )}

      {lensLate && <StaggerItem i={4}>{lens}</StaggerItem>}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <StaggerItem i={4} className="grid">
          <ComingUp events={timeline} loading={eventsStatus === 'loading'} animate={comingAnim} />
        </StaggerItem>
        <StaggerItem i={5} className="grid">
          <AutopilotCard rules={ap.rules} notifications={ap.notifications} lastRun={ap.lastRun} />
        </StaggerItem>
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <StaggerItem i={6}>
          <Holdings p={p} />
        </StaggerItem>
        <div className="flex flex-col gap-6">
          <StaggerItem i={6}>
            <Allocation p={p} />
          </StaggerItem>
          <StaggerItem i={7} className="flex flex-1 flex-col">
            <Accounts p={p} />
          </StaggerItem>
        </div>
      </div>

      {!moversFirst && (
        <StaggerItem i={8}>
          <MovingNow />
        </StaggerItem>
      )}
    </Stagger>
  )
}
