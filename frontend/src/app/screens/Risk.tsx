import { memo, useEffect, useMemo } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion, MotionConfig, useReducedMotion } from 'motion/react'
import { ShieldCheckIcon, StampIcon } from '@phosphor-icons/react'
import { Slider } from '@/components/ui/slider'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { compactUsd, pct, prob, usd } from '@/lib/format'
import type { EventRisk, Holding, Simulation } from '@/lib/types'
import { cn } from '@/lib/utils'
import { gridOf, Histogram } from '../components/Histogram'
import { Card, CardTitle, Kpi, Label, NoPortfolio, SegIndicator, Segmented, Skel, Spinner, stagger, Tween, usePortfolioGate, useSegGroup } from '../components/RiskKit'
import { DUR, EASE, GrowBar, iVar, Reveal, useFirstVisit } from '../motion'
import { AssetLogo } from '../components/v2/AssetLogo'
import { MarketThumb } from '../components/v2/MarketThumb'
import { useDragFlag, useWhatIf, type WhatIfSource } from '../hooks/useWhatIf'
import { badSide, downside, HORIZONS, protectedUsd, shortQuestion, useRisk, type Forced } from '../store/risk'
import { useUi } from '../store/ui'

const horizonWord = (h: number) => (h >= 365 ? 'year' : h === 30 ? 'month' : h % 30 === 0 ? `${h / 30} months` : `${h} days`)
const horizonTag = (h: number) => (h >= 365 ? '1Y' : h % 30 === 0 ? `${h / 30}M` : `${h}D`)
const money = (v: number) => usd(v)
const pctRound = (v: number) => `${Math.round(v)}%`
const signedUsd = (v: number) => usd(v, { sign: true })
const ENGINE: Record<Simulation['engine'], string> = { rust: 'RUST ENGINE', numpy: 'NUMPY ENGINE', browser: 'IN-BROWSER ENGINE', wasm: 'WASM ENGINE · IN YOUR BROWSER' }
/** Tween length while a what-if is on (YES / NO taps); while a slider is dragged numbers follow instantly */
const LIVE_TWEEN = 0.25
/** Number tween for the current state: instant while dragging, short in a scenario, a full count otherwise */
const tweenFor = (active: boolean, dragging: boolean) => (dragging ? 0 : active ? LIVE_TWEEN : 0.8)

const Header = memo(function Header({ busy }: { busy: boolean }) {
  const horizon = useRisk((s) => s.horizon)
  const setHorizon = useRisk((s) => s.setHorizon)
  const setAttest = useUi((s) => s.setAttest)
  const reduce = useReducedMotion()
  return (
    <Card
      className="relative overflow-hidden"
      style={{ background: 'radial-gradient(40% 180% at 86% 50%, rgba(122,82,48,0.28), rgba(122,82,48,0) 100%), #0E0D0C' }}
    >
      <motion.img
        src="/assets/objects/astrolabe.webp"
        width={190}
        height={190}
        decoding="async"
        alt=""
        aria-hidden
        className="pointer-events-none absolute top-1/2 right-4 hidden h-[170px] w-auto -translate-y-[38%] object-contain drop-shadow-[0_24px_40px_rgba(0,0,0,0.6)] sm:block lg:right-14 lg:h-[190px]"
        initial={reduce ? false : { opacity: 0, rotate: -8, scale: 0.94 }}
        animate={{ opacity: 1, rotate: 0, scale: 1 }}
        transition={{ duration: DUR.data, ease: EASE }}
      />
      <div className="relative flex flex-col gap-4 p-6 sm:p-7 sm:pr-[260px]">
        <div className="space-y-2">
          <h1 className="font-display text-[40px] leading-none text-text-light">Risk</h1>
          <p className="max-w-xl text-[13.5px] text-[#A9A49B]">20,000 simulated futures of your exact holdings, with every event priced by live prediction markets.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            label="Horizon"
            value={horizon}
            onChange={(h) => setHorizon(h)}
            options={HORIZONS.map((h) => ({ value: h, label: horizonTag(h) }))}
            className="[&>span:first-child]:hidden"
          />
          <button className="btn btn-md btn-secondary-dark" onClick={() => setAttest(true)}>
            <StampIcon /> Stamp risk receipt on Solana
          </button>
          {busy && <Spinner size={18} label="Simulating" className="m-fade-in text-[#8C8880]" />}
        </div>
      </div>
    </Card>
  )
})

