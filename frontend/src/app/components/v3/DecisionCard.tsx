// One plan step (Pen v3 / Decision Card n6QIzs): image strip (event painting, or a logo pair for a rebalance) with kind
// + "30% LIKELY" chips, serif title, mono caption, a PAY -> GET box, BAD CASE now/after bars, "$3,584 SMALLER", actions.
import { memo } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRightIcon, ArrowsLeftRightIcon, ArrowUpRightIcon, ShieldCheckIcon, SparkleIcon, TrendDownIcon, TrendUpIcon } from '@phosphor-icons/react'
import type { PlanStep } from '@/lib/types'
import { usd } from '@/lib/format'
import { cn } from '@/lib/utils'
import { GrowBar } from '../../motion'
import { reviewStep } from '../../store/ui'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketArt, marketPath } from '../v2/MarketThumb'

export interface DecisionCardProps {
  step: PlanStep
  /** opens HedgeTicket with step.quote (protect) or the rebalance sheet */
  onReview: (step: PlanStep) => void
  onDismiss?: (step: PlanStep) => void
  /** bars scale: the plan's baseline bad case, so cards in a row compare */
  scaleUsd?: number
  className?: string
}

/** The default `onReview` (ui store): protection opens the ticket for the step's event, a rebalance its sheet. */
export const useStepReview = () => reviewStep

/** Gain steps (a positive-EV bet, cash into a holding, a locked gain): judged by what they add on average. */
const isGainStep = (step: PlanStep) => step.kind === 'bet' || step.kind === 'add' || step.kind === 'gain'

const KIND_LABEL: Record<PlanStep['kind'], string> = { protect: 'Protect', rebalance: 'Rebalance', bet: 'Upside', add: 'Add', gain: 'Upside' }

/** Chance the step's protection pays: the event's YES odds, or NO's when the cover is on NO. */
export function payChance(step: PlanStep): number | null {
  if (step.prob == null) return null
  return step.quote?.side === 'no' ? 1 - step.prob : step.prob
}

