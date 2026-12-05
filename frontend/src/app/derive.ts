import type { EventRisk, Exposure, Holding, Portfolio, Simulation } from '@/lib/types'

export interface HoldingRisk {
  level: 0 | 1 | 2 | 3
  /** total event swing on this holding / its value */
  ratio: number
  top?: { event: EventRisk; exposure: Exposure }
  events: number
}

export function holdingRisks(holdings: Holding[], events: EventRisk[]): Map<string, HoldingRisk> {
  const out = new Map<string, HoldingRisk>()
  for (const h of holdings) {
    let best: HoldingRisk['top']
    let bestSwing = 0
    let total = 0
    let n = 0
    for (const e of events) {
      const x = e.exposures.find((x) => x.holding_id === h.id) ?? e.exposures.find((x) => x.symbol === h.symbol)
      if (!x) continue
      n++
      const swing = Math.abs(x.impact_yes_usd - x.impact_no_usd)
      total += swing
      if (swing > bestSwing) {
        bestSwing = swing
        best = { event: e, exposure: x }
      }
    }
    out.set(h.id, { level: 0, top: best, events: n, ratio: h.value_usd > 0 ? total / h.value_usd : 0 })
  }
  // Meter is relative to the most event-exposed holding, so it spreads out on any portfolio.
  const max = Math.max(0, ...[...out.values()].map((r) => r.ratio))
  for (const r of out.values()) {
    const x = max > 0 ? r.ratio / max : 0
    r.level = x > 0.66 ? 3 : x > 0.3 ? 2 : x > 0.02 ? 1 : 0
  }
  return out
}

export function riskLabel(sim: Simulation | null, events: EventRisk[]): 'Low' | 'Moderate' | 'High' | '—' {
  if (sim && sim.start_value_usd > 0) {
    const r = sim.var95_usd / sim.start_value_usd
    return r > 0.16 ? 'High' : r > 0.06 ? 'Moderate' : 'Low'
  }
  if (!events.length) return '—'
  return events.some((e) => e.severity === 'high') ? 'High' : events.some((e) => e.severity === 'moderate') ? 'Moderate' : 'Low'
}

export function shortQuestion(q: string, max = 46): string {
  let s = q
    .replace(/^Will there be an? /i, '')
    .replace(/^Will (the )?/i, '')
    .replace(/\?$/, '')
    .replace(/^US enter a /i, 'US ')
  s = s.charAt(0).toUpperCase() + s.slice(1)
  return s.length > max ? s.slice(0, max - 1).trimEnd() + '…' : s
}

export function accountLabel(p: Portfolio | null, accountId: string): string {
  return p?.accounts.find((a) => a.id === accountId)?.label ?? ''
}

/** The exposure that hurts most if the event resolves badly, for one-line meta text. */
export function worstLeg(e: EventRisk): { symbol: string; usd: number; outcome: 'YES' | 'NO' } | null {
  const x = e.exposures[0]
  if (!x) return null
  const yesWorse = e.portfolio_impact_yes_usd < e.portfolio_impact_no_usd
  return { symbol: x.symbol, usd: yesWorse ? x.impact_yes_usd : x.impact_no_usd, outcome: yesWorse ? 'YES' : 'NO' }
}
