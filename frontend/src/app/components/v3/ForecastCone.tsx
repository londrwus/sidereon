// Forecast cone (platform v3, Pen "v3 / Forecast Cone" t9wbSn): the portfolio's past value (left of TODAY), then the
// p5..p95 and p25..p75 bands of its simulated value per horizon, the median, a red bad-case edge, event pins (painting
// thumb + %) at their decision dates, and an optional "what if" overlay in terracotta. Plain SVG in pixel space
// (measured once per resize), so labels never stretch; the bands draw in once per visit (DrawIn). Hover reads any point:
// the past value on a history sample left of TODAY, the cone at any whole day right of it (re-renders only when the
// snapped sample or day changes).
import { memo, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, useId } from 'react'
import { expectedOf } from '../../hooks/useForecast'
import type { ForecastPoint, TimelineEvent, ValuePoint } from '@/lib/types'
import { compactUsd, usd } from '@/lib/format'
import { cn } from '@/lib/utils'
import { DrawIn, useFirstVisit } from '../../motion'
import { MarketThumb } from '../v2/MarketThumb'

export interface ForecastConeProps {
  /** today's odds, ascending horizons (useForecast().base) */
  base: ForecastPoint[]
  /** belief overlay (useForecast().what) */
  what?: ForecastPoint[] | null
  /** today's value: the cone's apex */
  start: number
  /** past value (e.g. 1M), drawn left of TODAY */
  history?: ValuePoint[]
  /** pins on the timeline (timelineEvents()) */
  events?: TimelineEvent[]
  /** pin click: open the event (Explore) or set it as the belief */
  onEvent?: (e: TimelineEvent) => void
  height?: number
  /** Today / mobile: fewer labels, no y axis */
  compact?: boolean
  className?: string
}

type Q = 'p5' | 'p25' | 'p50' | 'p75' | 'p95' | 'exp'
const DAY = 86_400_000
const SAMPLES = 36

const C = {
  grid: '#24221F',
  today: '#3A3229',
  hist: '#D9B97F',
  median: '#E3C79A',
  bad: '#D9775C',
  good: '#5F8A5B',
  outer: 'rgba(198,154,91,0.09)',
  inner: 'rgba(198,154,91,0.15)',
  wOuter: 'rgba(217,119,92,0.13)',
  wInner: 'rgba(217,119,92,0.2)',
  wLine: '#E08566',
}

type Hover = { kind: 'past'; i: number } | { kind: 'day'; d: number }
const dayLabel = (ms: number) => new Date(ms).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })
const dateLabel = (ms: number) => new Date(ms).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }).toUpperCase()

/**
 * A quantile's value at day t: piecewise linear in sqrt(t) between the simulated horizons (spread grows like the
 * square root of time), starting from today's value at t = 0. Gives the cone its vertical tangent at TODAY.
 */
function valueAt(points: ForecastPoint[], start: number, q: Q, t: number): number {
  const u = Math.sqrt(Math.max(0, t))
  let u0 = 0
  let v0 = start
  for (const p of points) {
    const u1 = Math.sqrt(p.horizon_days)
    const v1 = q === 'exp' ? expectedOf(p) : p[q]
    if (u <= u1) return v0 + ((v1 - v0) * (u - u0)) / (u1 - u0 || 1)
    u0 = u1
    v0 = v1
  }
  return v0
}

function niceTicks(lo: number, hi: number, n = 3): number[] {
  const raw = (hi - lo) / n
  const mag = 10 ** Math.floor(Math.log10(raw || 1))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v)
  return out
}

