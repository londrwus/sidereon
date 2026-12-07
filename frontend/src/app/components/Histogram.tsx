import { memo, useMemo, useState, type CSSProperties } from 'react'
import { useReducedMotion } from 'motion/react'
import { compactUsd, usd } from '@/lib/format'
import type { HistogramBin, Simulation } from '@/lib/types'
import { cn } from '@/lib/utils'

export interface Grid {
  lo: number
  hi: number
  n: number
}

/** Re-bin a histogram onto a fixed grid (uniform mass inside each source bin) so the axis stays still. */
export function rebin(hist: HistogramBin[], grid: Grid): HistogramBin[] {
  const w = (grid.hi - grid.lo) / grid.n
  const out = Array.from({ length: grid.n }, (_, i) => ({ lo: grid.lo + i * w, hi: grid.lo + (i + 1) * w, count: 0 }))
  for (const b of hist) {
    const span = b.hi - b.lo || 1
    const first = Math.max(0, Math.floor((b.lo - grid.lo) / w))
    const last = Math.min(grid.n - 1, Math.floor((b.hi - grid.lo) / w))
    for (let i = first; i <= last; i++) {
      const ov = Math.min(b.hi, out[i].hi) - Math.max(b.lo, out[i].lo)
      if (ov > 0) out[i].count += (b.count * ov) / span
    }
    if (b.hi <= grid.lo) out[0].count += b.count
    if (b.lo >= grid.hi) out[grid.n - 1].count += b.count
  }
  return out
}

export function gridOf(sim: Simulation): Grid {
  const h = sim.histogram
  return { lo: h[0]?.lo ?? 0, hi: h[h.length - 1]?.hi ?? 1, n: h.length || 40 }
}

interface Props {
  sim: Simulation
  grid?: Grid
  height?: number
  baselineP5?: number
  showMarkers?: boolean
  compact?: boolean
  legend?: boolean
  /** a slider drives the simulation right now: bars follow in ~120 ms instead of easing */
  live?: boolean
  className?: string
}

const TONE = {
  down: { fill: '#C4664B', hover: '#D9775C' },
  mid: { fill: '#46413B', hover: '#5A544D' },
  up: { fill: '#5F8A5B', hover: '#76A472' },
} as const

/**
 * One bar, memoised so a hover change re-renders only the two bars whose highlight flips. Pure CSS (.m-grow-y): it
 * rises from the baseline on mount (a 12 ms left-to-right sweep) and eases to new heights with a compositor-only
 * `scale` transition, so a re-simulation costs no per-frame JS. `live` = a slider is being dragged: follow quickly.
 */
const Bar = memo(function Bar({ i, h, tone, hot, live, reduce, onHover }: { i: number; h: number; tone: keyof typeof TONE; hot: boolean; live: boolean; reduce: boolean; onHover: (i: number) => void }) {
  const style: CSSProperties = { background: hot ? TONE[tone].hover : TONE[tone].fill, scale: `1 ${h}`, animationDelay: `${i * 12}ms` }
  if (!reduce) style.transitionDuration = live ? '120ms' : '450ms'
  return (
    <div className="relative flex h-full min-w-0 flex-1 items-end" onMouseEnter={() => onHover(i)}>
      <div className="m-grow-y h-full w-full rounded-t-[2px]" style={style} />
    </div>
  )
})

