// Forecast cone for platform v3 (docs/PLATFORM_V3.md): the portfolio's value quantiles at several horizons, computed
// in the browser on the cached risk model (WebAssembly; demo Monte Carlo offline; POST /risk/simulate as fallback).
// No endpoint of its own: four useWhatIf calls, so horizon switches and belief what-ifs never hit the network.
import { useMemo } from 'react'
import type { EventRisk, ForecastPoint, Simulation, TimelineEvent } from '@/lib/types'
import { daysUntil } from '@/lib/format'
import { categoryArt } from '../components/v2/MarketThumb'
import { shortQuestion } from '../derive'
import { useWhatIf, type WhatIfSource } from './useWhatIf'

export type Horizons = readonly [number, number, number, number]
export const DEFAULT_HORIZONS: Horizons = [7, 30, 60, 90]
const CONE_PATHS = 6000

/** The cone's four horizons for a header horizon (30D / 90D / 1Y on Future, 7D..1Y tabs on Today). */
export function horizonsFor(days: number): Horizons {
  if (days <= 7) return [1, 3, 5, 7]
  if (days <= 30) return [7, 14, 21, 30]
  if (days <= 60) return [7, 21, 40, 60]
  if (days <= 90) return DEFAULT_HORIZONS
  if (days <= 180) return [30, 60, 120, 180]
  return [30, 90, 180, 365]
}

/** The expected (average) value at a forecast point; the median when the engine did not report the average. */
export const expectedOf = (p: ForecastPoint): number => (p.expected != null && Number.isFinite(p.expected) ? p.expected : p.p50)

export function toForecastPoint(sim: Simulation): ForecastPoint {
  const p = sim.percentiles
  return {
    horizon_days: sim.horizon_days,
    p5: p.p5,
    p25: p.p25,
    p50: p.p50,
    p75: p.p75,
    p95: p.p95,
    prob_loss_10pct: sim.prob_loss_10pct,
    prob_gain: sim.prob_gain,
    prob_drawdown_20: sim.prob_drawdown_20 ?? null,
    expected: Number.isFinite(sim.expected_usd) ? sim.expected_usd : null,
  }
}

export interface ForecastResult {
  /** today's odds, one point per horizon (empty until every horizon has answered) */
  base: ForecastPoint[]
  /** with `overrides` applied (null when no overrides were given) */
  what: ForecastPoint[] | null
  /** start value (today) */
  start: number | null
  /** the longest horizon's full simulations, for histograms and tail drivers */
  baseSim: Simulation | null
  whatSim: Simulation | null
  pending: boolean
  source: WhatIfSource | null
}

/**
 * The cone for `horizons` (always four, ascending) with optional probability overrides (market id -> P(YES)).
 * `preview` while a slider is dragged. Shared by Today (mini cone) and Future (full cone + belief overlay).
 */
export function useForecast(
  opts: {
    horizons?: Horizons
    overrides?: Record<string, number>
    /** a belief on a market outside the portfolio's top events: modelled as an extra event (one cached model fetch) */
    marketId?: string
    preview?: boolean
    enabled?: boolean
  } = {},
): ForecastResult {
  const [h1, h2, h3, h4] = opts.horizons ?? DEFAULT_HORIZONS
  const common = { overrides: opts.overrides, marketId: opts.marketId, preview: opts.preview, enabled: opts.enabled ?? true }
  // The intermediate horizons only shape the cone: 6k paths keep a belief tap under ~20 ms of engine time. The
  // last horizon (every number on screen, histograms, plan parity with /risk/simulate) stays on the full 20k.
  const a = useWhatIf({ horizon: h1, paths: CONE_PATHS, ...common })
  const b = useWhatIf({ horizon: h2, paths: CONE_PATHS, ...common })
  const c = useWhatIf({ horizon: h3, paths: CONE_PATHS, ...common })
  const d = useWhatIf({ horizon: h4, ...common })
  const hasOverrides = !!opts.overrides && Object.keys(opts.overrides).length > 0
  return useMemo(() => {
    const all = [a, b, c, d]
    const bases = all.map((r) => r.base)
    const sims = all.map((r) => r.sim)
    const ready = bases.every(Boolean)
    return {
      base: ready ? bases.map((s) => toForecastPoint(s!)) : [],
      what: hasOverrides && sims.every(Boolean) ? sims.map((s) => toForecastPoint(s!)) : null,
      start: d.base?.start_value_usd ?? null,
      baseSim: d.base,
      whatSim: hasOverrides ? d.sim : null,
      pending: all.some((r) => r.pending),
      source: d.source,
    }
  }, [a, b, c, d, hasOverrides])
}

/**
 * Overview/risk events as timeline pins ("Coming up"): plain short titles, the painting, the outcome that hurts
 * most and its dollar impact. Sorted by decision date (unknown dates last), max `limit`.
 */
export function timelineEvents(events: EventRisk[], limit = 8): TimelineEvent[] {
  return events
    .map((e): TimelineEvent => {
      const m = e.market
      const yesWorse = e.portfolio_impact_yes_usd <= e.portfolio_impact_no_usd
      const worst = Math.min(e.portfolio_impact_yes_usd, e.portfolio_impact_no_usd)
      const best = Math.max(e.portfolio_impact_yes_usd, e.portfolio_impact_no_usd)
      return {
        market_id: m.id,
        title: shortQuestion(m.event_title ?? m.question, 28),
        venue: m.venue,
        image: m.image ?? categoryArt(m.category, 'md'),
        category: m.category ?? null,
        date: m.end_date ?? null,
        days_away: daysUntil(m.end_date),
        prob: m.prob_yes,
        change_24h: m.change_24h ?? null,
        impact_usd: worst < 0 ? worst : best,
        side: worst < 0 ? (yesWorse ? 'yes' : 'no') : yesWorse ? 'no' : 'yes',
        symbols: e.exposures.slice(0, 3).map((x) => x.symbol),
        severity: e.severity,
        materiality: e.materiality ?? null,
      }
    })
    .sort((x, y) => (x.days_away ?? Infinity) - (y.days_away ?? Infinity))
    .slice(0, limit)
}
