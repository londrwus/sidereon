// Today (/app), platform v3 (docs/PLATFORM_V3.md, Pen XuXcl / nuYfK) with the v4 pieces (Pen Platform v4 / Components):
// the portfolio's next 90 days and what to do about it, first. Greeting + verdict; net worth + forecast cone with the
// status chips | Sidereon's plan (its details open in a centred modal); the plan's decision cards; coming up (biggest
// risk tagged) | Autopilot; then holdings, allocation and accounts (components/portfolio, shared with the Portfolio
// tab); markets last ("Moving now in Explore").
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowRightIcon, ChartBarIcon, ClockCounterClockwiseIcon, ShieldCheckIcon, TrendDownIcon } from '@phosphor-icons/react'
import { pct, relativeTime, usd } from '@/lib/format'
import type { HistoryRange, Portfolio as P, PlanStep, Simulation, TimelineEvent } from '@/lib/types'
import { cn } from '@/lib/utils'
import { shortQuestion } from '../derive'
import { BigMoney, EmptyState, GhostButton } from '../components/kit'
import { EventRow, worstOutcome } from '../components/v2/EventRow'
import { MarketCard, type CardImpact } from '../components/v2/MarketCard'
import { Skeleton, SkeletonCard, SkeletonRows } from '../components/v2/Skeleton'
import { useExplore, useLiveCount } from '../components/v2/TickerTape'
import { ForecastCone } from '../components/v3/ForecastCone'
import { DecisionCard } from '../components/v3/DecisionCard'
import { RuleRow } from '../components/v3/RuleRow'
import { PlanSummary, pickDeals } from '../components/v3/PlanSummary'
import { ComingUp } from '../components/v3/ComingUp'
import { WhatChanged } from '../components/v3/WhatChanged'
import { deriveVerdict, Verdict } from '../components/v3/Verdict'
import { ChipIcon, MiniGauge, StatusChip } from '../components/v3/StatusChip'
import { LiveMs } from '../components/v3/LiveMs'
import { Glossary, GLOSSARY } from '../components/v3/Glossary'
import { DetailModal } from '../components/v3/DetailModal'
import { Card, Eyebrow, Signed, useMd } from '../components/portfolio/parts'
import { useMonitorChanges } from '../store/monitor'
import { expectedOf, timelineEvents, useForecast, type Horizons } from '../hooks/useForecast'
import { usePortfolioKey, useWhatIf } from '../hooks/useWhatIf'
import { useBetTimeline, withBets } from '../hooks/useBetTimeline'
import { personaName, usePortfolio } from '../store/portfolio'
import { ForYouCard } from '../components/ForYou'
import { protectFirst, useForYouData } from '../store/foryou'
import { unreadCount, useAutopilot, usePlan } from '../store/plan'
import { hedgedShare, useRisk } from '../store/risk'
import { explorePath, reviewStep, useUi } from '../store/ui'
import { DUR, GrowBar, Reveal, Stagger, StaggerItem, Ticker, useFirstVisit } from '../motion'

// Ticker formatters (run per frame while a number counts: keep them cheap, Intl formatters are cached in lib/format)
const fmtSignedCents = (v: number) => usd(v, { sign: true, cents: true })
const fmtNegUsd = (v: number) => usd(-Math.abs(v))
const fmtSignedUsd = (v: number) => usd(v, { sign: true })
const fmtPctInt = (v: number) => `${Math.round(v)}%`
/** Literal classes so Tailwind emits them: CSS stagger index for components that only take a className. */
const I_VAR = ['[--i:0]', '[--i:1]', '[--i:2]', '[--i:3]'] as const

