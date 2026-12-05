import { memo } from 'react'
import { Link } from 'react-router-dom'
import { compactUsd, prob, usd, VENUE_LABEL } from '@/lib/format'
import type { Market } from '@/lib/types'
import { cn } from '@/lib/utils'
import { AssetLogo } from './AssetLogo'
import { cents, cleanQuestion, DeltaChip, endsLabel, flashClass, marketPath, MarketArt, noPrice, useFlash, VenueMark, yesPrice } from './MarketThumb'

export interface CardImpact {
  symbol: string
  usd: number
  logoUrl?: string | null
  outcome?: 'YES' | 'NO'
}

export const MarketCard = memo(function MarketCard({
  market: m,
  impact,
  className,
  artPriority = 'auto',
  grow = false,
}: {
  market: Market
  impact?: CardImpact | null
  className?: string
  /** 'low' for cards that start below the fold, so they never compete with the first screen's images */
  artPriority?: 'low' | 'auto' | 'high'
  /** grow the odds bar in on mount (cards that play the grid entrance); others render it static */
  grow?: boolean
}) {
  const flash = useFlash(m.prob_yes)
  const href = marketPath(m.id)
  const ends = endsLabel(m.end_date)
  const label = m.category ? (m.category === 'tech' ? 'TECH & AI' : m.category.toUpperCase()) : null
  return (
    <div
      className={cn(
        // hover: 3px lift + bronze border tint, press: .98 (motion.css; translate/scale props, no shadow or glow)
        'm-lift m-tint m-press group relative flex h-full flex-col overflow-hidden rounded-xl border border-[#2A2724] bg-[#161514]',
        className,
      )}
    >
      <div className="relative h-[120px] shrink-0 overflow-hidden">
        <MarketArt market={m} width={360} priority={artPriority} className="absolute inset-0 transition-transform duration-700 ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:scale-[1.04] motion-reduce:transition-none" />
        <div className="absolute inset-0 bg-gradient-to-b from-[#161514]/0 from-35% to-[#161514]" />
        {label && (
          <span className="absolute top-3 left-3 inline-flex h-[22px] items-center rounded-[5px] bg-[#0E0D0C]/90 px-2 font-mono text-[10px] tracking-[0.06em] text-gold-light">
            {label}
          </span>
        )}
        <VenueMark venue={m.venue} size={24} className="absolute top-3 right-3 shadow-[0_2px_8px_rgba(0,0,0,0.4)]" />
      </div>

      <div className="flex flex-1 flex-col gap-3 px-4 pt-1 pb-4">
        <Link to={href} className="line-clamp-2 min-h-[2.6em] text-[15px] leading-[1.3] font-medium text-text-light after:absolute after:inset-0 after:content-[''] hover:text-white">
          {cleanQuestion(m.question)}
        </Link>
        <div className="flex items-end justify-between gap-2">
          <div className="flex items-baseline gap-1.5">
            <span className={cn('font-display text-[34px] leading-none text-text-light tabular', flashClass(flash))}>{prob(m.prob_yes)}</span>
            <span className="text-[12px] text-text-dim">chance</span>
          </div>
          <DeltaChip pts={m.change_24h} />
        </div>
        <div className="h-1 overflow-hidden rounded-sm bg-[#2A2724]">
          {/* CSS scale from the left (motion.css .m-grow-x): no motion component per card, live re-prices ease */}
          <div
            className="m-grow-x h-full w-full rounded-sm bg-gradient-to-r from-[#7A5230] to-[#E3C79A]"
            style={{ scale: `${Math.max(0.01, Math.min(1, m.prob_yes))} 1`, animationName: grow ? undefined : 'none', ['--m-delay' as string]: '180ms' }}
          />
        </div>
        <div className="relative z-10 grid grid-cols-2 gap-2">
          <Link to={`${href}?side=yes`} className="grid h-[34px] place-items-center rounded-md bg-up/8 text-[13px] font-medium text-up transition-colors duration-200 hover:bg-up/16">
            Yes {cents(yesPrice(m))}
          </Link>
          <Link to={`${href}?side=no`} className="grid h-[34px] place-items-center rounded-md bg-down/8 text-[13px] font-medium text-down transition-colors duration-200 hover:bg-down/16">
            No {cents(noPrice(m))}
          </Link>
        </div>
        <div className="mt-auto flex items-center justify-between gap-2 border-t border-[#2A2724] pt-2.5">
          <span className="truncate font-mono text-[10px] tracking-[0.06em] text-text-dim" title={VENUE_LABEL[m.venue]}>
            {compactUsd(m.volume_usd).toUpperCase()} VOL{ends ? ` · ENDS ${ends}` : ''}
          </span>
          {impact && Math.abs(impact.usd) >= 1 && (
            <span className="relative z-10 flex shrink-0 items-center gap-1.5" title={`${impact.symbol} if ${impact.outcome ?? 'YES'}: ${usd(impact.usd, { sign: true })}`}>
              <AssetLogo symbol={impact.symbol} logoUrl={impact.logoUrl} size={18} />
              <span className={cn('font-mono text-[11px] tabular', impact.usd < 0 ? 'text-down' : 'text-up')}>{usd(impact.usd, { sign: true })}</span>
            </span>
          )}
        </div>
      </div>
    </div>
  )
})

export default MarketCard
