// Platform v3 (shell+today): Sidereon's plan in one card (Pen XuXcl Row A right, nuYfK). Gold coins, the plan's gain
// on the bad case as a big green number, bad case now vs with the plan as bars, cost / -10% chance / upside kept, one
// row per step and the view's accent CTA. Labels and numbers only.
import type { CSSProperties, ReactNode } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { CheckCircleIcon } from '@phosphor-icons/react'
import { usd } from '@/lib/format'
import type { PlanResponse, PlanStep } from '@/lib/types'
import { cn } from '@/lib/utils'
import { DUR, EASE, GrowBar, Ticker, useFirstVisit } from '../../motion'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'
import { Skeleton } from '../v2/Skeleton'

const fmtGain = (v: number) => `+${usd(Math.max(0, v))}`
const fmtLoss = (v: number) => usd(-Math.abs(v))
const pctInt = (v: number) => `${Math.round(v * 100)}%`

const BG = 'radial-gradient(90% 70% at 85% 0%, rgba(198,154,91,0.20), rgba(22,21,20,0) 62%), linear-gradient(180deg, #1B1814, #161514)'

/** Short row label: "Recession cover", "AI-stock crash cover", "Trim NVDA → USDC". */
export function stepLabel(s: PlanStep): string {
  if (s.kind === 'bet' || s.kind === 'add' || s.kind === 'gain') return s.title
  if (s.kind === 'rebalance') return `Trim ${s.trade?.symbol ?? s.symbol ?? ''} → ${s.trade?.into ?? 'USDC'}`
  const what = s.title.replace(/^cover\s+(an?\s+|the\s+)?/i, '').replace(/^(\d{4})\s+/, '')
  const cap = what.charAt(0).toUpperCase() + what.slice(1)
  return /cover$/i.test(cap) ? cap : `${cap} cover`
}

/** Thumbnail for a step row: the event painting (protect) or the asset logo (rebalance). */
export function StepThumb({ step, size = 28 }: { step: PlanStep; size?: number }) {
  if (step.kind === 'rebalance') return <AssetLogo symbol={step.trade?.symbol ?? step.symbol ?? step.symbols[0] ?? '?'} size={size} />
  if (step.kind === 'add') return <AssetLogo symbol={step.trade?.into ?? step.symbol ?? step.symbols[0] ?? '?'} size={size} />
  return <MarketThumb market={{ id: step.market_id ?? step.id, image: step.image ?? null, category: step.category ?? null }} size={size} className="rounded-md" />
}

function Bar({ label, value, scale, tone, delay }: { label: string; value: number; scale: number; tone: 'down' | 'gold'; delay: number }) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between font-mono text-[10px] tracking-[0.08em] uppercase">
        <span className="text-text-dim">{label}</span>
        <span className={cn('text-[12px] tracking-normal tabular', tone === 'down' ? 'text-down' : 'text-gold-light')}>
          <Ticker value={Math.abs(value)} format={fmtLoss} from={false} />
        </span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-[#2A2724]">
        <GrowBar value={scale ? Math.abs(value) / scale : 0} delay={delay} className={cn('h-full w-full rounded-full', tone === 'down' ? 'bg-down' : 'bg-[#E3C79A]')} />
      </div>
    </div>
  )
}

/** Gold ramp for the stack's segments (first step brightest). */
export const STACK_TONES = ['#E3C79A', '#C69A5B', '#A8763F', '#7E5A33'] as const

/**
 * What each shown step adds to the bad case on top of the steps before it: from the plan's stack (or the steps'
 * stack_bad_case_usd) when the backend sends one, else each step's own gain scaled so the steps add up to the total.
 */