function ForecastConeImpl({ base, what, start, history, events, onEvent, height = 262, compact = false, className }: ForecastConeProps) {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(0)
  const [hover, setHover] = useState<Hover | null>(null)
  const firstVisit = useFirstVisit(compact ? 'v3-cone-compact' : 'v3-cone')
  const clipId = `cone-clip${useId().replace(/:/g, '')}`

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    setW(Math.round(el.getBoundingClientRect().width))
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const ready = base.length > 0 && start > 0 && w > 0
  const H = base[base.length - 1]?.horizon_days ?? 90
  const top = compact ? 30 : 46
  const bottom = compact ? 22 : 30
  const right = compact ? 0 : 46
  const plotH = height - top - bottom
  const plotW = Math.max(1, w - right)
  const xToday = plotW * (compact ? 0.4 : 0.37)

  const g = useMemo(() => {
    if (!ready) return null
    const now = Date.now()
    const hist = (history ?? []).filter((p) => Number.isFinite(p.value_usd) && p.value_usd > 0)
    const step = Math.max(1, Math.floor(hist.length / 90))
    const past = hist.filter((_, i) => i % step === 0 || i === hist.length - 1)
    const t0 = past.length ? Math.min(past[0].t * 1000, now - DAY) : now - 30 * DAY
    const xPast = (ms: number) => (xToday * (ms - t0)) / (now - t0 || 1)
    const xDay = (d: number) => xToday + ((plotW - xToday) * d) / H
    const all = [what, base].filter(Boolean) as ForecastPoint[][]
    // the expected line can sit outside p5..p95 when a few big jumps pull the mean (price-level markets): keep it in view
    let lo = Math.min(start, ...past.map((p) => p.value_usd), ...all.flatMap((s) => s.map((p) => Math.min(p.p5, expectedOf(p)))))
    let hi = Math.max(start, ...past.map((p) => p.value_usd), ...all.flatMap((s) => s.map((p) => Math.max(p.p95, expectedOf(p)))))
    const pad = (hi - lo) * 0.08 || start * 0.05
    lo -= pad
    hi += pad * 0.6
    const y = (v: number) => top + plotH * (1 - (v - lo) / (hi - lo || 1))
    const f = (n: number) => n.toFixed(1)
    const days = Array.from({ length: SAMPLES + 1 }, (_, i) => (H * i) / SAMPLES)
    const line = (pts: ForecastPoint[], q: Q) => days.map((d, i) => `${i ? 'L' : 'M'}${f(xDay(d))} ${f(y(valueAt(pts, start, q, d)))}`).join('')
    const band = (pts: ForecastPoint[], a: Q, b: Q) =>
      line(pts, b) + [...days].reverse().map((d) => `L${f(xDay(d))} ${f(y(valueAt(pts, start, a, d)))}`).join('') + 'Z'
    const histPts = [...past.map((p) => [xPast(p.t * 1000), y(p.value_usd)] as const), [xToday, y(start)] as const]
    const pastPts = [...past.map((p) => ({ x: xPast(p.t * 1000), v: p.value_usd, ms: p.t * 1000 })), { x: xToday, v: start, ms: now }]
    const histLine = histPts.map(([x, yy], i) => `${i ? 'L' : 'M'}${f(x)} ${f(yy)}`).join('')
    const histArea = histPts.length > 1 ? `${histLine}L${f(xToday)} ${f(top + plotH)}L${f(histPts[0][0])} ${f(top + plotH)}Z` : ''
    const cone = (pts: ForecastPoint[]) => ({ outer: band(pts, 'p5', 'p95'), inner: band(pts, 'p25', 'p75'), mid: line(pts, 'exp'), bad: line(pts, 'p5'), good: line(pts, 'p95') })
    // pins: biggest impact first, no two closer than a pill's width
    const gap = compact ? 30 : 64
    // events landing on the same day stack into one pin (thumbnails overlap) instead of being dropped
    const placed: { e: TimelineEvent; x: number; more: TimelineEvent[] }[] = []
    const cands = (events ?? []).filter((e) => e.days_away != null && e.days_away >= 0 && e.days_away <= H).sort((a, b) => Math.abs(b.impact_usd) - Math.abs(a.impact_usd))
    for (const e of cands) {
      // an event days away on a long axis sits on top of TODAY: nudge its pin just clear of it instead of dropping it
      const x = Math.max(xDay(e.days_away!), xToday + gap * 0.6)
      if (x > plotW - (compact ? 12 : 26)) continue
      const near = placed.find((p) => Math.abs(p.x - x) < gap)
      if (near) {
        if (near.more.length < 2) near.more.push(e)
        continue
      }
      placed.push({ e, x, more: [] })
      if (placed.length >= (compact ? 3 : 4)) break
    }
    // events decided after the horizon: parked at the right edge (no date line), so the cone still shows what's coming
    const later: { e: TimelineEvent; x: number; more: TimelineEvent[] }[] = []
    const room = compact ? 3 : 4
    for (const e of (events ?? []).filter((e) => e.days_away != null && e.days_away > H).sort((a, b) => Math.abs(b.impact_usd) - Math.abs(a.impact_usd))) {
      if (placed.length + later.length >= room) break
      const x = plotW - (compact ? 12 : 30) - later.length * gap
      if (x < xToday + gap * 0.6 || placed.some((p) => Math.abs(p.x - x) < gap)) break
      later.push({ e, x, more: [] })
    }
    placed.sort((a, b) => a.x - b.x)
    const labels: { x: number; text: string; today?: boolean; align: 'start' | 'center' | 'end' }[] = [
      { x: 0, text: dateLabel(t0), align: 'start' },
      { x: xToday, text: 'TODAY', today: true, align: 'center' },
    ]
    if (!compact) for (const p of placed) if (p.e.date) labels.push({ x: p.x, text: dateLabel(Date.parse(p.e.date)), align: 'center' })
    const endX = xDay(H)
    if (!labels.some((l) => Math.abs(l.x - endX) < 70)) labels.push({ x: endX, text: dateLabel(now + H * DAY), align: 'end' })
    return {
      y,
      xDay,
      now,
      pastPts,
      ticks: compact ? [] : niceTicks(lo + pad, hi - pad * 0.6),
      histLine,
      histArea,
      base: cone(base),
      what: what?.length ? cone(what) : null,
      pins: placed,
      later,
      labels: labels.filter((l, i) => !labels.slice(0, i).some((m) => Math.abs(m.x - l.x) < 56)),
    }
  }, [ready, history, base, what, start, events, H, xToday, plotW, plotH, top, compact])

  // hover: a past sample, or the cone at a whole day (interpolated like the drawn bands)
  const hPast = hover?.kind === 'past' && g ? g.pastPts[hover.i] : null
  const hDay = hover?.kind === 'day' && g ? hover.d : null
  const at = (pts: ForecastPoint[], q: Q) => valueAt(pts, start, q, hDay ?? 0)
  const hp = hDay != null ? { p95: at(base, 'p95'), exp: at(base, 'exp'), p5: at(base, 'p5') } : null
  const hw = hDay != null && what?.length ? { p95: at(what, 'p95'), exp: at(what, 'exp'), p5: at(what, 'p5') } : null
  const hx = hPast ? hPast.x : hDay != null && g ? g.xDay(hDay) : null

  const onMove = (ev: PointerEvent<HTMLDivElement>) => {
    if (!g) return
    const x = ev.clientX - ev.currentTarget.getBoundingClientRect().left
    if (x < 0 || x > plotW) return setHover(null)
    let next: Hover
    if (x <= xToday) {
      let best = 0
      g.pastPts.forEach((p, i) => {
        if (Math.abs(p.x - x) < Math.abs(g.pastPts[best].x - x)) best = i
      })
      next = { kind: 'past', i: best }
    } else {
      next = { kind: 'day', d: Math.min(H, Math.max(1, Math.round(((x - xToday) / (plotW - xToday || 1)) * H))) }
    }
    if (next.kind !== hover?.kind || (next.kind === 'past' ? next.i !== (hover as { i: number }).i : next.d !== (hover as { d: number }).d)) setHover(next)
  }

  const svg = g && (
    <svg width={w} height={height} className="block overflow-visible" aria-hidden>
      <defs>
        <linearGradient id={compact ? 'cone-hist-c' : 'cone-hist'} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#C69A5B" stopOpacity="0.16" />
          <stop offset="1" stopColor="#C69A5B" stopOpacity="0" />
        </linearGradient>
        <clipPath id={clipId}>
          <rect x={0} y={compact ? 0 : top - 20} width={plotW} height={plotH + (compact ? top : 20)} />
        </clipPath>
      </defs>
      {g.ticks.map((t) => (
        <g key={t}>
          <line x1={0} x2={plotW} y1={g.y(t)} y2={g.y(t)} stroke={C.grid} strokeWidth={1} />
          <text x={w - 2} y={g.y(t) + 3} textAnchor="end" className="fill-[#6B6862] font-mono text-[10px]">
            {compactUsd(t)}
          </text>
        </g>
      ))}
      {g.pins.map((p) => (
        <line key={p.e.market_id} x1={p.x} x2={p.x} y1={compact ? top - 4 : top - 10} y2={top + plotH} stroke={C.today} strokeWidth={1} opacity={0.7} />
      ))}
      <line x1={xToday} x2={xToday} y1={compact ? 4 : top - 18} y2={top + plotH} stroke={C.today} strokeWidth={1} />
      {g.histArea && <path d={g.histArea} fill={`url(#${compact ? 'cone-hist-c' : 'cone-hist'})`} data-draw-fade />}
      {g.histLine && <path d={g.histLine} fill="none" stroke={C.hist} strokeWidth={1.5} strokeLinejoin="round" data-draw />}
      <g clipPath={`url(#${clipId})`}>
      <g className="transition-opacity duration-[240ms]" style={{ opacity: g.what ? 0.55 : 1 }}>
        <path d={g.base.outer} fill={C.outer} data-draw-fade />
        <path d={g.base.inner} fill={C.inner} data-draw-fade />
        <path d={g.base.good} fill="none" stroke={C.good} strokeWidth={1} opacity={0.8} data-draw />
        <path d={g.base.bad} fill="none" stroke={C.bad} strokeWidth={1.4} data-draw />
        <path d={g.base.mid} fill="none" stroke={C.median} strokeWidth={1.6} data-draw />
      </g>
      {g.what && (
        <g className="m-fade-in" key="what">
          <path d={g.what.outer} fill={C.wOuter} />
          <path d={g.what.inner} fill={C.wInner} />
          <path d={g.what.mid} fill="none" stroke={C.wLine} strokeWidth={2} />
          <path d={g.what.bad} fill="none" stroke={C.bad} strokeWidth={1} strokeDasharray="3 3" />
        </g>
      )}
      </g>
      {hx != null && (
        <g>
          <line x1={hx} x2={hx} y1={top} y2={top + plotH} stroke="#6B6862" strokeDasharray="2 3" />
          {hPast && <circle cx={hx} cy={g.y(hPast.v)} r={3.5} fill={C.hist} stroke="#121110" strokeWidth={1.5} />}
          {hp && (
            <>
              <circle cx={hx} cy={g.y(hp.p95)} r={3} fill={C.good} />
              <circle cx={hx} cy={g.y(hp.exp)} r={3.5} fill={C.median} />
              <circle cx={hx} cy={g.y(hp.p5)} r={3} fill={C.bad} />
              {hw && <circle cx={hx} cy={g.y(hw.exp)} r={3.5} fill={C.wLine} />}
            </>
          )}
        </g>
      )}
      <circle cx={xToday} cy={g.y(start)} r={4.5} fill="#E3C79A" stroke="#121110" strokeWidth={2} />
    </svg>
  )

  return (
    <div
      ref={ref}
      className={cn('relative w-full select-none', className)}
      style={{ height }}
      onPointerMove={onMove}
      onPointerDown={onMove}
      onPointerLeave={() => setHover(null)}
      role="img"
      aria-label={ready ? `Portfolio value in ${H} days: good case ${compactUsd(base[base.length - 1].p95)}, expected ${compactUsd(expectedOf(base[base.length - 1]))}, bad case ${compactUsd(base[base.length - 1].p5)}` : 'Forecast loading'}
    >
      {!ready ? (
        <ConeSkeleton height={height} compact={compact} />
      ) : firstVisit ? (
        <DrawIn replayKey={H}>{svg}</DrawIn>
      ) : (
        svg
      )}
      {g && [...g.pins, ...g.later.map((p) => ({ ...p, later: true }))].map((p, i) => (
        <button
          key={p.e.market_id}
          type="button"
          onClick={onEvent ? () => onEvent(p.e) : undefined}
          title={[p.e, ...p.more].map((e) => `${e.title} · ${Math.round(e.prob * 100)}%`).join(', ') + ('later' in p && p.e.date ? ` · decides ${dateLabel(Date.parse(p.e.date))} ${new Date(p.e.date).getFullYear()}` : '')}
          className={cn(
            'm-enter absolute -translate-x-1/2 items-center rounded-full border border-[#2A2724] bg-[#161514] transition-colors',
            compact ? 'top-0 flex p-0.5' : 'flex h-[26px] gap-1.5 py-0.5 pr-2.5 pl-0.5 hover:border-[#4A3B2A]',
            !onEvent && 'cursor-default',
            'later' in p && 'border-dashed',
          )}
          style={{ left: p.x, ['--i' as string]: i, ['--m-delay' as string]: '420ms', top: compact ? 0 : 8 }}
        >
          <span className="flex">
            {[p.e, ...p.more].map((e, k) => (
              <MarketThumb
                key={e.market_id}
                market={{ image: e.image, category: e.category ?? 'other', question: e.title }}
                size={20}
                rounded
                className={cn('rounded-full! ring-2 ring-[#161514]', k > 0 && '-ml-1.5')}
              />
            ))}
          </span>
          {!compact && (
            <span className="font-mono text-[11px] text-[#D8D4CC] tabular">
              {Math.round(p.e.prob * 100)}%{p.more.length > 0 && <span className="text-[#8C8880]"> +{p.more.length}</span>}
              {'later' in p && <span className="text-[#6B6862]"> ›</span>}
            </span>
          )}
        </button>
      ))}
      {g && (
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-3 font-mono text-[10px] tracking-[0.08em]" style={{ width: plotW }}>
          {g.labels.map((l) => (
            <span
              key={l.text + l.x}
              className={cn('absolute bottom-0 whitespace-nowrap', l.today ? 'text-gold-light' : 'text-[#6B6862]')}
              style={{ left: l.x, transform: l.align === 'center' ? 'translateX(-50%)' : l.align === 'end' ? 'translateX(-100%)' : undefined }}
            >
              {l.text}
            </span>
          ))}
        </div>
      )}
      {hx != null && g && (
        <div
          className="pointer-events-none absolute z-10 rounded-[8px] border border-[#2E2D2A] bg-[#1A1918] px-3 py-2 shadow-xl"
          style={{ left: hx > plotW / 2 ? hx - 10 : hx + 10, top: compact ? top - 4 : top + 6, transform: hx > plotW / 2 ? 'translateX(-100%)' : undefined }}
        >
          <div className="font-mono text-[9.5px] tracking-[0.08em] whitespace-nowrap text-[#8C8880] uppercase">
            {hPast ? (hover?.kind === 'past' && hover.i === g.pastPts.length - 1 ? 'Now' : dayLabel(hPast.ms)) : `${dayLabel(g.now + (hDay ?? 0) * DAY)} · in ${hDay} day${hDay === 1 ? '' : 's'}`}
          </div>
          {hPast ? (
            <div className="mt-1 font-mono text-[13px] whitespace-nowrap text-[#F4F2EE] tabular">
              {usd(hPast.v)}
              {hover?.kind === 'past' && hover.i < g.pastPts.length - 1 && (
                <span className={cn('ml-2 text-[11px]', start - hPast.v >= 0 ? 'text-up' : 'text-down')}>
                  {usd(start - hPast.v, { sign: true })} since
                </span>
              )}
            </div>
          ) : hp && (
            <div className="mt-1 grid grid-cols-[auto_auto] gap-x-3 gap-y-0.5 font-mono text-[11.5px] whitespace-nowrap tabular">
              <span className="text-[#8C8880]">Good case</span>
              <span className="text-right text-[#8FBF88]">{compactUsd(hp.p95)}{hw && <> → {compactUsd(hw.p95)}</>}</span>
              <span className="text-[#8C8880]">Expected</span>
              <span className="text-right text-gold-light">{compactUsd(hp.exp)}{hw && <span className="text-[#E08566]"> → {compactUsd(hw.exp)}</span>}</span>
              <span className="text-[#8C8880]">Bad case</span>
              <span className="text-right text-down">{compactUsd(hp.p5)}{hw && <> → {compactUsd(hw.p5)}</>}</span>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function ConeSkeleton({ height, compact }: { height: number; compact: boolean }) {
  return (
    <svg width="100%" height={height} preserveAspectRatio="none" viewBox="0 0 100 100" aria-hidden className="block">
      <path d={`M0 ${compact ? 62 : 60} L37 58 L100 34 L100 86 L37 58Z`} fill="#1C1A18" />
      <line x1="37" x2="37" y1="8" y2="94" stroke="#24221F" strokeWidth={0.4} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

export const ForecastCone = memo(ForecastConeImpl)
export default ForecastCone
