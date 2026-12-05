import { memo, useId, useMemo } from 'react'
import { Area, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { prob } from '@/lib/format'
import type { PricePoint } from '@/lib/types'
import { cn } from '@/lib/utils'
import { DrawIn } from '../../motion/Chart'

const TONES = { gold: '#E3C79A', up: '#8FBF8A', down: '#D9775C' } as const
const AXIS = { fill: '#6B6862', fontSize: 10, fontFamily: 'Geist Mono, ui-monospace, monospace' }

export interface OddsChartProps {
  data: PricePoint[]
  /** a second series on the same 0..1 axis (e.g. the same question on another venue) */
  compare?: { label: string; data: PricePoint[] } | null
  label?: string
  height?: number
  /** spark = no axes/tooltip, for cards and the featured market */
  variant?: 'full' | 'spark'
  tone?: keyof typeof TONES
  className?: string
  /** replays the draw-in when it changes (e.g. the picked range); data refreshes never replay */
  replayKey?: unknown
  /** seconds before the line starts drawing (screen choreography) */
  drawDelay?: number
}

function fmtTime(t: number, span: number) {
  const d = new Date(t * 1000)
  if (span <= 2 * 86400) return d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }).toUpperCase()
}

export const OddsChart = memo(function OddsChart({ data, compare, label = 'Yes', height = 220, variant = 'full', tone = 'gold', className, replayKey, drawDelay = 0 }: OddsChartProps) {
  const id = useId().replace(/:/g, '')
  const color = TONES[tone]
  const spark = variant === 'spark'

  const rows = useMemo(() => {
    const map = new Map<number, { t: number; p?: number; c?: number }>()
    for (const pt of data) map.set(pt.t, { t: pt.t, p: pt.p })
    if (compare?.data.length && data.length) {
      const lo = data[0].t
      for (const pt of compare.data) if (pt.t >= lo) map.set(pt.t, { ...(map.get(pt.t) ?? { t: pt.t }), c: pt.p })
    }
    return [...map.values()].sort((a, b) => a.t - b.t)
  }, [data, compare])

  const [lo, hi] = useMemo(() => {
    const vals = rows.flatMap((r) => [r.p, r.c]).filter((v): v is number => v != null)
    if (!vals.length) return [0, 1]
    const mn = Math.min(...vals)
    const mx = Math.max(...vals)
    const pad = Math.max(0.04, (mx - mn) * 0.35)
    return spark ? [Math.max(0, mn - pad), Math.min(1, mx + pad)] : [Math.max(0, Math.floor((mn - pad) * 20) / 20), Math.min(1, Math.ceil((mx + pad) * 20) / 20)]
  }, [rows, spark])

  const span = rows.length > 1 ? rows[rows.length - 1].t - rows[0].t : 0
  if (rows.length < 2) {
    return <div className={cn('grid place-items-center text-[13px] text-text-dim', className)} style={{ height }}>{spark ? null : 'No price history for this market yet.'}</div>
  }

  return (
    // Draw-in (Pen "App motion v1", row 04): the stroke draws left to right and the fill fades in, once on mount or
    // when replayKey changes, via WAAPI on the rendered SVG: no recharts animation loop, no React render per frame.
    <DrawIn
      replayKey={replayKey}
      delay={drawDelay}
      duration={spark ? 0.7 : 0.9}
      className={cn('w-full', className)}
      style={{ height }}
      role="img"
      aria-label={`${label} probability over time, now ${prob(data[data.length - 1]?.p)}`}
    >
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={rows} margin={spark ? { top: 4, right: 0, bottom: 4, left: 0 } : { top: 8, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={`odds-${id}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={spark ? 0.18 : 0.22} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis
            dataKey="t"
            type="number"
            domain={['dataMin', 'dataMax']}
            hide={spark}
            tickFormatter={(t: number) => fmtTime(t, span)}
            tick={AXIS}
            tickLine={false}
            axisLine={false}
            minTickGap={56}
            tickMargin={10}
          />
          <YAxis
            orientation="right"
            domain={[lo, hi]}
            hide={spark}
            tickCount={4}
            tickFormatter={(v: number) => `${Math.round(v * 100)}%`}
            tick={AXIS}
            tickLine={false}
            axisLine={false}
            width={40}
          />
          {!spark && (
            <Tooltip
              cursor={{ stroke: '#4A4844', strokeDasharray: '3 3' }}
              isAnimationActive={false}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const r = payload[0].payload as { t: number; p?: number; c?: number }
                return (
                  <div className="rounded-lg border border-[#2E2D2A] bg-[#181716]/95 px-3 py-2 shadow-xl">
                    <div className="mb-1 font-mono text-[10px] text-text-dim">
                      {new Date(r.t * 1000).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}
                    </div>
                    {r.p != null && (
                      <div className="flex items-center gap-2 text-[12px] text-text-light">
                        <span className="h-0.5 w-3 rounded" style={{ background: color }} />
                        {label} <span className="ml-auto pl-3 font-display text-[18px] leading-none tabular">{prob(r.p)}</span>
                      </div>
                    )}
                    {compare && r.c != null && (
                      <div className="mt-1 flex items-center gap-2 text-[12px] text-text-light">
                        <span className="h-0.5 w-3 rounded bg-[#8C8880]" />
                        {compare.label} <span className="ml-auto pl-3 font-display text-[18px] leading-none tabular">{prob(r.c)}</span>
                      </div>
                    )}
                  </div>
                )
              }}
            />
          )}
          <Area
            type="monotone"
            dataKey="p"
            stroke={color}
            strokeWidth={spark ? 1.6 : 2}
            fill={`url(#odds-${id})`}
            connectNulls
            dot={false}
            activeDot={spark ? false : { r: 4, fill: color, stroke: '#121110', strokeWidth: 2 }}
            isAnimationActive={false}
          />
          {compare && (
            <Line
              // the comparison series fades in when it lands after the main line (its own mount, CSS, once)
              className="m-fade-in"
              type="monotone"
              dataKey="c"
              stroke="#8C8880"
              strokeWidth={1.5}
              strokeDasharray="4 3"
              connectNulls
              dot={false}
              activeDot={{ r: 3.5, fill: '#8C8880', stroke: '#121110', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          )}
        </ComposedChart>
      </ResponsiveContainer>
    </DrawIn>
  )
})

export default OddsChart
