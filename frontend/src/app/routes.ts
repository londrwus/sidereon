import { loader } from '@/lib/lazy'
import { hasKnownHoldings } from '@/lib/mirror'

// Screen chunk loaders, shared by the lazy() route elements and the hover/idle prefetchers so both hit one import().
// Each remembers its module once loaded, so a route element for an already-loaded screen renders without suspending.
export const screens = {
  onboarding: loader(() => import('./screens/Onboarding')),
  today: loader(() => import('./screens/Today')),
  portfolio: loader(() => import('./screens/Portfolio')),
  future: loader(() => import('./screens/Future')),
  protect: loader(() => import('./screens/Protect')),
  ask: loader(() => import('./screens/Ask')),
  explore: loader(() => import('./screens/Markets')),
  exploreDetail: loader(() => import('./screens/MarketDetail')),
  accounts: loader(() => import('./screens/Accounts')),
  developers: loader(() => import('./screens/Developers')),
  verify: loader(() => import('./screens/Verify')),
}

export const overlays = {
  palette: loader(() => import('./components/CommandPalette')),
  chat: loader(() => import('./components/Chat')),
  hedge: loader(() => import('./components/HedgeTicket')),
  attest: loader(() => import('./components/AttestDialog')),
  /** "Show me" on a rebalance step (useUi().rebalance) */
  rebalance: loader(() => import('./components/v3/RebalanceSheet')),
}

const loaded = new Set<() => Promise<unknown>>()
function warm(load: () => Promise<unknown>) {
  if (loaded.has(load)) return
  loaded.add(load)
  load().catch(() => loaded.delete(load))
}

/** The screen loader for an /app path (null for unknown paths). Old v2 paths load the screen they redirect to. */
export function loaderFor(pathname: string): (() => Promise<unknown>) | null {
  const p = pathname.replace(/\/+$/, '')
  if (p === '/app') return screens.today
  if (p === '/app/connect') return screens.onboarding
  if (p === '/app/portfolio') return screens.portfolio
  if (p === '/app/future' || p === '/app/risk') return screens.future
  if (p === '/app/protect' || p.startsWith('/app/protect/') || p === '/app/hedges') return screens.protect
  if (p === '/app/ask') return screens.ask
  if (p === '/app/explore' || p === '/app/markets' || p === '/app/signals') return screens.explore
  if (/^\/app\/(explore|markets|signals)\/./.test(p)) return screens.exploreDetail
  if (p === '/app/accounts') return screens.accounts
  if (p === '/app/developers') return screens.developers
  if (p === '/app/verify' || p.startsWith('/app/verify/')) return screens.verify
  return null
}

/**
 * Settles when the current /app path's screen module is in (or failed). main.tsx waits for it before the first
 * render, so the route element renders synchronously instead of suspending a second time behind AppRoot's own.
 */
export function screenReady(pathname: string): Promise<unknown> {
  const loads = [loaderFor(pathname)]
  // /app shows onboarding instead of Today when this browser has no holdings yet
  if (/^\/app\/?$/.test(pathname) && !hasKnownHoldings()) loads.push(screens.onboarding)
  return Promise.all(loads.map((load) => load?.().catch(() => undefined)))
}

/** Start downloading a route's chunk (nav hover/focus). */
export function prefetchRoute(pathname: string) {
  const load = loaderFor(pathname)
  if (load) warm(load)
}

/**
 * Chunk files per screen/overlay key, written into index.html by vite.config.ts (routePreload) in production builds.
 * `f` = file URLs, `k` = key -> indices into `f` (minus the shell and wallet chunks, which load on their own).
 */
type WarmManifest = { f: string[]; k: Record<string, number[]> }
const warmOrder: Array<[keyof typeof screens | keyof typeof overlays, () => Promise<unknown>]> = [
  ['today', screens.today],
  ['portfolio', screens.portfolio],
  ['future', screens.future],
  ['protect', screens.protect],
  ['ask', screens.ask],
  ['explore', screens.explore],
  ['palette', overlays.palette],
  ['chat', overlays.chat],
  ['exploreDetail', screens.exploreDetail],
  ['hedge', overlays.hedge],
  ['accounts', screens.accounts],
  ['developers', screens.developers],
]

type Conn = { saveData?: boolean; effectiveType?: string }
/** Data saver or a 2G/3G-class link: don't spend bandwidth on screens the user may never open. */
function constrainedNetwork() {
  const c = (navigator as Navigator & { connection?: Conn }).connection
  return !!c && (c.saveData === true || /(^|-)(2g|3g)$/.test(c.effectiveType ?? ''))
}

const prefetched = new Set<string>()
/** Already fetched (route modulepreload, an earlier import() or a hover prefetch): nothing to warm. */
const fetchedBefore = (href: string) => performance.getEntriesByName(new URL(href, location.href).href).length > 0
/** <link rel=prefetch>: lowest network priority, lands in the HTTP cache that the later import() reads. */
function prefetchFile(href: string): Promise<void> {
  if (prefetched.has(href)) return Promise.resolve()
  prefetched.add(href)
  return new Promise((resolve) => {
    const l = document.createElement('link')
    l.rel = 'prefetch'
    l.href = href
    // Same request mode as the module/style loads that will reuse it.
    l.crossOrigin = ''
    l.onload = l.onerror = () => resolve()
    document.head.appendChild(l)
    setTimeout(resolve, 8000)
  })
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
let warming = false

/**
 * After the first data has arrived (`ready`) and the window has loaded: prefetch the remaining screen and overlay
 * chunks one file at a time, ~300 ms apart, at prefetch priority. Skipped on data saver / slow links; hover and
 * focus prefetch (prefetchRoute) still covers the next click there.
 */
export function warmAfterFirstData(ready: Promise<unknown>) {
  if (warming || typeof window === 'undefined') return
  warming = true
  const loaded = new Promise<void>((r) => (document.readyState === 'complete' ? r() : window.addEventListener('load', () => r(), { once: true })))
  void Promise.all([ready, loaded]).then(async () => {
    if (constrainedNetwork()) return
    const m = (window as Window & { __sdrnWarm?: WarmManifest }).__sdrnWarm
    if (!m) {
      // Dev server (no manifest): plain sequential imports, still one at a time.
      if (!import.meta.env.DEV) return
      for (const [, load] of warmOrder) {
        await sleep(300)
        await load().catch(() => undefined)
      }
      return
    }
    for (const [key] of warmOrder) {
      for (const i of m.k[key] ?? []) {
        const href = m.f[i]
        if (!href || prefetched.has(href) || fetchedBefore(href)) continue
        await sleep(300)
        if (constrainedNetwork()) return
        await prefetchFile(href)
      }
    }
  })
}
