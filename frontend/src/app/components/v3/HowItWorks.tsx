// "How it works" strip (Pen v3 Protect): 1 PAY ONCE (coins) -> 2 THE EVENT DECIDES (event painting) -> 3 IF IT
// HAPPENS (compass). Three tiles, a gold object or painting each, one serif line each.
import { ArrowRightIcon } from '@phosphor-icons/react'
import type { Market } from '@/lib/types'
import { usd } from '@/lib/format'
import { cn } from '@/lib/utils'
import { enterCls, iVar } from '../../motion'
import { MarketThumb } from '../v2/MarketThumb'

export interface HowItWorksProps {
  cost: number
  payout: number
  /** the event the protection pays on (painting thumb) */
  market: Pick<Market, 'image' | 'category'> & Partial<Pick<Market, 'id' | 'question'>>
  /** ISO end date of the event ("Jan 1"); null = no date */
  date?: string | null
  /** chance the protection pays (0..1) */
  prob: number
  className?: string
}

const dayLabel = (iso?: string | null) => {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  // the year only when it isn't this year ("Jan 1 '28")
  const md = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
  return d.getUTCFullYear() === new Date().getUTCFullYear() ? md : `${md} '${String(d.getUTCFullYear()).slice(2)}`
}

function Tile({ i, step, label, art, line }: { i: number; step: number; label: string; art: React.ReactNode; line: React.ReactNode }) {
  return (
    <div className={cn('flex min-w-0 flex-1 items-center gap-4 rounded-[12px] border border-[#2A2724] bg-[#161514] px-4 py-4 sm:px-5', enterCls(i))} style={iVar(i, { ['--m-delay' as string]: '120ms' })}>
      {art}
      <div className="min-w-0">
        <div className="font-mono text-[10px] tracking-[0.1em] text-gold uppercase">
          {step} · {label}
        </div>
        <div className="mt-1 truncate font-display text-[20px] leading-tight text-text-light">{line}</div>
      </div>
    </div>
  )
}

const Arrow = () => <ArrowRightIcon aria-hidden className="hidden size-4 shrink-0 text-[#5E5B56] md:block" />

const objectArt = (src: string) => (
  <img src={src} alt="" width={56} height={56} loading="lazy" decoding="async" className="size-14 shrink-0 object-contain drop-shadow-[0_8px_14px_rgba(0,0,0,0.55)]" />
)

export function HowItWorks({ cost, payout, market, date, prob, className }: HowItWorksProps) {
  const day = dayLabel(date)
  return (
    <div className={cn('flex flex-col items-stretch gap-3 md:flex-row md:items-center', className)} aria-label="How protection works">
      <Tile i={0} step={1} label="Pay once" art={objectArt('/assets/objects/coins.webp')} line={`${usd(cost)} today`} />
      <Arrow />
      <Tile
        i={1}
        step={2}
        label="The event decides"
        art={<MarketThumb market={market} size={52} rounded />}
        line={`${day ? `${day} · ` : ''}${Math.round(prob * 100)}% likely`}
      />
      <Arrow />
      <Tile i={2} step={3} label="If it happens" art={objectArt('/assets/objects/compass.webp')} line={`You get ${usd(payout)}`} />
    </div>
  )
}

export default HowItWorks
