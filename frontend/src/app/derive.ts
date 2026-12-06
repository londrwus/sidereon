import { usd } from '@/lib/format'
import type { EventRisk, Exposure, Holding, Portfolio, Simulation } from '@/lib/types'

/** What the user owns of a holding. A perp's value_usd is its signed exposure (negative for a short) and its
 *  collateral sits in a separate cash leg; equity_usd is the collateral + P&L, and the cash leg only its free part. */
export const equityOf = (h: Holding) => h.equity_usd ?? h.value_usd

/** A Phoenix perp position (not the account's cash leg). */
export const isPerp = (h: Holding) => h.source === 'phoenix' && h.asset_class !== 'stablecoin' && h.asset_class !== 'cash'

/** The 24h price move as it lands on the user (fraction): a short gains when the price falls. */
export const userMove = (h: Holding) => ((h.change_24h_pct ?? 0) / 100) * (isPerp(h) && h.quantity < 0 ? -1 : 1)

/** P&L since entry as a share of the money put in: a bet's cost, a perp's collateral. Null without an entry. */
export function pnlShare(h: Holding): number | null {
  if (h.pnl_usd == null) return null
  const cost = isPerp(h) ? equityOf(h) - h.pnl_usd : h.entry_price_usd != null ? Math.abs(h.quantity) * h.entry_price_usd : 0
  return cost > 0 ? h.pnl_usd / cost : null
}

const qty = (n: number) => Math.abs(n).toLocaleString('en-US', { maximumFractionDigits: Math.abs(n) >= 100 ? 0 : 4 })
const px = (n: number) => usd(n, { cents: n < 1000 })

/** "Short 0.025 at $139.32 · closes at $189.10" */
export function perpLine(h: Holding): string {
  const side = `${h.quantity < 0 ? 'Short' : 'Long'} ${qty(h.quantity)}`
  return [h.entry_price_usd != null ? `${side} at ${px(h.entry_price_usd)}` : side, h.exit_price_usd != null && `closes at ${px(h.exit_price_usd)}`]
    .filter(Boolean)
    .join(' · ')
}

/** "18.19 shares · pays $18.19 if YES" (a winning share pays $1). */
export function betLine(h: Holding): string {
  const shares = h.quantity.toLocaleString('en-US', { maximumFractionDigits: h.quantity >= 100 ? 0 : 2 })
  return `${shares} shares · pays ${usd(h.quantity, { cents: h.quantity < 1000 })} if ${h.symbol}`
}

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
    out.set(h.id, { level: 0, top: best, events: n, ratio: h.value_usd !== 0 ? total / Math.abs(h.value_usd) : 0 })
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
