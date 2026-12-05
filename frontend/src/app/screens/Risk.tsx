import { useEffect, useMemo } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion, MotionConfig } from 'motion/react'
import { ShieldCheckIcon, StampIcon } from '@phosphor-icons/react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { compactUsd, pct, prob, usd } from '@/lib/format'
import type { EventRisk, Holding, Simulation } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Histogram } from '../components/Histogram'
import { Card, CardTitle, Kpi, Label, NoPortfolio, Segmented, Skel, Spinner, stagger, Tween, usePortfolioGate } from '../components/RiskKit'
import { AssetLogo } from '../components/v2/AssetLogo'
import { MarketThumb } from '../components/v2/MarketThumb'
import { badSide, downside, HORIZONS, protectedUsd, shortQuestion, useRisk, type Forced } from '../store/risk'
import { useUi } from '../store/ui'

const horizonWord = (h: number) => (h >= 365 ? 'year' : `${h} days`)
const horizonTag = (h: number) => (h >= 365 ? '1Y' : `${h}D`)
const money = (v: number) => usd(v)
const ENGINE: Record<Simulation['engine'], string> = { rust: 'RUST ENGINE', numpy: 'NUMPY ENGINE', browser: 'IN-BROWSER ENGINE' }

function Header() {
  const horizon = useRisk((s) => s.horizon)
  const simulate = useRisk((s) => s.simulate)
  const busy = useRisk((s) => s.simStatus === 'loading')
  const setAttest = useUi((s) => s.setAttest)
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
        initial={{ opacity: 0, rotate: -8, scale: 0.94 }}
        animate={{ opacity: 1, rotate: 0, scale: 1 }}
        transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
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
            onChange={(h) => void simulate(h)}
            options={HORIZONS.map((h) => ({ value: h, label: horizonTag(h) }))}
            className="[&>span:first-child]:hidden"
          />
          <button className="btn btn-md btn-secondary-dark" onClick={() => setAttest(true)}>
            <StampIcon /> Stamp risk receipt on Solana
          </button>
          {busy && <Spinner className="text-[#8C8880]" />}
        </div>
      </div>
    </Card>
  )
}

function Kpis({ sim, events }: { sim: Simulation | null; events: EventRisk[] }) {
  const hedges = useRisk((s) => s.hedges)
  const horizon = useRisk((s) => s.horizon)
  const level = events.some((e) => e.severity === 'high') ? 'High' : events.some((e) => e.severity === 'moderate') ? 'Moderate' : events.length ? 'Low' : '—'
  const top3 = sim ? sim.event_contributions.slice(0, 3).reduce((s, c) => s + c.cvar_share, 0) : 0
  const totalDown = events.reduce((s, e) => s + downside(e), 0)
  const prot = Math.min(totalDown, protectedUsd(events, hedges))
  const share = totalDown ? prot / totalDown : 0
  const p10 = sim?.prob_loss_10pct ?? 0
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
      <Kpi label="Event risk" tone="gold" value={level} loading={!events.length} sub={sim && top3 > 0 ? `Top 3 events drive ${Math.round(top3 * 100)}% of the bad tail` : 'Across the events we track'} />
      <Kpi label={`${horizonTag(horizon)} value at risk`} tone="down" loading={!sim} value={sim && <Tween value={-sim.var95_usd} format={money} />} sub="1-in-20 bad outcome" />
      <Kpi label="Average bad case" tone="down" loading={!sim} value={sim && <Tween value={-sim.cvar95_usd} format={money} />} sub="Mean of the worst 5% (CVaR)" />
      <Kpi label="Chance of −10%" loading={!sim} value={sim && <Tween value={p10 * 100} format={(v) => `${Math.round(v)}%`} />} sub={p10 > 0.005 ? `About 1 in ${Math.max(1, Math.round(1 / p10))}` : 'Very unlikely'} />
      <Kpi className="col-span-2 lg:col-span-1" label="Hedged" tone={share > 0 ? 'up' : 'dim'} value={<Tween value={share * 100} format={(v) => `${Math.round(v)}%`} />} sub={`${usd(prot)} of ${usd(totalDown)} event downside`} />
    </div>
  )
}

