// Platform v4 header (Pen lxcHa): full width, 24 px sides, 56 px. Logo, 32 px gap, six tabs with icons (active =
// light text + bronze underline that slides); right: search (opens the command palette, Ctrl/⌘K), bell, wallet chip,
// avatar. Phones get a compact bar (logo, search, bell, avatar) and the bottom tab bar (MobileNav).
import { Link, NavLink, useLocation } from 'react-router-dom'
import { MagnifyingGlassIcon } from '@phosphor-icons/react'
import { Logo } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { prefetchRoute } from '../../routes'
import { useUi } from '../../store/ui'
import { NavInk } from '../../motion/Route'
import { useDeeplinkReturn } from '../useDeeplinkReturn'
import { AvatarMenu } from './AvatarMenu'
import { BellPopover, headerIconBtn } from './BellPopover'
import { DataSourceBadge } from './DataSourceBadge'
import { WalletChip } from './WalletChip'
import { MOBILE_NAV, NAV, isMac } from './nav'

function SearchButton() {
  const setPalette = useUi((s) => s.setPalette)
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button onClick={() => setPalette(true)} aria-label="Search" className={headerIconBtn}>
          <MagnifyingGlassIcon className="size-[17px]" />
        </button>
      </TooltipTrigger>
      <TooltipContent side="bottom" className="text-xs">
        Search or ask <span className="ml-1 font-mono text-[10px] opacity-70">{isMac ? '⌘K' : 'Ctrl K'}</span>
      </TooltipContent>
    </Tooltip>
  )
}

export function Header() {
  const { pathname } = useLocation()
  // Finishes a Phantom or Solflare deeplink round trip on whatever page the wallet returned to (mounted on every size).
  useDeeplinkReturn()
  return (
    <header className="sticky top-0 z-40 border-b border-[#2A2724] bg-[#0E0D0C]">
      <div className="mx-auto flex h-14 w-full max-w-[1440px] items-center gap-8 px-4 sm:px-6 lg:px-8">
        <Link to="/app" className="flex shrink-0 items-center text-[#F4F2EE]" aria-label="Sidereon home">
          <Logo size={22} markClassName="text-gold" className="text-[16.3px]" />
        </Link>
        <nav aria-label="Main" className="relative hidden h-14 items-stretch gap-0.5 md:flex">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={'end' in n ? n.end : false}
              onPointerEnter={() => prefetchRoute(n.to)}
              onFocus={() => prefetchRoute(n.to)}
              className={({ isActive }) =>
                cn('group flex items-center gap-2 px-2 text-[14px] font-medium transition-colors duration-200 lg:px-3', isActive ? 'text-[#F4F2EE]' : 'text-[#8C8880] hover:text-[#C9C3B9]')
              }
            >
              {({ isActive }) => (
                <>
                  <n.icon className={cn('hidden size-4 transition-colors duration-200 lg:block', isActive ? 'text-[#E3C79A]' : 'text-[#8C8880] group-hover:text-[#C9C3B9]')} />
                  {n.label}
                </>
              )}
            </NavLink>
          ))}
          <NavInk activeKey={pathname} inset={0} className="bg-[#C69A5B]!" />
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <DataSourceBadge className="mr-1 hidden xl:inline-flex" />
          <SearchButton />
          <BellPopover />
          <div className="hidden sm:flex md:hidden lg:flex"><WalletChip /></div>
          <AvatarMenu />
        </div>
      </div>
    </header>
  )
}

export function MobileNav() {
  const { pathname } = useLocation()
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 border-t border-[#2A2724] bg-[#0E0D0C] pb-[env(safe-area-inset-bottom)] md:hidden">
      <div className="relative grid grid-cols-5">
        {MOBILE_NAV.map((n) => (
          <NavLink
            key={n.to}
            to={n.to}
            end={'end' in n ? n.end : false}
            onPointerDown={() => prefetchRoute(n.to)}
            onFocus={() => prefetchRoute(n.to)}
            className={({ isActive }) => cn('m-press flex flex-col items-center gap-1 pt-2.5 pb-2 text-[10.5px]', isActive ? 'text-text-light' : 'text-text-dim')}
          >
            {({ isActive }) => (
              <>
                <n.icon
                  className={cn('size-[20px] transition-[translate,color] duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none', isActive && '-translate-y-px text-gold-light')}
                  weight={isActive ? 'fill' : 'regular'}
                />
                {n.label}
              </>
            )}
          </NavLink>
        ))}
        <NavInk activeKey={pathname} inset={24} className="top-0 bottom-auto" />
      </div>
    </nav>
  )
}
