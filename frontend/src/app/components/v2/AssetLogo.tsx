import { useState, type SyntheticEvent } from 'react'
import type { AssetClass } from '@/lib/types'
import { cn } from '@/lib/utils'

/** Local logos shipped in public/assets (used when the backend gives no logo_url). */
const TOKENS = new Set(['aapl', 'btc', 'eth', 'jup', 'nvda', 'qqq', 'sol', 'tsla', 'usdc', 'vwrl'])
const MARKS = new Set(['btc', 'nvda', 'qqq', 'sol', 'tsla', 'vwrl'])
const PROVIDERS: Record<string, string> = {
  phantom: 'phantom',
  solflare: 'solflare',
  backpack: 'backpack',
  solana: 'phantom',
  trading212: 'trading212',
  ibkr: 'interactivebrokers',
  interactivebrokers: 'interactivebrokers',
  coinbase: 'coinbase',
  coinmarketcap: 'coinmarketcap',
  csv: 'coinmarketcap',
  polymarket: 'polymarket',
  kalshi: 'kalshi',
  jupiter: 'jup',
  jup: 'jup',
  phoenix: 'phoenix',
  dflow: 'jup',
  world: 'world',
}

/** Logo for a venue / wallet / broker key (polymarket, kalshi, phantom, trading212, ibkr, ...). */
export function venueLogo(key?: string | null): string | null {
  const k = (key ?? '').toLowerCase().replace(/[^a-z0-9]/g, '')
  return PROVIDERS[k] ? `/assets/venues/${PROVIDERS[k]}.webp` : null
}

const TINTS: Record<string, [string, string]> = {
  crypto: ['#2A2216', '#D8B57A'],
  stablecoin: ['#16222A', '#8FB8D8'],
  equity: ['#1E2620', '#9FC7A6'],
  etf: ['#22202A', '#B7A8D8'],
  cash: ['#232220', '#C9C3B8'],
  prediction: ['#2A1E1A', '#E0A48A'],
  other: ['#232220', '#C9C3B8'],
}

export function localMark(symbol?: string | null): string | null {
  const k = (symbol ?? '').toLowerCase()
  if (TOKENS.has(k)) return `/assets/tokens/${k}.webp`
  return MARKS.has(k) ? `/assets/marks/${k}.webp` : null
}

// Logos fade in once decoded instead of popping in. Direct DOM writes (no React state per image), and an image that is
// already decoded at mount (cached revisit) is shown at once, so nothing blinks.
const showImg = (img: HTMLImageElement | null) => {
  if (img && img.complete && img.naturalWidth > 0) img.style.opacity = '1'
}
const onImgLoad = (e: SyntheticEvent<HTMLImageElement>) => {
  e.currentTarget.style.opacity = '1'
}

export interface AssetLogoProps {
  symbol: string
  logoUrl?: string | null
  assetClass?: AssetClass | string | null
  size?: number
  /** square-ish (radius 8) instead of a circle, e.g. for market images */
  square?: boolean
  className?: string
}

/** Token / ticker logo with a graceful monogram fallback. */
export function AssetLogo({ symbol, logoUrl, assetClass, size = 28, square, className }: AssetLogoProps) {
  const candidates = [logoUrl, localMark(symbol)].filter(Boolean) as string[]
  const [failed, setFailed] = useState<string[]>([])
  const src = candidates.find((c) => !failed.includes(c))
  const [bg, fg] = TINTS[assetClass ?? 'other'] ?? TINTS.other
  const letters = (symbol || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, symbol.length > 4 ? 2 : 3).toUpperCase() || '?'
  const radius = square ? Math.min(8, size / 4) : size / 2
  return (
    <span
      className={cn('relative inline-grid shrink-0 place-items-center overflow-hidden ring-1 ring-white/8', className)}
      style={{ width: size, height: size, borderRadius: radius, background: src ? '#1C1B19' : bg }}
      aria-hidden
    >
      {src ? (
        <img
          key={src}
          src={src}
          alt=""
          width={size}
          height={size}
          loading="lazy"
          decoding="async"
          ref={showImg}
          onLoad={onImgLoad}
          onError={() => setFailed((f) => [...f, src])}
          style={{ opacity: 0 }}
          className="size-full object-cover transition-opacity duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none"
        />
      ) : (
        <span className="font-mono font-semibold tracking-tight" style={{ color: fg, fontSize: Math.max(8, size * (letters.length > 2 ? 0.3 : 0.36)) }}>
          {letters}
        </span>
      )}
    </span>
  )
}

export default AssetLogo
