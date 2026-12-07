import { useEffect, useRef } from 'react'
import { animate, useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { EASE } from '../../components/utils'

export const VIEWPORT = { once: true, margin: '0px 0px -12% 0px' } as const

export const usd = (v: number) => `$${Math.round(v).toLocaleString('en-US')}`
export const loss = (v: number) => `−${usd(v)}`
export const pct = (v: number) => `${Math.round(v)}%`

/** Counts from -> to once `run` turns true; frames write the text node directly (no React render per frame). */
export function Num({ run, from = 0, to, delay = 0, duration = 0.9, format, className }: {
  run: boolean
  from?: number
  to: number
  delay?: number
  duration?: number
  format: (v: number) => string
  className?: string
}) {
  const ref = useRef<HTMLSpanElement>(null)
  const reduce = useReducedMotion()
  const fmt = useRef(format)
  useEffect(() => {
    const el = ref.current
    if (!el || reduce || !run) return
    const c = animate(from, to, { duration, delay, ease: EASE, onUpdate: (v) => void (el.textContent = fmt.current(v)) })
    return () => c.stop()
  }, [run, from, to, delay, duration, reduce])
  return (
    <span ref={ref} className={cn('tabular-nums', className)}>
      {format(reduce ? to : from)}
    </span>
  )
}
