// Loops (Pen "App motion v1", rows 09 and 11): the only continuous motion in the platform. CSS only (composited
// rotate / scale / opacity), mounted only while needed, and paused offscreen or when the tab is hidden.
import { useEffect, useRef, type CSSProperties, type RefObject } from 'react'
import { cn } from '@/lib/utils'

/** Adds .is-paused to `ref` while it is offscreen or the tab is hidden (pauses .m-tape / .m-live-dot / .m-orbit). */
export function usePauseOffscreen(ref: RefObject<Element | null>) {
  useEffect(() => {
    const el = ref.current
    if (!el) return
    let onscreen = true
    const apply = () => el.classList.toggle('is-paused', !onscreen || document.hidden)
    const io = typeof IntersectionObserver !== 'undefined' ? new IntersectionObserver(([e]) => ((onscreen = e.isIntersecting), apply())) : null
    io?.observe(el)
    document.addEventListener('visibilitychange', apply)
    return () => {
      io?.disconnect()
      document.removeEventListener('visibilitychange', apply)
    }
  }, [ref])
}

/**
 * Astrolabe loading mark: a ring with two counter-rotating bodies. Replaces CircleNotch spinners.
 * Colour = currentColor (default gold). Size = `size` (px number or CSS length; default 1em like an icon).
 * Mount it only while loading.
 */
export function Orbit({ size = '1em', className, label = 'Loading', style }: { size?: number | string; className?: string; label?: string; style?: CSSProperties }) {
  return (
    <span role="status" aria-label={label} className={cn('m-orbit text-gold', className)} style={{ width: size, height: size, ...style }}>
      <svg viewBox="0 0 24 24" aria-hidden>
        <circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" strokeOpacity="0.4" strokeWidth="1.5" />
        <circle cx="12" cy="12" r="5.5" fill="none" stroke="currentColor" strokeOpacity="0.25" strokeWidth="1.2" />
        <circle cx="12" cy="12" r="1.7" fill="currentColor" />
      </svg>
      <svg className="m-orbit-arm" viewBox="0 0 24 24" aria-hidden>
        <circle cx="12" cy="2" r="2.4" fill="currentColor" />
      </svg>
      <svg className="m-orbit-arm-2" viewBox="0 0 24 24" aria-hidden>
        <circle cx="12" cy="6.5" r="1.6" fill="currentColor" fillOpacity="0.75" />
      </svg>
    </span>
  )
}

/** LIVE dot + label. The ring pulses every 2 s (CSS), paused offscreen / on a hidden tab; static under reduced motion. */
export function LivePulse({ label = 'LIVE', className, dotClassName }: { label?: string | null; className?: string; dotClassName?: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  usePauseOffscreen(ref)
  return (
    <span ref={ref} className={cn('eyebrow inline-flex items-center gap-1.5 text-[10px] text-up', className)}>
      <span className={cn('m-live-dot', dotClassName)} aria-hidden />
      {label}
    </span>
  )
}
