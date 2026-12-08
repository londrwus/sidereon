// Route change (Pen "App motion v1", row 01). The new screen replaces the old one at once (no double DOM, no
// AnimatePresence mode="wait", no remount) and rises 8px while fading in over 220 ms. First paint is never animated.
import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { useLocation, useNavigationType } from 'react-router-dom'
import { useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { EASE_CSS } from './tokens'

/** `routeKey` (default: the pathname) decides what counts as a new screen: sheets with their own path pass the base. */
export function RouteTransition({ children, className, routeKey }: { children: ReactNode; className?: string; routeKey?: string }) {
  const location = useLocation()
  const navType = useNavigationType()
  const pathname = routeKey ?? location.pathname
  const ref = useRef<HTMLDivElement>(null)
  const prev = useRef(pathname)
  const mounted = useRef(false)
  const reduce = useReducedMotion()
  useLayoutEffect(() => {
    const first = !mounted.current
    mounted.current = true
    if (!first && prev.current === pathname) return
    prev.current = pathname
    // A new screen opens at its top (Back/Forward keep the browser's restored position; #anchors scroll themselves).
    // Also on mount: arriving from a page outside this shell (e.g. Connect, scrolled down) must not keep its offset.
    if (navType !== 'POP' && !location.hash) window.scrollTo(0, 0)
    if (first) return
    const el = ref.current
    if (reduce || !el || typeof el.animate !== 'function') return
    const a = el.animate([{ opacity: 0, transform: 'translate3d(0, 8px, 0)' }, { opacity: 1, transform: 'none' }], { duration: 220, easing: EASE_CSS })
    return () => a.cancel()
  }, [pathname, reduce, navType, location.hash])
  return (
    <div ref={ref} className={cn(className)}>
      {children}
    </div>
  )
}

/**
 * Sliding underline for a tab bar. Put it inside the (position: relative) nav that holds the links; it follows the
 * element matching `selector` (NavLink sets aria-current="page") with a 240 ms transform, and re-measures on
 * `activeKey` change (pass the pathname) and on resize. Drop the links' own static underline when using it.
 */
export function NavInk({ activeKey, selector = '[aria-current="page"]', inset = 8, className }: { activeKey: unknown; selector?: string; inset?: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const ink = ref.current
    const host = ink?.parentElement
    if (!ink || !host) return
    const place = () => {
      const el = host.querySelector<HTMLElement>(selector)
      if (!el) {
        ink.style.opacity = '0'
        return
      }
      const w = Math.max(0, el.offsetWidth - inset * 2)
      ink.style.transform = `translate3d(${el.offsetLeft + inset}px, 0, 0) scaleX(${w / 100})`
      ink.style.opacity = '1'
    }
    place()
    // Transitions switch on after the first placement, so the ink never slides in from x=0 on load.
    let raf = 0
    if (ink.dataset.ready !== 'true') raf = requestAnimationFrame(() => (ink.dataset.ready = 'true'))
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(place) : null
    ro?.observe(host)
    return () => {
      cancelAnimationFrame(raf)
      ro?.disconnect()
    }
  }, [activeKey, selector, inset])
  return <span ref={ref} aria-hidden className={cn('m-nav-ink', className)} style={{ opacity: 0 }} />
}
