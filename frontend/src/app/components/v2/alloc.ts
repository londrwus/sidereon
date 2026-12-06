import type { Holding } from '@/lib/types'
import { equityOf } from '../../derive'

// Allocation grouping without recharts, so screens can use it without pulling the charts chunk.
/** Fixed categorical order (validated on the dark card surface #161514; legend + % labels as secondary encoding). */
export const ALLOC_GROUPS = [
  { key: 'stocks', label: 'Stocks & ETFs', color: '#BE8E42', classes: ['equity', 'etf'] },
  { key: 'crypto', label: 'Crypto', color: '#4F8FD0', classes: ['crypto'] },
  { key: 'cash', label: 'Cash & stables', color: '#B8663A', classes: ['cash', 'stablecoin'] },
  { key: 'prediction', label: 'Predictions', color: '#5FA870', classes: ['prediction'] },
  { key: 'other', label: 'Other', color: '#A07CC8', classes: ['other'] },
] as const

export type AllocKey = (typeof ALLOC_GROUPS)[number]['key']

export function groupOf(assetClass: string): AllocKey {
  return ALLOC_GROUPS.find((g) => (g.classes as readonly string[]).includes(assetClass))?.key ?? 'other'
}

/** Where the user's money sits: by what they own of each holding (a perp counts its collateral + P&L, not its exposure). */
export function allocation(holdings: Holding[]) {
  const total = holdings.reduce((s, h) => s + Math.max(0, equityOf(h)), 0)
  return ALLOC_GROUPS.map((g) => {
    const value = holdings.filter((h) => groupOf(h.asset_class) === g.key).reduce((s, h) => s + Math.max(0, equityOf(h)), 0)
    return { key: g.key, label: g.label, color: g.color, value, share: total > 0 ? value / total : 0 }
  }).filter((g) => g.value > 0)
}
