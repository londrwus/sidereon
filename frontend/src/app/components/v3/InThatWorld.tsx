// "In that world" card (platform v3, Future, Pen FF7lk right of the cone): the event's painting, what the outcome
// does to the portfolio as one big number, where it hits (logo + bar + $ per holding), the cover that pays in that
// world (pay -> get, bad case now -> after) and the screen's one accent CTA.
import { memo } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRightIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { compactUsd, pct, usd } from '@/lib/format'
import type { AssetClass } from '@/lib/types'
import { cn } from '@/lib/utils'
import { GrowBar, Orbit } from '../../motion'
import { Skel, Tween } from '../RiskKit'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb, marketPath } from '../v2/MarketThumb'

export interface WorldHit {
  symbol: string
  usd: number
  logo_url?: string | null
  asset_class?: AssetClass
}

export interface InThatWorldProps {
  /** the world: an event and the outcome assumed */
  world: { market_id: string; title: string; image: string; category?: string | null; side: 'yes' | 'no'; question?: string } | null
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
  /** reading the belief or computing this world: placeholders, never a $0 that reads as an answer */
  loading?: boolean
  /** the portfolio model could not take this market: say so instead of "helps you" */
  unknown?: boolean
  className?: string
}

function InThatWorldImpl({ world, impact, start, hits, cover, bad, onProtect, chosen, loading, unknown, className }: InThatWorldProps) {
  const settled = !loading && !unknown
  const hurts = settled && impact < 0
  const max = Math.max(1, ...hits.map((h) => Math.abs(h.usd)))
  // under 0.5% of the portfolio, or a cover that pays nothing: not worth protecting (no "Pay $0 -> get $0")
  const small = hurts && ((start > 0 && Math.abs(impact) < 0.005 * start) || (!!cover && cover.payout < 1))
  return (
    <section
      className={cn('flex min-w-0 flex-col gap-5 rounded-[14px] border border-[#2A2724] p-5 sm:p-6', className)}
      style={{ background: 'radial-gradient(70% 45% at 0% 0%, rgba(196,102,75,0.16), rgba(196,102,75,0) 100%), #161514' }}
      data-testid="in-that-world"
      data-impact={Math.round(impact)}
    >
      {!world ? (
        <div className="space-y-4" aria-busy={loading || undefined}>
          {loading && (
            <div className="m-fade-in flex items-center gap-2 text-[13px] text-[#A9A49B]">
              <Orbit size={14} label="Reading your belief" /> Reading your belief and finding its market…
            </div>
          )}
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
          <div key={world.market_id + world.side} className="m-fade-in flex items-start gap-4">
            <MarketThumb market={{ image: world.image, category: world.category ?? 'other', question: world.title }} size={64} rounded />
            <div className="min-w-0 flex-1">
              <div className="font-mono text-[10px] tracking-[0.08em] text-[#A9A49B] uppercase">
                {chosen ? 'If you’re right' : 'Biggest risk'} · resolves <span className={world.side === 'yes' ? 'text-up' : 'text-down'}>{world.side.toUpperCase()}</span>
              </div>
              <Link
                to={marketPath(world.market_id)}
                title={world.question ?? world.title}
                className="mt-1 line-clamp-2 text-[13.5px] leading-snug text-text-light transition-colors hover:text-gold-light"
              >
                {world.question ?? world.title}
              </Link>
              <div className="mt-2 flex items-baseline gap-2">
                {loading ? (
                  <Skel className="h-[38px] w-32" />
                ) : unknown ? (
                  <span className="font-display text-[30px] leading-none text-text-dim">—</span>
                ) : (
                  <>
                    <span className={cn('font-display text-[38px] leading-none', hurts ? 'text-down' : 'text-up')}>
                      <Tween value={impact} format={(v) => usd(v, { sign: true })} duration={0.35} />
                    </span>
                    {start > 0 && <span className={cn('font-mono text-[12px]', hurts ? 'text-down' : 'text-up')}>{pct(impact / start, { sign: true })}</span>}
                  </>
                )}
                <Link to={marketPath(world.market_id)} className="ml-auto inline-flex shrink-0 items-center gap-1 text-[12px] whitespace-nowrap text-gold-light hover:underline">
                  Open market <ArrowRightIcon className="size-3" />
                </Link>
              </div>
            </div>
          </div>

          {loading ? (
            <div className="m-fade-in flex flex-col gap-3" aria-busy="true">
              <div className="flex items-center gap-2 text-[13px] text-[#A9A49B]">
                <Orbit size={14} label="Working it out" /> Working out what this does to your portfolio…
              </div>
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="flex items-center gap-3">
                  <Skel className="size-[22px] rounded-full" />
                  <Skel className="h-3 w-12" />
                  <Skel className="h-[5px] flex-1" />
                  <Skel className="h-3 w-14" />
                </div>
              ))}
            </div>
          ) : unknown ? (
            <div className="text-[13px] leading-relaxed text-[#A9A49B]">Sidereon could not model this market for your portfolio yet. Open it to see the odds, or try another.</div>
          ) : (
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
          )}

          {small && (
            <div className="rounded-[10px] border border-[#2A2724] bg-[#121110] px-3.5 py-3 text-[13px] text-[#C9C3B8]">
              A small hit for you{start > 0 ? ` (${pct(Math.abs(impact) / start)} of your portfolio)` : ''} · no cover needed
            </div>
          )}

          {hurts && !small && (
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
            {!settled ? (
              loading ? <Skel className="h-12 w-full rounded-[10px]" /> : null
            ) : hurts ? (
              <button type="button" className={cn('btn btn-lg w-full', small ? 'btn-secondary-dark' : 'btn-accent')} onClick={onProtect} disabled={!onProtect}>
                <ShieldCheckIcon /> {small ? 'Protect anyway' : 'Protect against this world'}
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
