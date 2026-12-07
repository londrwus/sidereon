import { Outlet, useLocation } from 'react-router-dom'
import { cn } from '@/lib/utils'
import { useNarrow } from './kit'
import { TickerTape } from './v2/TickerTape'
import { Header, MobileNav } from './shell/Header'
import { DataSourceBadge } from './shell/DataSourceBadge'

export { NAV, isMac } from './shell/nav'
export { DataSourceBadge }

/** `enter`: the app fades in over the splash it replaces (Gate sets it once a splash was on screen). */
export function Shell({ enter = false }: { enter?: boolean }) {
  const { pathname } = useLocation()
  // Mounted only at md+ (not just CSS-hidden): on phones it would still poll, fetch thumbnails and animate.
  const desktop = !useNarrow(767)
  const tape = desktop && !/^\/app\/(ask|developers|accounts)/.test(pathname)
  return (
    <div className={cn('min-h-dvh bg-[#0E0D0C] pb-20 md:pb-0', enter && 'm-fade-in')} style={enter ? { animationDuration: '360ms' } : undefined}>
      <Header />
      {tape && <TickerTape className="hidden md:block" />}
      <div className="flex justify-center pt-3 sm:hidden">
        <DataSourceBadge />
      </div>
      <main className="mx-auto w-full max-w-[1440px] px-4 pt-5 pb-24 sm:px-6 md:pb-28 lg:px-8 lg:pt-8">
        <Outlet />
      </main>
      <MobileNav />
    </div>
  )
}
