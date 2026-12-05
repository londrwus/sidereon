import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import {
  animate,
  motion,
  useInView,
  useReducedMotion,
  type HTMLMotionProps,
} from 'motion/react'
import { ArrowRightIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { EASE } from './utils'

const VIEWPORT = { once: true, margin: '0px 0px -12% 0px' } as const

type RevealProps = HTMLMotionProps<'div'> & { delay?: number; y?: number }

/**
 * Block rise + fade when scrolled into view. Transform + opacity only: a blur on these large blocks
 * (whole windows, painting cards, live shader stages) costs a full-size filter pass every frame.
 */
export function Reveal({ delay = 0, y = 28, children, ...rest }: RevealProps) {
  return (
    <motion.div
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={VIEWPORT}
      transition={{ duration: 0.9, ease: EASE, delay }}
      {...rest}
    >
      {children}
    </motion.div>
  )
}

/** Container that staggers its <StaggerItem> children in. */
export function Stagger({
  children,
  className,
  gap = 0.12,
  delay = 0,
}: {
  children: ReactNode
  className?: string
  gap?: number
  delay?: number
}) {
  return (
    <motion.div
      className={className}
      initial="hidden"
      whileInView="show"
      viewport={VIEWPORT}
      variants={{ hidden: {}, show: { transition: { staggerChildren: gap, delayChildren: delay } } }}
    >
      {children}
    </motion.div>
  )
}

export function StaggerItem({ children, className, y = 40 }: { children: ReactNode; className?: string; y?: number }) {
  return (
    <motion.div
      className={className}
      variants={{
        hidden: { opacity: 0, y, scale: 0.98 },
        show: { opacity: 1, y: 0, scale: 1, transition: { duration: 0.9, ease: EASE } },
      }}
    >
      {children}
    </motion.div>
  )
}

/**
 * Headline that reveals word by word (rise, soft 3px de-blur, 55ms stagger). Use "\n" for line breaks.
 * The filter is dropped once a word lands, so no word keeps its own filter layer afterwards.
 */
export function TextReveal({
  text,
  as: Tag = 'h2',
  className,
  delay = 0,
  stagger = 0.055,
}: {
  text: string
  as?: 'h1' | 'h2' | 'h3' | 'p' | 'span'
  className?: string
  delay?: number
  stagger?: number
}) {
  const ref = useRef<HTMLElement>(null)
  const inView = useInView(ref, VIEWPORT)
  const lines = text.split('\n')
  let i = 0
  return (
    <Tag ref={ref as never} className={className} aria-label={text.replace(/\n/g, ' ')}>
      {lines.map((line, li) => (
        <span key={li} className="block" aria-hidden>
          {line.split(' ').map((word, wi) => {
            const idx = i++
            return (
              <span key={wi} className="inline-block overflow-hidden pb-[0.12em] align-bottom">
                <motion.span
                  className="inline-block"
                  initial={{ y: '0.6em', opacity: 0, filter: 'blur(3px)' }}
                  animate={inView ? { y: 0, opacity: 1, filter: 'blur(0px)', transitionEnd: { filter: 'none' } } : undefined}
                  transition={{ duration: 0.8, ease: EASE, delay: delay + idx * stagger }}
                >
                  {word}
                  {wi < line.split(' ').length - 1 ? ' ' : ''}
                </motion.span>
              </span>
            )
          })}
        </span>
      ))}
    </Tag>
  )
}

/** Number that counts up when visible. format() receives the animated value. */
export function CountUp({
  to,
  from = 0,
  duration = 0.9,
  format = (v) => Math.round(v).toLocaleString('en-US'),
  className,
}: {
  to: number
  from?: number
  duration?: number
  format?: (v: number) => string
  className?: string
}) {
  const ref = useRef<HTMLSpanElement>(null)
  const inView = useInView(ref, VIEWPORT)
  const reduce = useReducedMotion()
  const fmt = useRef(format)
  fmt.current = format
  // Frames write the span's text directly (no React render per frame); React only renders the start value.
  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (reduce) {
      el.textContent = fmt.current(to)
      return
    }
    if (!inView) return
    const c = animate(from, to, { duration, ease: EASE, onUpdate: (v) => void (el.textContent = fmt.current(v)) })
    return () => c.stop()
  }, [inView, to, from, duration, reduce])
  return (
    <span ref={ref} className={cn('tabular-nums', className)}>
      {format(reduce ? to : from)}
    </span>
  )
}

