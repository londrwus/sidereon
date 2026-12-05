import { useEffect, useRef, useState, type CSSProperties } from 'react'
import type { Market, Venue } from '@/lib/types'
import { categoryImage } from '@/lib/types'
import { sizedImage } from '@/lib/img'
import { cn } from '@/lib/utils'

type ThumbMarket = Pick<Market, 'image' | 'category'> & Partial<Pick<Market, 'question' | 'id'>>

function hash(s: string) {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619)
  return h >>> 0
}

/** Category paintings are shared by many markets: give each market its own crop so a grid does not repeat. */
function artStyle(m: ThumbMarket, usingFallback: boolean, zoom: number): CSSProperties | undefined {
  if (!usingFallback || !m.id) return undefined
  const h = hash(m.id)
  const x = 15 + (h % 71)
  const y = 25 + ((h >>> 8) % 51)
  const s = 1 + (((h >>> 16) % 100) / 100) * zoom
  return { objectPosition: `${x}% ${y}%`, transform: `scale(${s.toFixed(2)})`, transformOrigin: `${x}% ${y}%` }
}

const ALIASES: [RegExp, string][] = [
  [/rate|fed|inflation|cpi|gdp|recession|econom|jobs|stock|earn/i, 'economy'],
  [/ai|chip|tech|robot|software/i, 'tech'],
  [/crypto|bitcoin|btc|eth|sol|stable|defi/i, 'crypto'],
  [/elect|politic|congress|senate|president/i, 'politics'],
  [/war|geopolit|world|tariff|trade|china|russia|iran/i, 'geopolitics'],
  [/sport|nfl|nba|soccer|football/i, 'sports'],
  [/culture|movie|music|award|celebr/i, 'culture'],
]

/** Category painting for a market, mapping legacy/free-form categories onto the eight art keys. */
export function categoryArt(category?: string | null): string {
  const direct = categoryImage(category)
  if (!category || !direct.endsWith('/other.webp') || category === 'other') return direct
  const hit = ALIASES.find(([re]) => re.test(category))
  return categoryImage(hit ? hit[1] : 'other')
}

/** Kalshi questions sometimes carry markdown bold markers. */
export function cleanQuestion(q: string) {
  return q.replace(/\*\*/g, '').replace(/\s+/g, ' ').trim()
}

/** Market image with the category painting as fallback (also when the image fails to load). */
export function MarketThumb({
  market,
  size = 40,
  rounded = true,
  className,
  priority = 'auto',
}: {
  market: ThumbMarket
  size?: number
  rounded?: boolean
  className?: string
  /** 'low' for decorative copies (e.g. the ticker's duplicated row) so they never compete with content images */
  priority?: 'low' | 'auto' | 'high'
}) {
  const fallback = categoryArt(market.category)
  const primary = market.image ? sizedImage(market.image, size) : fallback
  const [src, setSrc] = useState(primary)
  useEffect(() => setSrc(primary), [primary])
  return (
    <span
      className={cn('relative inline-block shrink-0 overflow-hidden bg-[#1C1B19] ring-1 ring-white/8', className)}
      style={{ width: size, height: size, borderRadius: rounded ? Math.min(8, size / 4) : 0 }}
    >
      <img
        src={src}
        alt=""
        width={size}
        height={size}
        loading="lazy"
        decoding="async"
        fetchPriority={priority}
        onError={() => src !== fallback && setSrc(fallback)}
        className="size-full object-cover"
        style={artStyle(market, src === fallback, 0.6)}
      />
    </span>
  )
}

/** Header art for a market: its image, else the category painting; falls back on load errors. */
export function MarketArt({ market, className, imgClassName, width = 480 }: { market: ThumbMarket; className?: string; imgClassName?: string; width?: number }) {
  const fallback = categoryArt(market.category)
  const primary = market.image ? sizedImage(market.image, width) : fallback
  const [src, setSrc] = useState(primary)
  useEffect(() => setSrc(primary), [primary])
  return (
    <div className={cn('relative overflow-hidden bg-[#1C1B19]', className)}>
      <img
        src={src}
        alt=""
        loading="lazy"
        decoding="async"
        onError={() => src !== fallback && setSrc(fallback)}
        className={cn('size-full object-cover', imgClassName)}
        style={artStyle(market, src === fallback, 0.35)}
      />
    </div>
  )
}

