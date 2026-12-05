import { memo, useId, useMemo } from 'react'
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { usd } from '@/lib/format'
import type { HistoryRange, ValuePoint } from '@/lib/types'
import { cn } from '@/lib/utils'
import { DrawIn, Reveal } from '../../motion'
import { Skeleton } from './Skeleton'

const LINE = '#D9B97F'

function fmtTick(t: number, range: HistoryRange) {
  const d = new Date(t * 1000)
  if (range === '1D') return d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  if (range === '1W') return d.toLocaleDateString('en-GB', { weekday: 'short' })
  if (range === '1Y') return d.toLocaleDateString('en-GB', { month: 'short' })
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}

function fmtFull(t: number, range: HistoryRange) {
  const d = new Date(t * 1000)
  return range === '1D' || range === '1W'
    ? d.toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
}

function Tip({ active, point, range, start }: { active?: boolean; point?: ValuePoint; range: HistoryRange; start: number }) {
  if (!active || !point) return null
  const ch = point.value_usd - start
  return (
    <div className="rounded-lg border border-[#2A2724] bg-[#1C1B19] px-3 py-2 shadow-[0_12px_28px_-12px_rgba(0,0,0,0.9)]">
      <div className="font-mono text-[13px] text-text-light tabular">{usd(point.value_usd, { cents: true })}</div>
      <div className={cn('font-mono text-[11px] tabular', ch < 0 ? 'text-down' : 'text-up')}>{usd(ch, { sign: true })} in range</div>
      <div className="mt-0.5 text-[11px] text-text-dim">{fmtFull(point.t, range)}</div>
    </div>
  )
}

/** Net-worth area chart: one gold series, recessive axis, crosshair tooltip. */
export const ValueChart = memo(function ValueChart({
  data,
  range,
  height = 220,
  loading,
  className,
  axis = true,
}: {
  data: ValuePoint[]
  range: HistoryRange
  height?: number
  loading?: boolean
  className?: string
  axis?: boolean
}) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const { domain, ticks, start } = useMemo(() => {
    if (!data.length) return { domain: [0, 1] as [number, number], ticks: [] as number[], start: 0 }
    const vals = data.map((d) => d.value_usd)
    const lo = Math.min(...vals)
    const hi = Math.max(...vals)
    const pad = Math.max((hi - lo) * 0.18, hi * 0.002, 1)
    const n = 5
    const ticks = Array.from({ length: n }, (_, i) => data[Math.round((i * (data.length - 1)) / (n - 1))].t)
    return { domain: [lo - pad, hi + pad * 0.6] as [number, number], ticks, start: data[0].value_usd }
  }, [data])

  // skeleton -> chart crossfade (none when the range is cached); the line then draws in, on mount and on a range
  // switch only (replayKey), never on a background refresh of the same range
  const pending = !!loading && !data.length
  const last = data[data.length - 1]
  return (
    <Reveal ready={!pending} skeleton={<Skeleton className="w-full" style={{ height }} />} className={className}>
      {!data.length ? (
        <div className="grid place-items-center text-[13px] text-text-dim" style={{ height }}>
          No history for this range yet.
        </div>
      ) : (
        <DrawIn
          replayKey={range}
          className={cn('relative w-full transition-opacity duration-[240ms]', loading && 'opacity-60')}
          style={{ height }}
          role="img"
          aria-label={`Portfolio value over ${range}: from ${usd(start)} to ${usd(last.value_usd)}`}
        >
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 8, right: 6, bottom: 0, left: 0 }}>
              <defs>
                <linearGradient id={`vc${id}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#C69A5B" stopOpacity={0.26} />
                  <stop offset="100%" stopColor="#C69A5B" stopOpacity={0} />
                </linearGradient>
              </defs>
              <YAxis hide domain={domain} />
              <XAxis
                dataKey="t"
                type="number"
                scale="time"
                domain={['dataMin', 'dataMax']}
                ticks={ticks}
                hide={!axis}
                tick={(props: { x?: number | string; y?: number | string; payload: { value: number }; index: number }) => (
                  <text
                    x={props.x}
                    y={props.y}
                    dy={10}
                    textAnchor={props.index === 0 ? 'start' : props.index === ticks.length - 1 ? 'end' : 'middle'}
                    fill="#6B6862"
                    fontSize={10}
                    fontFamily="Geist Mono, monospace"
                    letterSpacing={0.6}
                  >
                    {fmtTick(props.payload.value, range).toUpperCase()}
                  </text>
                )}
                tickLine={false}
                axisLine={false}
                tickMargin={10}
                interval={0}
              />
              <Tooltip
                content={({ active, payload }) => <Tip active={active} point={payload?.[0]?.payload as ValuePoint | undefined} range={range} start={start} />}
                cursor={{ stroke: '#5E5A54', strokeWidth: 1, strokeDasharray: '3 3' }}
                isAnimationActive={false}
              />
              <Area
                type="monotone"
                dataKey="value_usd"
                stroke={LINE}
                strokeWidth={2}
                fill={`url(#vc${id})`}
                isAnimationActive={false}
                dot={false}
                activeDot={{ r: 4, fill: LINE, stroke: '#161514', strokeWidth: 2 }}
              />
            </AreaChart>
          </ResponsiveContainer>
        </DrawIn>
      )}
    </Reveal>
  )
})

/** Tiny line for table rows. Colour follows direction; flat series read neutral. */
export function Sparkline({ values, width = 96, height = 24, className }: { values: number[]; width?: number; height?: number; className?: string }) {
  if (values.length < 2) return <div style={{ width, height }} className={className} />
  const lo = Math.min(...values)
  const hi = Math.max(...values)
  const span = hi - lo || 1
  const flat = hi - lo <= Math.abs(hi) * 1e-6
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * (width - 2) + 1
    const y = flat ? height / 2 : height - 2 - ((v - lo) / span) * (height - 4)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  })
  const up = values[values.length - 1] >= values[0]
  const color = flat ? '#5E5A54' : up ? '#8FBF8A' : '#D9775C'
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className={className} aria-hidden>
      <polyline points={pts.join(' ')} fill="none" stroke={color} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

export default ValueChart
