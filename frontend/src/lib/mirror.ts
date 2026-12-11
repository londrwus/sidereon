import type { Portfolio } from './types'

export const MIRROR_KEY = 'sidereon.mirror'

/** Remember the last portfolio the live backend returned so the offline mode keeps showing it. */
export function mirrorLivePortfolio(p: Portfolio) {
  try {
    localStorage.setItem(MIRROR_KEY, JSON.stringify({ accounts: p.accounts, holdings: p.holdings }))
  } catch {
    /* ignore */
  }
}

/** True when this browser has seen a non-empty portfolio before (live mirror or offline demo). */
export function hasKnownHoldings(): boolean {
  try {
    if (localStorage.getItem('sidereon.demo')) return true
    for (const key of [MIRROR_KEY, 'sidereon.offline']) {
      const raw = localStorage.getItem(key)
      if (raw && (JSON.parse(raw) as { holdings?: unknown[] }).holdings?.length) return true
    }
  } catch {
    /* ignore */
  }
  return false
}
