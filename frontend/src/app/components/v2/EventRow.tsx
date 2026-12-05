import { memo, useRef, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { prob, usd, VENUE_LABEL } from '@/lib/format'
import type { EventRisk } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useFlash } from '../../motion'
import { cleanQuestion, deltaLabel, deltaTone, marketPath, MarketThumb } from './MarketThumb'

/** The outcome that moves the portfolio most and its dollar impact. */
export function worstOutcome(e: EventRisk): { outcome: 'YES' | 'NO'; usd: number } | null {
  const y = e.portfolio_impact_yes_usd
  const n = e.portfolio_impact_no_usd
  if (!y && !n) return null
  if (Math.min(y, n) < 0) return y <= n ? { outcome: 'YES', usd: y } : { outcome: 'NO', usd: n }
  return Math.abs(y) >= Math.abs(n) ? { outcome: 'YES', usd: y } : { outcome: 'NO', usd: n }
}

export const EventRow = memo(function EventRow({ risk, compact, className, style }: { risk: EventRisk; compact?: boolean; className?: string; style?: CSSProperties }) {
  const m = risk.market
  const leg = worstOutcome(risk)
  const probRef = useRef<HTMLSpanElement>(null)
  // live odds change: 600 ms up/down tint behind the number only (no re-render, no colour swap on the text)
  useFlash(probRef, m.prob_yes)
  const size = compact ? 36 : 44
  return (
    <Link
      to={marketPath(m.id)}
      style={style}
      className={cn('group m-press flex items-center gap-3 border-b border-[#2A2724] last:border-0', compact ? 'py-2.5' : 'py-3', className)}
    >
      <MarketThumb market={m} size={size} className="transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:scale-[1.04] motion-reduce:transition-none" />
      <div className="min-w-0 flex-1 space-y-1">
        <div className={cn('truncate font-medium text-text-light transition-colors group-hover:text-white', compact ? 'text-[13px]' : 'text-[13.5px]')} title={cleanQuestion(m.question)}>
          {cleanQuestion(m.question)}
        </div>
        <div className="flex items-center gap-1.5 font-mono text-[10px] tracking-[0.06em] whitespace-nowrap text-text-dim uppercase">
          {leg && (
            <>
              <span>IF {leg.outcome}</span>
              <span className={cn('text-[11px] tracking-normal', leg.usd < 0 ? 'text-down' : 'text-up')}>{usd(leg.usd, { sign: true })}</span>
              <span>·</span>
            </>
          )}
          <span className="truncate">{VENUE_LABEL[m.venue] ?? m.venue}</span>
        </div>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-0.5">
        <span ref={probRef} className={cn('font-display leading-none text-gold-light tabular', compact ? 'text-[20px]' : 'text-[24px]')}>
          {prob(m.prob_yes)}
        </span>
        <span className={cn('font-mono text-[10px] tabular', deltaTone(m.change_24h))}>{deltaLabel(m.change_24h, 'short')}</span>
      </div>
    </Link>
  )
})

export default EventRow