export function stackMarginals(plan: PlanResponse, steps: PlanStep[]): number[] {
  const marg = new Map<string, number>()
  const stack = plan.stack ?? []
  if (stack.some((it) => it.step_id)) {
    let prev = stack.find((it) => !it.step_id)?.cumulative_bad_case_usd ?? plan.baseline.bad_case_usd
    for (const it of stack) {
      if (!it.step_id) continue
      marg.set(it.step_id, it.cumulative_bad_case_usd - prev)
      prev = it.cumulative_bad_case_usd
    }
  } else if (plan.steps.length && plan.steps.every((st) => st.stack_bad_case_usd != null)) {
    let prev = plan.baseline.bad_case_usd
    for (const st of plan.steps) {
      marg.set(st.id, st.stack_bad_case_usd! - prev)
      prev = st.stack_bad_case_usd!
    }
  }
  if (steps.length && steps.every((st) => marg.has(st.id))) return steps.map((st) => marg.get(st.id)!)
  const raw = steps.map((st) => Math.max(0, st.gain_usd))
  const sum = raw.reduce((t, v) => t + v, 0)
  const total = Math.max(0, plan.gain_usd)
  return sum > 0 && total > 0 ? raw.map((v) => (v * total) / sum) : raw
}

/** The plan as a stack of small steps: one segment per step, each step's gain adding up to the total. */
export function PlanStack({ steps, marginals, className }: { steps: PlanStep[]; marginals: number[]; className?: string }) {
  const pos = marginals.map((v) => Math.max(0, v))
  const total = pos.reduce((t, v) => t + v, 0)
  if (!steps.length || total <= 0) return null
  return (
    <div className={cn('flex flex-col gap-2', className)}>
      <div className="flex items-baseline justify-between font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
        <span>Small steps add up</span>
        <span className="text-[12px] tracking-normal text-up tabular">{fmtGain(total)}</span>
      </div>
      <div className="flex h-2.5 gap-[3px] overflow-hidden rounded-full bg-[#2A2724]" role="img" aria-label={`The plan adds ${fmtGain(total)} to the bad case in ${steps.length} steps`}>
        {steps.map((st, i) =>
          pos[i] > 0 ? (
            <GrowBar
              key={st.id}
              value={1}
              i={i}
              delay={260}
              title={`${stepLabel(st)} ${fmtGain(pos[i])}`}
              className="h-full"
              style={{ width: `${(pos[i] / total) * 100}%`, background: STACK_TONES[i % STACK_TONES.length] }}
            />
          ) : null,
        )}
      </div>
    </div>
  )
}

function Stat({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="font-mono text-[9.5px] tracking-[0.08em] text-text-dim uppercase">{label}</span>
      <span className={cn('font-display text-[20px] leading-none text-text-light tabular', className)}>{children}</span>
    </div>
  )
}

export interface PlanSummaryProps {
  plan: PlanResponse | null
  /** steps the user has not dismissed */
  steps: PlanStep[]
  loading?: boolean
  /** the accent CTA: scroll to the plan row (desktop) or open Protect (mobile) */
  onReview: () => void
  /** a step row tapped */
  onStep?: (step: PlanStep) => void
  ctaLabel?: string
  className?: string
}

