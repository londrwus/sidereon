import { useEffect } from 'react'
import Lenis from 'lenis'
import 'lenis/dist/lenis.css'

const NAV_OFFSET = 96

let lenis: Lenis | null = null

// Lenis already subtracts scroll-margin-top (sections use scroll-mt-24); only pad elements without one.
function offsetFor(el: HTMLElement) {
  return parseFloat(getComputedStyle(el).scrollMarginTop) > 0 ? 0 : -NAV_OFFSET
}

/** Scrolls to an element, through Lenis when it is active, clearing the sticky nav. */
export function smoothScrollTo(el: HTMLElement, { immediate = false } = {}) {
  if (lenis) {
    lenis.scrollTo(el, { offset: offsetFor(el), immediate })
    return
  }
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  el.scrollIntoView({ behavior: immediate || reduce ? 'auto' : 'smooth', block: 'start' })
}

/** Light wheel smoothing for the landing page only; off for touch and reduced motion. */
export function useSmoothScroll() {
  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')

    const start = () => {
      if (lenis || media.matches) return
      lenis = new Lenis({
        lerp: 0.15,
        wheelMultiplier: 1,
        smoothWheel: true,
        syncTouch: false,
        autoRaf: true,
      })
    }
    const stop = () => {
      lenis?.destroy()
      lenis = null
    }
    const onChange = () => (media.matches ? stop() : start())

    start()
    media.addEventListener('change', onChange)

    const id = window.location.hash.slice(1)
    const target = id ? document.getElementById(id) : null
    if (target) requestAnimationFrame(() => smoothScrollTo(target, { immediate: true }))

    return () => {
      media.removeEventListener('change', onChange)
      stop()
    }
  }, [])
}
