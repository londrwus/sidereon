// Numbers that count (Pen "App motion v1", row 03). A motion value drives the text directly: zero React renders
// per frame. Live changes can flash a short up/down tint on the changed number only.
import { memo, useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import { animate, motion, useMotionValue, useReducedMotion, useTransform, type MotionValue } from 'motion/react'
import { cn } from '@/lib/utils'
import { isBooting } from '../bootProgress'
import { DUR, EASE } from './tokens'

const lastShown = new Map<string, number>()

export type CountOpts = {
  /** seconds (default DUR.data = 0.9) */
  duration?: number
  /** seconds */
  delay?: number
  /**
   * Where the first mount counts from. Default: value * 0.92 (a short count-in). `false` = no count on mount.
   * Ignored when `memoryKey` remembers a value.
   */
  from?: number | false
  /** remember the last shown value across mounts: a revisit counts from it (or not at all if unchanged) */
  memoryKey?: string
}

/**
 * A MotionValue that tweens to `value` whenever it changes (from wherever it currently is, so a change mid-count
 * re-targets smoothly). Render it with <motion.span>{useTransform(mv, fmt)}</motion.span> or use <Ticker>.
 */
export function useCountTo(value: number, { duration = DUR.data, delay = 0, from, memoryKey }: CountOpts = {}): MotionValue<number> {
  const reduce = useReducedMotion()
  const remembered = memoryKey !== undefined ? lastShown.get(memoryKey) : undefined
  const start = reduce ? value : remembered !== undefined ? remembered : from === false ? value : (from ?? value * 0.92)
  const mv = useMotionValue(start)
  useEffect(() => {
    if (memoryKey !== undefined && !isBooting()) lastShown.set(memoryKey, value)
    if (reduce || !Number.isFinite(value) || mv.get() === value) {
      mv.jump(value)
      return
    }
    const c = animate(mv, value, { duration, delay, ease: EASE })
    return () => c.stop()
  }, [value, duration, delay, reduce, mv, memoryKey])
  return mv
}

/**
 * Flashes a 600 ms tint on `ref` when `value` changes after mount: green when it went up, red when down.
 * The element gets .m-flash (pseudo-element tint, opacity only). `enabled=false` to opt out.
 */
export function useFlash(ref: RefObject<HTMLElement | null>, value: number, enabled = true) {
  const prev = useRef(value)
  useLayoutEffect(() => {
    const el = ref.current
    const before = prev.current
    prev.current = value
    if (!enabled || !el || before === value || !Number.isFinite(before) || !Number.isFinite(value)) return
    el.classList.add('m-flash')
    el.classList.remove('m-flash-up', 'm-flash-down')
    void el.offsetWidth // restart the animation if a flash is still running
    el.classList.add(value > before ? 'm-flash-up' : 'm-flash-down')
  }, [ref, value, enabled])
}

export type TickerProps = CountOpts & {
  value: number
  /** formats every frame; keep it cheap (Intl formatters created once, outside the component) */
  format: (v: number) => string
  /** tint flash on live changes after mount */
  flash?: boolean
  className?: string
}

/** Counting number. <Ticker value={v} format={usd} flash memoryKey="home-total" className="font-display text-5xl" /> */
export const Ticker = memo(function Ticker({ value, format, flash = false, className, duration, delay, from, memoryKey }: TickerProps) {
  const ref = useRef<HTMLSpanElement>(null)
  const mv = useCountTo(value, { duration, delay, from, memoryKey })
  const fmt = useRef(format)
  useLayoutEffect(() => {
    fmt.current = format
  })
  const text = useTransform(mv, (v) => fmt.current(v))
  useFlash(ref, value, flash)
  return (
    <motion.span ref={ref} className={cn('tabular', className)}>
      {text}
    </motion.span>
  )
})
