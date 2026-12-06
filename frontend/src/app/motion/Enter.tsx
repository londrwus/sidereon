// One-shot entrances (Pen "App motion v1", rows 02 and 07). transform + opacity only; they play on mount and never
// again for the same element, so background refreshes (same keys) don't replay them.
import { createContext, useContext, useEffect, useState, type ComponentProps, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { isBooting } from '../bootProgress'
import { DUR, EASE, STAGGER, STAGGER_CAP } from './tokens'

const played = new Set<string>()

/**
 * True while this component instance is the first mount of `key` in this session (stable for its lifetime).
 * Use it to play an entrance on the first visit to a screen only. No key: always true.
 */
export function useFirstVisit(key?: string) {
  const [first] = useState(() => !key || !played.has(key))
  useEffect(() => {
    if (key && !isBooting()) played.add(key)
  }, [key])
  return first
}

type Tag = 'div' | 'section' | 'article' | 'header' | 'li' | 'ul' | 'span' | 'aside' | 'nav'

type EnterProps = Omit<ComponentProps<typeof motion.div>, 'initial' | 'animate' | 'transition'> & {
  as?: Tag
  /** seconds */
  delay?: number
  /** rise distance in px (default 12) */
  y?: number
  /** seconds (default DUR.enter = 0.48) */
  duration?: number
  /** play only on the first mount of this key in the session (e.g. 'home-hero') */
  once?: string
  children?: ReactNode
}

/** A single element that fades and rises in once on mount. */
export function Enter({ as = 'div', delay = 0, y = 12, duration = DUR.enter, once, children, ...rest }: EnterProps) {
  const first = useFirstVisit(once)
  const reduced = useReducedMotion()
  const C = motion[as] as typeof motion.div
  return (
    <C initial={first && !reduced ? { opacity: 0, y } : false} animate={{ opacity: 1, y: 0 }} transition={{ duration, delay, ease: EASE }} {...rest}>
      {children}
    </C>
  )
}

type StaggerCtx = { animate: boolean; delay: number; step: number; cap: number; y: number; t0: number }
const Ctx = createContext<StaggerCtx | null>(null)

/** Items mounting later than this after their <Stagger> (load-more, refresh) render static. */
const LATE_MS = 700

type StaggerProps = ComponentProps<'div'> & {
  as?: Tag
  /** seconds from mount before item 0 (absolute, not added to an outer Stagger's delay) */
  delay?: number
  /** seconds between items (default 0.04) */
  step?: number
  /** items past this index arrive with the last stepped one (default 10) */
  cap?: number
  /** rise distance in px for items (default 12) */
  y?: number
  /** play only on the first mount of this key in the session */
  once?: string
}

/**
 * A plain (non-motion) container that orders its <StaggerItem i={n}> children. Nesting is fine: an inner Stagger
 * with a `delay` continues the choreography (header -> KPI row -> cards).
 */
export function Stagger({ as = 'div', delay = 0, step = STAGGER, cap = STAGGER_CAP, y = 12, once, children, ...rest }: StaggerProps) {
  const first = useFirstVisit(once)
  const [t0] = useState(() => performance.now())
  const parent = useContext(Ctx)
  const value: StaggerCtx = { animate: first && (parent?.animate ?? true), delay, step, cap, y, t0 }
  const C = as as 'div'
  return (
    <Ctx.Provider value={value}>
      <C {...rest}>{children}</C>
    </Ctx.Provider>
  )
}

type ItemProps = Omit<ComponentProps<typeof motion.div>, 'initial' | 'animate' | 'transition'> & {
  as?: Tag
  /** position in the stagger (0-based). Required for a stable order; indexes past `cap` share the last step. */
  i: number
  children?: ReactNode
}

/** One staggered child: fade + rise once, delay = Stagger.delay + min(i, cap) * step. Works without a Stagger too. */
export function StaggerItem({ as = 'div', i, children, ...rest }: ItemProps) {
  const ctx = useContext(Ctx)
  const reduced = useReducedMotion()
  const [play] = useState(() => !reduced && (ctx ? ctx.animate && performance.now() - ctx.t0 < LATE_MS : true))
  const step = ctx?.step ?? STAGGER
  const cap = ctx?.cap ?? STAGGER_CAP
  const C = motion[as] as typeof motion.div
  return (
    <C
      initial={play ? { opacity: 0, y: ctx?.y ?? 12 } : false}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: DUR.enter, ease: EASE, delay: (ctx?.delay ?? 0) + Math.min(Math.max(0, i), cap) * step }}
      {...rest}
    >
      {children}
    </C>
  )
}
