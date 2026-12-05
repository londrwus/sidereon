// Motion tokens for the platform (Pen: "App motion v1"). Mirrored as CSS variables in motion.css.
import type { CSSProperties } from 'react'

/** Ease-out-expo. Every platform animation uses it unless it is a linear loop. */
export const EASE = [0.16, 1, 0.3, 1] as const
export const EASE_CSS = 'cubic-bezier(0.16, 1, 0.3, 1)'

/** Durations in seconds (motion). Multiply by 1000 for WAAPI / CSS. */
export const DUR = {
  /** press, tint, nav ink, close */
  fast: 0.16,
  /** route change */
  route: 0.22,
  /** hover, dialogs, crossfades */
  ui: 0.24,
  /** drawers / sheets */
  sheet: 0.32,
  /** screen + card entrance */
  enter: 0.48,
  /** numbers, chart draw-in */
  data: 0.9,
  /** live-change tint */
  flash: 0.6,
} as const

/** Seconds between staggered items, and how many items get their own step (the rest arrive with the last one). */
export const STAGGER = 0.04
export const STAGGER_CAP = 10
/** Items in a big CSS-animated list (Markets grid) that get .m-enter at all; the rest render static. */
export const CSS_ENTER_CAP = 12

/** Delay (s) for item i of a stagger: capped so long lists never wait. */
export function staggerDelay(i: number, step = STAGGER, cap = STAGGER_CAP) {
  return Math.min(Math.max(0, i), cap) * step
}

/** 'm-enter' for the first `cap` items of a big list, '' for the rest (they render static). */
export function enterCls(i: number, cap = CSS_ENTER_CAP) {
  return i < cap ? 'm-enter' : ''
}

/** Inline style that feeds the item index to the CSS stagger (.m-enter, .m-grow-x/y). */
export function iVar(i: number, style?: CSSProperties): CSSProperties {
  return { ...style, ['--i' as string]: i } as CSSProperties
}

/** One-shot fade + rise, for motion components that cannot use <Enter>. Spread: <motion.div {...riseIn} />. */
export const riseIn = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  transition: { duration: DUR.enter, ease: EASE },
} as const

/** Dialog / popover / palette panel (motion components inside AnimatePresence). */
export const popMotion = {
  initial: { opacity: 0, scale: 0.97 },
  animate: { opacity: 1, scale: 1, transition: { duration: DUR.ui, ease: EASE } },
  exit: { opacity: 0, scale: 0.98, transition: { duration: DUR.fast, ease: [0.4, 0, 1, 1] } },
} as const

/** Drawer sliding in from an edge (motion components inside AnimatePresence). Moves on one axis only. */
export function sheetMotion(side: 'right' | 'left' | 'bottom' | 'top' = 'right') {
  const off = side === 'right' ? { x: '100%' } : side === 'left' ? { x: '-100%' } : side === 'bottom' ? { y: '100%' } : { y: '-100%' }
  return {
    initial: off,
    animate: { x: 0, y: 0, transition: { duration: DUR.sheet, ease: EASE } },
    exit: { ...off, transition: { duration: 0.2, ease: [0.4, 0, 1, 1] } },
  } as const
}
