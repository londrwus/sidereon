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
import { warmEngine } from '@/lib/engine'
import { portfolioKeyNow } from './hooks/useWhatIf'
import { overlays, prefetchRoute, screens, warmAfterFirstData } from './routes'
import { usePortfolio } from './store/portfolio'
import { useRisk } from './store/risk'
import { useUi } from './store/ui'
import { RouteTransition } from './motion/Route'
import { Orbit } from './motion/Loader'
import { EASE_CSS } from './motion/tokens'
import './app.css'
import './motion/motion.css'

let booted = false
/** Settles once the first screen's data has arrived (portfolio, risk batch, then the API going quiet). */
let firstData: Promise<unknown> = Promise.resolve()
/**
 * First data for /app, started as early as possible and in parallel: /health + /portfolio together, and, when this
 * browser already knows the portfolio has holdings, GET /overview (events, simulation and the 1M value history in
 * one request) plus allocation and brief alongside them.
 */
function boot() {
  if (booted) return
  booted = true
  prefetchBoot()
  const known = hasKnownHoldings()
  const risk = known ? useRisk.getState().refresh() : null
  const portfolio = usePortfolio
    .getState()
    .load()
    .then((p) => {
      if (p?.holdings.length) {
        if (!known) return useRisk.getState().refresh()
      } else if (known) useRisk.getState().reset()
    })
  firstData = Promise.all([portfolio, risk])
    .catch(() => undefined)
    .then(() => whenApiQuiet(400, 12000))
  // The what-if engine (WebAssembly module + risk model) loads once the first screen is in, on idle.
  void firstData.then(() => warmEngine(portfolioKeyNow()))
}

// Module evaluation: the current screen's chunk and the first API calls start before React even mounts.
if (typeof window !== 'undefined' && window.location.pathname.startsWith('/app')) {
  boot()
  prefetchRoute(window.location.pathname)
}

const def = <T,>(m: { default: T }) => m.default
const Onboarding = lazyFrom(screens.onboarding, def)
const Portfolio = lazyFrom(screens.portfolio, def)
const Markets = lazyFrom(screens.markets, def)
const MarketDetail = lazyFrom(screens.marketDetail, def)
const Risk = lazyFrom(screens.risk, def)
const Ask = lazyFrom(screens.ask, def)
const Hedges = lazyFrom(screens.hedges, def)
const Accounts = lazyFrom(screens.accounts, def)
const Developers = lazyFrom(screens.developers, def)

// Overlays render nothing until first opened, so their code (cmdk, sheets, web3 tx builders) stays off first paint.
const CommandPalette = lazyFrom(overlays.palette, (m) => m.CommandPalette)
const ChatDrawer = lazyFrom(overlays.chat, (m) => m.ChatDrawer)
const HedgeTicket = lazyFrom(overlays.hedge, (m) => m.HedgeTicket)
const AttestDialog = lazyFrom(overlays.attest, (m) => m.AttestDialog)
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
        <p className="text-sm text-text-dim">Your data is fine. Try again, or head back to your portfolio.</p>
        <div className="flex gap-2">
          <button onClick={() => this.setState({ error: null })} className="btn btn-md btn-secondary">
            Try again
          </button>
          <a href="/app" className="btn btn-md btn-primary">
            Home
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

/** Fades in after 150 ms (a fast boot never flashes it); the orbit is the only motion and unmounts with the splash. */
function Splash() {
  return (
    <div className="grid min-h-dvh place-items-center bg-[#0E0D0C]">
      <div className="m-fade-in flex flex-col items-center gap-4" style={{ ['--m-delay' as string]: '150ms', animationDuration: '480ms' } as CSSProperties}>
        <LogoMark size={28} className="text-gold" />
        <span className="eyebrow inline-flex items-center gap-2 text-text-dim">
          <Orbit size={12} label="Reading your portfolio" />
          Reading your portfolio…
        </span>
      </div>
    </div>
  )
}

function SignalRedirect() {
  const { marketId } = useParams()
  return <Navigate to={marketId ? `/app/markets/${encodeURIComponent(marketId)}` : '/app/markets'} replace />
}

function Gate() {
  const status = usePortfolio((s) => s.status)
  const empty = usePortfolio((s) => !s.portfolio || s.portfolio.accounts.length === 0)
  const { pathname } = useLocation()
  const atRoot = /^\/app\/?$/.test(pathname)
  const splash = status === 'idle' || (status === 'loading' && atRoot)
  // Whatever replaces a splash that was on screen fades in over it (the same ink background: a crossfade).
  const [splashed, setSplashed] = useState(false)
  if (splash && !splashed) setSplashed(true)
  if (splash) return <Splash />
  if ((empty && atRoot) || /^\/app\/connect\/?$/.test(pathname))
    return (
      <Suspense fallback={<Splash />}>
        <Boundary resetKey={pathname}>
          <div className={splashed ? 'm-fade-in' : undefined} style={splashed ? { animationDuration: '360ms' } : undefined}>
            <Onboarding />
          </div>
        </Boundary>
      </Suspense>
    )
  return <Shell enter={splashed} />
}

function Screen({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const fallbackShown = useRef(false)
  return (
    <Boundary resetKey={pathname}>
      <RouteTransition>
        <Suspense fallback={<ScreenFallback shownRef={fallbackShown} />}>
          <AfterFallback shownRef={fallbackShown}>{children}</AfterFallback>
        </Suspense>
      </RouteTransition>
    </Boundary>
  )
}

export default function AppRoot() {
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
              <Route index element={<Screen><Portfolio /></Screen>} />
              <Route path="connect" element={null} />
              <Route path="markets" element={<Screen><Markets /></Screen>} />
              <Route path="markets/:marketId" element={<Screen><MarketDetail /></Screen>} />
              <Route path="risk" element={<Screen><Risk /></Screen>} />
              <Route path="signals" element={<SignalRedirect />} />
              <Route path="signals/:marketId" element={<SignalRedirect />} />
              <Route path="ask" element={<Screen><Ask /></Screen>} />
              <Route path="hedges" element={<Screen><Hedges /></Screen>} />
              <Route path="accounts" element={<Screen><Accounts /></Screen>} />
              <Route path="developers" element={<Screen><Developers /></Screen>} />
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
    </>
  )
}
