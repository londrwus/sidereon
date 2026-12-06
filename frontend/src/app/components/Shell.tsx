import { useEffect, useRef, useState } from 'react'
import { NavLink, Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  ArrowRightIcon,
  BellIcon,
  BriefcaseIcon,
  ChartLineUpIcon,
  CheckIcon,
  CodeIcon,
  CompassIcon,
  HouseIcon,
  MagnifyingGlassIcon,
  PlusIcon,
  ShieldCheckIcon,
  SparkleIcon,
  UploadSimpleIcon,
  UserIcon,
} from '@phosphor-icons/react'
import { Logo } from '@/components/brand/Logo'
import { useBackend, whenApiQuiet } from '@/lib/api'
import { num } from '@/lib/format'
import { cn } from '@/lib/utils'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { followNotification, PERSONAS, useUi } from '../store/ui'
import { personaName, usePortfolio } from '../store/portfolio'
import { unreadCount, useAutopilot } from '../store/plan'
import { WalletButton } from './WalletButton'
import { useNarrow } from './kit'
import { prefetchRoute } from '../routes'
import { TickerTape, useLiveCount } from './v2/TickerTape'
import { NavInk } from '../motion/Route'
import { LivePulse } from '../motion/Loader'
import { useFlash } from '../motion/Ticker'
import { NotificationList } from './v3/Notifications'
import { SolflareAlertsRow } from './SolflareAlerts'

/** Platform v3 navigation (docs/PLATFORM_V3.md): the portfolio's future first, markets last under Explore. */
export const NAV = [
  { to: '/app', label: 'Today', icon: HouseIcon, end: true },
  { to: '/app/future', label: 'Future', icon: ChartLineUpIcon },
  { to: '/app/protect', label: 'Protect', icon: ShieldCheckIcon },
  { to: '/app/ask', label: 'Ask', icon: SparkleIcon },
  { to: '/app/explore', label: 'Explore', icon: CompassIcon },
] as const

export const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

export function DataSourceBadge({ className }: { className?: string }) {
  const mode = useBackend((s) => s.mode)
  const fallbacks = useBackend((s) => s.fallbacks)
  if (mode === 'checking') return null
  const offline = mode === 'offline'
  if (!offline && !fallbacks.length) return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className={cn('m-fade-in eyebrow inline-flex cursor-default items-center gap-1.5 whitespace-nowrap rounded-md border border-[#4A3A22] bg-[#1C1915] px-2 py-1 text-[9.5px] text-gold-light', className)}>
          <span className="size-1.5 rounded-full bg-gold" />
          {offline ? 'Demo data' : 'Partial demo'}
        </span>
      </TooltipTrigger>
      <TooltipContent side="bottom" className="max-w-64 text-xs">
        {offline
          ? 'The Sidereon backend is not reachable, so you are seeing realistic demo data computed in your browser. It reconnects automatically.'
          : `These parts use demo data because the backend has not answered yet: ${fallbacks.join(', ')}.`}
      </TooltipContent>
    </Tooltip>
  )
}