const VENUE_MARK: Partial<Record<Venue, string>> = {
  polymarket: '/assets/marks/polymarket.webp',
  kalshi: '/assets/marks/kalshi.webp',
  dflow: '/assets/marks/kalshi.webp',
  jupiter: '/assets/logos/jupiter.svg',
  phoenix: '/assets/marks/phoenix.webp',
}

export function VenueMark({ venue, size = 20, className }: { venue: Venue; size?: number; className?: string }) {
  const src = VENUE_MARK[venue]
  return (
    <span className={cn('inline-grid shrink-0 place-items-center overflow-hidden bg-white', className)} style={{ width: size, height: size, borderRadius: Math.max(4, size / 4) }}>
      {src ? <img src={src} alt={venue} width={size} height={size} decoding="async" className="size-full object-cover" /> : <span className="font-mono text-[9px] text-black">{venue[0].toUpperCase()}</span>}
    </span>
  )
}

/** 24h change in points: "▲ 12 pts" / "▼ 3 pts" / "– 0". */
export function deltaLabel(pts: number | null | undefined, unit: 'pts' | 'short' = 'pts'): string {
  const v = Math.round(pts ?? 0)
  if (v === 0) return '– 0'
  const n = Math.abs(v)
  return `${v > 0 ? '▲' : '▼'} ${n}${unit === 'pts' ? (n === 1 ? ' pt' : ' pts') : ''}`
}

export function deltaTone(pts: number | null | undefined) {
  const v = Math.round(pts ?? 0)
  return v > 0 ? 'text-up' : v < 0 ? 'text-down' : 'text-text-dim'
}

export function DeltaChip({ pts, className }: { pts: number | null | undefined; className?: string }) {
  const v = Math.round(pts ?? 0)
  return (
    <span
      className={cn(
        'inline-flex h-5 items-center rounded px-1.5 font-mono text-[11px] whitespace-nowrap tabular',
        v > 0 ? 'bg-up/12 text-up' : v < 0 ? 'bg-down/12 text-down' : 'bg-white/5 text-text-dim',
        className,
      )}
    >
      {deltaLabel(pts)}
    </span>
  )
}

/** Returns 'up' | 'down' for ~1.4s after the value changes (live flash), else null. */
export function useFlash(value: number | null | undefined): 'up' | 'down' | null {
  const prev = useRef(value)
  const [flash, setFlash] = useState<'up' | 'down' | null>(null)
  useEffect(() => {
    const p = prev.current
    prev.current = value
    if (p == null || value == null || Math.abs(value - p) < 0.0005) return
    setFlash(value > p ? 'up' : 'down')
    const t = setTimeout(() => setFlash(null), 1400)
    return () => clearTimeout(t)
  }, [value])
  return flash
}

export function flashClass(f: 'up' | 'down' | null) {
  return f === 'up' ? 'text-up! transition-none' : f === 'down' ? 'text-down! transition-none' : 'transition-colors duration-1000'
}

export function marketPath(id: string) {
  return `/app/markets/${encodeURIComponent(id)}`
}

export function yesPrice(m: Pick<Market, 'prob_yes' | 'outcomes'>) {
  const y = m.outcomes?.find((o) => /^yes$/i.test(o.name))?.price
  return y ?? m.prob_yes
}

export function noPrice(m: Pick<Market, 'prob_yes' | 'outcomes'>) {
  const n = m.outcomes?.find((o) => /^no$/i.test(o.name))?.price
  return n ?? 1 - m.prob_yes
}

export function cents(p: number) {
  const c = p * 100
  if (c > 0 && c < 1) return '<1¢'
  if (c < 100 && c > 99) return '>99¢'
  return `${Math.round(c)}¢`
}

export function endsLabel(iso?: string | null) {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  const sameYear = d.getFullYear() === new Date().getFullYear()
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(sameYear ? {} : { year: 'numeric' }) }).toUpperCase()
}

export default MarketThumb