/** "Was $X at today's odds" under a KPI while a scenario is on and moved the number */
function was(cur: number | null | undefined, base: number | null | undefined, fmt: (v: number) => string, active: boolean): string | null {
  if (!active || cur == null || base == null || Math.abs(cur - base) < Math.max(1, Math.abs(base) * 0.002)) return null
  return `Was ${fmt(base)} at today’s odds`
}

function Kpis({ sim, base, events, active, dragging }: { sim: Simulation | null; base: Simulation | null; events: EventRisk[]; active: boolean; dragging: boolean }) {
  const hedges = useRisk((s) => s.hedges)
  const horizon = useRisk((s) => s.horizon)
  const level = events.some((e) => e.severity === 'high') ? 'High' : events.some((e) => e.severity === 'moderate') ? 'Moderate' : events.length ? 'Low' : '—'
  const top3 = sim ? sim.event_contributions.slice(0, 3).reduce((s, c) => s + c.cvar_share, 0) : 0
  const totalDown = events.reduce((s, e) => s + downside(e), 0)
  const prot = Math.min(totalDown, protectedUsd(events, hedges))
  const share = totalDown ? prot / totalDown : 0
  const p10 = sim?.prob_loss_10pct ?? 0
  const d = tweenFor(active, dragging)
  // live tint on the changed number; off while a slider streams values (it would just stay lit)
  const flash = !dragging
  const pct0 = (v: number) => `${Math.round(v * 100)}%`
  const p10Was = active && base && Math.round(base.prob_loss_10pct * 100) !== Math.round(p10 * 100) ? `Was ${pct0(base.prob_loss_10pct)} at today’s odds` : null
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="risk-kpis" data-var95={sim?.var95_usd} data-expected={sim?.expected_usd}>
      <Kpi label="Event risk" tone="gold" value={<span key={level} className="m-fade-in">{level}</span>} loading={!events.length} sub={sim && top3 > 0 ? `Top 3 events drive ${Math.round(top3 * 100)}% of the bad tail` : 'Across the events we track'} />
      <Kpi
        label={`${horizonTag(horizon)} value at risk`}
        tone="down"
        loading={!sim}
        value={sim && <Tween value={-sim.var95_usd} format={money} duration={d} flash={flash} memoryKey={`risk-var-${horizon}`} />}
        sub={was(sim && -sim.var95_usd, base && -base.var95_usd, money, active) ?? '1-in-20 bad outcome'}
      />
      <Kpi
        label="Average bad case"
        tone="down"
        loading={!sim}
        value={sim && <Tween value={-sim.cvar95_usd} format={money} duration={d} delay={0.04} flash={flash} memoryKey={`risk-cvar-${horizon}`} />}
        sub={was(sim && -sim.cvar95_usd, base && -base.cvar95_usd, money, active) ?? 'Mean of the worst 5% (CVaR)'}
      />
      <Kpi
        label="Chance of −10%"
        loading={!sim}
        value={sim && <Tween value={p10 * 100} format={pctRound} duration={d} delay={0.08} flash={flash} memoryKey={`risk-p10-${horizon}`} />}
        sub={p10Was ?? (p10 > 0.005 ? `About 1 in ${Math.max(1, Math.round(1 / p10))}` : 'Very unlikely')}
      />
      <Kpi className="col-span-2 lg:col-span-1" label="Hedged" tone={share > 0 ? 'up' : 'dim'} value={<Tween value={share * 100} format={pctRound} delay={0.12} flash={flash} memoryKey="risk-hedged" />} sub={`${usd(prot)} of ${usd(totalDown)} event downside`} />
    </div>
  )
}

/** Static stand-in bars while the first simulation runs (crossfades to the real histogram). */
const FUTURES_SKELETON = (
  <div className="flex h-[260px] items-end gap-[3px] pb-6">
    {Array.from({ length: 40 }, (_, i) => (
      <div key={i} className="flex h-full flex-1 items-end">
        <div className="w-full rounded-t-[2px] bg-[#1F1D1B]" style={{ height: `${12 + 78 * Math.exp(-((i - 18) ** 2) / 90)}%` }} />
      </div>
    ))}
  </div>
)

