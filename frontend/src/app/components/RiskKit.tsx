// Small v2 building blocks shared by the Risk, Ask and Hedges screens (Pen App v2: o0fIEm / Hfqdq / RvbSV).
import { useEffect, useRef, type ComponentProps, type ReactNode } from 'react'
import { animate, motion, useMotionValue, useReducedMotion, useTransform, type Variants } from 'motion/react'
import { useNavigate } from 'react-router-dom'
import { CircleNotchIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { usePortfolio } from '../store/portfolio'

export const EASE = [0.16, 1, 0.3, 1] as const

/** Container + item variants: children enter 60 ms apart. */
export const stagger: Variants = { hidden: {}, show: { transition: { staggerChildren: 0.06 } } }
export const rise: Variants = {
  hidden: { opacity: 0, y: 10 },
  show: { opacity: 1, y: 0, transition: { duration: 0.45, ease: EASE } },
}

export function Card({ className, children, ...rest }: ComponentProps<typeof motion.section>) {
  return (
    <motion.section variants={rise} className={cn('rounded-[14px] border border-[#2A2724] bg-[#161514]', className)} {...rest}>
      {children}
    </motion.section>
  )
}

export function Label({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn('font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase', className)}>{children}</div>
}

export function CardTitle({ title, sub, right, className }: { title: ReactNode; sub?: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex items-start justify-between gap-4', className)}>
      <div className="min-w-0 space-y-1">
        <h2 className="font-display text-[22px] leading-tight text-text-light">{title}</h2>
        {sub && <div className="text-[12.5px] text-[#8C8880]">{sub}</div>}
      </div>
      {right}
    </div>
  )
}

/**
 * Animated number: tweens from the previous value whenever `value` changes. Driven by a motion value that
 * writes the span's text directly, so a tween costs zero React renders per frame.
 */
export function Tween({ value, format, className, duration = 0.8 }: { value: number; format: (v: number) => string; className?: string; duration?: number }) {
  const reduce = useReducedMotion()
  const mv = useMotionValue(reduce ? value : value * 0.9)
  const fmt = useRef(format)
  fmt.current = format
  const text = useTransform(mv, (v) => fmt.current(v))
  useEffect(() => {
    if (reduce || mv.get() === value) {
      mv.jump(value)
      return
    }
    const c = animate(mv, value, { duration, ease: EASE })
    return () => c.stop()
  }, [value, duration, reduce, mv])
  return <motion.span className={cn('tabular', className)}>{text}</motion.span>
}

export function Kpi({ label, value, sub, tone = 'light', loading, className }: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: 'light' | 'gold' | 'down' | 'up' | 'dim'; loading?: boolean; className?: string }) {
  const color = { light: 'text-text-light', gold: 'text-gold-light', down: 'text-down', up: 'text-up', dim: 'text-[#8C8880]' }[tone]
  return (
    <Card className={cn('flex min-w-0 flex-col gap-2 p-4', className)}>
      <Label className="truncate">{label}</Label>
      {loading ? <Skel className="h-[30px] w-28" /> : <div className={cn('truncate font-display text-[30px] leading-none', color)}>{value}</div>}
      {sub && <div className="truncate text-[11.5px] text-[#8C8880]">{sub}</div>}
    </Card>
  )
}

export function Skel({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded-md bg-[#1F1D1B]', className)} />
}

/** Mono segmented control (30D / 90D / 1Y, 25% / 50% / 100%). Radius 8, never pills. */
export function Segmented<T extends string | number>({ value, options, onChange, label, className }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label?: string; className?: string }) {
  return (
    <div role="radiogroup" aria-label={label} className={cn('inline-flex items-center gap-1 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1', className)}>
      {label && <span className="px-2 font-mono text-[10px] tracking-[0.08em] text-[#6B6862] uppercase">{label}</span>}
      {options.map((o) => (
        <button
          key={String(o.value)}
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn('h-7 rounded-[7px] px-2.5 font-mono text-[11.5px] transition-colors', value === o.value ? 'bg-[#2A2826] text-text-light shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]' : 'text-[#8C8880] hover:text-text-light')}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <CircleNotchIcon className={cn('size-4 animate-spin', className)} />
}

/** Shown instead of a screen's analytics when there is nothing to analyse yet. */
export function NoPortfolio({ what, image = '/assets/objects/compass.webp' }: { what: string; image?: string }) {
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const navigate = useNavigate()
  return (
    <Card initial="hidden" animate="show" className="flex flex-col items-center gap-4 px-6 py-14 text-center">
      <img src={image} alt="" width={112} height={112} loading="lazy" decoding="async" className="h-28 w-auto object-contain drop-shadow-[0_18px_30px_rgba(0,0,0,0.5)]" />
      <div className="font-display text-[26px] text-text-light">Connect a portfolio first</div>
      <p className="max-w-md text-[13.5px] text-[#8C8880]">Sidereon needs to know what you hold to show {what}. It takes a minute, or explore with Maya’s demo portfolio.</p>
      <div className="mt-1 flex flex-wrap justify-center gap-2">
        <button className="btn btn-md btn-primary" disabled={demoLoading} onClick={() => void loadDemo()}>
          {demoLoading && <Spinner />} Load the demo portfolio
        </button>
        <button className="btn btn-md btn-secondary-dark" onClick={() => navigate('/app/connect')}>
          Connect an account
        </button>
      </div>
    </Card>
  )
}

/** Holdings gate: skeleton while the portfolio loads, the connect prompt when empty. */
export function usePortfolioGate() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  return { portfolio: p, loading: !p && (status === 'loading' || status === 'idle'), empty: !!p && !p.holdings.length, ready: !!p?.holdings.length }
}
