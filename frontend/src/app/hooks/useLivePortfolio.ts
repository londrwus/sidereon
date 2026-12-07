// Keeps the portfolio's prices live: a silent reload every 30 s while the tab is visible (the backend reprices every
// holding on each read — stocks, crypto, xStocks, Phoenix perps, prediction shares at their venue's live price —
// and resyncs wallets/venues in the background; the offline demo re-reads live crypto prices). Hidden tabs stop.
import { useEffect } from 'react'
import { usePortfolio } from '../store/portfolio'

const EVERY_MS = 30_000

export function useLivePortfolio() {
  useEffect(() => {
    let last = Date.now()
    const tick = () => {
      if (document.visibilityState !== 'visible') return
      const { portfolio, status } = usePortfolio.getState()
      if (!portfolio?.holdings.length || status === 'loading' || Date.now() - last < EVERY_MS - 1000) return
      last = Date.now()
      void usePortfolio.getState().load({ silent: true })
    }
    const timer = setInterval(tick, EVERY_MS)
    document.addEventListener('visibilitychange', tick)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [])
}