function Futures({ sim, base, active, source, busy, dragging }: { sim: Simulation | null; base: Simulation | null; active: boolean; source: WhatIfSource | null; busy: boolean; dragging: boolean }) {
  const horizon = useRisk((s) => s.horizon)
  // While a scenario is on, keep today's axis (the bars move, the axis stays still) and mark today's bad case.
  const grid = useMemo(() => (active && base ? gridOf(base) : undefined), [active, base])
  return (
    <Card className="flex min-w-0 flex-col gap-5 p-5 sm:p-6">
      <CardTitle
        title={active ? `Your next ${horizonWord(horizon)}, in this world` : `Your next ${horizonWord(horizon)}`}
        sub={
          sim ? (
            <span>
              Expected <span className="text-[#D8D4CC]" data-testid="risk-expected">{usd(sim.expected_usd)}</span> · Most likely <span className="text-[#D8D4CC]">{usd(sim.percentiles.p50)}</span> · Bad case (5%){' '}
              <span className="text-[#D8D4CC]">{usd(sim.percentiles.p5)}</span> · Good case (95%) <span className="text-[#D8D4CC]">{usd(sim.percentiles.p95)}</span>
            </span>
          ) : (
            'Simulating your futures…'
          )
        }
        right={
          sim && (
            <span
              className="hidden shrink-0 pt-2 font-mono text-[10px] tracking-[0.08em] text-gold md:inline-flex md:items-center md:gap-2"
              title={source === 'wasm' ? 'Simulated on this device: a new horizon or scenario needs no server round trip' : undefined}
            >
              {busy && <Spinner size={12} label="Simulating" />}
              {ENGINE[sim.engine] ?? 'ENGINE'} · {sim.paths.toLocaleString()} FUTURES · {sim.elapsed_ms < 1 ? '<1' : Math.round(sim.elapsed_ms)} MS
            </span>
          )
        }
      />
      <Reveal ready={!!sim} skeleton={FUTURES_SKELETON}>
        {sim && (
          <div className={cn('transition-opacity duration-[240ms]', busy && 'opacity-70')}>
            <Histogram sim={sim} grid={grid} baselineP5={active && base ? base.percentiles.p5 : undefined} height={260} legend live={dragging} />
          </div>
        )}
      </Reveal>
    </Card>
  )
}

