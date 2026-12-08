import { useEffect, useRef } from 'react'
import { animate, useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { EASE } from '../../components/utils'
import type { Option } from './options'

export const VIEWPORT = { once: true, margin: '0px 0px -12% 0px' } as const

export const usd = (v: number) => `$${Math.round(v).toLocaleString('en-US')}`
export const loss = (v: number) => `−${usd(v)}`
export const pct = (v: number) => `${Math.round(v)}%`

/**
 * Counts from -> to once `run` turns true; frames write the text node directly (no React render per frame).
 * A later change of `to` counts on from the value on screen, without the entrance delay.
 */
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
  const shown = useRef<number | null>(null)
  useEffect(() => {
    const el = ref.current
    if (!el || !run) return
    const start = shown.current
    if (reduce || start === to) {
      shown.current = to
      el.textContent = fmt.current(to)
      return
    }
    const c = animate(start ?? from, to, {
      duration: start === null ? duration : 0.6,
      delay: start === null ? delay : 0,
      ease: EASE,
      onUpdate: (v) => {
        shown.current = v
        el.textContent = fmt.current(v)
      },
    })
    return () => c.stop()
  }, [run, from, to, delay, duration, reduce])
  return (
    <span ref={ref} className={cn('tabular-nums', className)}>
      {format(reduce ? to : from)}
    </span>
  )
}

/** Event picture: a square tile with an optional backdrop colour and crop. */
export function Thumb({ thumb, size = 'size-9 @min-[600px]:size-10' }: { thumb: Option['thumb']; size?: string }) {
  return (
    <span
      className={cn('relative inline-block shrink-0 overflow-hidden rounded-[8px] ring-1 ring-white/8', size)}
      style={{ background: thumb.bg ?? '#1C1B19' }}
    >
      <img src={thumb.src} alt="" width={52} height={52} loading="lazy" decoding="async" className="size-full object-cover" style={thumb.style} />
    </span>
  )
}