/**
 * Step index for looping scenes. Advances only while >= 40% visible; returns the last step when reduced motion is on.
 * durations[i] = ms to stay on step i.
 */
export function useSceneLoop(durations: number[]) {
  const ref = useRef<HTMLDivElement>(null)
  const inView = useInView(ref, { amount: 0.4 })
  const reduce = useReducedMotion()
  const [step, setStep] = useState(0)
  useEffect(() => {
    if (reduce || !inView) return
    const t = setTimeout(() => setStep((s) => (s + 1) % durations.length), durations[step])
    return () => clearTimeout(t)
  }, [step, inView, reduce, durations])
  return { ref, step: reduce ? durations.length - 1 : step, inView, setStep }
}

/** Card that lifts slightly on hover (no cursor glow). */
export function HoverCard({ children, className, ...rest }: HTMLMotionProps<'div'> & { glow?: string }) {
  return (
    <motion.div
      className={cn('relative isolate overflow-hidden', className)}
      whileHover={{ y: -4 }}
      transition={{ type: 'spring', stiffness: 260, damping: 26 }}
      {...rest}
    >
      {children as ReactNode}
    </motion.div>
  )
}

export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn('font-mono text-[11px] uppercase leading-[1.3] tracking-[0.13em] text-bronze', className)}>{children}</p>
}

export function Wordmark({ className, markSize = 28, tone = 'light' }: { className?: string; markSize?: number; tone?: 'light' | 'dark' }) {
  return (
    <span className={cn('inline-flex items-center gap-2.5', tone === 'light' ? 'text-text-light' : 'text-text-dark', className)}>
      <LogoMark size={markSize} />
      <span className="lp-serif text-[1em] font-semibold leading-none tracking-[-0.015em]">Sidereon</span>
    </span>
  )
}

/**
 * Buttons v3 (Pen RnJAy): compact solid buttons, radius 8, classes in src/index.css (.btn-*).
 * accent = one main CTA per view; primary = solid dark; secondary = flat light grey; secondary-dark = on dark surfaces.
 * Legacy names map: gold -> accent, dark -> primary, ghost -> secondary, ghost-dark -> secondary-dark.
 */
type Variant = 'accent' | 'primary' | 'secondary' | 'secondary-dark' | 'gold' | 'dark' | 'ghost' | 'ghost-dark'

const VARIANT_CLASS: Record<Variant, string> = {
  accent: 'btn-accent',
  gold: 'btn-accent',
  primary: 'btn-primary',
  dark: 'btn-primary',
  secondary: 'btn-secondary',
  ghost: 'btn-secondary',
  'secondary-dark': 'btn-secondary-dark',
  'ghost-dark': 'btn-secondary-dark',
}

type PillProps = {
  to: string
  variant?: Variant
  arrow?: boolean
  icon?: ReactNode
  size?: 'sm' | 'md' | 'lg'
  className?: string
  children: ReactNode
} & Omit<ComponentProps<'a'>, 'href'>

/** Link styled as a Buttons v3 button (name kept for older call sites). */
export function PillLink({ to, variant = 'primary', arrow = false, icon, size = 'lg', className, children, ...rest }: PillProps) {
  const cls = cn('btn', `btn-${size}`, VARIANT_CLASS[variant], 'group', className)
  const inner = (
    <>
      {icon && <span className="flex text-[16px] opacity-80">{icon}</span>}
      <span>{children}</span>
      {arrow && <ArrowRightIcon className="transition-transform duration-150 group-hover:translate-x-0.5" />}
    </>
  )
  if (/^(mailto:|https?:|#)/.test(to)) {
    return (
      <a href={to} className={cls} {...rest}>
        {inner}
      </a>
    )
  }
  return (
    <Link to={to} className={cls} {...rest}>
      {inner}
    </Link>
  )
}

export const Btn = PillLink
