import { Suspense, useEffect } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { lazyFrom } from '@/lib/lazy'
import { isAppPath, loadApp, loadLanding } from './routeLoaders'

const LandingPage = lazyFrom(loadLanding, (m) => m.default)
const AppRoot = lazyFrom(loadApp, (m) => m.default)

// On /app, start /health + /portfolio as soon as the (small) api chunk is in, instead of after the AppRoot chunk
// graph has downloaded and evaluated. prefetchBoot() is idempotent and AppRoot's boot() reuses its request.
if (typeof window !== 'undefined' && isAppPath(window.location.pathname)) {
  void import('@/lib/api').then((m) => m.prefetchBoot()).catch(() => undefined)
  void loadApp().catch(() => undefined)
}

/**
 * Starts loading the other route's code as soon as a link to it is hovered, focused or touched,
 * so the click (usually 100-300 ms later) finds the chunks already in flight. The current route's
 * own chunks are modulepreloaded from index.html (vite.config.ts routePreload).
 */
function usePrefetchRoutes() {
  useEffect(() => {
    const done = new Set<string>()
    const onIntent = (e: Event) => {
      const a = (e.target as Element | null)?.closest?.('a[href]')
      if (!a) return
      const url = new URL((a as HTMLAnchorElement).href, location.href)
      if (url.origin !== location.origin) return
      const key = url.pathname === '/app' || url.pathname.startsWith('/app/') ? 'app' : url.pathname === '/' ? 'landing' : null
      if (!key || done.has(key)) return
      done.add(key)
      void (key === 'app' ? loadApp() : loadLanding()).catch(() => done.delete(key))
    }
    const opts = { passive: true, capture: true } as const
    document.addEventListener('pointerover', onIntent, opts)
    document.addEventListener('focusin', onIntent, opts)
    document.addEventListener('touchstart', onIntent, opts)
    return () => {
      document.removeEventListener('pointerover', onIntent, opts)
      document.removeEventListener('focusin', onIntent, opts)
      document.removeEventListener('touchstart', onIntent, opts)
    }
  }, [])
}

export default function App() {
  usePrefetchRoutes()
  return (
    <BrowserRouter>
      <Suspense fallback={<div className="min-h-screen bg-ink" />}>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/app/*" element={<AppRoot />} />
          <Route path="*" element={<LandingPage />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
