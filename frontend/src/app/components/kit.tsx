import { forwardRef, memo, useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react'
import { animate, motion, useReducedMotion } from 'motion/react'
import { ArrowUpRightIcon, CircleNotchIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { VENUE_LABEL, usdParts } from '@/lib/format'
import type { Severity, Venue } from '@/lib/types'

export function Eyebrow({ className, children, gold }: { className?: string; children: ReactNode; gold?: boolean }) {
  return <div className={cn('eyebrow', gold ? 'text-gold-light' : 'text-text-dim', className)}>{children}</div>
}

export function Panel({ className, children, ...rest }: ComponentProps<'section'>) {
  return (
    <section className={cn('rounded-xl border border-[#2A2724] bg-[#161514]', className)} {...rest}>
      {children}
    </section>
  )
}

type BtnProps = ComponentProps<'button'> & { loading?: boolean; size?: 'sm' | 'md' | 'lg'; asChildHref?: string }

const sizes = { sm: 'btn-sm', md: 'btn-md', lg: 'btn-lg' }

/** The one accent action of a view: solid bronze, radius 8 (global .btn .btn-accent). */
export const GoldButton = forwardRef<HTMLButtonElement, BtnProps>(function GoldButton({ className, loading, size = 'md', children, disabled, ...rest }, ref) {
  return (
    <button ref={ref} disabled={disabled || loading} className={cn('btn btn-accent', sizes[size], className)} {...rest}>
      {loading && <CircleNotchIcon className="animate-spin" />}
      {children}
    </button>
  )
})

/** Secondary action: solid dark neutral, radius 8 (global .btn .btn-secondary). */
export const GhostButton = forwardRef<HTMLButtonElement, BtnProps>(function GhostButton({ className, loading, size = 'md', children, disabled, ...rest }, ref) {
  return (
    <button ref={ref} disabled={disabled || loading} className={cn('btn btn-secondary', sizes[size], className)} {...rest}>
      {loading && <CircleNotchIcon className="animate-spin" />}
      {children}
    </button>
  )
})

/** Light neutral primary (global .btn .btn-primary; light on the dark app). */
export const PrimaryButton = forwardRef<HTMLButtonElement, BtnProps>(function PrimaryButton({ className, loading, size = 'md', children, disabled, ...rest }, ref) {
  return (
    <button ref={ref} disabled={disabled || loading} className={cn('btn btn-primary', sizes[size], className)} {...rest}>
      {loading && <CircleNotchIcon className="animate-spin" />}
      {children}
    </button>
  )
})

export function Tag({ className, children, active, ...rest }: ComponentProps<'span'> & { active?: boolean }) {
  return (
    <span
      className={cn(
        'eyebrow inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[10px] leading-none whitespace-nowrap',
        active ? 'border-[#3A3835] bg-[#262422] text-text-light' : 'border-[#2A2724] bg-[#1C1B19] text-[#BDB8AF]',
        className,
      )}
      {...rest}
    >
      {children}
    </span>
  )
}

export function VenueBadge({ venue, url, className }: { venue: Venue; url?: string; className?: string }) {
  const label = VENUE_LABEL[venue] ?? venue
  const dot = venue === 'kalshi' || venue === 'dflow' ? 'bg-[#6FB7A0]' : venue === 'phoenix' ? 'bg-[#D9775C]' : 'bg-[#7C8CF0]'
  const inner = (
    <>
      <span className={cn('size-1.5 rounded-full', dot)} />
      {label}
      {url && <ArrowUpRightIcon className="size-3 opacity-60" />}
    </>
  )
  if (url)
    return (
      <a href={url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} className={cn('eyebrow inline-flex items-center gap-1.5 text-[10px] text-text-dim transition-colors hover:text-text-light', className)}>
        {inner}
      </a>
    )
  return <span className={cn('eyebrow inline-flex items-center gap-1.5 text-[10px] text-text-dim', className)}>{inner}</span>
}

export function LiveDot({ className, label = 'LIVE' }: { className?: string; label?: string }) {
  return (
    <span className={cn('eyebrow inline-flex items-center gap-1.5 text-[10px] text-up', className)}>
      <span className="relative flex size-1.5">
        <span className="absolute inline-flex size-full animate-ping rounded-full bg-up opacity-60 motion-reduce:animate-none" />
        <span className="relative inline-flex size-1.5 rounded-full bg-up" />
      </span>
      {label}
    </span>
  )
}

export function useCountUp(value: number, duration = 0.9) {
  const reduce = useReducedMotion()
  const [v, setV] = useState(value)
  const prev = useRef<number | null>(null)
  useEffect(() => {
    const from = prev.current ?? value * 0.92
    prev.current = value
    if (reduce) {
      setV(value)
      return
    }
    const c = animate(from, value, { duration, ease: [0.16, 1, 0.3, 1], onUpdate: setV })
    return () => c.stop()
  }, [value, duration, reduce])
  return v
}

/** $128,486<dim>.07</dim> in the display serif. */
export const BigMoney = memo(function BigMoney({ value, className, decimalsClassName, animateIn = true }: { value: number; className?: string; decimalsClassName?: string; animateIn?: boolean }) {
  const n = useCountUp(value)
  const [whole, dec] = usdParts(animateIn ? n : value)
  return (
    <span className={cn('font-display tabular leading-none tracking-[-0.02em] text-text-light', className)}>
      {whole}
      <span className={cn('text-[#4A4844]', decimalsClassName)}>{dec}</span>
    </span>
  )
})

export function ProbBar({ value, className, tone = 'gold', animateKey }: { value: number; className?: string; tone?: 'gold' | 'down' | 'up' | 'dim'; animateKey?: string }) {
  const fill =
    tone === 'down'
      ? 'linear-gradient(90deg,#6E3426,#D9775C)'
      : tone === 'up'
        ? 'linear-gradient(90deg,#3E5A3B,#8FBF8A)'
        : tone === 'dim'
          ? 'linear-gradient(90deg,#3A3835,#6B6862)'
          : 'linear-gradient(90deg,#7A5230,#E3C79A)'
  return (
    <div className={cn('h-1 w-full overflow-hidden rounded-full bg-[#2C2C2C]', className)}>
      <motion.div
        key={animateKey}
        className="h-full rounded-full"
        style={{ background: fill }}
        initial={{ width: 0 }}
        animate={{ width: `${Math.max(1.5, Math.min(100, value * 100))}%` }}
        transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
      />
    </div>
  )
}

export function RiskMeter({ level, className }: { level: 0 | 1 | 2 | 3; className?: string }) {
  return (
    <div className={cn('flex items-center gap-1', className)} aria-label={`event risk ${level} of 3`}>
      {[1, 2, 3].map((i) => (
        <span key={i} className={cn('h-[3px] w-[22px] rounded-full', i <= level ? 'bg-gold-light' : 'bg-[#3A3835]')} />
      ))}
    </div>
  )
}

export function severityLevel(s?: Severity | null): 0 | 1 | 2 | 3 {
  return s === 'high' ? 3 : s === 'moderate' ? 2 : s === 'low' ? 1 : 0
}

export function Signed({ value, children, className, neutralBelow = 0 }: { value: number; children: ReactNode; className?: string; neutralBelow?: number }) {
  return <span className={cn('tabular', Math.abs(value) <= neutralBelow ? 'text-text-dim' : value < 0 ? 'text-down' : 'text-up', className)}>{children}</span>
}

export function Shimmer({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded-md bg-[#1F1E1C] motion-reduce:animate-none', className)} />
}

export function EmptyState({ icon, title, body, action, className }: { icon?: ReactNode; title: string; body?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-3 px-6 py-12 text-center', className)}>
      {icon && <div className="grid size-11 place-items-center rounded-lg bg-[#232120] text-gold-light">{icon}</div>}
      <div className="font-display text-2xl text-text-light">{title}</div>
      {body && <p className="max-w-sm text-sm text-text-dim">{body}</p>}
      {action}
    </div>
  )
}

export function Disclaimer({ className }: { className?: string }) {
  return (
    <p className={cn('text-[11.5px] leading-relaxed text-[#5E5B56]', className)}>
      Probabilities come from live prediction-market prices and can be wrong. Simulations are illustrative, not forecasts. Nothing in
      Sidereon is investment advice or an offer to buy or sell anything.
    </p>
  )
}

export function PageHeader({ eyebrow, title, sub, right }: { eyebrow: string; title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex flex-col gap-2">
        <Eyebrow>{eyebrow}</Eyebrow>
        <h1 className="font-display text-[32px] leading-[1.05] tracking-[-0.01em] text-text-light sm:text-[38px]">{title}</h1>
        {sub && <p className="max-w-2xl text-[14px] text-text-dim">{sub}</p>}
      </div>
      {right}
    </div>
  )
}

export function useNarrow(px = 640) {
  const [narrow, setNarrow] = useState(() => typeof window !== 'undefined' && window.matchMedia(`(max-width: ${px}px)`).matches)
  useEffect(() => {
    const m = window.matchMedia(`(max-width: ${px}px)`)
    const on = () => setNarrow(m.matches)
    m.addEventListener('change', on)
    return () => m.removeEventListener('change', on)
  }, [px])
  return narrow
}

export const fadeUp = {
  initial: { opacity: 0, y: 10 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: 0.45, ease: [0.16, 1, 0.3, 1] as const },
}