function Futures({ sim }: { sim: Simulation | null }) {
  const horizon = useRisk((s) => s.horizon)
  const status = useRisk((s) => s.simStatus)
  return (
    <Card className="flex min-w-0 flex-col gap-5 p-5 sm:p-6">
      <CardTitle
        title={`Your next ${horizonWord(horizon)}`}
        sub={
          sim ? (
            <span>
              Most likely <span className="text-[#D8D4CC]">{usd(sim.percentiles.p50)}</span> · Bad case (5%) <span className="text-[#D8D4CC]">{usd(sim.percentiles.p5)}</span> · Good case (95%){' '}
              <span className="text-[#D8D4CC]">{usd(sim.percentiles.p95)}</span>
            </span>
          ) : (
            'Simulating your futures…'
          )
        }
        right={
          sim && (
            <span className="hidden shrink-0 pt-2 font-mono text-[10px] tracking-[0.08em] text-gold md:inline-flex md:items-center md:gap-2">
              {status === 'loading' && <Spinner className="size-3" />}
              {ENGINE[sim.engine] ?? 'ENGINE'} · {sim.paths.toLocaleString()} FUTURES · {Math.max(1, Math.round(sim.elapsed_ms))} MS
            </span>
          )
        }
      />
      {sim ? (
        <div className={cn('transition-opacity', status === 'loading' && 'opacity-70')}>
          <Histogram sim={sim} height={260} legend />
        </div>
      ) : (
        <div className="flex h-[260px] items-end gap-[3px] pb-6">
          {Array.from({ length: 40 }, (_, i) => (
            <div key={i} className="flex h-full flex-1 items-end">
              <div className="w-full animate-pulse rounded-t-[2px] bg-[#1F1D1B]" style={{ height: `${12 + 78 * Math.exp(-((i - 18) ** 2) / 90)}%` }} />
            </div>
          ))}
        </div>
      )}
    </Card>
  )
}

