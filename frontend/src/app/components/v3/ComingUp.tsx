// Platform v3 (shell+today): "Coming up for your money" (Pen XuXcl, component X5v5tu). A date axis with a dot per
// event and one node each: date, painting, short title, big %, and the $ the outcome that hurts most would move.
import { memo, useRef, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRightIcon } from '@phosphor-icons/react'
import { prob, usd } from '@/lib/format'
import type { TimelineEvent } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useFlash } from '../../motion'
import { explorePath } from '../../store/ui'
import { MarketArt } from '../v2/MarketThumb'
import { Skeleton } from '../v2/Skeleton'
import { quietClass, TierBadge, tierNote } from './Tier'

/** "DEC 31 · 25D", "DEC '27" (another year, far out), "OPEN" (no date). */
export function whenLabel(e: Pick<TimelineEvent, 'date' | 'days_away'>): string {
  if (!e.date) return 'Open'
  const d = new Date(e.date)
  if (Number.isNaN(d.getTime())) return 'Open'
  const month = d.toLocaleDateString('en-US', { month: 'short' })
  if (d.getFullYear() !== new Date().getFullYear() && (e.days_away ?? 0) > 120) return `${month} ’${String(d.getFullYear()).slice(2)}`
  const day = `${month} ${d.getDate()}`
  return e.days_away != null && e.days_away >= 0 ? `${day} · ${e.days_away}D` : day
}

/** $ impact chip: red for a loss, green for a gain. */
export function ImpactChip({ usd: v, className }: { usd: number; className?: string }) {
  return (
    <span className={cn('rounded px-1.5 py-0.5 font-mono text-[11px] tabular', v < 0 ? 'bg-down/12 text-down' : 'bg-up/12 text-up', className)}>
      {usd(v, { sign: true })}
    </span>
  )
}

export const ComingUpNode = memo(function ComingUpNode({ e, className, style }: { e: TimelineEvent; className?: string; style?: CSSProperties }) {
  const probRef = useRef<HTMLSpanElement>(null)
  useFlash(probRef, e.prob)
  const soon = e.days_away != null && e.days_away <= 30
  const m = e.materiality
  const note = e.bet ? `Your bet · ${e.bet === 'yes' ? 'Yes' : 'No'}` : tierNote(m, e.prob)
  return (
    <Link to={explorePath(e.market_id)} style={style} className={cn('group m-press flex min-w-0 flex-col gap-2.5', quietClass(m), className)}>
      <span className="flex items-center justify-between gap-2">
        <span className={cn('truncate font-mono text-[10px] tracking-[0.08em] uppercase', soon ? 'text-gold-light' : 'text-text-dim')}>{whenLabel(e)}</span>
        {m && <TierBadge tier={m.tier} />}
      </span>
      <MarketArt
        market={{ id: e.market_id, image: e.image, category: e.category ?? null }}
        width={170}
        priority="low"
        className="aspect-[166/86] w-full rounded-lg ring-1 ring-white/8"
        imgClassName="transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:scale-[1.04] motion-reduce:transition-none"
      />
      <span className="truncate text-[13px] font-medium text-text-light group-hover:text-white" title={e.title}>
        {e.title}
      </span>
      <span className="flex items-center justify-between gap-2">
        <span ref={probRef} className="font-display text-[22px] leading-none text-gold-light tabular">
          {prob(e.prob)}
        </span>
        {Math.abs(e.impact_usd) >= 1 && <ImpactChip usd={e.impact_usd} />}
      </span>
      {note && (
        <span className={cn('-mt-1 truncate font-mono text-[9.5px] tracking-[0.06em] uppercase', m?.tier === 'watch' || e.bet ? 'text-[#C9AE84]' : 'text-text-dim')}>{note}</span>
      )}
    </Link>
  )
})

export interface ComingUpProps {
  events: TimelineEvent[]
  loading?: boolean
  /** "All events" link */
  allTo?: string
  className?: string
  /** play the entrance (first visit, or replacing a skeleton) */
  animate?: boolean
}

export function ComingUp({ events, loading, allTo = '/app/future', className, animate }: ComingUpProps) {
  const list = events.slice(0, 5)
  return (
    <section className={cn('flex flex-col rounded-xl border border-[#2A2724] bg-[#161514] p-6', className)}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-display text-[22px] leading-none text-text-light">Coming up for your money</h2>
        <Link to={allTo} className="inline-flex items-center gap-1 text-[12.5px] font-medium text-gold-light hover:underline">
          All events <ArrowRightIcon className="size-3.5" />
        </Link>
      </div>
      {loading && !list.length ? (
        <div className="mt-7 grid grid-cols-5 gap-4">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="flex flex-col gap-2.5">
              <Skeleton className="h-2.5 w-16" />
              <Skeleton className="aspect-[166/86] w-full rounded-lg" />
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-5 w-12" />
            </div>
          ))}
        </div>
      ) : list.length ? (
        <div className="mt-6">
          {/* the axis: one dot above each node (gold = within 30 days) */}
          <div className="relative mb-3 grid gap-4" style={{ gridTemplateColumns: `repeat(${list.length}, minmax(0, 1fr))` }} aria-hidden>
            <span className={cn('absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-[#2A2724]', animate && 'm-grow-x')} style={{ transformOrigin: 'left center' }} />
            {list.map((e, i) => (
              <span
                key={e.market_id}
                className={cn('relative size-2 rounded-full ring-4 ring-[#161514]', e.days_away != null && e.days_away <= 30 ? 'bg-[#E3C79A]' : 'bg-[#5E5A54]', animate && 'm-enter')}
                style={{ ['--i' as string]: i, ['--m-delay' as string]: '120ms' } as CSSProperties}
              />
            ))}
          </div>
          <div className="grid gap-4" style={{ gridTemplateColumns: `repeat(${list.length}, minmax(0, 1fr))` }}>
            {list.map((e, i) => (
              <ComingUpNode key={e.market_id} e={e} className={animate ? 'm-enter' : undefined} style={animate ? ({ ['--i' as string]: i, ['--m-delay' as string]: '160ms' } as CSSProperties) : undefined} />
            ))}
          </div>
        </div>
      ) : (
        <div className="mt-6 flex items-center gap-4 rounded-lg border border-dashed border-[#2A2724] p-5">
          <img src="/assets/objects/telescope.webp" alt="" width={56} height={56} className="size-14 object-contain" />
          <div className="flex flex-col gap-1">
            <span className="text-[14px] text-text-light">Nothing on the horizon</span>
            <span className="font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">Re-checked every few minutes</span>
          </div>
        </div>
      )}
    </section>
  )
}

export default ComingUp