/** The index size; a live change gets the 600 ms up/down tint (never on mount). */
function LiveNumber({ n }: { n: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  useFlash(ref, n)
  return (
    <span ref={ref} className="tabular">
      {num(n)}
    </span>
  )
}

function LiveCount({ className }: { className?: string }) {
  const n = useLiveCount()
  const offline = useBackend((s) => s.mode === 'offline')
  if (!n) return null
  return (
    <Link to="/app/explore" className={cn('m-fade-in inline-flex items-center gap-1.5 font-mono text-[11px] text-text-dim transition-colors hover:text-text-light', className)}>
      {offline ? <span className="size-1.5 rounded-full bg-gold" /> : <LivePulse label={null} className="text-up" dotClassName="size-1.5" />}
      <LiveNumber n={n} />{' '}
      {offline ? 'demo' : 'live'}
    </Link>
  )
}

/** Autopilot's notifications. Loads once the first screen's data is in (cached in the store: revisits make no request). */
function Bell() {
  const items = useAutopilot((s) => s.notifications)
  const status = useAutopilot((s) => s.status)
  const load = useAutopilot((s) => s.load)
  const markRead = useAutopilot((s) => s.markRead)
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const unread = unreadCount(items)
  useEffect(() => {
    let alive = true
    void whenApiQuiet(400, 8000).then(() => {
      if (alive) void load()
    })
    return () => {
      alive = false
    }
  }, [load])
  const onOpenChange = (next: boolean) => {
    setOpen(next)
    // opening shows the gold dots; closing marks them read
    if (!next && unread) void markRead().catch(() => undefined)
  }
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>
        <button aria-label={unread ? `Notifications, ${unread} new` : 'Notifications'} className="m-press m-tint relative grid size-9 place-items-center rounded-lg border border-[#2A2724] bg-[#161514] text-[#BDB8AF] hover:text-text-light">
          <BellIcon className="size-4" />
          {unread > 0 && <span className="m-fade-in absolute top-2 right-2 size-1.5 rounded-full bg-gold" />}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[360px] border-[#2A2724] bg-[#161514] p-0">
        <div className="flex items-center gap-3 border-b border-[#2A2724] px-4 py-3">
          <img src="/assets/objects/telescope.webp" alt="" width={34} height={34} className="size-[34px] object-contain" />
          <div className="min-w-0 flex-1">
            <div className="font-display text-[17px] leading-none text-text-light">Autopilot</div>
            <div className="mt-1 font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">{unread ? `${unread} new` : 'All quiet'}</div>
          </div>
          {unread > 0 && (
            <button onClick={() => void markRead().catch(() => undefined)} className="text-[12px] text-text-dim hover:text-text-light">
              Mark read
            </button>
          )}
        </div>
        {items.length ? (
          <NotificationList
            items={items}
            limit={5}
            className="max-h-[360px] overflow-y-auto px-2 py-1"
            onAction={(n) => {
              setOpen(false)
              followNotification(n, navigate)
            }}
          />
        ) : (
          <div className="m-fade-in flex flex-col items-center gap-2 px-4 py-7 text-center">
            <CheckIcon className="size-5 text-up" />
            <span className="text-[12.5px] text-text-dim">{status === 'loading' ? 'Checking…' : 'Nothing new'}</span>
          </div>
        )}
        <SolflareAlertsRow className="border-t border-[#2A2724] px-4 py-2.5 hover:bg-white/[0.02]" onOpen={() => setOpen(false)} />
        <Link
          to="/app/protect/autopilot"
          onClick={() => setOpen(false)}
          className="flex items-center justify-between border-t border-[#2A2724] px-4 py-3 text-[12.5px] font-medium text-gold-light hover:bg-white/[0.02]"
        >
          Manage rules <ArrowRightIcon className="size-3.5" />
        </Link>
      </PopoverContent>
    </Popover>
  )
}

function AvatarMenu() {
  const navigate = useNavigate()
  const persona = useUi((s) => s.persona)
  const setPersona = useUi((s) => s.setPersona)
  const setPalette = useUi((s) => s.setPalette)
  const isDemo = usePortfolio((s) => s.isDemo)
  const demoPersona = usePortfolio((s) => s.demoPersona)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const accounts = usePortfolio((s) => s.portfolio?.accounts.length ?? 0)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button aria-label="Account menu" className="m-press size-9 shrink-0 overflow-hidden rounded-full ring-1 ring-[#E3C79A]/35 hover:ring-[#E3C79A]/70">
          <img src="/assets/app/avatar.webp" alt="" className="size-full object-cover" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64 border-[#2A2724] bg-[#161514]">
        <DropdownMenuLabel className="flex flex-col gap-0.5 py-2">
          <span className="text-[13px] font-medium text-text-light">{isDemo ? `${personaName(demoPersona)} (demo)` : 'Your workspace'}</span>
          <span className="text-[11.5px] font-normal text-text-dim">
            {accounts} account{accounts === 1 ? '' : 's'} connected · read-only
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigate('/app/accounts')}>
          <BriefcaseIcon /> Accounts
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => navigate('/app/connect')}>
          <PlusIcon /> Connect an account
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => navigate('/app/developers')}>
          <CodeIcon /> Developers · API & MCP
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => setPalette(true)}>
          <MagnifyingGlassIcon /> Search
          <DropdownMenuShortcut>{isMac ? '⌘K' : 'Ctrl K'}</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel className="eyebrow py-1 text-[9.5px] font-normal text-text-dim">I mostly trade</DropdownMenuLabel>
        {PERSONAS.map((p) => (
          <DropdownMenuItem key={p.key} onSelect={() => setPersona(p.key)}>
            <UserIcon className={cn(persona === p.key ? 'text-gold-light' : 'opacity-40')} />
            {p.title}
            {persona === p.key && <CheckIcon className="ml-auto text-gold-light" />}
          </DropdownMenuItem>
        ))}
        {!isDemo && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => void loadDemo().then((ok) => ok && navigate('/app'))}>
              <UploadSimpleIcon /> Load Maya’s demo portfolio
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function TopBar() {
  const setPalette = useUi((s) => s.setPalette)
  const { pathname } = useLocation()
  return (
    <header className="sticky top-0 z-40 bg-[#0E0D0C]">
      <div className="border-b border-[#2A2724]">
        <div className="mx-auto flex h-[60px] max-w-[1440px] items-center gap-4 px-4 sm:px-6 lg:px-8">
          <Link to="/app" className="text-text-light" aria-label="Sidereon home">
            <Logo size={20} markClassName="text-gold" className="text-[15px]" />
          </Link>
          <nav className="relative ml-4 hidden h-full items-stretch gap-1 md:flex lg:ml-10">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={'end' in n ? n.end : false}
                onPointerEnter={() => prefetchRoute(n.to)}
                onFocus={() => prefetchRoute(n.to)}
                className={({ isActive }) =>
                  cn(
                    'relative flex items-center px-3 text-[14px] transition-colors lg:px-4',
                    isActive ? 'font-medium text-text-light' : 'text-text-dim hover:text-text-light',
                  )
                }
              >
                {n.label}
              </NavLink>
            ))}
            <NavInk activeKey={pathname} />
          </nav>
          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            <DataSourceBadge className="hidden xl:inline-flex" />
            <button
              onClick={() => setPalette(true)}
              className="m-press hidden h-9 w-[240px] items-center gap-2.5 rounded-lg border border-[#2A2724] bg-[#161514] px-3 text-left hover:border-[#3A3835] lg:flex xl:w-[320px]"
            >
              <MagnifyingGlassIcon className="size-[15px] text-text-dim" />
              <span className="flex-1 truncate text-[13px] text-[#6B6862]">Ask anything or search an event</span>
              <kbd className="rounded bg-[#2A2724] px-1.5 py-0.5 font-mono text-[10px] text-[#8C8880]">{isMac ? '⌘K' : 'Ctrl K'}</kbd>
            </button>
            <button
              onClick={() => setPalette(true)}
              aria-label="Search"
              className="m-press m-tint grid size-9 place-items-center rounded-lg border border-[#2A2724] bg-[#161514] text-[#BDB8AF] lg:hidden"
            >
              <MagnifyingGlassIcon className="size-4" />
            </button>
            <LiveCount className="hidden md:inline-flex" />
            <div className="hidden sm:block">
              <Bell />
            </div>
            <WalletButton className="hidden whitespace-nowrap sm:inline-flex" />
            <AvatarMenu />
          </div>
        </div>
      </div>
    </header>
  )
}

function MobileNav() {
  const { pathname } = useLocation()
  return (
    <nav className="fixed inset-x-0 bottom-0 z-40 border-t border-[#2A2724] bg-[#0E0D0C] pb-[env(safe-area-inset-bottom)] md:hidden">
      <div className="relative grid grid-cols-5">
        {NAV.map((n) => (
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

/** `enter`: the app fades in over the splash it replaces (Gate sets it once a splash was on screen). */
export function Shell({ enter = false }: { enter?: boolean }) {
  const { pathname } = useLocation()
  // Mounted only at md+ (not just CSS-hidden): on phones it would still poll, fetch thumbnails and animate.
  const desktop = !useNarrow(767)
  const tape = desktop && !/^\/app\/(ask|developers|accounts)/.test(pathname)
  return (
    <div className={cn('min-h-dvh bg-[#0E0D0C] pb-20 md:pb-0', enter && 'm-fade-in')} style={enter ? { animationDuration: '360ms' } : undefined}>
      <TopBar />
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