function Drivers({ sim, events }: { sim: Simulation | null; events: EventRisk[] }) {
  const rows = sim?.event_contributions.slice(0, 4) ?? []
  const ordinary = sim ? Math.max(0, 1 - (sim.event_contributions.reduce((s, r) => s + r.cvar_share, 0) || 0)) : 0
  const byId = useMemo(() => new Map(events.map((e) => [e.market.id, e])), [events])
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
              <Link key={r.market_id} to={`/app/markets/${encodeURIComponent(r.market_id)}`} className="group space-y-2">
                <div className="flex items-center gap-3">
                  <MarketThumb market={e?.market ?? { image: null, category: 'other', question: r.question }} size={24} rounded />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] text-[#D8D4CC] group-hover:text-text-light">{shortQuestion(r.question, 44)}</span>
                  <span className="font-mono text-[12px] text-gold-light">{Math.round(r.cvar_share * 100)}%</span>
                </div>
                <div className="h-[3px] overflow-hidden rounded-full bg-[#2A2724]">
                  <motion.div
                    className="h-full w-full origin-left rounded-full bg-gradient-to-r from-[#8A5E34] to-[#E3C79A]"
                    initial={{ scaleX: 0 }}
                    animate={{ scaleX: Math.max(0.02, (r.cvar_share / (rows[0].cvar_share || 1)) * 0.9) }}
                    transition={{ duration: 0.8, delay: 0.1 + i * 0.06, ease: [0.16, 1, 0.3, 1] }}
                  />
                </div>
              </Link>
            )
          })}
          {ordinary > 0.01 && (
            <div className="space-y-2">
              <div className="flex items-center gap-3">
                <span className="size-6 rounded-[6px] bg-[#2A2724]" />
                <span className="flex-1 text-[13.5px] text-[#D8D4CC]">Ordinary market moves</span>
                <span className="font-mono text-[12px] text-gold-light">{Math.round(ordinary * 100)}%</span>
              </div>
              <div className="h-[3px] overflow-hidden rounded-full bg-[#2A2724]">
                <motion.div className="h-full w-full origin-left rounded-full bg-[#6B6862]" initial={{ scaleX: 0 }} animate={{ scaleX: Math.min(1, Math.max(0.02, (ordinary / (rows[0]?.cvar_share || 1)) * 0.9)) }} transition={{ duration: 0.8, delay: 0.35 }} />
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

function ExposureMap({ events, holdings }: { events: EventRisk[]; holdings: Holding[] }) {
  const cols = useMemo(() => [...events].sort((a, b) => downside(b) - downside(a)).slice(0, 6), [events])
  const rows = useMemo(() => {
    const syms = new Set(cols.flatMap((e) => e.exposures.map((x) => x.symbol)))
    return holdings.filter((h) => syms.has(h.symbol)).sort((a, b) => b.value_usd - a.value_usd).slice(0, 8)
  }, [cols, holdings])
  const max = useMemo(() => Math.max(0.01, ...cols.flatMap((e) => e.exposures.map((x) => Math.abs(x.impact_yes_pct)))), [cols])
  return (
    <Card className="flex min-w-0 flex-col gap-5 p-5 sm:p-6">
      <CardTitle title="Exposure map" sub="How much each holding moves if each event happens. Hover a cell for dollars." />
      {!cols.length ? (
        <Skel className="h-[320px]" />
      ) : (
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
                            <motion.div
                              initial={{ opacity: 0, scale: 0.96 }}
                              animate={{ opacity: 1, scale: 1 }}
                              transition={{ duration: 0.35, delay: 0.05 + (ri + ci) * 0.025 }}
                              tabIndex={0}
                              className="grid h-[38px] cursor-default place-items-center rounded-[6px] font-mono text-[12px] text-[#F4F2EE] outline-none hover:brightness-125 focus-visible:ring-1 focus-visible:ring-gold"
                              style={{ background: cellColor(v, max) }}
                            >
                              {x ? pct(v, { sign: true }) : <span className="text-[#4A4844]">—</span>}
                            </motion.div>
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
    </Card>
  )
}

function Toggle({ value, onChange }: { value: Forced | null; onChange: (v: Forced | null) => void }) {
  const opts: { v: Forced | null; l: string }[] = [
    { v: 'yes', l: 'YES' },
    { v: 'no', l: 'NO' },
    { v: null, l: '—' },
  ]
  return (
    <div className="inline-flex shrink-0 gap-0.5 rounded-[7px] border border-[#2A2724] bg-[#121110] p-0.5">
      {opts.map((o) => (
        <button
          key={o.l}
          aria-pressed={value === o.v}
          onClick={() => onChange(o.v)}
          className={cn(
            'h-6 min-w-8 rounded-[5px] px-1.5 font-mono text-[10px] transition-colors',
            value === o.v ? (o.v === 'yes' ? 'bg-[#E9E4DA] text-[#141312]' : o.v === 'no' ? 'bg-[#E9E4DA] text-[#141312]' : 'bg-[#2A2826] text-text-light') : 'text-[#6B6862] hover:text-text-light',
          )}
        >
          {o.l}
        </button>
      ))}
    </div>
  )
}

function Scenario({ events, sim }: { events: EventRisk[]; sim: Simulation | null }) {
  const scenario = useRisk((s) => s.scenario)
  const setScenario = useRisk((s) => s.setScenario)
  const scenarioSim = useRisk((s) => s.scenarioSim)
  const status = useRisk((s) => s.scenarioStatus)
  const horizon = useRisk((s) => s.horizon)
  const navigate = useNavigate()
  const list = useMemo(() => [...events].sort((a, b) => downside(b) - downside(a)).slice(0, 5), [events])
  const forced = list.filter((e) => scenario[e.market.id])
  const start = sim?.start_value_usd ?? scenarioSim?.start_value_usd ?? 0
  // Instant estimate from the event exposures while the simulation runs.
  const estimate = forced.reduce((s, e) => s + (scenario[e.market.id] === 'yes' ? e.portfolio_impact_yes_usd : e.portfolio_impact_no_usd), 0)
  const delta = scenarioSim && status === 'ready' ? scenarioSim.percentiles.p50 - scenarioSim.start_value_usd : estimate
  const odds = forced.reduce((s, e) => s * (scenario[e.market.id] === 'yes' ? e.market.prob_yes : 1 - e.market.prob_yes), 1)
  const worst = () => {
    useRisk.setState({ scenario: Object.fromEntries(list.slice(0, 3).map((e) => [e.market.id, badSide(e)])) })
    void useRisk.getState().runScenario()
  }
  const protect = () => {
    const ids = forced.filter((e) => scenario[e.market.id] === badSide(e)).map((e) => e.market.id)
    navigate(`/app/hedges${ids.length ? `?markets=${encodeURIComponent(ids.join(','))}` : ''}`)
  }
  return (
    <Card className="flex flex-col gap-4 p-5 sm:p-6">
      <CardTitle title="Build a scenario" sub="Pick what happens. See your portfolio in that world." />
      {!list.length ? (
        <div className="space-y-2">
          {[0, 1, 2, 3].map((i) => (
            <Skel key={i} className="h-12" />
          ))}
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {list.map((e) => (
            <div key={e.market.id} className="flex items-center gap-3 rounded-[8px] border border-[#2A2724] bg-[#0E0D0C] py-2 pr-2 pl-2.5">
              <MarketThumb market={e.market} size={26} rounded />
              <span className="min-w-0 flex-1 truncate text-[13px] text-[#D8D4CC]" title={e.market.question}>
                {shortQuestion(e.market.question, 34)}
              </span>
              <Toggle value={scenario[e.market.id] ?? null} onChange={(v) => setScenario(e.market.id, v)} />
            </div>
          ))}
        </div>
      )}
      <div className={cn('rounded-[10px] border p-4 transition-colors', forced.length ? (delta < 0 ? 'border-[#D9775C44] bg-[#1F1514]' : 'border-[#8FBF8A33] bg-[#141A14]') : 'border-[#2A2724] bg-[#121110]')}>
        <Label className="flex items-center gap-2">
          In this world, over {horizon >= 365 ? "the next year" : horizonWord(horizon)} {status === 'loading' && <Spinner className="size-3" />}
        </Label>
        {forced.length ? (
          <>
            <div className="mt-2 flex items-baseline gap-2">
              <span className={cn('font-display text-[32px] leading-none', delta < 0 ? 'text-down' : 'text-up')}>
                <Tween value={delta} format={(v) => usd(v, { sign: true })} duration={0.5} />
              </span>
              {start > 0 && <span className={cn('font-mono text-[12px]', delta < 0 ? 'text-down' : 'text-up')}>{pct(delta / start, { sign: true })}</span>}
            </div>
            <div className="mt-2 text-[12px] text-[#8C8880]">
              Joint odds of this world: about {prob(odds)}
              {scenarioSim && status === 'ready' && <> · bad case {compactUsd(scenarioSim.percentiles.p5)}</>}
            </div>
          </>
        ) : (
          <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
            <span className="text-[13px] text-[#8C8880]">Set an event to YES or NO.</span>
            <button className="btn btn-sm btn-secondary-dark" onClick={worst} disabled={!list.length}>
              Load my worst world
            </button>
          </div>
        )}
      </div>
      <button className="btn btn-lg btn-accent w-full" disabled={!forced.length} onClick={protect}>
        <ShieldCheckIcon /> Protect against this world
      </button>
    </Card>
  )
}

export default function Risk() {
  const gate = usePortfolioGate()
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const sim = useRisk((s) => s.simulation)
  const simStatus = useRisk((s) => s.simStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const simulate = useRisk((s) => s.simulate)
  const prefetch = useRisk((s) => s.prefetchHorizons)

  useEffect(() => {
    if (!gate.ready) return
    if (eventsStatus === 'idle') void loadEvents()
    if (!sim && simStatus === 'idle') void simulate()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gate.ready])

  useEffect(() => {
    if (sim && simStatus === 'ready') prefetch()
  }, [sim, simStatus, prefetch])

  return (
    <MotionConfig reducedMotion="user">
      <motion.div className="flex flex-col gap-5" variants={stagger} initial="hidden" animate="show">
        <Header />
        {gate.loading ? (
          <Skel className="h-[420px] rounded-[14px]" />
        ) : !gate.ready ? (
          <NoPortfolio what="your simulated futures and what drives them" image="/assets/objects/astrolabe.webp" />
        ) : (
          <>
            <Kpis sim={sim} events={events} />
            <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <Futures sim={sim} />
              <Drivers sim={sim} events={events} />
            </div>
            <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <ExposureMap events={events} holdings={gate.portfolio?.holdings ?? []} />
              <Scenario events={events} sim={sim} />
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
