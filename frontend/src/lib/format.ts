const usd0 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })
const usd2 = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 })
const num0 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })

const MINUS = '−'

/** "$41,220" (or "−$1,410"). `sign` adds "+" for positive values. */
export function usd(v: number | null | undefined, opts: { sign?: boolean; cents?: boolean } = {}): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const abs = Math.abs(v)
  const body = (opts.cents ? usd2 : usd0).format(abs)
  if (v < 0 && Math.round(abs * (opts.cents ? 100 : 1)) !== 0) return MINUS + body
  return (opts.sign && v > 0 ? '+' : '') + body
}

/** A holding or account amount: cents below $1,000 (a $1.69 position is not "$2"), whole dollars above. */
export function usdAmount(v: number | null | undefined, opts: { sign?: boolean } = {}): string {
  return usd(v, { ...opts, cents: v != null && Math.abs(v) < 1000 })
}

/** Splits a dollar amount into its whole and decimal parts for the big-serif style: ["$128,486", ".07"]. */
export function usdParts(v: number): [string, string] {
  const s = usd2.format(Math.abs(v))
  const i = s.lastIndexOf('.')
  const whole = (v < 0 ? MINUS : '') + s.slice(0, i)
  return [whole, s.slice(i)]
}

/** "$4.2M", "$860k", "$12" */
export function compactUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const abs = Math.abs(v)
  const sign = v < 0 ? MINUS : ''
  if (abs >= 1e9) return `${sign}$${trim(abs / 1e9)}B`
  if (abs >= 1e6) return `${sign}$${trim(abs / 1e6)}M`
  if (abs >= 1e3) return `${sign}$${trim(abs / 1e3, abs >= 1e5 ? 0 : 1)}k`
  return `${sign}$${num0.format(abs)}`
}

function trim(n: number, digits = 1) {
  return n.toFixed(digits).replace(/\.0+$/, '')
}

/** Fraction -> "−7.8%". */
export function pct(v: number | null | undefined, opts: { sign?: boolean; digits?: number } = {}): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const digits = opts.digits ?? 1
  const s = (Math.abs(v) * 100).toFixed(digits)
  if (v < 0 && Number(s) !== 0) return MINUS + s + '%'
  return (opts.sign && v > 0 ? '+' : '') + s + '%'
}

/** Probability 0..1 -> "31%" (with "<1%" / ">99%" at the edges). */
export function prob(p: number | null | undefined): string {
  if (p == null || !Number.isFinite(p)) return '—'
  if (p > 0 && p < 0.01) return '<1%'
  if (p < 1 && p > 0.99) return '>99%'
  return `${Math.round(p * 100)}%`
}

/** Plain-English reading of a probability: 0.31 -> "roughly 1 in 3". */
export function oddsInWords(p: number): string {
  if (p >= 0.97) return 'almost certain'
  if (p <= 0.03) return 'very unlikely'
  if (p >= 0.5) {
    const q = 1 - p
    const n = Math.round(1 / q)
    if (p >= 0.7) return `about ${n - 1} in ${n}`
    return p >= 0.58 ? 'more likely than not' : 'roughly a coin flip'
  }
  const n = Math.round(1 / p)
  if (n === 2) return 'roughly a coin flip'
  return `roughly 1 in ${n}`
}

export function num(v: number, digits = 0): string {
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(v)
}

export function shortDate(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  const sameYear = d.getFullYear() === new Date().getFullYear()
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(sameYear ? {} : { year: 'numeric' }) })
}

export function relativeTime(iso?: string | null): string {
  if (!iso) return 'never'
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return '—'
  const s = Math.round((Date.now() - t) / 1000)
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  return `${Math.round(s / 86400)} d ago`
}

export function daysUntil(iso?: string | null): number | null {
  if (!iso) return null
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return null
  return Math.ceil((t - Date.now()) / 86400000)
}

export function shortAddress(a?: string | null, n = 4): string {
  if (!a) return ''
  return a.length <= n * 2 + 1 ? a : `${a.slice(0, n)}…${a.slice(-n)}`
}

export const VENUE_LABEL: Record<string, string> = {
  polymarket: 'Polymarket',
  kalshi: 'Kalshi',
  dflow: 'Kalshi · DFlow',
  jupiter: 'Jupiter',
  phoenix: 'Phoenix',
  world: 'World',
}

export const PROVIDER_LABEL: Record<string, string> = {
  solana: 'Solana wallet',
  trading212: 'Trading 212',
  ibkr: 'Interactive Brokers',
  csv: 'CSV import',
  coingecko: 'CoinGecko',
  evm: 'EVM wallet',
  manual: 'Manual',
  demo: 'Demo',
}
