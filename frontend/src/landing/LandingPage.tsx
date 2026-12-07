import { lazy, startTransition, Suspense, useEffect, useState } from 'react'
import { MotionConfig } from 'motion/react'
import './landing.css'
import { useSmoothScroll } from './useSmoothScroll'
import { Ticker } from './sections/Ticker'
import { Nav } from './sections/Nav'
import { Hero } from './sections/Hero'
import { Sources } from './sections/Sources'

const loadBelow = () => import('./BelowFold')
const BelowFoldMain = lazy(() => loadBelow().then((m) => ({ default: m.BelowFoldMain })))
const BelowFoldFooter = lazy(() => loadBelow().then((m) => ({ default: m.BelowFoldFooter })))

type IdleWindow = Window & {
  requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number
  cancelIdleCallback?: (id: number) => void
}

/**
 * The first screen (ticker, nav, hero, sources) renders on its own; the rest of the page is fetched in
 * parallel and mounted in a time-sliced transition once the hero has painted, so the initial commit stays small.
 * With a #hash in the URL the rest mounts at once so the jump target exists.
 */
function useBelowFold() {
  const [ready, setReady] = useState(() => typeof window !== 'undefined' && window.location.hash.length > 1)
  useEffect(() => {
    if (ready) return
    void loadBelow()
    const w = window as IdleWindow
    const show = () => startTransition(() => setReady(true))
    if (w.requestIdleCallback) {
      const id = w.requestIdleCallback(show, { timeout: 600 })
      return () => w.cancelIdleCallback?.(id)
    }
    const id = window.setTimeout(show, 200)
    return () => window.clearTimeout(id)
  }, [ready])
  return ready
}

export default function LandingPage() {
  useSmoothScroll()
  const below = useBelowFold()

  useEffect(() => {
    document.title = 'Sidereon — Know what’s coming for your money'
  }, [])

  return (
    <MotionConfig reducedMotion="user">
      <div className="landing min-h-screen overflow-x-clip bg-paper text-text-dark">
        <a
          href="#main"
          className="sr-only z-[60] rounded-lg bg-ink px-4 py-2 text-sm text-text-light focus:not-sr-only focus:fixed focus:top-4 focus:left-4"
        >
          Skip to content
        </a>
        <Ticker />
        <Nav />
        <main id="main">
          <Hero />
          <Sources />
          <Suspense fallback={<div className="min-h-screen bg-paper" />}>{below ? <BelowFoldMain /> : <div className="min-h-screen bg-paper" />}</Suspense>
        </main>
        {below && (
          <Suspense fallback={null}>
            <BelowFoldFooter />
          </Suspense>
        )}
      </div>
    </MotionConfig>
  )
}
