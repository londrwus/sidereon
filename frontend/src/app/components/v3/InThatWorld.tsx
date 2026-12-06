// "In that world" card (platform v3, Future, Pen FF7lk right of the cone): the event's painting, what the outcome
// does to the portfolio as one big number, where it hits (logo + bar + $ per holding), the cover that pays in that
// world (pay -> get, bad case now -> after) and the screen's one accent CTA.
import { memo } from 'react'
import { ShieldCheckIcon } from '@phosphor-icons/react'
import { compactUsd, pct, usd } from '@/lib/format'
import type { AssetClass } from '@/lib/types'
import { cn } from '@/lib/utils'
import { GrowBar } from '../../motion'
import { Skel, Tween } from '../RiskKit'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'

export interface WorldHit {
  symbol: string
  usd: number
  logo_url?: string | null
  asset_class?: AssetClass
}

export interface InThatWorldProps {
  /** the world: an event and the outcome assumed */
  world: { market_id: string; title: string; image: string; category?: string | null; side: 'yes' | 'no' } | null
  /** what that outcome does to the portfolio (USD, negative = loss) */
  impact: number
  start: number
  hits: WorldHit[]
  /** the cover that pays in this world; undefined = still pricing, null = none */
  cover?: { cost: number; payout: number } | null
  /** bad case (1 in 20) in this world, without and with the cover (USD change vs today) */
  bad?: { now: number; after: number } | null
  onProtect?: () => void
  /** a belief is on (otherwise this is the biggest risk's world, shown by default) */
  chosen?: boolean
  className?: string
}

function InThatWorldImpl({ world, impact, start, hits, cover, bad, onProtect, chosen, className }: InThatWorldProps) {
  const hurts = impact < 0
  const max = Math.max(1, ...hits.map((h) => Math.abs(h.usd)))
  return (
    <section
      className={cn('flex min-w-0 flex-col gap-5 rounded-[14px] border border-[#2A2724] p-5 sm:p-6', className)}
      style={{ background: 'radial-gradient(70% 45% at 0% 0%, rgba(196,102,75,0.16), rgba(196,102,75,0) 100%), #161514' }}
      data-testid="in-that-world"
      data-impact={Math.round(impact)}
    >
      {!world ? (
        <div className="space-y-4">
          <div className="flex items-center gap-4">
            <Skel className="size-16" />
            <Skel className="h-10 w-40" />
          </div>
          {[0, 1, 2, 3].map((i) => (
            <Skel key={i} className="h-6" />
          ))}
        </div>
      ) : (
        <>
          <div key={world.market_id + world.side} className="m-fade-in flex items-center gap-4">
            <MarketThumb market={{ image: world.image, category: world.category ?? 'other', question: world.title }} size={64} rounded />
            <div className="min-w-0">
              <div className="truncate font-mono text-[10px] tracking-[0.08em] text-[#A9A49B] uppercase">
                {chosen ? 'If you’re right' : 'Biggest risk'} · {world.side === 'yes' ? '' : 'not '}
                {world.title}
              </div>
              <div className="mt-1 flex items-baseline gap-2">
                <span className={cn('font-display text-[38px] leading-none', hurts ? 'text-down' : 'text-up')}>
                  <Tween value={impact} format={(v) => usd(v, { sign: true })} duration={0.35} />
                </span>
                {start > 0 && <span className={cn('font-mono text-[12px]', hurts ? 'text-down' : 'text-up')}>{pct(impact / start, { sign: true })}</span>}
              </div>
            </div>
          </div>

          <div>
            <div className="font-mono text-[10px] tracking-[0.08em] text-[#8C8880]">{hurts ? 'WHERE IT HITS' : 'WHERE IT HELPS'}</div>
            <div className="mt-3 flex flex-col gap-3">
              {hits.slice(0, 5).map((h, i) => (
                <div key={h.symbol} className="m-enter flex items-center gap-3" style={{ ['--i' as string]: i }}>
                  <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={22} />
                  <span className="w-12 shrink-0 truncate text-[13px] font-medium text-text-light">{h.symbol}</span>
                  <div className="h-[5px] flex-1 overflow-hidden rounded-full bg-[#24221F]">
                    <GrowBar i={i} delay={120} value={Math.abs(h.usd) / max} className={cn('h-full w-full rounded-full', h.usd < 0 ? 'bg-[#D9775C]' : 'bg-[#8FBF8A]')} />
                  </div>
                  <span className={cn('w-[64px] shrink-0 text-right font-mono text-[12px] tabular', h.usd < 0 ? 'text-down' : 'text-up')}>{usd(h.usd, { sign: true })}</span>
                </div>
              ))}
              {!hits.length && <div className="text-[13px] text-[#8C8880]">Barely moves your holdings</div>}
            </div>
          </div>

          {hurts && (
            <button
              type="button"
              onClick={onProtect}
              className="m-press flex items-center gap-3 rounded-[10px] border border-[#2A2724] bg-[#121110] px-3.5 py-3 text-left transition-colors hover:border-[#3A3229]"
            >
              <img src="/assets/objects/coins.webp" alt="" width={44} height={44} loading="lazy" decoding="async" className="h-9 w-11 shrink-0 object-contain" />
              {cover === undefined ? (
                <div className="flex-1 space-y-1.5">
                  <Skel className="h-4 w-40" />
                  <Skel className="h-3 w-28" />
                </div>
              ) : cover ? (
                <div key="cover" className="m-fade-in min-w-0 flex-1">
                  <div className="text-[14.5px] text-text-light tabular">
                    Pay {usd(cover.cost)} → get <span className="text-gold-light">{usd(cover.payout)}</span>
                  </div>
                  {bad && (
                    <div className="mt-0.5 font-mono text-[10px] tracking-[0.06em] text-[#8C8880]">
                      BAD CASE <span className="text-down">{compactUsd(bad.now)}</span> → <span className="text-gold-light">{compactUsd(bad.after)}</span>
                    </div>
                  )}
                </div>
              ) : (
                <div className="flex-1 text-[13px] text-[#8C8880]">No cover priced yet</div>
              )}
            </button>
          )}

          <div className="mt-auto">
            {hurts ? (
              <button type="button" className="btn btn-lg btn-accent w-full" onClick={onProtect} disabled={!onProtect}>
                <ShieldCheckIcon /> Protect against this world
              </button>
            ) : (
              <div className="rounded-[10px] border border-[#8FBF8A33] bg-[#141A14] px-4 py-3 font-mono text-[11px] tracking-[0.06em] text-up">THIS WORLD HELPS YOU · NOTHING TO COVER</div>
            )}
          </div>
        </>
      )}
    </section>
  )
}

export const InThatWorld = memo(InThatWorldImpl)
export default InThatWorld
