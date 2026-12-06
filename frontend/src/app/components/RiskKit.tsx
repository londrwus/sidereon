// Small v2 building blocks shared by the Risk, Ask and Hedges screens (Pen App v2: o0fIEm / Hfqdq / RvbSV).
import { useEffect, useId, useLayoutEffect, useRef, type ComponentProps, type CSSProperties, type ReactNode } from 'react'
import { animate, motion, useMotionValue, useReducedMotion, useTransform, type Variants } from 'motion/react'
import { useNavigate } from 'react-router-dom'
import { cn } from '@/lib/utils'
import { DUR, EASE, Orbit, Reveal, STAGGER, useFlash } from '../motion'
import { usePortfolio } from '../store/portfolio'
import { ConnectorLogo, PROVIDER_NAME } from './connectorMeta'

export { EASE }

/** Container + item variants: children enter 40 ms apart (Pen "App motion v1", row 02). */
export const stagger: Variants = { hidden: {}, show: { transition: { staggerChildren: STAGGER } } }
export const rise: Variants = {
  hidden: { opacity: 0, y: 12 },
  show: { opacity: 1, y: 0, transition: { duration: DUR.enter, ease: EASE } },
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

const lastShown = new Map<string, number>()

/**
 * Animated number: counts in on mount, then tweens to every new `value`. A motion value writes the span's text
 * directly, so a tween costs zero React renders per frame. `duration={0}` = follow instantly (slider drags).
 */
export function Tween({
  value,
  format,
  className,
  duration = 0.8,
  enter,
  delay = 0,
  flash = false,
  memoryKey,
}: {
  value: number
  format: (v: number) => string
  className?: string
  /** seconds for changes after mount; 0 = jump */
  duration?: number
  /** seconds for the count-in on mount (default: `duration`, at least 0.6) */
  enter?: number
  /** seconds; staggers sibling tweens so they don't all write text in the same frames */
  delay?: number
  /** 600 ms up/down tint on live changes after mount */
  flash?: boolean
  /** remember the last shown value: a revisit counts from it (or not at all when unchanged) */
  memoryKey?: string
}) {
  const reduce = useReducedMotion()
  const ref = useRef<HTMLSpanElement>(null)
  const remembered = memoryKey !== undefined ? lastShown.get(memoryKey) : undefined
  const mv = useMotionValue(reduce || !Number.isFinite(value) ? value : (remembered ?? value * 0.92))
  const mounted = useRef(false)
  const fmt = useRef(format)
  useLayoutEffect(() => {
    fmt.current = format
  })
  const text = useTransform(mv, (v) => fmt.current(v))
  useEffect(() => {
    const first = !mounted.current
    mounted.current = true
    if (memoryKey !== undefined) lastShown.set(memoryKey, value)
    const d = first ? (enter ?? Math.max(0.6, duration)) : duration
    if (reduce || !Number.isFinite(value) || mv.get() === value || d <= 0) {
      mv.jump(value)
      return
    }
    const c = animate(mv, value, { duration: Math.min(d, DUR.data), delay: first ? delay : 0, ease: EASE })
    return () => c.stop()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, reduce, mv, memoryKey])
  useFlash(ref, value, flash)
  return (
    <motion.span ref={ref} className={cn('tabular', className)}>
      {text}
    </motion.span>
  )
}

export function Kpi({ label, value, sub, tone = 'light', loading, className }: { label: ReactNode; value: ReactNode; sub?: ReactNode; tone?: 'light' | 'gold' | 'down' | 'up' | 'dim'; loading?: boolean; className?: string }) {
  const color = { light: 'text-text-light', gold: 'text-gold-light', down: 'text-down', up: 'text-up', dim: 'text-[#8C8880]' }[tone]
  return (
    <Card className={cn('flex min-w-0 flex-col gap-2 p-4', className)}>
      <Label className="truncate">{label}</Label>
      <Reveal ready={!loading} skeleton={<Skel className="h-[30px] w-28" />}>
        <div className={cn('truncate font-display text-[30px] leading-none transition-colors duration-[240ms]', color)}>{value}</div>
      </Reveal>
      {sub && <div className="truncate text-[11.5px] text-[#8C8880]">{sub}</div>}
    </Card>
  )
}

/** Static skeleton block (no pulse loop); content crossfades in over it with <Reveal>. */
export function Skel({ className, style }: { className?: string; style?: CSSProperties }) {
  return <div className={cn('rounded-md bg-[#1F1D1B]', className)} style={style} />
}

/**
 * The active segment's background in a small tab bar / segmented control: one shared-layout element per group that
 * slides (transform only) to the selected option. Render it inside the selected `relative` option of an `isolate`
 * container; the label paints above it.
 */
export function SegIndicator({ group, className, radius = 7 }: { group: string; className?: string; radius?: number }) {
  return (
    <motion.span
      layoutId={group}
      aria-hidden
      className={cn('absolute inset-0 -z-10 bg-[#2A2826] shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]', className)}
      style={{ borderRadius: radius }}
      transition={{ duration: DUR.ui, ease: EASE }}
    />
  )
}

/** A stable layoutId for one SegIndicator group. */
export const useSegGroup = () => `seg-${useId()}`

/** Mono segmented control (30D / 90D / 1Y, 25% / 50% / 100%). Radius 8, never pills. */
export function Segmented<T extends string | number>({ value, options, onChange, label, className }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label?: string; className?: string }) {
  const group = useSegGroup()
  return (
    <div role="radiogroup" aria-label={label} className={cn('isolate inline-flex items-center gap-1 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1', className)}>
      {label && <span className="px-2 font-mono text-[10px] tracking-[0.08em] text-[#6B6862] uppercase">{label}</span>}
      {options.map((o) => (
        <button
          key={String(o.value)}
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn('relative h-7 rounded-[7px] px-2.5 font-mono text-[11.5px] transition-colors', value === o.value ? 'text-text-light' : 'text-[#8C8880] hover:text-text-light')}
        >
          {value === o.value && <SegIndicator group={group} />}
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** Loading mark (the astrolabe Orbit). Mount it only while loading. `size` in px or a CSS length (default 1em). */
export function Spinner({ className, size, label }: { className?: string; size?: number | string; label?: string }) {
  return <Orbit size={size} label={label} className={className} />
}

const CONNECT_LOGOS = ['trading212', 'ibkr', 'coinbase', 'binance', 'phantom', 'polymarket', 'bitcoin', 'kraken']

/** Shown instead of a screen's analytics when there is nothing to analyse yet. */
export function NoPortfolio({ what, image = '/assets/objects/compass.webp' }: { what: string; image?: string }) {
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const navigate = useNavigate()
  return (
    <Card initial="hidden" animate="show" className="flex flex-col items-center gap-4 px-6 py-14 text-center">
      <img src={image} alt="" width={112} height={112} loading="lazy" decoding="async" className="h-28 w-auto object-contain drop-shadow-[0_18px_30px_rgba(0,0,0,0.5)]" />
      <div className="font-display text-[26px] text-text-light">Connect a portfolio first</div>
      <div className="flex items-center" aria-label="Brokers, exchanges and wallets you can connect">
        {CONNECT_LOGOS.map((id, i) => (
          <span key={id} className="rounded-full ring-2 ring-[#161514]" style={{ marginLeft: i ? -8 : 0, zIndex: CONNECT_LOGOS.length - i }}>
            <ConnectorLogo id={id} label={PROVIDER_NAME[id]} size={30} className="rounded-full" />
          </span>
        ))}
        <span className="ml-2 font-mono text-[11px] text-[#8C8880]">+6</span>
      </div>
      <div className="font-mono text-[10.5px] tracking-[0.08em] text-[#8C8880] uppercase">
        Read-only · 1 minute · to see {what}
      </div>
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