function greeting() {
  const h = new Date().getHours()
  return h < 5 ? 'Good evening' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

type VerdictRead = ReturnType<typeof deriveVerdict>

// ------------------------------------------------------------------------------------------------ header

function Header({ p, verdict }: { p: P; verdict: VerdictRead }) {
  const isDemo = usePortfolio((s) => s.isDemo)
  const demoPersona = usePortfolio((s) => s.demoPersona)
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
      <Verdict state={verdict.state} line={verdict.line} align="right" className="max-w-[360px]" />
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
// small books read in dollars (a $10 wallet's bad case is "$7.92", not "$0.0k")
const fmtCompact = (v: number) =>
  Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : Math.abs(v) >= 1e3 ? `$${(v / 1e3).toFixed(1)}k` : usd(v, { cents: Math.abs(v) < 100 })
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

function StatCell({ label, children, className }: { label: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <Eyebrow>{label}</Eyebrow>
      <div className="truncate font-mono text-[13px] text-text-light tabular">{children}</div>
    </div>
  )
}

const paths = (sim: Simulation | null) => (sim?.paths ?? 20000).toLocaleString('en-US')

/** Bad 90 days in one place: the number, what it means, the chances around it and the events behind it. */
function BadCaseModal({ open, onOpenChange, sim }: { open: boolean; onOpenChange: (o: boolean) => void; sim: Simulation | null }) {
  const navigate = useNavigate()
  if (!sim) return null
  const start = sim.start_value_usd
  const bad = sim.percentiles.p5 - start
  const good = sim.percentiles.p95 - start
  const drivers = [...sim.event_contributions].sort((a, b) => b.cvar_share - a.cvar_share).slice(0, 4)
  const top = Math.max(0.01, ...drivers.map((d) => d.cvar_share))
  const facts: [string, ReactNode][] = [
    ['Bad 90 days', <span className="text-down">{usd(bad)}</span>],
    ['Expected', usd(sim.expected_usd)],
    ['Good case · 1 in 20', <span className="text-up">{usd(good, { sign: true })}</span>],
    ['Chance of −10%', `${Math.round(sim.prob_loss_10pct * 100)}% · ${oneIn(sim.prob_loss_10pct)}`],
  ]
  if (sim.prob_drawdown_20 != null) facts.push(['Chance of a 20% dip', dipLabel(sim.prob_drawdown_20)])
  const go = (to: string) => {
    onOpenChange(false)
    navigate(to)
  }
  return (
    <DetailModal
      open={open}
      onOpenChange={onOpenChange}
      thumb={
        <span className="grid size-[52px] place-items-center rounded-[10px] border border-[#3A2A24] bg-[#211915] text-[#E58C72]">
          <TrendDownIcon className="size-6" />
        </span>
      }
      eyebrow="Bad 90 days"
      eyebrowGold="1 in 20"
      title={`You could lose ${usd(Math.abs(bad))} or more`}
      meta={`${paths(sim)} simulations of the next 90 days · from live odds`}
      left={
        <>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-4 rounded-[12px] border border-[#4A2E24] bg-gradient-to-br from-[#2A1712] to-[#1A1412] px-5 py-4">
            <div className="min-w-0">
              <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B] uppercase">Today</div>
              <div className="tabular mt-1.5 truncate font-display text-[28px] leading-none text-text-light">{usd(start)}</div>
            </div>
            <ArrowRightIcon className="size-4 text-[#A9A49B]" />
            <div className="min-w-0 text-right">
              <div className="truncate font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B] uppercase">In the bad case</div>
              <div className="tabular mt-1.5 truncate font-display text-[28px] leading-none text-down">{usd(sim.percentiles.p5)}</div>
            </div>
          </div>
          <p className="text-[13.5px] leading-relaxed text-[#D6D1C9]">
            <Glossary word={GLOSSARY.bad90.word} className="font-medium text-text-light">
              {GLOSSARY.bad90.body}
            </Glossary>{' '}
            is how much you lose in the worst 1 of every 20 simulated next 90 days. Most of the time it goes better than this.
          </p>
          <LiveMs ms={sim.elapsed_ms} paths={sim.paths} />
        </>
      }
      right={
        <>
          <div className="divide-y divide-[#24221F] rounded-[12px] border border-[#2A2724] bg-[#151413]">
            {facts.map(([k, v]) => (
              <div key={k} className="flex items-center justify-between gap-4 px-4 py-3">
                <span className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase">{k}</span>
                <span className="tabular truncate font-mono text-[13px] text-text-light">{v}</span>
              </div>
            ))}
          </div>
          {drivers.length > 0 && (
            <div className="space-y-2.5">
              <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase">What drives the bad case</div>
              {drivers.map((d, i) => (
                <div key={d.market_id} className="grid grid-cols-[minmax(0,1fr)_88px_40px] items-center gap-3">
                  <span className="truncate text-[12.5px] text-[#D6D1C9]" title={d.question}>
                    {shortQuestion(d.question, 40)}
                  </span>
                  <span className="relative h-1.5 overflow-hidden rounded-full bg-[#24221F]">
                    <GrowBar value={d.cvar_share / top} i={i} className="absolute inset-0 rounded-full bg-[#D9775C]" />
                  </span>
                  <span className="tabular text-right font-mono text-[11.5px] text-text-dim">{Math.round(d.cvar_share * 100)}%</span>
                </div>
              ))}
            </div>
          )}
        </>
      }
      actions={
        <button type="button" onClick={() => go('/app/future')} className="inline-flex items-center gap-1.5 text-[13px] text-text-dim transition-colors hover:text-text-light">
          <ChartBarIcon className="size-4" />
          See all simulations
        </button>
      }
      cta={
        <button className="btn btn-lg btn-accent" onClick={() => go('/app/protect')}>
          Make it smaller
        </button>
      }
      fine="Simulations, not a promise · from live market odds · not advice"
    />
  )
}

/** The hero's status chips (Pen v4 LkhbH): bad 90 days, covered, Autopilot, simulations; each opens one place. */
function HeroChips({ sim, coverage, onBad, className }: { sim: Simulation | null; coverage: number; onBad: () => void; className?: string }) {
  const steps = usePlan((s) => (s.plan?.steps ?? []).filter((st) => !s.dismissed.includes(st.id)).length)
  const rulesOn = useAutopilot((s) => s.rules.filter((r) => r.enabled).length)
  const bad = sim ? sim.percentiles.p5 - sim.start_value_usd : null
  const covered = Math.round(coverage * 100)
  return (
    <div className={cn('flex items-center gap-1.5', className)}>
      {bad != null ? (
        <StatusChip icon={<ChipIcon tone="down"><TrendDownIcon /></ChipIcon>} tag="1 in 20" onClick={onBad} title={GLOSSARY.bad90.body}>
          Bad 90 days {fmtLossCompact(bad)}
        </StatusChip>
      ) : (
        <Skeleton className="h-8 w-52 rounded-full" />
      )}
      <StatusChip icon={<MiniGauge value={coverage} />} to="/app/protect" title={GLOSSARY.covered.body}>
        {covered > 0 ? `${covered}% covered` : 'Not covered yet'}
        {steps > 0 ? ' · plan ready' : ''}
      </StatusChip>
      <StatusChip icon={<ChipIcon tone="up"><ShieldCheckIcon /></ChipIcon>} to="/app/protect/autopilot">
        Autopilot · {rulesOn ? `watching ${rulesOn} rule${rulesOn === 1 ? '' : 's'}` : 'off'}
      </StatusChip>
      <StatusChip icon={<ChipIcon><ChartBarIcon /></ChipIcon>} to="/app/future" title={GLOSSARY.simulations.body}>
        {paths(sim)} simulations
      </StatusChip>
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
  // the chips always read the next 90 days (the same cached full run as the 90D tab's last knot)
  const ninety = useWhatIf({ horizon: 90 }).base
  const [badOpen, setBadOpen] = useState(false)
  const events = useRisk((s) => s.events)
  const coverage = useCoverage()
  const start = f.start ?? p.total_value_usd
  const last = f.base[f.base.length - 1] ?? null
  // every upcoming event: the cone keeps the biggest ones spread across its width (not just the soonest, which on 1Y
  // all land in the first weeks and stack into one pin) and parks the ones decided after the horizon at its edge
  const bets = useBetTimeline()
  const pins = useMemo(() => withBets(timelineEvents(events, Infinity), bets).filter((e) => e.days_away != null && e.days_away >= 0), [events, bets])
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
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
            <Eyebrow>Net worth · {NEXT_WORD[h]} from live odds</Eyebrow>
            {f.baseSim && <LiveMs ms={f.baseSim.elapsed_ms} paths={f.baseSim.paths} className="-my-1" />}
          </div>
          <HorizonTabs value={h} onChange={setH} className="w-[220px] shrink-0" />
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
          <StatCell
            label={
              <Glossary word={GLOSSARY.badCase.word} label="Bad case · 1 in 20" bare className="underline decoration-[#5E5A54] decoration-dotted underline-offset-[3px]">
                {GLOSSARY.badCase.body}
              </Glossary>
            }
          >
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
        <HeroChips sim={ninety} coverage={coverage} onBad={() => setBadOpen(true)} className="-mt-1 flex-wrap border-t border-[#2A2724] pt-5" />
        <BadCaseModal open={badOpen} onOpenChange={setBadOpen} sim={ninety} />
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
      <HeroChips sim={ninety} coverage={coverage} onBad={() => setBadOpen(true)} className="-mx-4 -mt-1 overflow-x-auto px-4 pb-1 [scrollbar-width:none]" />
      <BadCaseModal open={badOpen} onOpenChange={setBadOpen} sim={ninety} />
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

// ------------------------------------------------------------------------------------------------ coming up: biggest risk

/**
 * "Biggest risk" on the coming-up node whose outcome would cost the most (Pen v4 Coming Up Node q0SwM): a coral
 * frame and tag on that node's painting. Drawn with one scoped rule on the node's link (ComingUp stays as it is).
 */
function BiggestRiskTag({ marketId }: { marketId: string | null }) {
  if (!marketId) return null
  const art = `.sdr-coming a[href=${JSON.stringify(explorePath(marketId))}] > div`
  return (
    <style>{`${art}{box-shadow:0 0 0 1px rgba(229,140,114,.65)}${art}::after{content:'Biggest risk';position:absolute;left:8px;bottom:8px;padding:4px 6px;border-radius:4px;background:#D9775C;color:#1C1210;font:500 9px/1 var(--font-mono);letter-spacing:.1em;text-transform:uppercase;pointer-events:none}`}</style>
  )
}

/** The shown event whose hurting outcome costs the most (a loss), if any. */
const biggestRisk = (list: TimelineEvent[]) =>
  list.reduce<TimelineEvent | null>((w, e) => (e.impact_usd < 0 && (!w || e.impact_usd < w.impact_usd) ? e : w), null)?.market_id ?? null

// ------------------------------------------------------------------------------------------------ screen

export default function Today() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const persona = useUi((s) => s.persona)
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const { hash } = useLocation()
  const md = useMd()
  const { plan, steps, loading: planLoading } = usePlanData()
  const ap = useAutopilotData()
  const { changes, status: changesStatus } = useMonitorChanges(90)
  const foryou = useForYouData()
  const changed = <WhatChanged changes={changes} loading={changesStatus === 'loading' || changesStatus === 'idle'} />
  const bets = useBetTimeline()
  const allEvents = useMemo(() => withBets(timelineEvents(events, Infinity), bets), [events, bets])
  const timeline = useMemo(() => allEvents.slice(0, 5), [allEvents])
  // the coming-up row plays its entrance on the first visit, or when it replaces its skeleton
  const firstComing = useFirstVisit('today-coming')
  const [comingAnim] = useState(() => firstComing || !events.length)
  const coverage = useCoverage()
  const verdict = useMemo(
    () => deriveVerdict({ events: allEvents, coverage, totalUsd: p?.total_value_usd ?? 0, planAct: plan?.verdict === 'act' }),
    [allEvents, coverage, p?.total_value_usd, plan?.verdict],
  )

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
  // the portfolio's own lens: high on the page; when protection leads, it follows the plan instead
  // bets and idle money live on Portfolio; Today keeps the forward-looking parts
  const lens = <ForYouCard data={foryou.data} loading={foryou.status === 'loading' || foryou.status === 'idle'} hide={['book', 'idle']} />
  const lensLate = protectFirst(foryou.data)
  const summary = <PlanSummary plan={plan} steps={steps} loading={planLoading} onStep={reviewStep} className="h-full" />

  if (!md)
    // mobile Today (nuYfK): net worth + cone, plan summary, coming up, moving now (holdings: Portfolio)
    return (
      <Stagger once="today" className="flex flex-col gap-6">
        <StaggerItem i={0}>
          <Verdict state={verdict.state} line={verdict.line} />
        </StaggerItem>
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
        <StaggerItem i={4}>
          <MovingNow />
        </StaggerItem>
      </Stagger>
    )

  return (
    // header -> net worth | plan -> plan cards -> coming up | autopilot -> movers (holdings, allocation, accounts, bets: Portfolio)
    <Stagger once="today" className="flex flex-col gap-6">
      <Header p={p} verdict={verdict} />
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
          <BiggestRiskTag marketId={biggestRisk(timeline)} />
          <ComingUp events={timeline} loading={eventsStatus === 'loading'} animate={comingAnim} className="sdr-coming" />
        </StaggerItem>
        <StaggerItem i={5} className="grid">
          <AutopilotCard rules={ap.rules} notifications={ap.notifications} lastRun={ap.lastRun} />
        </StaggerItem>
      </div>

      {!moversFirst && (
        <StaggerItem i={8}>
          <MovingNow />
        </StaggerItem>
      )}
    </Stagger>
  )
}
