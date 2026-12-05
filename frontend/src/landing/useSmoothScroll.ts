import { useEffect } from 'react'
import Lenis from 'lenis'
import { cancelFrame, frame, type FrameData } from 'motion/react'
import 'lenis/dist/lenis.css'

const NAV_OFFSET = 96
const CV_ALL = 'lp-cv-all'

let lenis: Lenis | null = null
let cvTimer = 0

// Lenis already subtracts scroll-margin-top (sections use scroll-mt-24); only pad elements without one.
function offsetFor(el: HTMLElement) {
  return parseFloat(getComputedStyle(el).scrollMarginTop) > 0 ? 0 : -NAV_OFFSET
}

/**
 * Offscreen sections use content-visibility:auto with estimated heights. For a jump, render them all for
 * a moment so the target offset is exact; afterwards each keeps its remembered real height.
 */
function withRealHeights(run: () => void) {
  const root = document.documentElement
  root.classList.add(CV_ALL)
  window.clearTimeout(cvTimer)
  void root.offsetHeight
  run()
  cvTimer = window.setTimeout(() => root.classList.remove(CV_ALL), 1600)
}

/** Scrolls to an element, through Lenis when it is active, clearing the sticky nav. */
export function smoothScrollTo(el: HTMLElement, { immediate = false } = {}) {
  withRealHeights(() => {
    if (lenis) {
      lenis.scrollTo(el, { offset: offsetFor(el), immediate })
      wake()
      return
    }
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    el.scrollIntoView({ behavior: immediate || reduce ? 'auto' : 'smooth', block: 'start' })
  })
}

/** Calls back with the element once it exists (below-the-fold sections mount after first paint). */
function whenPresent(id: string, cb: (el: HTMLElement) => void, timeout = 6000) {
  const now = document.getElementById(id)
  if (now) {
    cb(now)
    return () => {}
  }
  const mo = new MutationObserver(() => {
    const el = document.getElementById(id)
    if (!el) return
    stop()
    cb(el)
  })
  const t = window.setTimeout(() => stop(), timeout)
  const stop = () => {
    mo.disconnect()
    window.clearTimeout(t)
  }
  mo.observe(document.body, { childList: true, subtree: true })
  return stop
}

// Lenis runs inside motion's frame loop (one rAF loop for scroll and the scroll-linked transforms), but only while
// it has a smooth scroll to animate: an idle page schedules no frames at all. Lenis starts every smooth scroll
// through scrollTo() -> startRaf() (a no-op with autoRaf off), which is routed to wake() below; a wheel listener
// covers the same moment in case that internal ever changes.
const IDLE_FRAMES = 3
let running = false
let idle = 0
let primed = false

function tick({ timestamp }: FrameData) {
  running = false
  const l = lenis
  if (!l) return
  // first frame after a pause: one frame of elapsed time, not the whole pause (which would jump to the target)
  if (!primed) {
    l.time = timestamp - 1000 / 60
    primed = true
  }
  l.raf(timestamp)
  if (l.isScrolling === 'smooth') idle = 0
  else if (++idle >= IDLE_FRAMES) {
    primed = false
    return
  }
  running = true
  frame.update(tick)
}

function wake() {
  idle = 0
  if (running || !lenis) return
  running = true
  frame.update(tick)
}

function sleep() {
  if (running) cancelFrame(tick)
  running = false
  primed = false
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
        autoRaf: false,
      })
      ;(lenis as unknown as { startRaf: () => void }).startRaf = wake
      window.addEventListener('wheel', wake, { passive: true })
    }
    const stop = () => {
      window.removeEventListener('wheel', wake)
      sleep()
      lenis?.destroy()
      lenis = null
    }
    const onChange = () => (media.matches ? stop() : start())

    start()
    media.addEventListener('change', onChange)

    const id = window.location.hash.slice(1)
    let raf = 0
    const cancelWait = id
      ? whenPresent(id, (target) => {
          raf = requestAnimationFrame(() => smoothScrollTo(target, { immediate: true }))
        })
      : () => {}

    return () => {
      cancelWait()
      cancelAnimationFrame(raf)
      media.removeEventListener('change', onChange)
      stop()
    }
  }, [])
}