function Chip({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-[6px] bg-[#121110]/80 px-2 py-1 font-mono text-[9.5px] tracking-[0.1em] text-[#D8D4CC] uppercase ring-1 ring-white/8 backdrop-blur-[2px]', className)}>
      {children}
    </span>
  )
}

function BadBar({ k, v, scale, tone, i }: { k: string; v: number; scale: number; tone: 'now' | 'after'; i: number }) {
  return (
    <div className="grid grid-cols-[52px_minmax(0,1fr)_76px] items-center gap-3">
      <span className="font-mono text-[9.5px] tracking-[0.08em] text-[#6B6862]">{k}</span>
      <div className="relative h-1.5 overflow-hidden rounded-full bg-[#24221F]">
        <GrowBar value={Math.min(1, Math.abs(v) / scale)} i={i} className={cn('absolute inset-0 rounded-full', tone === 'now' ? 'bg-[#D9775C]' : 'bg-[#E3C79A]')} />
      </div>
      <span className={cn('tabular text-right font-mono text-[12px]', tone === 'now' ? 'text-down' : 'text-gold-light')}>{usd(v)}</span>
    </div>
  )
}

export const DecisionCard = memo(function DecisionCard({ step, onReview, onDismiss, scaleUsd, className }: DecisionCardProps) {
  const add = step.kind === 'add'
  const rebalance = step.kind === 'rebalance' || add
  const gainStep = isGainStep(step)
  const chance = payChance(step)
  const scale = Math.max(1, Math.abs(scaleUsd ?? step.before.bad_case_usd), Math.abs(step.after.bad_case_usd))
  // step.before is the bad case after the steps ranked above this one, so only the first step's bar is today's figure.
  const fromToday = step.rank <= 1 || (scaleUsd != null && Math.abs(Math.abs(step.before.bad_case_usd) - scaleUsd) < 1)
  const smaller = step.gain_usd >= 0
  const into = step.trade?.into ?? step.symbols[1] ?? 'USDC'
  const from = step.trade?.symbol ?? step.symbol ?? step.symbols[0] ?? ''
  // a market step opens its market page from the picture and the title (rebalances have no market)
  const href = !rebalance && step.market_id ? marketPath(step.market_id) : null
  return (
    <article className={cn('flex min-w-0 flex-col overflow-hidden rounded-[14px] border border-[#2A2724] bg-[#161514]', className)} aria-label={step.title}>
      <div className="relative h-[112px] shrink-0 overflow-hidden">
        {rebalance ? (
          <div className="flex h-full items-center justify-center gap-5" style={{ background: 'radial-gradient(70% 120% at 50% 30%, #2A2219 0%, #161514 100%)' }}>
            <AssetLogo symbol={from} size={52} />
            <ArrowRightIcon className="size-5 text-[#A9A49B]" />
            <AssetLogo symbol={into} assetClass={add ? undefined : 'stablecoin'} size={52} />
          </div>
        ) : href ? (
          <Link to={href} aria-label={`Open the market: ${step.title}`} className="absolute inset-0 block transition-opacity hover:opacity-90">
            <MarketArt market={{ image: step.image ?? null, category: step.category ?? null, id: step.market_id ?? step.id }} width={420} className="absolute inset-0" />
            <div className="absolute inset-0 bg-gradient-to-b from-black/10 via-transparent to-[#161514]" />
          </Link>
        ) : (
          <>
            <MarketArt market={{ image: step.image ?? null, category: step.category ?? null, id: step.market_id ?? step.id }} width={420} className="absolute inset-0" />
            <div className="absolute inset-0 bg-gradient-to-b from-black/10 via-transparent to-[#161514]" />
          </>
        )}
        <div className="pointer-events-none absolute inset-x-3 top-3 flex items-start justify-between gap-2">
          <Chip>
            {rebalance ? <ArrowsLeftRightIcon className="size-3" /> : gainStep ? <SparkleIcon className="size-3" /> : <ShieldCheckIcon className="size-3" />}
            {KIND_LABEL[step.kind] ?? 'Step'}
          </Chip>
          {chance != null && <Chip className="text-text-light">{Math.round(chance * 100)}% likely</Chip>}
        </div>
      </div>

      <div className="flex flex-1 flex-col gap-4 px-4 pt-3 pb-4 sm:px-5">
        <div className="min-w-0">
          {href ? (
            <Link to={href} title="Open this market" className="group flex min-w-0 items-center gap-1.5 text-text-light transition-colors hover:text-gold-light">
              <h3 className="truncate font-display text-[21px] leading-tight">{step.title}</h3>
              <ArrowUpRightIcon className="size-4 shrink-0 text-[#6B6862] transition-colors group-hover:text-gold-light" />
            </Link>
          ) : (
            <h3 className="truncate font-display text-[21px] leading-tight text-text-light">{step.title}</h3>
          )}
          <div className="mt-1 truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">{step.caption}</div>
        </div>

        <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 rounded-[10px] border border-[#2A2724] bg-[#121110] px-4 py-3">
          <div className="min-w-0">
            <div className="truncate font-mono text-[9px] tracking-[0.1em] text-[#8C8880] uppercase">{rebalance ? `${add ? 'From' : 'Sell'} ${from}` : 'You pay'}</div>
            <div className="tabular mt-1 truncate font-display text-[23px] leading-none text-text-light">{usd(rebalance ? (step.trade?.amount_usd ?? 0) : step.cost_usd)}</div>
          </div>
          <ArrowRightIcon className="size-4 text-[#8C8880]" />
          <div className="min-w-0 text-right">
            <div className="truncate font-mono text-[9px] tracking-[0.1em] text-[#8C8880] uppercase">{rebalance ? `Into ${into}` : 'You get if it happens'}</div>
            <div className="tabular mt-1 truncate font-display text-[23px] leading-none text-gold-light">{usd(rebalance ? (step.trade?.amount_usd ?? 0) : (step.payout_usd ?? 0))}</div>
          </div>
        </div>

        <div className="space-y-2">
          <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880]">BAD CASE · 1 IN 20</div>
          <BadBar k={fromToday ? 'NOW' : 'BEFORE'} v={step.before.bad_case_usd} scale={scale} tone="now" i={0} />
          <BadBar k="AFTER" v={step.after.bad_case_usd} scale={scale} tone="after" i={1} />
        </div>

        <div className="mt-auto flex items-center gap-2 pt-1">
          {gainStep ? (
            <span className="inline-flex items-center gap-1.5 rounded-[6px] bg-[#1C1B19] px-2 py-1.5 font-mono text-[10px] tracking-[0.08em] text-[#D8D4CC] ring-1 ring-[#2A2724]">
              <TrendUpIcon className="size-3" />
              {`${usd(step.expected_gain_usd ?? 0, { sign: true })} ON AVERAGE`}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-[6px] bg-[#221A12] px-2 py-1.5 font-mono text-[10px] tracking-[0.08em] text-gold-light ring-1 ring-[#5A4128]/60">
              <TrendDownIcon className="size-3" />
              {`${usd(Math.abs(step.gain_usd))} ${smaller ? 'SMALLER' : 'BIGGER'}`}
            </span>
          )}
          <span className="flex-1" />
          {onDismiss && (
            <button type="button" className="btn btn-sm btn-ghost px-2 text-[13px] text-[#8C8880]" onClick={() => onDismiss(step)}>
              Not now
            </button>
          )}
          <button type="button" className="btn btn-sm btn-primary" onClick={() => onReview(step)}>
            {step.cta || 'Review'}
          </button>
        </div>
      </div>
    </article>
  )
})

export default DecisionCard
