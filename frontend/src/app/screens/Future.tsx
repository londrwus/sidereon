// Future (platform v3, Pen FF7lk, docs/PLATFORM_V3.md): the portfolio's next 30/90/365 days as a cone priced by live
// odds, "What if you're right?" (a typed belief or a tapped event redraws the cone in terracotta, in the browser),
// the world that belief means for each holding with the cover that pays in it, then the v2 histogram, bad-tail
// drivers and exposure map. Every number is computed on the cached risk model: no request per what-if.
import { memo, useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { motion, MotionConfig, useReducedMotion } from 'motion/react'
import { StampIcon } from '@phosphor-icons/react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { api } from '@/lib/api'
import { compactUsd, pct, prob, usd } from '@/lib/format'
import type { EventRisk, ForecastPoint, Holding, Market, Simulation, TimelineEvent } from '@/lib/types'
import { cn } from '@/lib/utils'
import { gridOf, Histogram } from '../components/Histogram'
import { Card, CardTitle, Label, NoPortfolio, Segmented, Skel, Spinner, stagger, Tween, usePortfolioGate } from '../components/RiskKit'
import { DUR, EASE, GrowBar, iVar, Reveal, useFirstVisit } from '../motion'
import { AssetLogo } from '../components/v2/AssetLogo'
import { categoryArt, MarketThumb } from '../components/v2/MarketThumb'
import { BeliefComposer, type BeliefChip } from '../components/v3/BeliefComposer'
import { BestMixCard } from '../components/v3/BestMix'
import { ForecastCone } from '../components/v3/ForecastCone'
import { InThatWorld, type WorldHit } from '../components/v3/InThatWorld'
import { quietClass, TierBadge, tierNote } from '../components/v3/Tier'
import { expectedOf, horizonsFor, timelineEvents, useForecast } from '../hooks/useForecast'
import { usePortfolioKey, useWhatIf, type WhatIfSource } from '../hooks/useWhatIf'
import { useEngine } from '@/lib/engine'
import { usePlan } from '../store/plan'
import { usePortfolio } from '../store/portfolio'
import { downside, shortQuestion, useRisk } from '../store/risk'
import { LiveMs } from '../components/v3/LiveMs'
import { useUi } from '../store/ui'
import { quote } from './quotes'

const HORIZON_OPTS = [
  { value: 30, label: '30D' },
  { value: 90, label: '90D' },
  { value: 365, label: '1Y' },
]
const horizonWord = (h: number) => (h >= 365 ? 'year' : `${h} days`)
const ENGINE: Record<Simulation['engine'], string> = { rust: 'RUST ENGINE', numpy: 'NUMPY ENGINE', browser: 'IN-BROWSER ENGINE', wasm: 'WASM · IN YOUR BROWSER' }
const explorePath = (id: string) => `/app/explore/${encodeURIComponent(id)}`
const signedCompact = (v: number) => (v > 0 ? '+' : '') + compactUsd(v)
const pct0 = (v: number) => `${Math.round(v * 100)}%`
/** A 20% dip: "1 in 25" while rare, a plain % once it is common. */
const dipFmt = (v: number) => (v <= 0.005 ? '<1%' : v < 0.2 ? `1 in ${Math.max(2, Math.round(1 / v))}` : pct0(v))

/** A market the user named in words (Ask's belief call) or linked to (?belief=), outside the portfolio's top events. */
interface Named {
  market: Market
  impact?: number
  hits?: { symbol: string; impact_usd: number }[]
}

/** Covers priced this session (market -> pay/get): a revisit or a toggle back never asks again. */
const covers = new Map<string, { at: number; v: { cost: number; payout: number } | null }>()
const COVER_TTL = 5 * 60_000

// ------------------------------------------------------------------------------------------- header

const Header = memo(function Header({ horizon, busy }: { horizon: number; busy: boolean }) {
  const setHorizon = useRisk((s) => s.setHorizon)
  const setAttest = useUi((s) => s.setAttest)
  const reduce = useReducedMotion()
  return (
    <Card className="relative overflow-hidden" style={{ background: 'radial-gradient(40% 180% at 86% 50%, rgba(122,82,48,0.28), rgba(122,82,48,0) 100%), #0E0D0C' }}>
      <motion.img
        src="/assets/objects/astrolabe.webp"
        width={190}
        height={190}
        decoding="async"
        alt=""
        aria-hidden
        className="pointer-events-none absolute top-1/2 -right-8 h-[120px] w-auto -translate-y-[50%] object-contain opacity-70 drop-shadow-[0_24px_40px_rgba(0,0,0,0.6)] sm:right-4 sm:h-[170px] sm:opacity-100 lg:right-14 lg:h-[190px]"
        initial={reduce ? false : { opacity: 0, rotate: -8, scale: 0.94 }}
        animate={{ opacity: 1, rotate: 0, scale: 1 }}
        transition={{ duration: DUR.data, ease: EASE }}
      />
      <div className="relative flex flex-col gap-4 p-5 pr-[104px] sm:p-7 sm:pr-[260px]">
        <div className="space-y-2">
          <h1 className="font-display text-[36px] leading-none text-text-light sm:text-[40px]">Your future</h1>
          <p className="text-[13.5px] text-[#A9A49B]">20,000 simulations of your holdings · priced by live odds</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented value={horizon} onChange={(h) => setHorizon(h)} options={HORIZON_OPTS} />
          <button className="btn btn-md btn-secondary-dark" onClick={() => setAttest(true)}>
            <StampIcon /> <span className="hidden sm:inline">Stamp risk receipt on Solana</span>
            <span className="sm:hidden">Risk receipt</span>
          </button>
          {busy && <Spinner size={18} label="Simulating" className="m-fade-in text-[#8C8880]" />}
        </div>
      </div>
    </Card>
  )
})

// ------------------------------------------------------------------------------------------- cone + compare strip

function Compare({ label, a, b, fmt, goodWhenUp }: { label: string; a: number | null; b: number | null; fmt: (v: number) => string; goodWhenUp: boolean }) {
  const moved = a != null && b != null && fmt(a) !== fmt(b)
  const better = moved && (goodWhenUp ? b! > a! : b! < a!)
  return (
    <div className="min-w-0 space-y-1.5">
      <Label className="truncate">{label}</Label>
      {a == null ? (
        <Skel className="h-5 w-24" />
      ) : (
        <div className="flex items-baseline gap-2 font-mono text-[14px] tabular">
          <span className={moved ? 'text-[#8C8880]' : 'text-text-light'}>{fmt(a)}</span>
          {moved && (
            <span key="b" className="m-fade-in flex items-baseline gap-2">
              <span className="text-[#6B6862]">→</span>
              <span className={cn('text-[15px]', better ? 'text-up' : 'text-down')}>
                <Tween value={b!} format={fmt} duration={0.25} enter={0.3} />
              </span>
            </span>
          )}
        </div>
      )}
    </div>
  )
}

function ConeCard({
  horizon,
  base,
  what,
  start,
  events,
  beliefTitle,
  onEvent,
}: {
  horizon: number
  base: ForecastPoint[]
  what: ForecastPoint[] | null
  start: number | null
  events: TimelineEvent[]
  beliefTitle: string | null
  onEvent: (e: TimelineEvent) => void
}) {
  const history = usePortfolio((s) => s.history['1M']?.points)
  const loadHistory = usePortfolio((s) => s.loadHistory)
  useEffect(() => {
    if (!history) void loadHistory('1M').catch(() => undefined)
  }, [history, loadHistory])
  const b = base[base.length - 1] ?? null
  const w = what?.[what.length - 1] ?? null
  const s = start ?? 0
  return (
    <Card className="flex min-w-0 flex-col gap-4 p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="font-display text-[22px] leading-tight text-text-light">Your next {horizonWord(horizon)}</h2>
        <div className="flex items-center gap-4 pt-1.5 font-mono text-[10px] tracking-[0.08em] text-[#8C8880]">
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-3 rounded-[2px] bg-[#C69A5B]" /> TODAY’S ODDS
          </span>
          {beliefTitle && (
            <span key={beliefTitle} className="m-fade-in flex max-w-[220px] items-center gap-1.5">
              <span className="h-2 w-3 shrink-0 rounded-[2px] bg-[#D9775C]" /> <span className="truncate uppercase">IF {beliefTitle}</span>
            </span>
          )}
        </div>
      </div>
      <ForecastCone base={base} what={what} start={s} history={history} events={events} onEvent={onEvent} height={300} className="hidden sm:block" />
      <ForecastCone base={base} what={what} start={s} history={history} events={events} onEvent={onEvent} height={220} compact className="sm:hidden" />
      <div className="grid grid-cols-2 gap-x-4 gap-y-4 border-t border-[#24221F] pt-4 lg:grid-cols-5" data-testid="future-compare" data-p5={b?.p5} data-what-p5={w?.p5}>
        <Compare label="Expected" a={b ? expectedOf(b) : null} b={w ? expectedOf(w) : null} fmt={compactUsd} goodWhenUp />
        <Compare label="Bad case · 1 in 20" a={b ? b.p5 - s : null} b={w ? w.p5 - s : null} fmt={signedCompact} goodWhenUp />
        <Compare label="Chance of −10%" a={b?.prob_loss_10pct ?? null} b={w?.prob_loss_10pct ?? null} fmt={pct0} goodWhenUp={false} />
        <Compare label="Chance of ending up" a={b?.prob_gain ?? null} b={w?.prob_gain ?? null} fmt={pct0} goodWhenUp />
        {b?.prob_drawdown_20 != null && (
          <Compare label="Chance of a 20% dip" a={b.prob_drawdown_20} b={w?.prob_drawdown_20 ?? null} fmt={dipFmt} goodWhenUp={false} />
        )}
      </div>
    </Card>
  )
}

// ------------------------------------------------------------------------------------------- histogram + drivers

const FUTURES_SKELETON = (
  <div className="flex h-[240px] items-end gap-[3px] pb-6">
    {Array.from({ length: 40 }, (_, i) => (
      <div key={i} className="flex h-full flex-1 items-end">
        <div className="w-full rounded-t-[2px] bg-[#1F1D1B]" style={{ height: `${12 + 78 * Math.exp(-((i - 18) ** 2) / 90)}%` }} />
      </div>
    ))}
  </div>
)

function Futures({ sim, base, active, source, busy, horizon }: { sim: Simulation | null; base: Simulation | null; active: boolean; source: WhatIfSource | null; busy: boolean; horizon: number }) {
  const grid = useMemo(() => (active && base ? gridOf(base) : undefined), [active, base])
  return (
    <Card className="flex min-w-0 flex-col gap-5 p-5 sm:p-6">
      <CardTitle
        title={`All ${(sim?.paths ?? 20000).toLocaleString('en-US')} simulations`}
        sub={sim ? `Where your ${usd(sim.start_value_usd)} could end up in ${horizonWord(horizon)}` : 'Running the simulations…'}
        right={
          sim && (
            <span className="hidden shrink-0 pt-1 md:inline-flex" title={`${ENGINE[sim.engine] ?? 'Engine'}${source === 'wasm' ? ' · simulated on this device' : ''}`}>
              <LiveMs ms={Math.max(sim.elapsed_ms, 0.1)} paths={sim.paths} />
            </span>
          )
        }
      />
      <Reveal ready={!!sim} skeleton={FUTURES_SKELETON}>
        {sim && (
          <div className={cn('transition-opacity duration-[240ms]', busy && 'opacity-70')}>
            <Histogram sim={sim} grid={grid} baselineP5={active && base ? base.percentiles.p5 : undefined} height={240} legend />
          </div>
        )}
      </Reveal>
    </Card>
  )
}

function Drivers({ sim, events }: { sim: Simulation | null; events: EventRisk[] }) {
  const rows = sim?.event_contributions.slice(0, 4) ?? []
  const ordinary = sim ? Math.max(0, 1 - (sim.event_contributions.reduce((s, r) => s + r.cvar_share, 0) || 0)) : 0
  const byId = useMemo(() => new Map(events.map((e) => [e.market.id, e])), [events])
  return (
    <Card className="flex flex-col gap-4 p-5 sm:p-6">
      <CardTitle title="What drives the bad tail" sub="Share of losses in the worst 5% of simulations" />
      {!sim ? (
        <div className="space-y-5 pt-1">
          {[0, 1, 2, 3].map((i) => (
            <Skel key={i} className="h-9" />
          ))}
        </div>
      ) : (
        <div className="flex flex-col gap-3.5">
          {rows.map((r, i) => {
            const e = byId.get(r.market_id)
            return (
              <Link key={r.market_id} to={explorePath(r.market_id)} className="group m-enter block space-y-2" style={iVar(i, { ['--m-delay' as string]: '120ms' })}>
                <div className="flex items-center gap-3">
                  <MarketThumb market={e?.market ?? { image: null, category: 'other', question: r.question }} size={26} rounded />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] text-[#D8D4CC] transition-colors group-hover:text-text-light">{shortQuestion(r.question, 40)}</span>
                  <span className="font-mono text-[12px] text-gold-light">{Math.round(r.cvar_share * 100)}%</span>
                </div>
                <div className="h-[3px] overflow-hidden rounded-full bg-[#2A2724]">
                  <GrowBar i={i} delay={180} value={Math.max(0.02, (r.cvar_share / (rows[0].cvar_share || 1)) * 0.9)} className="h-full w-full rounded-full bg-gradient-to-r from-[#8A5E34] to-[#E3C79A]" />
                </div>
              </Link>
            )
          })}
          {ordinary > 0.01 && (
            <div className="m-enter space-y-2" style={iVar(rows.length, { ['--m-delay' as string]: '120ms' })}>
              <div className="flex items-center gap-3">
                <span className="size-[26px] rounded-[6px] bg-[#2A2724]" />
                <span className="flex-1 text-[13.5px] text-[#D8D4CC]">Ordinary market moves</span>
                <span className="font-mono text-[12px] text-gold-light">{Math.round(ordinary * 100)}%</span>
              </div>
              <div className="h-[3px] overflow-hidden rounded-full bg-[#2A2724]">
                <GrowBar i={rows.length} delay={180} value={Math.min(1, Math.max(0.02, (ordinary / (rows[0]?.cvar_share || 1)) * 0.9))} className="h-full w-full rounded-full bg-[#6B6862]" />
              </div>
            </div>
          )}
        </div>
      )}
    </Card>
  )
}

// ------------------------------------------------------------------------------------------- exposure map

function cellColor(v: number, max: number) {
  const t = Math.min(1, Math.abs(v) / (max || 1))
  if (Math.abs(v) < 0.0005) return '#1C1B19'
  if (v < 0) return `color-mix(in oklab, #C4664B ${Math.round(18 + t * 72)}%, #221A17)`
  return `color-mix(in oklab, #5F8A5B ${Math.round(18 + t * 55)}%, #1A211A)`
}

const ExposureMap = memo(function ExposureMap({ events, holdings }: { events: EventRisk[]; holdings: Holding[] }) {
  const cols = useMemo(() => [...events].sort((a, b) => downside(b) - downside(a)).slice(0, 6), [events])
  const rows = useMemo(() => {
    const syms = new Set(cols.flatMap((e) => e.exposures.map((x) => x.symbol)))
    return holdings.filter((h) => syms.has(h.symbol)).sort((a, b) => Math.abs(b.value_usd) - Math.abs(a.value_usd)).slice(0, 8)
  }, [cols, holdings])
  const max = useMemo(() => Math.max(0.01, ...cols.flatMap((e) => e.exposures.map((x) => Math.abs(x.impact_yes_pct)))), [cols])
  return (
    <Card className="flex min-w-0 flex-col gap-5 p-5 sm:p-6">
      <CardTitle title="Exposure map" sub="How much each holding moves if each event happens" />
      <Reveal ready={cols.length > 0} skeleton={<Skel className="h-[320px]" />}>
        {cols.length > 0 && (
          <div className="-mx-5 overflow-x-auto px-5 sm:-mx-6 sm:px-6">
            <table className="w-full min-w-[640px] border-separate border-spacing-[6px]">
              <thead>
                <tr>
                  <th className="w-[110px]" />
                  {cols.map((e) => {
                    const mat = e.materiality
                    const note = mat?.tier === 'watch' ? tierNote(mat, e.market.prob_yes) : null
                    return (
                      <th key={e.market.id} className="px-1 pb-2 align-bottom font-normal">
                        <Link to={explorePath(e.market.id)} className={cn('group flex flex-col items-center gap-1.5', quietClass(mat))}>
                          <MarketThumb market={e.market} size={30} rounded />
                          <span className="line-clamp-2 text-center text-[11.5px] leading-tight text-[#D8D4CC] group-hover:text-text-light">{shortQuestion(e.market.question, 22)}</span>
                          <span className="flex items-center gap-1.5">
                            <span className="font-mono text-[10px] text-gold">{prob(e.market.prob_yes)}</span>
                            {mat && <TierBadge tier={mat.tier} />}
                          </span>
                          <span className="min-h-[13px] font-mono text-[9px] tracking-[0.06em] whitespace-nowrap text-[#C9AE84] uppercase">{note}</span>
                        </Link>
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.map((h, ri) => (
                  <tr key={h.id}>
                    <td className="pr-2">
                      <div className="flex items-center gap-2.5">
                        <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={26} />
                        <span className="truncate text-[13px] font-medium text-text-light">{h.symbol}</span>
                      </div>
                    </td>
                    {cols.map((e, ci) => {
                      const x = e.exposures.find((y) => y.symbol === h.symbol)
                      const v = x?.impact_yes_pct ?? 0
                      return (
                        <td key={e.market.id} className={cn('p-0', e.materiality?.tier === 'quiet' && 'opacity-55')}>
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <div
                                tabIndex={0}
                                className="m-fade-in grid h-[38px] cursor-default place-items-center rounded-[6px] border border-transparent font-mono text-[12px] text-[#F4F2EE] outline-none focus-visible:border-gold"
                                style={{ background: cellColor(v, max), ['--m-delay' as string]: `${80 + (ri + ci) * 30}ms` }}
                              >
                                {x ? pct(v, { sign: true }) : <span className="text-[#4A4844]">—</span>}
                              </div>
                            </TooltipTrigger>
                            <TooltipContent side="top" className="max-w-[260px] border border-[#2E2D2A] bg-[#1A1918] px-3 py-2 text-[12px] text-[#D8D4CC]">
                              <div className="font-medium text-text-light">
                                {h.symbol} · {shortQuestion(e.market.question, 36)}
                              </div>
                              {x ? (
                                <div className="mt-1 space-y-0.5 font-mono text-[11.5px]">
                                  <div>
                                    If YES <span className={x.impact_yes_usd < 0 ? 'text-down' : 'text-up'}>{usd(x.impact_yes_usd, { sign: true })}</span>
                                  </div>
                                  <div>
                                    If NO <span className={x.impact_no_usd < 0 ? 'text-down' : 'text-up'}>{usd(x.impact_no_usd, { sign: true })}</span>
                                  </div>
                                </div>
                              ) : (
                                <div className="mt-1 text-[#8C8880]">Barely moves</div>
                              )}
                            </TooltipContent>
                          </Tooltip>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Reveal>
    </Card>
  )
})

// ------------------------------------------------------------------------------------------- screen

/** "US recession by end of 2027" -> "US recession": chips and legends carry the event, the date lives on the pin. */
function eventTitle(q: string, max = 24): string {
  const s = shortQuestion(q, 80)
  const cut = s.replace(/\s+(by|before|in|on|during|until)\s+(the\s+)?(end\s+of\s+)?(\w+\s+)?(\d{1,2},?\s+)?\d{4}.*$/i, '').replace(/\s+(by|before)(\s+.*)?$/i, '').replace(/(\.\.\.|…)$/, '').replace(/\s+(by|before|in|on)$/i, '')
  const t = cut.length >= 6 ? cut : s
  return t.length > max ? t.slice(0, max - 1).trimEnd() + '…' : t
}

const pinOf = (m: Market) => ({ image: m.image ?? categoryArt(m.category, 'md'), category: m.category ?? null })

/** One outcome of a multi-outcome event ("Largest energy source in 2030?: Oil") keeps its outcome when shortened. */
function marketTitle(m: Pick<Market, 'question' | 'event_title' | 'outcome_label'>, max = 24): string {
  const out = m.outcome_label?.trim()
  if (!m.event_title || !out || /^(yes|no)$/i.test(out)) return eventTitle(m.question, max)
  if (out.length >= max - 6) return eventTitle(out, max)
  // "What will be the largest source…" -> "Largest source…": the room goes to the words that say what it is
  const lead = m.event_title.replace(/^(what|which|who|how many|how much|when|where)\s+(will|is|are|was|were|does|do)\s+(be\s+)?(the\s+)?/i, '')
  const head = lead.charAt(0).toUpperCase() + lead.slice(1)
  return `${eventTitle(head, max + 6 - out.length - 2)}: ${out}`
}

/** The full question as the venue words it ("event: outcome" for multi-outcome markets). */
const fullQuestion = (m: Pick<Market, 'question' | 'event_title' | 'outcome_label'>) =>
  m.event_title && m.outcome_label && !/^(yes|no)$/i.test(m.outcome_label) && !m.question.includes(m.outcome_label)
    ? `${m.event_title}: ${m.outcome_label}`
    : m.question

export default function Future() {
  const gate = usePortfolioGate()
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const storeHorizon = useRisk((s) => s.horizon)
  const scenario = useRisk((s) => s.scenario)
  const setScenario = useRisk((s) => s.setScenario)
  const adoptSimulation = useRisk((s) => s.adoptSimulation)
  const openHedge = useUi((s) => s.openHedge)
  const holdings = gate.portfolio?.holdings
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const reduceMotion = useReducedMotion()
  const firstVisit = useFirstVisit('future') && !reduceMotion
  const horizon = storeHorizon >= 365 ? 365 : storeHorizon <= 30 ? 30 : 90

  /** the event the "In that world" card follows: the last one the user picked */
  const [focus, setFocus] = useState<string | null>(null)
  const [named, setNamed] = useState<Named | null>(null)
  /** markets the typed "what if" was read as (best first), offered as chips with the user's side preselected */
  const [found, setFound] = useState<{ market: Market; side: 'yes' | 'no' }[]>([])
  const [asking, setAsking] = useState(false)
  const [note, setNote] = useState<string | null>(null)

  useEffect(() => {
    if (gate.ready && eventsStatus === 'idle') void loadEvents()
  }, [gate.ready, eventsStatus, loadEvents])

  // /app/future?belief=<marketId>:<yes|no> (Explore's "See it in Future", Ask): set that belief once.
  useEffect(() => {
    const raw = params.get('belief')
    if (!raw) return
    const i = raw.lastIndexOf(':')
    const id = i > 0 ? raw.slice(0, i) : raw
    const side = raw.slice(i + 1) === 'no' ? 0 : 1
    useRisk.setState({ scenario: { [id]: side } })
    setFocus(id)
    params.delete('belief')
    setParams(params, { replace: true })
    if (!useRisk.getState().events.some((e) => e.market.id === id))
      void api
        .market(id)
        .then((market) => setNamed((n) => (n?.market.id === id ? n : { market })))
        .catch(() => undefined)
  }, [params, setParams])

  const byId = useMemo(() => new Map(events.map((e) => [e.market.id, e])), [events])
  const active = Object.keys(scenario).length > 0
  // The belief to model if the cached risk model lacks it (useWhatIf fetches an extended model only when needed).
  const extra = focus && scenario[focus] != null ? focus : Object.keys(scenario).pop()

  const fc = useForecast({ horizons: horizonsFor(horizon), overrides: active ? scenario : undefined, marketId: extra, enabled: gate.ready })
  const start = fc.start ?? gate.portfolio?.total_value_usd ?? null
  const local = fc.source === 'wasm' || fc.source === 'browser'
  // also while a typed belief is read, or a market outside the cached model loads (its numbers are not in yet)
  const busy = fc.pending || asking

  // Keep the store (risk receipt, Today's numbers) on what this screen shows.
  useEffect(() => {
    if (fc.source === 'wasm' && fc.baseSim && fc.baseSim.horizon_days === storeHorizon) adoptSimulation(fc.baseSim)
  }, [fc.source, fc.baseSim, storeHorizon, adoptSimulation])

  const pins = useMemo(() => timelineEvents(events, Infinity), [events])

  const chips = useMemo((): BeliefChip[] => {
    const top = [...pins].sort((a, b) => Math.abs(b.impact_usd) - Math.abs(a.impact_usd)).slice(0, 5)
    const list: BeliefChip[] = top.map((p) => ({ market_id: p.market_id, title: eventTitle(p.title), image: p.image, category: p.category, bad: p.side }))
    // what the typed belief was read as: first, the user's own side preselected (a portfolio risk chip it repeats moves up)
    const typed = found.map((f): BeliefChip => ({ market_id: f.market.id, title: marketTitle(f.market), full: fullQuestion(f.market), ...pinOf(f.market), bad: f.side }))
    if (typed.length) return [...typed, ...list.filter((c) => !typed.some((t) => t.market_id === c.market_id))].slice(0, 8)
    if (named && !list.some((c) => c.market_id === named.market.id)) {
      const e = byId.get(named.market.id)
      const bad = e ? (e.portfolio_impact_yes_usd <= e.portfolio_impact_no_usd ? 'yes' : 'no') : (named.impact ?? -1) < 0 ? 'yes' : 'no'
      list.unshift({ market_id: named.market.id, title: marketTitle(named.market), full: fullQuestion(named.market), ...pinOf(named.market), bad })
    }
    return list
  }, [pins, named, byId, found])

  const toggle = useCallback(
    (id: string, next: 'yes' | 'no' | null) => {
      setScenario(id, next === 'yes' ? 1 : next === 'no' ? 0 : null)
      setFocus(next ? id : null)
      setNote(null)
    },
    [setScenario],
  )

  const ask = useCallback(async (text: string) => {
    setAsking(true)
    setNote(null)
    try {
      const r = await api.whatif(text)
      const top = r.markets[0]
      if (!top) {
        setNote('No live market is close to that · try naming a country, company, asset or date')
        return
      }
      setFound(r.markets.slice(0, 4).map((x) => ({ market: x.market, side: x.side })))
      if (!r.close) {
        setNote('No market tests that directly · the closest ones are first below · tap one')
        return
      }
      setNamed({ market: top.market })
      useRisk.setState({ scenario: { [top.market.id]: top.side === 'yes' ? 1 : 0 } })
      setFocus(top.market.id)
      const more = r.markets.length - 1
      setNote(`Read as · ${shortQuestion(top.market.question, 40)} · ${top.side.toUpperCase()} · market ${prob(top.market.prob_yes)}${more > 0 ? ` · ${more} more below` : ''}`)
    } catch {
      setNote('Could not read that · try again or tap an event')
    } finally {
      setAsking(false)
    }
  }, [])

  // The world the right card shows: the focused belief, any belief, or (none set) the biggest risk's bad outcome.
  const world = useMemo(() => {
    const ids = Object.keys(scenario)
    const id = focus && scenario[focus] != null ? focus : ids[ids.length - 1]
    if (id) {
      const side: 'yes' | 'no' = scenario[id] >= 0.5 ? 'yes' : 'no'
      const e = byId.get(id)
      const m = e?.market ?? (named?.market.id === id ? named.market : found.find((f) => f.market.id === id)?.market ?? null)
      if (!m) return null
      return { market_id: id, title: marketTitle(m, 30), question: fullQuestion(m), ...pinOf(m), side, e, chosen: true }
    }
    const worst = [...events].sort((a, b) => downside(b) - downside(a))[0]
    if (!worst || downside(worst) <= 0) return null
    const side: 'yes' | 'no' = worst.portfolio_impact_yes_usd <= worst.portfolio_impact_no_usd ? 'yes' : 'no'
    return { market_id: worst.market.id, title: marketTitle(worst.market, 30), question: fullQuestion(worst.market), ...pinOf(worst.market), side, e: worst, chosen: false }
  }, [scenario, focus, byId, named, found, events])

  // That world at the screen's horizon (WASM, same model): its bad case, without and with the cover.
  const worldOverrides = useMemo(() => (world ? { [world.market_id]: world.side === 'yes' ? 1 : 0 } : undefined), [world])
  const ws = useWhatIf({ horizon, overrides: worldOverrides, marketId: world?.market_id, enabled: gate.ready && !!world })
  // a market outside the cached model: the extended model is still loading (its $0 is not an answer), or it failed
  const ownNumbers = !!world && (!!world.e || (named?.market.id === world.market_id && !!named.hits))
  const worldLoading = asking || (!!world && !ownNumbers && (ws.pending || !ws.sim || !ws.base))
  const worldUnknown = !worldLoading && !!world && !ownNumbers && !ws.covered

  const pk = usePortfolioKey()
  const worldModel = useEngine((st) => {
    if (!pk || !world || world.e) return null
    const m = st.models[`${pk}#${world.market_id}`]?.model ?? st.models[pk]?.model
    return m?.events.some((x) => x.market_id === world.market_id) ? m : null
  })
  const { impact, hits } = useMemo((): { impact: number; hits: WorldHit[] } => {
    if (!world) return { impact: 0, hits: [] }
    const logo = new Map((holdings ?? []).map((h) => [h.symbol, h]))
    const dress = (symbol: string, v: number): WorldHit => ({ symbol, usd: v, logo_url: logo.get(symbol)?.logo_url, asset_class: logo.get(symbol)?.asset_class })
    let impact: number
    let raw: WorldHit[]
    if (world.e) {
      const yes = world.side === 'yes'
      impact = yes ? world.e.portfolio_impact_yes_usd : world.e.portfolio_impact_no_usd
      raw = world.e.exposures.map((x) => dress(x.symbol, yes ? x.impact_yes_usd : x.impact_no_usd))
    } else if (named?.market.id === world.market_id && named.hits) {
      impact = named.impact ?? named.hits.reduce((s, h) => s + h.impact_usd, 0)
      raw = named.hits.map((h) => dress(h.symbol, h.impact_usd))
    } else {
      impact = ws.sim && ws.base ? ws.sim.expected_usd - ws.base.expected_usd : 0
      // No exposure list for this market: split the simulated move over the holdings by the model's event deltas.
      const ev = worldModel?.events.find((x) => x.market_id === world.market_id)
      const assets = (worldModel?.assets ?? []) as { symbol: string; value_usd: number }[]
      if (ev && assets.length === ev.deltas.length) {
        const p = ev.prob_market
        const moves = assets.map((a, i) => a.value_usd * ev.deltas[i] * (world.side === 'yes' ? 1 - p : -p))
        const sum = moves.reduce((s, v) => s + v, 0)
        const k = sum && impact ? impact / sum : 1
        raw = assets.map((a, i) => dress(a.symbol, moves[i] * k))
      } else raw = []
    }
    const hits = raw.filter((h) => Math.abs(h.usd) >= 1).sort((a, b) => (impact < 0 ? a.usd - b.usd : b.usd - a.usd))
    return { impact, hits }
  }, [world, named, holdings, ws.sim, ws.base, worldModel])

  // The cover that pays in that world: Sidereon's plan when it already priced it, else one cached quote.
  const planStep = usePlan((s) => (world ? s.plan?.steps.find((p) => p.kind === 'protect' && p.market_id === world.market_id) : undefined))
  const [cover, setCover] = useState<{ id: string; v: { cost: number; payout: number } | null } | null>(null)
  const coverId = world && impact < 0 ? world.market_id : null
  useEffect(() => {
    if (!coverId || planStep) return
    const hit = covers.get(coverId)
    if (hit && Date.now() - hit.at < COVER_TTL) {
      setCover({ id: coverId, v: hit.v })
      return
    }
    let alive = true
    quote(coverId, null)
      .then((q) => ({ cost: q.cost_usd, payout: q.payout_usd }))
      .catch(() => null)
      .then((v) => {
        covers.set(coverId, { at: Date.now(), v })
        if (alive) setCover({ id: coverId, v })
      })
    return () => {
      alive = false
    }
  }, [coverId, planStep])
  const coverNow = planStep ? { cost: planStep.cost_usd, payout: planStep.payout_usd ?? 0 } : cover?.id === coverId ? cover.v : undefined
  const badNow = ws.sim && start ? ws.sim.percentiles.p5 - ws.sim.start_value_usd : null
  const bad = coverNow && badNow != null ? { now: badNow, after: Math.min(0, badNow + coverNow.payout - coverNow.cost) } : null

  const beliefTitle = active ? (Object.keys(scenario).length > 1 ? 'you’re right' : world?.chosen ? `${world.side === 'no' ? 'not ' : ''}${world.title}` : null) : null
  const onPin = useCallback((e: TimelineEvent) => toggle(e.market_id, scenario[e.market_id] != null ? null : e.side), [toggle, scenario])
  const shownSim = (active ? fc.whatSim : null) ?? fc.baseSim
  const ms = fc.whatSim?.elapsed_ms ?? fc.baseSim?.elapsed_ms

  return (
    <MotionConfig reducedMotion="user">
      <motion.div className="flex flex-col gap-5" variants={stagger} initial={firstVisit ? 'hidden' : false} animate="show">
        <Header horizon={horizon} busy={busy} />
        {gate.loading ? (
          <Skel className="h-[420px] rounded-[14px]" />
        ) : !gate.ready ? (
          <NoPortfolio what="your next 90 days" image="/assets/objects/astrolabe.webp" />
        ) : (
          <>
            <Card className="flex flex-col gap-4 p-5 sm:p-6" style={{ background: 'radial-gradient(60% 120% at 0% 0%, rgba(122,82,48,0.16), rgba(122,82,48,0) 100%), #161514' }}>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-display text-[24px] leading-tight text-text-light">What if you’re right?</h2>
                <span className="font-mono text-[10px] tracking-[0.08em] text-[#8C8880]">
                  TYPE A BELIEF OR TAP ONE{local && ms != null ? ` · ANSWERS IN ${Math.max(1, Math.round(ms))} MS` : ''}
                </span>
              </div>
              {chips.length || eventsStatus === 'ready' ? (
                <BeliefComposer chips={chips} value={scenario} onToggle={toggle} onAsk={ask} busy={asking} note={note} />
              ) : (
                <div className="space-y-3">
                  <Skel className="h-14 rounded-[12px]" />
                  <div className="flex gap-2">
                    {[0, 1, 2, 3].map((i) => (
                      <Skel key={i} className="h-9 w-32 rounded-full" />
                    ))}
                  </div>
                </div>
              )}
              {active && (
                <button className="m-fade-in self-start font-mono text-[10.5px] tracking-[0.08em] text-[#8C8880] transition-colors hover:text-text-light" onClick={() => (useRisk.setState({ scenario: {} }), setFocus(null), setNote(null), setFound([]))}>
                  RESET TO TODAY’S ODDS
                </button>
              )}
            </Card>

            <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <ConeCard horizon={horizon} base={fc.base} what={active ? fc.what : null} start={start} events={pins} beliefTitle={beliefTitle} onEvent={onPin} />
              <InThatWorld
                world={asking ? null : world}
                impact={impact}
                start={start ?? 0}
                hits={hits}
                cover={coverNow}
                bad={bad}
                chosen={world?.chosen}
                loading={worldLoading}
                unknown={worldUnknown}
                onProtect={world ? () => openHedge(world.market_id) : undefined}
              />
            </div>

            <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <Futures sim={shownSim} base={fc.baseSim} active={active} source={fc.source} busy={busy} horizon={horizon} />
              <Drivers sim={shownSim} events={events} />
            </div>

            <BestMixCard portfolioKey={pk} />

            <ExposureMap events={events} holdings={holdings ?? []} />

            <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] tracking-[0.08em] text-[#5E5B56]">
              <span>ODDS FROM LIVE MARKETS · NOT ADVICE</span>
              <button className="transition-colors hover:text-text-light" onClick={() => navigate('/app/protect')}>
                SEE YOUR PROTECTION →
              </button>
            </div>
          </>
        )}
      </motion.div>
    </MotionConfig>
  )
}
