import { useRef } from 'react'
import { NavLink, Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  BellIcon,
  BriefcaseIcon,
  ChartBarIcon,
  CheckIcon,
  CodeIcon,
  HouseIcon,
  MagnifyingGlassIcon,
  PlusIcon,
  ShieldCheckIcon,
  SparkleIcon,
  SquaresFourIcon,
  UploadSimpleIcon,
  UserIcon,
} from '@phosphor-icons/react'
import { Logo } from '@/components/brand/Logo'
import { useBackend } from '@/lib/api'
import { num, prob } from '@/lib/format'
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
import { PERSONAS, useUi } from '../store/ui'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'
import { WalletButton } from './WalletButton'
import { useNarrow } from './kit'
import { prefetchRoute } from '../routes'
import { TickerTape, useLiveCount } from './v2/TickerTape'
import { NavInk } from '../motion/Route'
import { LivePulse } from '../motion/Loader'
import { useFlash } from '../motion/Ticker'
import { iVar } from '../motion/tokens'
import { deltaLabel, deltaTone, marketPath, MarketThumb } from './v2/MarketThumb'

export const NAV = [
  { to: '/app', label: 'Home', icon: HouseIcon, end: true },
  { to: '/app/markets', label: 'Markets', icon: SquaresFourIcon },
  { to: '/app/risk', label: 'Risk', icon: ChartBarIcon },
  { to: '/app/ask', label: 'Ask', icon: SparkleIcon },
  { to: '/app/hedges', label: 'Hedges', icon: ShieldCheckIcon },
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
        <span className={cn('m-fade-in eyebrow inline-flex cursor-default items-center gap-1.5 rounded-md border border-[#4A3A22] bg-[#1C1915] px-2 py-1 text-[9.5px] text-gold-light', className)}>
          <span className="size-1.5 rounded-full bg-gold" />
          {offline ? 'Offline demo data' : 'Partial demo data'}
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
    <Link to="/app/markets" className={cn('m-fade-in inline-flex items-center gap-1.5 font-mono text-[11px] text-text-dim transition-colors hover:text-text-light', className)}>
      {offline ? <span className="size-1.5 rounded-full bg-gold" /> : <LivePulse label={null} className="text-up" dotClassName="size-1.5" />}
      <LiveNumber n={n} />{' '}
      {offline ? 'demo' : 'live'}
    </Link>
  )
}

function Bell() {
  const events = useRisk((s) => s.events)
  const moved = events.filter((e) => Math.abs(e.market.change_24h ?? 0) >= 1).slice(0, 5)
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button aria-label="Alerts" className="m-press m-tint relative grid size-9 place-items-center rounded-lg border border-[#2A2724] bg-[#161514] text-[#BDB8AF] hover:text-text-light">
          <BellIcon className="size-4" />
          {moved.length > 0 && <span className="m-fade-in absolute top-2 right-2 size-1.5 rounded-full bg-gold" />}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[340px] border-[#2A2724] bg-[#161514] p-0">
        <div className="border-b border-[#2A2724] px-4 py-3">
          <div className="text-[13px] font-medium text-text-light">Odds that moved today</div>
          <div className="text-[11.5px] text-text-dim">Events mapped to your holdings, 24h change</div>
        </div>
        {moved.length ? (
          <ul className="max-h-80 overflow-y-auto py-1">
            {moved.map((e, i) => (
              <li key={e.market.id} className="m-enter" style={iVar(i, { ['--m-delay' as string]: '60ms' })}>
                <Link to={marketPath(e.market.id)} className="flex items-center gap-3 px-4 py-2.5 transition-colors hover:bg-white/[0.03]">
                  <MarketThumb market={e.market} size={30} />
                  <span className="min-w-0 flex-1 truncate text-[12.5px] text-[#D6D1C9]">{e.market.question}</span>
                  <span className="text-right">
                    <span className="block font-mono text-[12px] text-text-light tabular">{prob(e.market.prob_yes)}</span>
                    <span className={cn('block font-mono text-[10px] tabular', deltaTone(e.market.change_24h))}>{deltaLabel(e.market.change_24h, 'short')}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <div className="m-fade-in px-4 py-6 text-center text-[12.5px] text-text-dim">Quiet day. Nothing that touches your holdings moved more than a point.</div>
        )}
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
          <span className="text-[13px] font-medium text-text-light">{isDemo ? 'Maya (demo)' : 'Your workspace'}</span>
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
              <span className="flex-1 truncate text-[13px] text-[#6B6862]">Search markets, tickers, events</span>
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
            <WalletButton className="hidden sm:inline-flex" />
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