function Drivers({ sim, events, dragging }: { sim: Simulation | null; events: EventRisk[]; dragging: boolean }) {
  const rows = sim?.event_contributions.slice(0, 4) ?? []
  const ordinary = sim ? Math.max(0, 1 - (sim.event_contributions.reduce((s, r) => s + r.cvar_share, 0) || 0)) : 0
  const byId = useMemo(() => new Map(events.map((e) => [e.market.id, e])), [events])
  // while a slider streams new simulations the bars follow quickly instead of easing 600 ms behind
  const barStyle = dragging ? { transitionDuration: '120ms' } : undefined
  return (
    <Card className="flex flex-col gap-4 p-5 sm:p-6">
      <CardTitle title="What drives the bad tail" sub="Share of losses in the worst 5% of futures" />
      {!sim ? (
        <div className="space-y-5 pt-1">
          {[0, 1, 2, 3].map((i) => (
            <Skel key={i} className="h-9" />
          ))}
        </div>
      ) : rows.length ? (
        <div className="flex flex-col gap-3.5">
          {rows.map((r, i) => {
            const e = byId.get(r.market_id)
            return (
              <Link key={r.market_id} to={`/app/markets/${encodeURIComponent(r.market_id)}`} className="group m-enter block space-y-2" style={iVar(i, { ['--m-delay' as string]: '120ms' })}>
                <div className="flex items-center gap-3">
                  <MarketThumb market={e?.market ?? { image: null, category: 'other', question: r.question }} size={24} rounded />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] text-[#D8D4CC] transition-colors group-hover:text-text-light">{shortQuestion(r.question, 44)}</span>
                  <span className="font-mono text-[12px] text-gold-light">{Math.round(r.cvar_share * 100)}%</span>
                </div>
                <div className="h-[3px] overflow-hidden rounded-full bg-[#2A2724]">
                  <GrowBar
                    i={i}
                    delay={180}
                    value={Math.max(0.02, (r.cvar_share / (rows[0].cvar_share || 1)) * 0.9)}
                    className="h-full w-full rounded-full bg-gradient-to-r from-[#8A5E34] to-[#E3C79A]"
                    style={barStyle}
                  />
                </div>
              </Link>
            )
          })}
          {ordinary > 0.01 && (
            <div className="m-enter space-y-2" style={iVar(rows.length, { ['--m-delay' as string]: '120ms' })}>
              <div className="flex items-center gap-3">
                <span className="size-6 rounded-[6px] bg-[#2A2724]" />
                <span className="flex-1 text-[13.5px] text-[#D8D4CC]">Ordinary market moves</span>
                <span className="font-mono text-[12px] text-gold-light">{Math.round(ordinary * 100)}%</span>
              </div>
              <div className="h-[3px] overflow-hidden rounded-full bg-[#2A2724]">
                <GrowBar i={rows.length} delay={180} value={Math.min(1, Math.max(0.02, (ordinary / (rows[0]?.cvar_share || 1)) * 0.9))} className="h-full w-full rounded-full bg-[#6B6862]" style={barStyle} />
              </div>
            </div>
          )}
          <p className="pt-1 text-[12px] leading-relaxed text-[#6B6862]">
            In the worst 1-in-20 futures, these events are what pull your portfolio down. Hedging the top one usually moves your bad case the most.
          </p>
        </div>
      ) : (
        <p className="text-[13px] text-[#8C8880]">No single event dominates your bad tail. It is mostly ordinary market moves.</p>
      )}
    </Card>
  )
}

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
    return holdings.filter((h) => syms.has(h.symbol)).sort((a, b) => b.value_usd - a.value_usd).slice(0, 8)
  }, [cols, holdings])
  const max = useMemo(() => Math.max(0.01, ...cols.flatMap((e) => e.exposures.map((x) => Math.abs(x.impact_yes_pct)))), [cols])
  return (
    <Card className="flex min-w-0 flex-col gap-5 p-5 sm:p-6">
      <CardTitle title="Exposure map" sub="How much each holding moves if each event happens. Hover a cell for dollars." />
      <Reveal ready={cols.length > 0} skeleton={<Skel className="h-[320px]" />}>
        {cols.length > 0 && (
        <div className="-mx-5 overflow-x-auto px-5 sm:-mx-6 sm:px-6">
          <table className="w-full min-w-[640px] border-separate border-spacing-[6px]">
            <thead>
              <tr>
                <th className="w-[110px]" />
                {cols.map((e) => (
                  <th key={e.market.id} className="px-1 pb-2 align-bottom font-normal">
                    <Link to={`/app/markets/${encodeURIComponent(e.market.id)}`} className="group flex flex-col items-center gap-1.5">
                      <MarketThumb market={e.market} size={28} rounded />
                      <span className="line-clamp-2 text-center text-[11.5px] leading-tight text-[#D8D4CC] group-hover:text-text-light">{shortQuestion(e.market.question, 26)}</span>
                      <span className="font-mono text-[10px] text-gold">{prob(e.market.prob_yes)}</span>
                    </Link>
                  </th>
                ))}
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
                      <td key={e.market.id} className="p-0">
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <div
                              tabIndex={0}
                              className="m-fade-in m-tint grid h-[38px] cursor-default place-items-center rounded-[6px] border border-transparent font-mono text-[12px] text-[#F4F2EE] outline-none focus-visible:border-gold"
                              style={{ background: cellColor(v, max), ['--m-delay' as string]: `${80 + (ri + ci) * 30}ms` }}
                            >
                              {x ? pct(v, { sign: true }) : <span className="text-[#4A4844]">—</span>}
                            </div>
                          </TooltipTrigger>
                          <TooltipContent side="top" className="max-w-[260px] border border-[#2E2D2A] bg-[#1A1918] px-3 py-2 text-[12px] text-[#D8D4CC]">
                            <div className="font-medium text-text-light">
                              {h.symbol} · {shortQuestion(e.market.question, 40)}
                            </div>
                            {x ? (
                              <div className="mt-1 space-y-0.5 font-mono text-[11.5px]">
                                <div>
                                  If it happens <span className={x.impact_yes_usd < 0 ? 'text-down' : 'text-up'}>{usd(x.impact_yes_usd, { sign: true })}</span>
                                </div>
                                <div>
                                  If it doesn’t <span className={x.impact_no_usd < 0 ? 'text-down' : 'text-up'}>{usd(x.impact_no_usd, { sign: true })}</span>
                                </div>
                              </div>
                            ) : (
                              <div className="mt-1 text-[#8C8880]">Barely moves on this event.</div>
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

const asForced = (p: number | undefined): Forced | null => (p === 1 ? 'yes' : p === 0 ? 'no' : null)

/** value 'custom': a dragged probability, none of the three highlights */
function Toggle({ value, onChange }: { value: Forced | null | 'custom'; onChange: (v: Forced | null) => void }) {
  const opts: { v: Forced | null; l: string }[] = [
    { v: 'yes', l: 'YES' },
    { v: 'no', l: 'NO' },
    { v: null, l: '—' },
  ]
  const group = useSegGroup()
  return (
    <div className="isolate inline-flex shrink-0 gap-0.5 rounded-[7px] border border-[#2A2724] bg-[#121110] p-0.5">
      {opts.map((o) => (
        <button
          key={o.l}
          aria-pressed={value === o.v}
          onClick={() => onChange(o.v)}
          className={cn(
            'relative h-6 min-w-8 rounded-[5px] px-1.5 font-mono text-[10px] transition-colors duration-[240ms]',
            value === o.v ? (o.v ? 'text-[#141312]' : 'text-text-light') : 'text-[#6B6862] hover:text-text-light',
          )}
        >
          {value === o.v && <SegIndicator group={group} radius={5} className={cn('shadow-none transition-colors duration-[240ms]', o.v ? 'bg-[#E9E4DA]' : 'bg-[#2A2826]')} />}
          {o.l}
        </button>
      ))}
    </div>
  )
}

/** One event of the scenario: YES / NO / today's odds, or any probability on the slider. */
function ScenarioRow({ e, p, onDragStart, i }: { e: EventRisk; p: number | undefined; onDragStart: () => void; i: number }) {
  const setScenario = useRisk((s) => s.setScenario)
  const market = e.market.prob_yes
  const moved = p != null
  const cur = p ?? market
  return (
    <div className={cn('m-enter rounded-[8px] border bg-[#0E0D0C] py-2 pr-2 pl-2.5 transition-colors duration-[240ms]', moved ? 'border-[#4A3B2A]' : 'border-[#2A2724] hover:border-[#3A3835]')} style={iVar(i, { ['--m-delay' as string]: '160ms' })}>
      <div className="flex items-center gap-3">
        <MarketThumb market={e.market} size={26} rounded />
        <span className="min-w-0 flex-1 truncate text-[13px] text-[#D8D4CC]" title={e.market.question}>
          {shortQuestion(e.market.question, 34)}
        </span>
        <Toggle value={moved ? (asForced(p) ?? 'custom') : null} onChange={(v) => setScenario(e.market.id, v === 'yes' ? 1 : v === 'no' ? 0 : null)} />
      </div>
      <div className="mt-2 flex items-center gap-3 pr-1 pl-[38px]">
        <Slider
          className="gold-slider flex-1"
          min={0}
          max={100}
          step={1}
          value={[Math.round(cur * 100)]}
          onPointerDown={onDragStart}
          onValueChange={(v) => setScenario(e.market.id, v[0] / 100)}
          aria-label={`Probability: ${e.market.question}`}
        />
        <span className={cn('w-[76px] shrink-0 text-right font-mono text-[11px] tabular', moved ? 'text-gold-light' : 'text-[#6B6862]')}>
          {moved ? (
            <>
              <span className="text-[#6B6862]">{Math.round(market * 100)} → </span>
              {Math.round(cur * 100)}%
            </>
          ) : (
            `${Math.round(market * 100)}% today`
          )}
        </span>
      </div>
    </div>
  )
}

function Scenario({ events, sim, base, onDragStart, dragging }: { events: EventRisk[]; sim: Simulation | null; base: Simulation | null; onDragStart: () => void; dragging: boolean }) {
  const scenario = useRisk((s) => s.scenario)
  const horizon = useRisk((s) => s.horizon)
  const navigate = useNavigate()
  const list = useMemo(() => [...events].sort((a, b) => downside(b) - downside(a)).slice(0, 5), [events])
  const moved = list.filter((e) => scenario[e.market.id] != null)
  const start = base?.start_value_usd ?? sim?.start_value_usd ?? 0
  // Linear estimate from the event exposures until the first simulation of this world is in.
  const estimate = moved.reduce((s, e) => s + (scenario[e.market.id] - e.market.prob_yes) * (e.portfolio_impact_yes_usd - e.portfolio_impact_no_usd), 0)
  const delta = sim && base ? sim.expected_usd - base.expected_usd : estimate
  const forced = moved.filter((e) => asForced(scenario[e.market.id]))
  const odds = forced.reduce((s, e) => s * (scenario[e.market.id] === 1 ? e.market.prob_yes : 1 - e.market.prob_yes), 1)
  const beliefs = moved.length - forced.length
  const worst = () => useRisk.setState({ scenario: Object.fromEntries(list.slice(0, 3).map((e) => [e.market.id, badSide(e) === 'yes' ? 1 : 0])) })
  const towardBad = (e: EventRisk) => (badSide(e) === 'yes' ? scenario[e.market.id] > e.market.prob_yes : scenario[e.market.id] < e.market.prob_yes)
  const protect = () => {
    const ids = moved.filter(towardBad).map((e) => e.market.id)
    navigate(`/app/hedges${ids.length ? `?markets=${encodeURIComponent(ids.join(','))}` : ''}`)
  }
  return (
    <Card className="flex flex-col gap-4 p-5 sm:p-6">
      <CardTitle
        title="Build a scenario"
        sub="Pick what happens or drag the odds. Your futures re-run as you move."
        right={
          moved.length > 0 && (
            <button className="m-fade-in pt-1 font-mono text-[10.5px] tracking-[0.08em] text-[#8C8880] transition-colors hover:text-text-light" onClick={() => useRisk.setState({ scenario: {} })}>
              RESET
            </button>
          )
        }
      />
      {!list.length ? (
        <div className="space-y-2">
          {[0, 1, 2, 3].map((i) => (
            <Skel key={i} className="h-16" />
          ))}
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {list.map((e, i) => (
            <ScenarioRow key={e.market.id} i={i} e={e} p={scenario[e.market.id]} onDragStart={onDragStart} />
          ))}
        </div>
      )}
      <div
        className={cn('rounded-[10px] border p-4 transition-colors duration-[240ms]', moved.length ? (delta < 0 ? 'border-[#D9775C44] bg-[#1F1514]' : 'border-[#8FBF8A33] bg-[#141A14]') : 'border-[#2A2724] bg-[#121110]')}
        data-testid="scenario-result"
        data-delta={moved.length ? delta : undefined}
      >
        <Label>In this world, over {horizon >= 365 ? 'the next year' : `the next ${horizonWord(horizon)}`}</Label>
        {moved.length ? (
          <div key="world" className="m-fade-in">
            <div className="mt-2 flex items-baseline gap-2">
              <span className={cn('font-display text-[32px] leading-none', delta < 0 ? 'text-down' : 'text-up')}>
                <Tween value={delta} format={signedUsd} duration={dragging ? 0 : LIVE_TWEEN} enter={0.4} flash={!dragging} />
              </span>
              {start > 0 && <span className={cn('font-mono text-[12px]', delta < 0 ? 'text-down' : 'text-up')}>{pct(delta / start, { sign: true })}</span>}
              <span className="font-mono text-[10.5px] tracking-[0.06em] text-[#6B6862]">EXPECTED VALUE</span>
            </div>
            <div className="mt-2 text-[12px] leading-relaxed text-[#8C8880]">
              {forced.length > 0 && <>Joint odds of this world: about {prob(odds)}</>}
              {forced.length > 0 && beliefs > 0 && ' · '}
              {beliefs > 0 && `${beliefs} ${beliefs === 1 ? 'probability' : 'probabilities'} changed`}
              {sim && base && (
                <>
                  {' · '}value at risk {compactUsd(-base.var95_usd)} →{' '}
                  <span className={sim.var95_usd > base.var95_usd + 1 ? 'text-down' : sim.var95_usd < base.var95_usd - 1 ? 'text-up' : undefined}>{compactUsd(-sim.var95_usd)}</span>
                </>
              )}
            </div>
          </div>
        ) : (
          <div key="empty" className="m-fade-in mt-2 flex flex-wrap items-center justify-between gap-3">
            <span className="text-[13px] text-[#8C8880]">Set an event to YES or NO, or drag its odds.</span>
            <button className="btn btn-sm btn-secondary-dark" onClick={worst} disabled={!list.length}>
              Load my worst world
            </button>
          </div>
        )}
      </div>
      <button className="btn btn-lg btn-accent w-full" disabled={!moved.length} onClick={protect}>
        <ShieldCheckIcon /> Protect against this world
      </button>
    </Card>
  )
}

export default function Risk() {
  const gate = usePortfolioGate()
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const storeSim = useRisk((s) => s.sims[s.horizon] ?? s.simulation)
  const simStatus = useRisk((s) => s.simStatus)
  const horizon = useRisk((s) => s.horizon)
  const scenario = useRisk((s) => s.scenario)
  const loadEvents = useRisk((s) => s.loadEvents)
  const simulate = useRisk((s) => s.simulate)
  const prefetch = useRisk((s) => s.prefetchHorizons)
  const adoptSimulation = useRisk((s) => s.adoptSimulation)
  const [dragging, startDrag] = useDragFlag()
  const reduceMotion = useReducedMotion()
  // first visit only (revisits get the route rise); reduced motion: everything is simply there
  const firstVisit = useFirstVisit('risk') && !reduceMotion

  // Every horizon and scenario runs in the browser (WebAssembly on the cached risk model) once the engine and the
  // model are in; until then, and if they cannot load, the server's simulations show.
  const wi = useWhatIf({ horizon, overrides: scenario, preview: dragging, enabled: gate.ready })
  const active = Object.keys(scenario).length > 0
  const base = wi.base ?? storeSim
  const shown = (active ? wi.sim : null) ?? base
  const local = wi.source === 'wasm' || wi.source === 'browser'
  const busy = !local && (simStatus === 'loading' || (active && wi.pending))

  useEffect(() => {
    if (!gate.ready) return
    if (eventsStatus === 'idle') void loadEvents()
    if (!storeSim && simStatus === 'idle') void simulate()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gate.ready])

  // Keep the store (portfolio home's value at risk, the risk receipt) on the numbers this screen shows.
  useEffect(() => {
    if (wi.source === 'wasm' && wi.base) adoptSimulation(wi.base)
  }, [wi.source, wi.base, adoptSimulation])

  useEffect(() => {
    if (storeSim && simStatus === 'ready') prefetch()
  }, [storeSim, simStatus, prefetch])

  return (
    <MotionConfig reducedMotion="user">
      <motion.div className="flex flex-col gap-5" variants={stagger} initial={firstVisit ? 'hidden' : false} animate="show">
        <Header busy={busy} />
        {gate.loading ? (
          <Skel className="h-[420px] rounded-[14px]" />
        ) : !gate.ready ? (
          <NoPortfolio what="your simulated futures and what drives them" image="/assets/objects/astrolabe.webp" />
        ) : (
          <>
            <Kpis sim={shown} base={base} events={events} active={active} dragging={dragging} />
            <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <Futures sim={shown} base={base} active={active} source={wi.source} busy={busy} dragging={dragging} />
              <Drivers sim={shown} events={events} dragging={dragging} />
            </div>
            <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <ExposureMap events={events} holdings={gate.portfolio?.holdings ?? []} />
              <Scenario events={events} sim={active ? wi.sim : null} base={base} onDragStart={startDrag} dragging={dragging} />
            </div>
            <p className="text-[11.5px] leading-relaxed text-[#5E5B56]">
              Probabilities come from live prediction-market prices and can be wrong. Simulations are illustrative, not forecasts. Not investment advice.
            </p>
          </>
        )}
      </motion.div>
    </MotionConfig>
  )
}
