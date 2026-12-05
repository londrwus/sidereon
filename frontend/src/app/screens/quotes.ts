import { api } from '@/lib/api'
import type { HedgeQuote } from '@/lib/types'

/** Short-lived hedge quote cache shared by Home and Hedges: one request per (market, coverage, instrument) per TTL. */
const TTL = 45_000
type Entry = { at: number; value?: HedgeQuote; pending?: Promise<HedgeQuote> }
const cache = new Map<string, Entry>()

function cached(key: string, fetch: () => Promise<HedgeQuote>): Promise<HedgeQuote> {
  const hit = cache.get(key)
  if (hit?.pending) return hit.pending
  if (hit?.value && Date.now() - hit.at < TTL) return Promise.resolve(hit.value)
  const pending = fetch().then(
    (value) => {
      cache.set(key, { at: Date.now(), value })
      return value
    },
    (e) => {
      cache.delete(key)
      throw e
    },
  )
  cache.set(key, { at: 0, pending })
  return pending
}

function peek(key: string): HedgeQuote | undefined {
  const hit = cache.get(key)
  return hit?.value && Date.now() - hit.at < TTL ? hit.value : undefined
}

export const peekQuote = (marketId: string, coverage: number, instrument: 'outcome' | 'perp' = 'outcome') => peek(`${marketId}|${coverage}|${instrument}`)

export function quote(marketId: string, coverage: number, instrument: 'outcome' | 'perp' = 'outcome'): Promise<HedgeQuote> {
  return cached(`${marketId}|${coverage}|${instrument}`, () =>
    api.hedgeQuote(instrument === 'perp' ? { instrument: 'perp', market_id: marketId, coverage } : { market_id: marketId, coverage }),
  )
}

export const peekBestQuote = (marketId: string, coverage: number) => peek(`${marketId}|${coverage}|best`)

/** Outcome token on Solana when possible, else a Phoenix perp short, else the off-Solana outcome quote. */
export function bestQuote(marketId: string, coverage: number): Promise<HedgeQuote> {
  return cached(`${marketId}|${coverage}|best`, async () => {
    const q = await quote(marketId, coverage)
    if (q.executable_on_solana) return q
    try {
      const p = await quote(marketId, coverage, 'perp')
      if ((p.perp_notional_usd ?? 0) > 0) return p
    } catch {
      /* no perp for this event */
    }
    return q
  })
}
