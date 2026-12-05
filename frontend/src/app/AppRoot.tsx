import { Component, lazy, Suspense, useEffect, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { MotionConfig } from 'motion/react'
import { LogoMark } from '@/components/brand/Logo'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { checkHealth, useBackend } from '@/lib/api'
import { SolanaProvider } from '@/lib/solana'
import { AttestDialog } from './components/AttestDialog'
import { ChatDrawer } from './components/Chat'
import { CommandPalette } from './components/CommandPalette'
import { HedgeTicket } from './components/HedgeTicket'
import { Shell } from './components/Shell'
import { NoWalletDialog } from './components/WalletButton'
import { Shimmer } from './components/kit'
import { usePortfolio } from './store/portfolio'
import { useRisk } from './store/risk'
import './app.css'

const Onboarding = lazy(() => import('./screens/Onboarding'))
const Portfolio = lazy(() => import('./screens/Portfolio'))
const Markets = lazy(() => import('./screens/Markets'))
const MarketDetail = lazy(() => import('./screens/MarketDetail'))
const Risk = lazy(() => import('./screens/Risk'))
const Ask = lazy(() => import('./screens/Ask'))
const Hedges = lazy(() => import('./screens/Hedges'))
const Accounts = lazy(() => import('./screens/Accounts'))
const Developers = lazy(() => import('./screens/Developers'))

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

function ScreenFallback() {
  return (
    <div className="space-y-6">
      <Shimmer className="h-4 w-40" />
      <Shimmer className="h-16 w-80 max-w-full" />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[1fr_400px]">
        <Shimmer className="h-72" />
        <Shimmer className="h-72" />
      </div>
    </div>
  )
}

function Splash() {
  return (
    <div className="grid min-h-dvh place-items-center bg-[#0E0D0C]">
      <div className="flex flex-col items-center gap-4">
        <LogoMark size={28} className="animate-pulse text-gold motion-reduce:animate-none" />
        <span className="eyebrow text-text-dim">Reading your portfolio…</span>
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
  if (status === 'idle' || (status === 'loading' && atRoot)) return <Splash />
  if ((empty && atRoot) || /^\/app\/connect\/?$/.test(pathname))
    return (
      <Suspense fallback={<Splash />}>
        <Boundary resetKey={pathname}>
          <Onboarding />
        </Boundary>
      </Suspense>
    )
  return <Shell />
}

function Screen({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  return (
    <Boundary resetKey={pathname}>
      <Suspense fallback={<ScreenFallback />}>{children}</Suspense>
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
    void (async () => {
      await checkHealth()
      const p = await usePortfolio.getState().load()
      if (p?.holdings.length) void useRisk.getState().refresh()
    })()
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

  return (
    <SolanaProvider>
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
            <CommandPalette />
            <ChatDrawer />
            <HedgeTicket />
            <AttestDialog />
            <NoWalletDialog />
          </Overlays>
          <Toaster theme="dark" position="bottom-center" richColors={false} closeButton />
        </div>
      </TooltipProvider>
      </MotionConfig>
    </SolanaProvider>
  )
}
