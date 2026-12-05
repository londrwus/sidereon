// Chart draw-ins (Pen "App motion v1", rows 04-05). One-shot per mount (or per `replayKey`), driven by the Web
// Animations API on the SVG recharts already rendered: no React renders per frame, no rAF loop of our own.
import { useLayoutEffect, useRef, type ComponentProps, type CSSProperties } from 'react'
import { useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { DUR, EASE_CSS } from './tokens'

const LINES = '.recharts-line-curve, .recharts-area-curve, [data-draw]'
const FADES = '.recharts-area-area, [data-draw-fade]'
const SECTORS = '.recharts-pie-sector'
const PIES = '.recharts-pie'
const BARS = '.recharts-bar-rectangle, [data-draw-bar]'

type DrawInProps = ComponentProps<'div'> & {
  /** change it to replay (e.g. the user picked another range); data refreshes with the same key never replay */
  replayKey?: unknown
  /** seconds */
  delay?: number
  /** seconds for the line draw (default DUR.data = 0.9) */
  duration?: number
}

/**
 * Wrap a recharts chart (series with isAnimationActive={false}) or any SVG. On mount it draws:
 * lines/area strokes left -> right (stroke-dashoffset), area fills fade in, pie sectors sweep in, bars rise
 * (scaleY from the baseline, 40 ms stagger, capped). Custom SVG: mark paths data-draw, fills data-draw-fade,
 * bars data-draw-bar.
 */
export function DrawIn({ replayKey, delay = 0, duration = DUR.data, children, ...rest }: DrawInProps) {
  const ref = useRef<HTMLDivElement>(null)
  const reduce = useReducedMotion()
  useLayoutEffect(() => {
    const root = ref.current
    if (!root || reduce || typeof root.animate !== 'function') return
    const anims: Animation[] = []
    const dashed: SVGGeometryElement[] = []
    const d = delay * 1000
    const ms = duration * 1000
    const run = () => {
      const lines = root.querySelectorAll<SVGGeometryElement>(LINES)
      const fades = root.querySelectorAll<SVGElement>(FADES)
      const sectors = root.querySelectorAll<SVGElement>(SECTORS)
      const bars = root.querySelectorAll<SVGElement>(BARS)
      if (!lines.length && !fades.length && !sectors.length && !bars.length) return false
      lines.forEach((p) => {
        const len = typeof p.getTotalLength === 'function' ? p.getTotalLength() : 0
        if (!len || p.getAttribute('stroke-dasharray')) {
          anims.push(p.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms * 0.6, delay: d, easing: EASE_CSS, fill: 'backwards' }))
          return
        }
        p.style.strokeDasharray = `${len} ${len}`
        dashed.push(p)
        const a = p.animate([{ strokeDashoffset: len }, { strokeDashoffset: 0 }], { duration: ms, delay: d, easing: EASE_CSS, fill: 'backwards' })
        a.onfinish = () => {
          p.style.strokeDasharray = ''
        }
        anims.push(a)
      })
      fades.forEach((f) => {
        anims.push(f.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms * 0.8, delay: d + ms * 0.25, easing: EASE_CSS, fill: 'backwards' }))
      })
      root.querySelectorAll<SVGElement>(PIES).forEach((g) => {
        g.style.transformBox = 'fill-box'
        g.style.transformOrigin = 'center'
        anims.push(g.animate([{ transform: 'rotate(-50deg)' }, { transform: 'rotate(0deg)' }], { duration: ms * 0.8, delay: d, easing: EASE_CSS, fill: 'backwards' }))
      })
      sectors.forEach((s, i) => {
        anims.push(s.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ms * 0.5, delay: d + Math.min(i, 10) * 60, easing: EASE_CSS, fill: 'backwards' }))
      })
      bars.forEach((b, i) => {
        b.style.transformBox = 'fill-box'
        b.style.transformOrigin = 'center bottom'
        anims.push(b.animate([{ transform: 'scaleY(0)' }, { transform: 'scaleY(1)' }], { duration: 500, delay: d + Math.min(i, 12) * 40, easing: EASE_CSS, fill: 'backwards' }))
      })
      return true
    }
    let mo: MutationObserver | undefined
    let timer: ReturnType<typeof setTimeout> | undefined
    if (!run()) {
      // ResponsiveContainer renders the SVG a tick after mount: wait for it (bounded), MutationObserver callbacks
      // run before paint so the full line never flashes first.
      mo = new MutationObserver(() => {
        if (run()) {
          mo?.disconnect()
          clearTimeout(timer)
        }
      })
      mo.observe(root, { childList: true, subtree: true })
      timer = setTimeout(() => mo?.disconnect(), 3000)
    }
    return () => {
      mo?.disconnect()
      clearTimeout(timer)
      anims.forEach((a) => a.cancel())
      dashed.forEach((p) => (p.style.strokeDasharray = ''))
    }
  }, [replayKey, reduce, delay, duration])
  return (
    <div ref={ref} {...rest}>
      {children}
    </div>
  )
}

type GrowBarProps = Omit<ComponentProps<'div'>, 'children'> & {
  /** 0..1, the bar's share of its track */
  value: number
  /** 'x' grows from the left (prob bars), 'y' from the bottom (histogram bars) */
  axis?: 'x' | 'y'
  /** stagger index (40 ms steps, capped at 12) */
  i?: number
  /** ms before it grows */
  delay?: number
}

/**
 * A bar that grows from its origin edge on mount (scale, not width) and eases to new values afterwards.
 * Size it like the full track (e.g. h-full w-full); `value` scales it. Colour via className / style.
 */
export function GrowBar({ value, axis = 'x', i, delay, className, style, ...rest }: GrowBarProps) {
  const v = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0))
  const s: CSSProperties = { ...style, scale: axis === 'x' ? `${v} 1` : `1 ${v}` }
  if (i !== undefined) (s as Record<string, unknown>)['--i'] = i
  if (delay) (s as Record<string, unknown>)['--m-delay'] = `${delay}ms`
  return <div className={cn(axis === 'x' ? 'm-grow-x' : 'm-grow-y', className)} style={s} {...rest} />
}