export function PlanSummary({ plan, steps, loading, onReview, onStep, ctaLabel = 'Review the plan', className }: PlanSummaryProps) {
  const reduce = useReducedMotion()
  const first = useFirstVisit('v3-plan-coins') && !reduce
  const shell = cn('relative flex flex-col overflow-hidden rounded-xl border border-[#3A3229] p-6', className)

  if (!plan)
    return (
      <section className={shell} style={{ background: BG }} aria-busy={loading}>
        <Skeleton className="h-3 w-40" />
        <Skeleton className="mt-4 h-10 w-44" />
        <Skeleton className="mt-8 h-2 w-full" />
        <Skeleton className="mt-5 h-2 w-3/4" />
        <Skeleton className="mt-8 h-24 w-full" />
        <Skeleton className="mt-6 h-11 w-full" />
      </section>
    )

  const scale = Math.max(1, Math.abs(plan.baseline.bad_case_usd))
  const empty = steps.length === 0
  // a plan of gain steps only (bets, adds) leaves the bad case where it is: its headline number is what it adds on average
  const upside = !empty && plan.gain_usd <= 0 && (plan.expected_gain_usd ?? 0) > 0
  const gain = empty ? 0 : upside ? (plan.expected_gain_usd ?? 0) : plan.gain_usd
  // 'fine' (most days): nothing urgent, the steps are optional small improvements
  const calm = empty || plan.verdict === 'fine'
  const marginals = empty ? [] : stackMarginals(plan, steps)

  return (
    <section className={shell} style={{ background: BG }}>
      <motion.img
        src="/assets/objects/coins.webp"
        alt=""
        aria-hidden
        width={260}
        height={142}
        initial={first ? { opacity: 0, x: 20, rotate: -4 } : false}
        animate={{ opacity: 1, x: 0, rotate: 0 }}
        transition={{ duration: DUR.data, delay: 0.25, ease: EASE }}
        decoding="async"
        className={cn('pointer-events-none absolute h-auto select-none', calm && !empty ? 'top-12 -right-10 w-[150px] sm:w-[160px]' : 'top-6 -right-8 w-[170px] sm:-top-2 sm:-right-10 sm:w-[250px]')}
      />
      <div className={cn('relative flex flex-col gap-2', calm && !empty && 'max-w-[66%]')}>
        <span className="font-mono text-[10px] tracking-[0.08em] text-gold-light uppercase">
          Sidereon’s plan{empty ? '' : ` · ${steps.length}${calm ? ' small' : ''} step${steps.length === 1 ? '' : 's'}`}
        </span>
        {calm ? (
          <span className="flex items-center gap-2.5 py-1">
            <CheckCircleIcon weight="fill" className="size-8 text-up" />
            <span className="font-display text-[30px] whitespace-nowrap leading-none text-text-light">Nothing urgent</span>
          </span>
        ) : (
          <Ticker value={gain} format={fmtGain} memoryKey="v3-plan-gain" className="font-display text-[40px] leading-none text-up tabular" />
        )}
        <span className="mt-1 font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
          {empty ? 'Your bad case is covered' : calm ? `Optional · ${fmtGain(gain)} ${upside ? 'more on average' : 'better bad case'}` : upside ? 'More on average' : 'Better bad case'}
        </span>
        {!calm && plan.headline && <span className="max-w-[62%] text-[13px] leading-snug text-[#D6D1C9]">{plan.headline}</span>}
      </div>

      {!empty && <PlanStack steps={steps.slice(0, 4)} marginals={marginals.slice(0, 4)} className="relative mt-6" />}

      <div className={cn('relative flex flex-col gap-4', empty ? 'mt-7' : 'mt-5')}>
        <Bar label="Bad case now" value={plan.baseline.bad_case_usd} scale={scale} tone="down" delay={200} />
        {!empty && <Bar label="With the plan" value={plan.with_plan.bad_case_usd} scale={scale} tone="gold" delay={320} />}
      </div>

      {!empty && (
        <>
          <div className="relative mt-6 grid grid-cols-3 gap-4 border-t border-[#2A2724] pt-5">
            <Stat label="Cost">{usd(plan.cost_usd)}</Stat>
            <Stat label="−10% chance">
              {pctInt(plan.baseline.prob_loss_10pct).replace('%', '')}
              <span className="text-text-dim">→</span>
              {pctInt(plan.with_plan.prob_loss_10pct)}
            </Stat>
            <Stat label="Upside kept" className="text-up">
              {pctInt(plan.upside_kept)}
            </Stat>
          </div>

          <ul className="relative mt-5 flex flex-col">
            {steps.slice(0, 3).map((s, i) => (
              <li key={s.id} className="m-enter" style={{ ['--i' as string]: i, ['--m-delay' as string]: '260ms' } as CSSProperties}>
                <button onClick={() => (onStep ? onStep(s) : onReview())} title={s.why ?? undefined} className="m-press flex w-full items-center gap-3 py-2 text-left">
                  <span className="h-4 w-[3px] shrink-0 rounded-full" style={{ background: STACK_TONES[i % STACK_TONES.length] }} aria-hidden />
                  <StepThumb step={s} />
                  <span className="min-w-0 flex-1 truncate text-[13.5px] text-[#D6D1C9]">{stepLabel(s)}</span>
                  <span className="font-mono text-[12px] text-text-dim tabular">{usd(s.cost_usd)}</span>
                  <span className="rounded bg-up/12 px-1.5 py-0.5 font-mono text-[11px] text-up tabular">+{usd(Math.max(0, marginals[i] ?? s.gain_usd))}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      <div className="relative mt-auto pt-5">
        <button onClick={onReview} className={cn('btn btn-lg w-full', calm ? 'btn-secondary' : 'btn-accent')}>
          {empty ? 'See your future' : calm ? 'See the small steps' : ctaLabel}
        </button>
      </div>
    </section>
  )
}

export default PlanSummary
