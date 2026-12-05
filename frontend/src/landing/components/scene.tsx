import { useEffect, useRef, useState } from 'react'
import { animate, motion, useInView, useMotionValue, useReducedMotion, useTransform } from 'motion/react'
import { cn } from '@/lib/utils'
import { EASE } from './utils'

export const SPRING = { type: 'spring' as const, stiffness: 260, damping: 26 }

/**
 * Types `text` out char by char while `run` is true (restarts whenever `run` turns on or `text` changes).
 * When not running it shows the full text (`idle="full"`) or nothing (`idle="empty"`). Reduced motion: full text.
 */
export function useTypewriter(text: string, run: boolean, { speed = 38, delay = 0, idle = 'full' as 'full' | 'empty' } = {}) {
  const reduce = useReducedMotion()
  const [prog, setProg] = useState({ text: '', n: 0 })
  useEffect(() => {
    if (!run || reduce) return
    let id = 0
    const start = window.setTimeout(() => {
      id = window.setInterval(() => {
        setProg((p) => {
          const n = p.text === text ? p.n + 1 : 1
          if (n >= text.length) window.clearInterval(id)
          return { text, n: Math.min(n, text.length) }
        })
      }, speed)
    }, delay)
    return () => {
      window.clearTimeout(start)
      window.clearInterval(id)
      setProg({ text: '', n: 0 })
    }
  }, [text, run, reduce, speed, delay])
  if (reduce) return { typed: text, done: true }
  if (!run) return idle === 'full' ? { typed: text, done: true } : { typed: '', done: false }
  const n = prog.text === text ? prog.n : 0
  return { typed: text.slice(0, n), done: n >= text.length }
}

/** True once the element has been >= `amount` visible (for one-shot scene parts). */
export function useSeenOnce(amount = 0.4) {
  const ref = useRef<HTMLDivElement>(null)
  const seen = useInView(ref, { once: true, amount })
  return { ref, seen }
}

/** Number that tweens from its previous value to `value` whenever `value` changes (first render starts at `from`). */
export function Tween({
  value,
  from,
  duration = 0.9,
  delay = 0,
  format = (v) => Math.round(v).toLocaleString('en-US'),
  className,
}: {
  value: number
  from?: number
  duration?: number
  delay?: number
  format?: (v: number) => string
  className?: string
}) {
  const reduce = useReducedMotion()
  const mv = useMotionValue(reduce ? value : (from ?? value))
  const text = useTransform(mv, format)
  useEffect(() => {
    if (reduce) {
      mv.set(value)
      return
    }
    const c = animate(mv, value, { duration, delay, ease: EASE })
    return () => c.stop()
  }, [value, duration, delay, reduce, mv])
  return <motion.span className={cn('tabular-nums', className)}>{text}</motion.span>
}

/** Blinking text caret. */
export function Caret({ className }: { className?: string }) {
  return <span aria-hidden className={cn('lp-caret', className)} />
}

/** Signed money in the scenes' style: −$1,410 / +$0.4M (true minus sign). */
export function money(v: number, { compact = false, digits = 0 } = {}) {
  const sign = v < 0 ? '−' : v > 0 ? '+' : ''
  const a = Math.abs(v)
  const body = compact ? `${(a / 1e6).toFixed(1)}M` : a.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
  return `${sign}$${body}`
}
