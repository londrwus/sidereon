import { loader } from '@/lib/lazy'

// Route root chunks. Kept out of App.tsx so that file only exports components (React fast refresh).
export const loadLanding = loader(() => import('@/landing/LandingPage'))
export const loadApp = loader(() => import('@/app/AppRoot'))

export const isAppPath = (p: string) => /^\/app(\/|$)/.test(p)

/**
 * Resolves once the code for `pathname` is in: the route root, and on /app also the current screen. main.tsx awaits
 * it before the first render so neither level suspends (each Suspense reveal is throttled by React for ~300 ms).
 */
export function routeReady(pathname: string): Promise<unknown> {
  const ready = isAppPath(pathname)
    ? Promise.all([loadApp(), import('@/app/routes').then((m) => m.screenReady(pathname))])
    : loadLanding()
  return ready.catch(() => undefined)
}
