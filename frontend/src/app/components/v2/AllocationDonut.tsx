import { memo, useMemo, useState, type CSSProperties } from 'react'
import { Cell, Pie, PieChart } from 'recharts'
import { usd } from '@/lib/format'
import type { Holding } from '@/lib/types'
import { allocation } from './alloc'
import { cn } from '@/lib/utils'
import { DrawIn, iVar } from '../../motion'

export { ALLOC_GROUPS, allocation, groupOf, type AllocKey } from './alloc'

/** Allocation donut with its legend (label + share); hover a slice or a legend row to focus it. */
export const AllocationDonut = memo(function AllocationDonut({ holdings, size = 128, className }: { holdings: Holding[]; size?: number; className?: string }) {
  const rows = useMemo(() => allocation(holdings), [holdings])
  const [hover, setHover] = useState<string | null>(null)
  const focus = rows.find((r) => r.key === hover)
  return (
    <div className={cn('flex items-center gap-6', className)}>
      {/* ring sweeps in and sectors fade in sequence (WAAPI, once per mount); legend rows follow */}
      <DrawIn className="relative shrink-0" style={{ width: size, height: size }}>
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
            isAnimationActive={false}
            onMouseEnter={(_, i) => setHover(rows[i]?.key ?? null)}
            onMouseLeave={() => setHover(null)}
          >
            {rows.map((r) => (
              <Cell key={r.key} fill={r.color} opacity={hover && hover !== r.key ? 0.35 : 1} style={{ transition: 'opacity 150ms', outline: 'none' }} />
            ))}
          </Pie>
        </PieChart>
        <div className="m-fade-in pointer-events-none absolute inset-0 grid place-items-center text-center" style={{ ['--m-delay' as string]: '360ms' } as CSSProperties}>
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
      </DrawIn>
      <ul className="flex min-w-0 flex-1 flex-col gap-2.5">
        {rows.map((r, i) => (
          <li
            key={r.key}
            style={iVar(i, { ['--m-delay' as string]: '160ms' } as CSSProperties)}
            onMouseEnter={() => setHover(r.key)}
            onMouseLeave={() => setHover(null)}
            className={cn('m-enter flex items-center gap-2.5 text-[13px] transition-opacity', hover && hover !== r.key && 'opacity-50')}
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
