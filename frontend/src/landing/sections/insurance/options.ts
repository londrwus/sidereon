import type { CSSProperties } from 'react'

/*
 * The four protection options shown in the table; picking a row loads its hedge ticket.
 * Ticket outcomes: "Protected" = Without + payout − pay if it happens, Without − pay if it doesn’t (a perp short also
 * gives back what the short loses as the market rises).
 */
export type Tier = 'watch' | 'act'

export interface Option {
  title: string
  thumb: { src: string; bg?: string; style?: CSSProperties }
  tier: Tier
  venue: string
  odds: number
  note?: string
  hit: number
  get: string
  via: string
  logo: string
  pay: number
  ticket: {
    /** Header chip, e.g. "Solana · Jupiter". */
    rail: string
    /** Last part of the "venue · odds" line. */
    tail: string
    pay: number
    get: number
    happens: readonly [without: number, protectedValue: number]
    doesnt: readonly [without: number, protectedValue: number]
  }
}

const JUP = '/assets/venues/jup.webp'

export const OPTIONS: Option[] = [
  {
    title: 'China invades Taiwan by 2027',
    thumb: { src: '/assets/landing/insurance/taiwan.webp' },
    tier: 'watch',
    venue: 'Polymarket',
    odds: 9,
    note: 'Matters above 23%',
    hit: 16435,
    get: '15,999 YES',
    via: 'Jupiter · Solana',
    logo: JUP,
    pay: 1440,
    ticket: { rail: 'Solana · Jupiter', tail: 'hits NVDA', pay: 1440, get: 15999, happens: [-16435, -1876], doesnt: [5800, 4360] },
  },
  {
    title: 'Bitcoin hits $100k by 2027',
    thumb: { src: '/assets/tokens/btc.webp', bg: '#F7931A' },
    tier: 'watch',
    venue: 'Polymarket',
    odds: 28,
    note: 'Worth keeping an eye on',
    hit: 11845,
    get: '3,475 NO',
    via: 'Jupiter · Solana',
    logo: JUP,
    pay: 2502,
    ticket: { rail: 'Solana · Jupiter', tail: 'hits BTC', pay: 2502, get: 3475, happens: [-11845, -10872], doesnt: [6900, 4398] },
  },
  {
    title: 'Recession in 2027',
    thumb: { src: '/assets/categories/sm/economy.webp', style: { objectPosition: '88% 70%', transform: 'scale(1.5)', transformOrigin: '88% 70%' } },
    tier: 'watch',
    venue: 'Kalshi',
    odds: 26,
    note: 'Large, but the estimate is uncertain',
    hit: 9957,
    get: 'Short SOL-PERP',
    via: 'Phoenix · $20,249 notional',
    logo: '/assets/venues/phoenix.webp',
    pay: 14,
    ticket: { rail: 'Solana · Phoenix perp', tail: 'short SOL-PERP', pay: 14, get: 7087, happens: [-9957, -2884], doesnt: [5600, 3400] },
  },
  {
    title: 'AI bubble burst in 2026',
    thumb: { src: '/assets/landing/insurance/ai-bubble.webp' },
    tier: 'act',
    venue: 'Polymarket',
    odds: 35,
    hit: 7882,
    get: '6,780 YES',
    via: 'Jupiter · Solana',
    logo: JUP,
    pay: 2502,
    ticket: { rail: 'Solana · Jupiter', tail: 'hits SOL', pay: 2501, get: 6777, happens: [-7874, -3598], doesnt: [6400, 3899] },
  },
]

/** The ticket opens on the one option we'd act on. */
export const DEFAULT_PICK = OPTIONS.findIndex((o) => o.tier === 'act')