function HistogramImpl({ sim, grid, height = 220, baselineP5, showMarkers = false, compact, legend, live = false, className }: Props) {
  const reduce = useReducedMotion()
  const [hover, setHover] = useState<number | null>(null)
  const data = useMemo(() => {
    const bins = grid ? rebin(sim.histogram, grid) : sim.histogram
    const total = bins.reduce((s, b) => s + b.count, 0) || 1
    const max = Math.max(...bins.map((b) => b.count), 1)
    const p5 = sim.percentiles.p5
    return bins.map((b, i) => {
      const mid = (b.lo + b.hi) / 2
      const tone: keyof typeof TONE = mid < p5 ? 'down' : mid > sim.start_value_usd ? 'up' : 'mid'
      return { i, lo: b.lo, hi: b.hi, mid, share: b.count / total, h: b.count / max, tone }
    })
  }, [sim, grid])

  const lo = data[0]?.lo ?? 0
  const hi = data[data.length - 1]?.hi ?? 1
  const xPct = (v: number) => Math.min(100, Math.max(0, ((v - lo) / (hi - lo || 1)) * 100))
  const ticks = useMemo(() => {
    const k = compact ? 4 : 7
    return Array.from({ length: k }, (_, j) => lo + ((hi - lo) * j) / (k - 1))
  }, [lo, hi, compact])
  const markers = showMarkers && !compact
    ? [
        { key: 'p5', label: 'BAD CASE', v: sim.percentiles.p5, color: '#D9775C' },
        { key: 'p50', label: 'EXPECTED', v: sim.expected_usd, color: '#E3C79A' },
        { key: 'p95', label: 'GOOD CASE', v: sim.percentiles.p95, color: '#8FBF8A' },
      ]
    : []
  const hd = hover != null ? data[hover] : null
  const axisH = compact ? 20 : 26
  const top = markers.length ? 18 : 6

  return (
    <div className={cn('w-full select-none', className)}>
      <div className="relative" style={{ height }} onMouseLeave={() => setHover(null)}>
        <div className="absolute inset-x-0 flex items-end gap-[2px] sm:gap-[3px]" style={{ top, bottom: axisH }} role="img" aria-label={`Distribution of ${sim.paths.toLocaleString()} simulated portfolio values in ${sim.horizon_days} days`}>
          {data.map((d) => (
            <Bar key={d.i} i={d.i} h={Math.max(d.share > 0 ? 0.012 : 0, d.h)} tone={d.tone} hot={hover === d.i} live={live} reduce={!!reduce} onHover={setHover} />
          ))}
        </div>
        {baselineP5 != null && (
          <div className="m-fade-in pointer-events-none absolute border-l border-dashed border-[#6B6862]" style={{ left: `${xPct(baselineP5)}%`, top, bottom: axisH }}>
            {!compact && <span className="absolute -top-4 left-1 font-mono text-[9px] tracking-wider text-[#6B6862]">WAS</span>}
          </div>
        )}
        {markers.map((m) => (
          <div key={m.key} className="m-fade-in pointer-events-none absolute border-l border-dashed" style={{ left: `${xPct(m.v)}%`, top, bottom: axisH, borderColor: `${m.color}88`, ['--m-delay' as string]: '500ms' }}>
            <span className="absolute -top-4 -translate-x-1/2 font-mono text-[9px] tracking-wider whitespace-nowrap" style={{ color: m.color }}>
              {m.label}
            </span>
          </div>
        ))}
        <div className="absolute inset-x-0 bottom-0 flex justify-between font-mono text-[10px] text-[#6B6862]" style={{ height: axisH - 8 }}>
          {ticks.map((t, j) => (
            <span key={j} className={cn('tabular', j % 2 === 1 && 'hidden sm:inline')}>
              {compactUsd(t)}
            </span>
          ))}
        </div>
        {hd && (
          <div
            className="m-fade-in pointer-events-none absolute z-10 -translate-x-1/2 rounded-lg border border-[#2E2D2A] bg-[#1A1918] px-3 py-2 text-xs whitespace-nowrap shadow-xl"
            style={{ left: `${Math.min(88, Math.max(12, ((hd.i + 0.5) / data.length) * 100))}%`, top: 0 }}
          >
            <div className="tabular font-mono text-text-light">
              {usd(hd.lo)} – {usd(hd.hi)}
            </div>
            <div className="mt-0.5 text-[#8C8880]">
              {(hd.share * 100).toFixed(1)}% of simulations · {hd.mid < sim.start_value_usd ? `lose ${usd(sim.start_value_usd - hd.mid)}` : `gain ${usd(hd.mid - sim.start_value_usd)}`}
            </div>
          </div>
        )}
      </div>
      {legend && (
        <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-[12px] text-[#8C8880]">
          {[
            ['down', 'Bad 5% of simulations'],
            ['mid', 'Middle'],
            ['up', 'Better than today'],
          ].map(([k, l]) => (
            <span key={k} className="inline-flex items-center gap-1.5">
              <span className="size-2.5 rounded-[2px]" style={{ background: TONE[k as keyof typeof TONE].fill }} /> {l}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

export const Histogram = memo(HistogramImpl)
