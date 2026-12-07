// "What changed" strip (v3:intel): one calm line under the Today header. Headline + up to 3 driver chips (painting or
// logo, short label, +/- $ effect on the forecast). An odds driver with a news reason shows it on hover or tap, with
// its source domains. Most days it is one quiet line.
import { memo, useState } from 'react'
import { ArrowUpRightIcon, CheckCircleIcon, PulseIcon } from '@phosphor-icons/react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { compactUsd, usd } from '@/lib/format'
import type { ChangeDriver, MonitorChanges } from '@/lib/types'
import { cn } from '@/lib/utils'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'
import { Skeleton } from '../v2/Skeleton'
import { useRisk } from '../../store/risk'
import { usePortfolio } from '../../store/portfolio'

const DOT: Record<MonitorChanges['tier'], string> = { act: 'bg-[#D9775C]', watch: 'bg-[#E3C79A]', quiet: 'bg-up' }

function DriverThumb({ d }: { d: ChangeDriver }) {
  const market = useRisk((s) => (d.market_id ? s.events.find((e) => e.market.id === d.market_id)?.market : undefined))
  // a held bet's price move carries its market: find that position, not the first "YES"
  const holding = usePortfolio((s) =>
    d.symbol ? s.portfolio?.holdings.find((h) => h.symbol === d.symbol && (d.kind !== 'price' || !d.market_id || h.market_id === d.market_id)) : undefined,
  )
  if (d.kind === 'odds' && d.market_id)
    return <MarketThumb market={market ?? { id: d.market_id, image: null, category: null }} size={22} className="rounded-full" />
  if (d.symbol) return <AssetLogo symbol={d.symbol} logoUrl={holding?.logo_url} assetClass={holding?.asset_class} size={22} />
  return (
    <span className="grid size-[22px] place-items-center rounded-full bg-[#232120] text-[#A9A49B]">
      <PulseIcon className="size-3" />
    </span>
  )
}

const smallUsd = (v: number) => (Math.abs(v) < 100 ? usd(v, { cents: true }) : compactUsd(v))

function chipBody(d: ChangeDriver) {
  return (
    <>
      <DriverThumb d={d} />
      <span className="max-w-[200px] truncate text-[12.5px] text-[#D8D4CC]">{d.label}</span>
      <span className={cn('font-mono text-[11.5px] tabular', d.effect_usd > 0 ? 'text-up' : d.effect_usd < 0 ? 'text-down' : 'text-text-dim')}>
        {Math.abs(d.effect_usd) < 10 ? usd(d.effect_usd, { sign: true, cents: true }) : usd(Math.round(d.effect_usd), { sign: true })}
      </span>
    </>
  )
}

const CHIP = 'm-press inline-flex h-8 shrink-0 items-center gap-2 rounded-full border border-[#2A2724] bg-[#1C1B19] pr-3 pl-1 transition-colors duration-[240ms]'

/** An odds driver with a reason: hover (mouse) or tap opens the why + sources. */
function WhyChip({ d }: { d: ChangeDriver }) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          onPointerEnter={(e) => e.pointerType === 'mouse' && setOpen(true)}
          onPointerLeave={(e) => e.pointerType === 'mouse' && setOpen(false)}
          className={cn(CHIP, 'hover:border-[#3A3229]')}
          aria-label={`${d.label}: why`}
        >
          {chipBody(d)}
          <span className="size-1 rounded-full bg-[#C69A5B]" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent
        side="bottom"
        align="start"
        onOpenAutoFocus={(e) => e.preventDefault()}
        onPointerEnter={() => setOpen(true)}
        onPointerLeave={(e) => e.pointerType === 'mouse' && setOpen(false)}
        className="w-[280px] border border-[#2E2B27] bg-[#1A1918] p-3 text-[#D8D4CC] shadow-[0_12px_32px_rgba(0,0,0,0.45)] ring-0"
      >
        <div className="font-mono text-[9.5px] tracking-[0.08em] text-text-dim uppercase">Why it moved</div>
        <div className="text-[13px] leading-snug text-text-light">{d.why}</div>
        {!!d.sources?.length && (
          <div className="flex flex-wrap gap-1.5">
            {d.sources.slice(0, 3).map((s) => (
              <a
                key={s.url}
                href={s.url}
                target="_blank"
                rel="noreferrer noopener"
                title={s.title}
                className="inline-flex items-center gap-1 rounded-[5px] bg-[#232120] px-1.5 py-1 font-mono text-[10px] text-[#A9A49B] transition-colors hover:text-text-light"
              >
                {s.domain}
                <ArrowUpRightIcon className="size-2.5" />
              </a>
            ))}
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}

export interface WhatChangedProps {
  changes: MonitorChanges | null
  loading?: boolean
  className?: string
}

export const WhatChanged = memo(function WhatChanged({ changes, loading, className }: WhatChangedProps) {
  if (!changes)
    return loading ? (
      <div className={cn('flex h-[52px] items-center gap-3 rounded-xl border border-[#2A2724] px-4', className)}>
        <Skeleton className="h-3 w-56" />
        <Skeleton className="h-7 w-32 rounded-full" />
        <Skeleton className="h-7 w-32 rounded-full" />
      </div>
    ) : null
  const calm = changes.tier !== 'act'
  const before = changes.yesterday.bad_case_usd
  const after = changes.forecast.bad_case_usd
  const better = after >= before
  return (
    <section
      aria-label="What changed since yesterday"
      className={cn('m-fade-in flex min-h-[52px] flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-[#2A2724] bg-[#141312] px-4 py-2.5', className)}
    >
      <div className="flex min-w-0 items-center gap-2.5">
        {calm ? <CheckCircleIcon weight="fill" className="size-4 shrink-0 text-up" /> : <span className={cn('size-2 shrink-0 rounded-full', DOT[changes.tier])} />}
        <span className="hidden font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase sm:inline">Since yesterday</span>
        <span className="truncate text-[14px] text-text-light">{changes.headline}</span>
      </div>
      {changes.drivers.length > 0 && (
        <div className="-mx-1 flex min-w-0 flex-1 items-center gap-2 overflow-x-auto px-1 [scrollbar-width:none]">
          {changes.drivers.slice(0, 3).map((d, i) =>
            d.why ? (
              <WhyChip key={`${d.kind}:${d.market_id ?? d.symbol}:${i}`} d={d} />
            ) : (
              <span key={`${d.kind}:${d.market_id ?? d.symbol}:${i}`} className={CHIP}>
                {chipBody(d)}
              </span>
            ),
          )}
        </div>
      )}
      <div className="ml-auto hidden shrink-0 items-baseline gap-2 font-mono text-[11.5px] tabular xl:flex">
        {/* the 1-in-20 value in 90 days (not the loss the net-worth card shows) */}
        <span className="text-[10px] tracking-[0.08em] text-text-dim uppercase">Bad-case value</span>
        <span className="text-[#8C8880]">{smallUsd(before)}</span>
        <span className="text-[#6B6862]">→</span>
        <span className={better ? 'text-up' : 'text-down'}>{smallUsd(after)}</span>
      </div>
    </section>
  )
})

export default WhatChanged
