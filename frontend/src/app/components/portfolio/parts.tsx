// Small pieces shared by Today and the Portfolio tab: the card shell, the mono eyebrow, a signed number, a number that
// tints on a live change, and the md breakpoint hook.
import { useRef, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { useFlash } from '../../motion'
import { useNarrow } from '../kit'

/** One tree per breakpoint instead of CSS-hidden duplicates (Tailwind md = 768px). */
export const useMd = () => !useNarrow(767)

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <section className={cn('rounded-xl border border-[#2A2724] bg-[#161514]', className)}>{children}</section>
}

export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase', className)}>{children}</div>
}

export function Signed({ v, children, className }: { v: number; children: ReactNode; className?: string }) {
  return <span className={cn('tabular', v > 0 ? 'text-up' : v < 0 ? 'text-down' : 'text-text-dim', className)}>{children}</span>
}

/** A number that tints up/down for 600 ms when `value` changes after mount (live refresh); no re-render per frame. */
export function FlashNum({ value, children, className }: { value: number; children: ReactNode; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  useFlash(ref, value)
  return (
    <span ref={ref} className={className}>
      {children}
    </span>
  )
}
