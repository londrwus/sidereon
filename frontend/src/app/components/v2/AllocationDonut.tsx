import { memo, useMemo, useState } from 'react'
import { useReducedMotion } from 'motion/react'
import { Cell, Pie, PieChart } from 'recharts'
import { usd } from '@/lib/format'
import type { Holding } from '@/lib/types'
import { cn } from '@/lib/utils'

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

export function allocation(holdings: Holding[]) {
  const total = holdings.reduce((s, h) => s + Math.max(0, h.value_usd), 0)
  return ALLOC_GROUPS.map((g) => {
    const value = holdings.filter((h) => groupOf(h.asset_class) === g.key).reduce((s, h) => s + Math.max(0, h.value_usd), 0)
    return { key: g.key, label: g.label, color: g.color, value, share: total > 0 ? value / total : 0 }
  }).filter((g) => g.value > 0)
}

/** Allocation donut with its legend (label + share); hover a slice or a legend row to focus it. */
export const AllocationDonut = memo(function AllocationDonut({ holdings, size = 128, className }: { holdings: Holding[]; size?: number; className?: string }) {
  const rows = useMemo(() => allocation(holdings), [holdings])
  const reduce = useReducedMotion()
  const [hover, setHover] = useState<string | null>(null)
  const [animateIn, setAnimateIn] = useState(!reduce)
  const focus = rows.find((r) => r.key === hover)
  return (
    <div className={cn('flex items-center gap-6', className)}>
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <PieChart width={size} height={size}>
          <Pie
            data={rows}
            dataKey="value"
            nameKey="label"
            cx="50%"
            cy="50%"
            innerRadius={size * 0.37}
            outerRadius={size * 0.5 - 1}
            paddingAngle={rows.length > 1 ? 2 : 0}
            stroke="#161514"
            strokeWidth={2}
            startAngle={90}
            endAngle={-270}
            isAnimationActive={animateIn}
            onAnimationEnd={() => setAnimateIn(false)}
            animationDuration={800}
            onMouseEnter={(_, i) => setHover(rows[i]?.key ?? null)}
            onMouseLeave={() => setHover(null)}
          >
            {rows.map((r) => (
              <Cell key={r.key} fill={r.color} opacity={hover && hover !== r.key ? 0.35 : 1} style={{ transition: 'opacity 150ms', outline: 'none' }} />
            ))}
          </Pie>
        </PieChart>
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
          {focus ? (
            <div>
              <div className="font-mono text-[13px] text-text-light tabular">{Math.round(focus.share * 100)}%</div>
              <div className="font-mono text-[10px] text-text-dim tabular">{usd(focus.value)}</div>
            </div>
          ) : (
            <div className="font-mono text-[10px] tracking-[0.1em] text-text-dim">
              {rows.length} {rows.length === 1 ? 'CLASS' : 'CLASSES'}
            </div>
          )}
        </div>
      </div>
      <ul className="flex min-w-0 flex-1 flex-col gap-2.5">
        {rows.map((r) => (
          <li
            key={r.key}
            onMouseEnter={() => setHover(r.key)}
            onMouseLeave={() => setHover(null)}
            className={cn('flex items-center gap-2.5 text-[13px] transition-opacity', hover && hover !== r.key && 'opacity-50')}
          >
            <span className="size-2 shrink-0 rounded-full" style={{ background: r.color }} />
            <span className="flex-1 truncate text-[#D6D1C9]">{r.label}</span>
            <span className="font-mono text-[12px] text-text-light tabular">{Math.round(r.share * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  )
})

export default AllocationDonut
