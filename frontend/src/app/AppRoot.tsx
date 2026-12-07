import { Component, Suspense, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from 'react'
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { MotionConfig } from 'motion/react'
import { LogoMark } from '@/components/brand/Logo'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { prefetchBoot, useBackend, whenApiQuiet } from '@/lib/api'
import { lazyFrom, loader } from '@/lib/lazy'
import { hasKnownHoldings } from '@/lib/mirror'
import { scheduleWalletRuntime, WalletRuntimeHost } from '@/lib/wallet'
import { Shell } from './components/Shell'
import { Shimmer } from './components/kit'
import { SolflareAlertsDialog, useSolflareAlerts } from './components/SolflareAlerts'
import { ChatAlertsDialog, useChatAlerts } from './components/ChatAlerts'
import { ensureModel, loadEngine, warmEngine } from '@/lib/engine'
import { startBootClock, trackChunks, trackStep, useBoot } from './bootProgress'
import { BootScreen } from './components/BootScreen'
import { portfolioKeyNow } from './hooks/useWhatIf'
import { overlays, prefetchRoute, screens, warmAfterFirstData } from './routes'
import { usePortfolio } from './store/portfolio'
import { useRisk } from './store/risk'
import { useUi } from './store/ui'
import { RouteTransition } from './motion/Route'
import { useLivePortfolio } from './hooks/useLivePortfolio'
import { EASE_CSS } from './motion/tokens'
import './app.css'
import './motion/motion.css'

let booted = false
/** Settles once the first screen's data has arrived (portfolio, risk batch, then the API going quiet). */
let firstData: Promise<unknown> = Promise.resolve()
/**
 * Everything /app needs, started as early as possible and in parallel while the loading screen is up (bootProgress):
 * /health + /portfolio together, and, when this browser already knows the portfolio has holdings, GET /overview
 * (events, simulation and the 1M value history in one request) plus allocation and brief alongside them; every
 * screen and overlay chunk; the WebAssembly what-if engine and, once the portfolio is in, its risk model.
 */
function boot() {
  if (booted) return
  booted = true
  startBootClock()
  prefetchBoot()
  const known = hasKnownHoldings()
  const risk = known ? useRisk.getState().refresh() : null
  const loaded = usePortfolio.getState().load()
  const portfolio = loaded.then((p) => {
    if (p?.holdings.length) {
      if (!known) return useRisk.getState().refresh()
    } else if (known) useRisk.getState().reset()
  })
  const odds = Promise.all([portfolio, risk])
  firstData = odds.catch(() => undefined).then(() => whenApiQuiet(400, 12000))
  trackStep('portfolio', loaded)
  trackStep('odds', odds)
  trackStep('forecast', firstData)
  trackStep(
    'engine',
    Promise.all([
      loadEngine(),
      loaded.then(() => {
        const key = portfolioKeyNow()
        return key ? ensureModel(key) : null
      }),
    ]),
  )
  trackChunks([...Object.values(screens), ...Object.values(overlays)])
  // Picks up a portfolio key that changed while the first data settled (e.g. demo fallback); cached otherwise.
  void firstData.then(() => warmEngine(portfolioKeyNow()))
}

// Module evaluation: the current screen's chunk and the first API calls start before React even mounts.
if (typeof window !== 'undefined' && window.location.pathname.startsWith('/app')) {
  boot()
  prefetchRoute(window.location.pathname)
}

const def = <T,>(m: { default: T }) => m.default
const Onboarding = lazyFrom(screens.onboarding, def)
const Today = lazyFrom(screens.today, def)
const Portfolio = lazyFrom(screens.portfolio, def)
const Future = lazyFrom(screens.future, def)
const Protect = lazyFrom(screens.protect, def)
const Ask = lazyFrom(screens.ask, def)
const Explore = lazyFrom(screens.explore, def)
const ExploreDetail = lazyFrom(screens.exploreDetail, def)
const Accounts = lazyFrom(screens.accounts, def)
const Developers = lazyFrom(screens.developers, def)
const Verify = lazyFrom(screens.verify, def)

// Overlays render nothing until first opened, so their code (cmdk, sheets, web3 tx builders) stays off first paint.
const CommandPalette = lazyFrom(overlays.palette, (m) => m.CommandPalette)
const ChatDrawer = lazyFrom(overlays.chat, (m) => m.ChatDrawer)
const HedgeTicket = lazyFrom(overlays.hedge, (m) => m.HedgeTicket)
const AttestDialog = lazyFrom(overlays.attest, (m) => m.AttestDialog)
const RebalanceSheet = lazyFrom(overlays.rebalance, (m) => m.RebalanceSheet)
const NoWalletDialog = lazyFrom(
  loader(() => import('./components/NoWalletDialog')),
  (m) => m.NoWalletDialog,
)

/** Mounts its children the first time `open` is true and keeps them mounted (so close animations still run). */
function OnceOpened({ open, children }: { open: boolean; children: ReactNode }) {
  const [seen, setSeen] = useState(open)
  if (open && !seen) setSeen(true)
  return seen ? <Suspense fallback={null}>{children}</Suspense> : null
}

function LazyOverlays() {
  const palette = useUi((s) => s.paletteOpen)
  const chat = useUi((s) => s.chatOpen)
  const hedge = useUi((s) => s.hedge !== null)
  const attest = useUi((s) => s.attestOpen)
  const noWallet = useUi((s) => s.noWalletOpen)
  const rebalance = useUi((s) => s.rebalance !== null)
  const solflareAlerts = useSolflareAlerts((s) => s.open)
  const chatAlerts = useChatAlerts((s) => s.open)
  return (
    <>
      <OnceOpened open={palette}>
        <CommandPalette />
      </OnceOpened>
      <OnceOpened open={chat}>
        <ChatDrawer />
      </OnceOpened>
      <OnceOpened open={hedge}>
        <HedgeTicket />
      </OnceOpened>
      <OnceOpened open={attest}>
        <AttestDialog />
      </OnceOpened>
      <OnceOpened open={noWallet}>
        <NoWalletDialog />
      </OnceOpened>
      <OnceOpened open={rebalance}>
        <RebalanceSheet />
      </OnceOpened>
      <OnceOpened open={solflareAlerts}>
        <SolflareAlertsDialog />
      </OnceOpened>
      <OnceOpened open={chatAlerts}>
        <ChatAlertsDialog />
      </OnceOpened>
    </>
  )
}

class Boundary extends Component<{ children: ReactNode; resetKey: string }, { error: Error | null }> {
  state = { error: null as Error | null }
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null })
  }
  componentDidCatch(error: Error) {
    console.error('[sidereon] view crashed', error)
  }
  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="mx-auto flex max-w-md flex-col items-center gap-4 py-24 text-center">
        <LogoMark size={22} className="text-gold-light" />
        <div className="font-display text-3xl text-text-light">This view hit a snag.</div>
        <p className="text-sm text-text-dim">Your data is fine. Try again, or go to Today.</p>
        <div className="flex gap-2">
          <button onClick={() => this.setState({ error: null })} className="btn btn-md btn-secondary">
            Try again
          </button>
          <a href="/app" className="btn btn-md btn-primary">
            Today
          </a>
        </div>
      </div>
    )
  }
}

