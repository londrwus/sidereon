/**
 * Demo book + markets shared by the top-half landing scenes (ticker, hero app window, scanner, heatmap).
 * Kept in one place so the numbers agree across sections:
 *  - each position's "if yes" hit in the hero table = its heatmap cell (e.g. NVDA × AI bubble = −17.3% of $23,046 = −$3,987);
 *  - venue odds match the scanner rows (heatmap/event column show the venue the odds come from);
 *  - volumes in the heatmap tooltip match the scanner's volume column.
 */

export type Venue = 'polymarket' | 'kalshi'

export const VENUE_NAME: Record<Venue, string> = { polymarket: 'Polymarket', kalshi: 'Kalshi' }

/** Square brand marks in /assets/marks (64px webp). */
export const MARK = (key: string) => `/assets/marks/${key}.webp`

export type Category = 'Macro' | 'Crypto' | 'Tech' | 'Politics' | 'Commodities'

export type Market = {
  id: string
  title: string
  short: string
  category: Category
  ends: string
  /** sort key for "Ending soon" (days from now) */
  endsIn: number
  /** sort key for "New" (days since listing) */
  listed: number
  thumb: string
  poly: number
  kalshi: number | null
  d24: number
  /** $M traded */
  vol: number
  linked: string[]
  spark: number[]
}

export const MARKETS: Market[] = [
  { id: 'fed', title: 'Fed cuts in January?', short: 'Fed cuts Jan', category: 'Macro', ends: 'JAN 28', endsIn: 54, listed: 41, thumb: 'economy', poly: 41, kalshi: 36, d24: 12, vol: 18.9, linked: ['QQQ', 'TLT'], spark: [8, 8, 10, 10, 12, 12, 14, 16, 18, 20, 24, 26] },
  { id: 'rec', title: 'Recession in 2027?', short: 'Recession 2027', category: 'Macro', ends: "DEC 31 '27", endsIn: 756, listed: 88, thumb: 'economy', poly: 33, kalshi: 30, d24: -2, vol: 1.2, linked: ['VWRL', 'SPY'], spark: [14, 14, 16, 14, 14, 12, 12, 14, 12, 12, 12, 10] },
  { id: 'chip', title: 'Chip export limits by June?', short: 'Chip limits June', category: 'Tech', ends: 'JUN 30', endsIn: 207, listed: 3, thumb: 'tech', poly: 31, kalshi: null, d24: 4, vol: 4.2, linked: ['NVDA', 'AMD'], spark: [10, 10, 10, 12, 12, 12, 14, 14, 14, 16, 16, 18] },
  { id: 'btc', title: 'Bitcoin below $45k by Dec 31?', short: 'BTC < $45k Dec', category: 'Crypto', ends: 'DEC 31', endsIn: 26, listed: 19, thumb: 'crypto', poly: 56, kalshi: 52, d24: 3, vol: 13.1, linked: ['BTC', 'MSTR'], spark: [12, 12, 14, 14, 16, 14, 16, 16, 18, 18, 18, 20] },
  { id: 'sol', title: 'SOL ETF approved in 2026?', short: 'SOL ETF 2026', category: 'Crypto', ends: 'DEC 31', endsIn: 26, listed: 64, thumb: 'crypto', poly: 58, kalshi: 62, d24: 1, vol: 9.6, linked: ['SOL', 'JUP'], spark: [16, 16, 16, 18, 18, 18, 18, 20, 20, 20, 20, 20] },
  { id: 'oil', title: 'Oil above $100 in Q1?', short: 'Oil > $100 Q1', category: 'Commodities', ends: 'MAR 31', endsIn: 116, listed: 9, thumb: 'geopolitics', poly: 12, kalshi: 14, d24: 0, vol: 2.3, linked: ['XOM', 'USO'], spark: [8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8] },
  { id: 'shut', title: 'Government shutdown by Feb 1?', short: 'Shutdown Feb', category: 'Politics', ends: 'FEB 1', endsIn: 58, listed: 6, thumb: 'politics', poly: 27, kalshi: 24, d24: -1, vol: 6.8, linked: ['SPY', 'TLT'], spark: [12, 12, 12, 14, 14, 12, 12, 12, 10, 12, 12, 10] },
]

/** Events in the heatmap / hero event column (odds from the venue shown). */
export type BookEvent = { id: string; label: string; question: string; venue: Venue; odds: number; vol: number }

export const EVENTS: BookEvent[] = [
  { id: 'rec', label: 'Recession 2027', question: 'Recession in 2027?', venue: 'kalshi', odds: 30, vol: 1.2 },
  { id: 'ai', label: 'AI bubble 2026', question: 'AI bubble burst in 2026?', venue: 'polymarket', odds: 23, vol: 3.9 },
  { id: 'btc', label: 'BTC < $45k Dec', question: 'Bitcoin below $45k by Dec 31?', venue: 'polymarket', odds: 56, vol: 13.1 },
  { id: 'fed', label: 'Fed cuts Jan', question: 'Fed cuts in January?', venue: 'polymarket', odds: 41, vol: 18.9 },
  { id: 'sol', label: 'SOL ETF 2026', question: 'SOL ETF approved in 2026?', venue: 'kalshi', odds: 62, vol: 9.6 },
]

export type Holding = { ticker: string; name: string; where: string; value: number; mark: string }

export const HOLDINGS: Holding[] = [
  { ticker: 'NVDA', name: 'NVIDIA', where: 'Trading 212', value: 23046, mark: 'nvda' },
  { ticker: 'BTC', name: 'Bitcoin', where: 'Phantom', value: 21386, mark: 'btc' },
  { ticker: 'SOL', name: 'Solana', where: 'Solflare', value: 21620, mark: 'sol' },
  { ticker: 'TSLA', name: 'Tesla', where: 'IBKR', value: 10322, mark: 'tsla' },
  { ticker: 'VWRL', name: 'Vanguard FTSE All-World', where: 'Trading 212', value: 28640, mark: 'vwrl' },
  { ticker: 'QQQ', name: 'Invesco QQQ', where: 'IBKR', value: 23472, mark: 'qqq' },
]

/** $ change to each holding if the event resolves YES (rows = HOLDINGS, columns = EVENTS; null = no exposure). */
export const IMPACT: (number | null)[][] = [
  [-1120, -3987, -210, 380, null],
  [-1840, -640, -2160, 520, 410],
  [-920, -380, -1310, 260, 3070],
  [-1586, -1210, -90, 310, null],
  [-3964, -1420, null, 620, null],
  [-2050, -1980, null, 1240, null],
]

/** Total book = the six holdings above + $0.07 cash dust = $128,486.07. */
export const BOOK_TOTAL = 128486.07

/** Cost of buying enough YES (loss) or NO (gain) shares to pay out |impact| if the event resolves that way. */
export function hedgeCost(impact: number, odds: number) {
  return Math.round(Math.abs(impact) * (impact < 0 ? odds : 100 - odds) / 100)
}

export const usd = (v: number, digits = 0) =>
  `${v < 0 ? '−' : v > 0 ? '+' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`
