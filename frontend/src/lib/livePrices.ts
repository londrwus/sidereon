// Live crypto prices for the offline demo: CoinGecko's public price API answers browsers directly (CORS *), so the
// demo shows today's BTC/SOL/... even without the backend. Stocks keep the dated real snapshot in fixtures.ts (Yahoo
// does not answer browsers); with the backend running every price is live anyway.
import type { Holding } from './types'
import { KNOWN_ASSETS } from './fixtures'

const COINGECKO_IDS: Record<string, string> = {
  BTC: 'bitcoin',
  ETH: 'ethereum',
  SOL: 'solana',
  JUP: 'jupiter-exchange-solana',
  BONK: 'bonk',
  USDC: 'usd-coin',
  USDT: 'tether',
}
const TTL_MS = 60_000
const TIMEOUT_MS = 4_000

let fetchedAt = 0
let inflight: Promise<void> | null = null

/** Refresh KNOWN_ASSETS crypto prices (at most once a minute; failures keep the snapshot). */
export function refreshLivePrices(): Promise<void> {
  if (Date.now() - fetchedAt < TTL_MS) return Promise.resolve()
  inflight ??= (async () => {
    try {
      const ids = Object.values(COINGECKO_IDS).join(',')
      const ctrl = new AbortController()
      const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS)
      const r = await fetch(`https://api.coingecko.com/api/v3/simple/price?ids=${ids}&vs_currencies=usd&include_24hr_change=true`, {
        signal: ctrl.signal,
      }).finally(() => clearTimeout(timer))
      if (!r.ok) return
      const body = (await r.json()) as Record<string, { usd?: number; usd_24h_change?: number }>
      for (const [sym, id] of Object.entries(COINGECKO_IDS)) {
        const q = body[id]
        const asset = KNOWN_ASSETS[sym]
        if (!asset || !q?.usd || q.usd <= 0) continue
        asset.price = q.usd
        if (typeof q.usd_24h_change === 'number') asset.change24h = q.usd_24h_change / 100
      }
      fetchedAt = Date.now()
    } catch {
      /* offline or rate limited: the dated snapshot stays */
    } finally {
      inflight = null
    }
  })()
  return inflight
}

/** Holdings at the current known prices (stored demo holdings keep their quantity; value follows the price). */
export function reprice(holdings: Holding[]): Holding[] {
  return holdings.map((h) => {
    const a = h.asset_class === 'prediction' ? undefined : KNOWN_ASSETS[h.symbol.toUpperCase()]
    if (!a) return h
    return { ...h, price_usd: a.price, value_usd: h.quantity * a.price, change_24h_pct: a.change24h * 100 }
  })
}