/** Global overlays fail closed: a crash in one never takes down the page. */
class Overlays extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidCatch(error: Error) {
    console.error('[sidereon] overlay crashed', error)
    setTimeout(() => this.setState({ failed: false }), 1500)
  }
  render() {
    return this.state.failed ? null : this.props.children
  }
}

/** The skeleton waits 120 ms before fading in, so a chunk that arrives quickly never flashes it. */
function ScreenFallback({ shownRef }: { shownRef: RefObject<boolean> }) {
  useLayoutEffect(() => {
    shownRef.current = true
  }, [shownRef])
  return (
    <div className="m-fade-in space-y-6" style={{ ['--m-delay' as string]: '120ms' } as CSSProperties}>
      <Shimmer className="h-4 w-40" />
      <Shimmer className="h-16 w-80 max-w-full" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[1fr_400px]">
        <Shimmer className="h-72" />
        <Shimmer className="h-72" />
      </div>
    </div>
  )
}

/**
 * Screen content that fades in (240 ms, opacity only) when it replaces the skeleton fallback. Layout effects also
 * re-run when a suspended boundary reveals its content again, so route changes that showed the fallback fade too.
 */
function AfterFallback({ shownRef, children }: { shownRef: RefObject<boolean>; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (!shownRef.current) return
    shownRef.current = false
    const el = ref.current
    if (!el || typeof el.animate !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 240, easing: EASE_CSS })
  })
  return <div ref={ref}>{children}</div>
}

/** A portfolio reload after the loading screen has lifted (rare): the logo on ink, nothing moving. */
function Splash() {
  const booting = useBoot((s) => s.open)
  if (booting) return <div className="min-h-dvh" />
  return (
    <div className="grid min-h-dvh place-items-center bg-[#0E0D0C]">
      <LogoMark size={28} className="text-gold" />
    </div>
  )
}

/** v2 paths keep working: markets/signals -> explore, risk -> future, hedges -> protect (query and hash kept). */
function Redirect({ to }: { to: string }) {
  const { marketId } = useParams()
  const { search, hash } = useLocation()
  return <Navigate to={`${to}${marketId ? `/${encodeURIComponent(marketId)}` : ''}${search}${hash}`} replace />
}

function Gate() {
  const status = usePortfolio((s) => s.status)
  const empty = usePortfolio((s) => !s.portfolio || s.portfolio.accounts.length === 0)
  const { pathname } = useLocation()
  const atRoot = /^\/app\/?$/.test(pathname)
  // Behind the loading screen the app renders (blurred) so every chunk and request is in; when the screen lifts the
  // app remounts under it, already laid out, and its entrance animations play as the blur clears.
  const round = useBoot((s) => (s.open ? 'boot' : 'live'))
  const splash = status === 'idle' || (status === 'loading' && atRoot)
  if (splash) return <Splash />
  if ((empty && atRoot) || /^\/app\/connect\/?$/.test(pathname))
    return (
      <Suspense key={round} fallback={<Splash />}>
        <Boundary resetKey={pathname}>
          <Onboarding />
        </Boundary>
      </Suspense>
    )
  return <Shell key={round} />
}

/** Sheets with their own path (/app/protect/autopilot) stay on their screen: no route rise, no boundary reset. */
const screenKey = (pathname: string) => pathname.replace(/^\/app\/protect\/.*$/, '/app/protect')

function Screen({ children }: { children: ReactNode }) {
  const key = screenKey(useLocation().pathname)
  const fallbackShown = useRef(false)
  return (
    <Boundary resetKey={key}>
      <RouteTransition routeKey={key}>
        <Suspense fallback={<ScreenFallback shownRef={fallbackShown} />}>
          <AfterFallback shownRef={fallbackShown}>{children}</AfterFallback>
        </Suspense>
      </RouteTransition>
    </Boundary>
  )
}

export default function AppRoot() {
  useLivePortfolio()
  useEffect(() => {
    const html = document.documentElement
    html.classList.add('dark')
    html.style.colorScheme = 'dark'
    return () => {
      html.classList.remove('dark')
      html.style.colorScheme = ''
    }
  }, [])

  useEffect(() => {
    boot()
    // Background work waits for the first data so it never competes with it on slow links: the remaining screen
    // chunks (prefetch priority, one file at a time) and, ~3 s later, the wallet runtime (unless intent loads it).
    warmAfterFirstData(firstData)
    scheduleWalletRuntime(firstData, 3000)
    // When the backend comes back (e.g. after a reload), swap demo fallbacks for live data.
    return useBackend.subscribe((s, prev) => {
      if (prev.mode === 'offline' && s.mode === 'live') {
        void usePortfolio
          .getState()
          .load({ silent: true })
          .then((p) => {
            if (p?.holdings.length) void useRisk.getState().refresh()
          })
      }
    })
  }, [])

  // Cmd/Ctrl-K lives here (not in the lazily mounted palette) so the shortcut works before the palette chunk loads.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        const ui = useUi.getState()
        ui.setPalette(!ui.paletteOpen)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <>
      <MotionConfig reducedMotion="user">
      <TooltipProvider delayDuration={250}>
        <div className="dark min-h-dvh bg-[#0E0D0C] font-sans text-foreground antialiased">
          <Routes>
            <Route element={<Gate />}>
              <Route index element={<Screen><Today /></Screen>} />
              <Route path="connect" element={null} />
              <Route path="portfolio" element={<Screen><Portfolio /></Screen>} />
              <Route path="future" element={<Screen><Future /></Screen>} />
              <Route path="protect/*" element={<Screen><Protect /></Screen>} />
              <Route path="ask" element={<Screen><Ask /></Screen>} />
              <Route path="explore" element={<Screen><Explore /></Screen>} />
              <Route path="explore/:marketId" element={<Screen><ExploreDetail /></Screen>} />
              <Route path="markets" element={<Redirect to="/app/explore" />} />
              <Route path="markets/:marketId" element={<Redirect to="/app/explore" />} />
              <Route path="signals" element={<Redirect to="/app/explore" />} />
              <Route path="signals/:marketId" element={<Redirect to="/app/explore" />} />
              <Route path="risk" element={<Redirect to="/app/future" />} />
              <Route path="hedges" element={<Redirect to="/app/protect" />} />
              <Route path="accounts" element={<Screen><Accounts /></Screen>} />
              <Route path="developers" element={<Screen><Developers /></Screen>} />
              <Route path="verify" element={<Screen><Verify /></Screen>} />
              <Route path="verify/:signature" element={<Screen><Verify /></Screen>} />
              <Route path="*" element={<Navigate to="/app" replace />} />
            </Route>
          </Routes>
          <Overlays>
            <LazyOverlays />
          </Overlays>
          <Toaster theme="dark" position="bottom-center" richColors={false} closeButton />
        </div>
      </TooltipProvider>
      </MotionConfig>
      <WalletRuntimeHost />
      <BootScreen />
    </>
  )
}
