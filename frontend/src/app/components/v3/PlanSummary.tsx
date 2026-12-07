// Platform v3 (shell+today): Sidereon's plan in one card (Pen XuXcl Row A right, nuYfK). Gold coins, the best deals
// for the portfolio led by what they are worth: how much smaller the bad case gets (gold, never a green "+" that reads
// like profit) or, for gain-only deals, what they add on average; bad case now vs with the plan as bars, cost / -10%
// chance / upside kept, one row per step and the view's accent CTA, which opens the whole plan in a centred modal
// (Pen App v3r / Detail Modal: never a side drawer; a bottom sheet on phones).
import { useState, type CSSProperties, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRightIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { compactUsd, usd } from '@/lib/format'
import type { PlanResponse, PlanStackItem, PlanStep } from '@/lib/types'
import { cn } from '@/lib/utils'
import { DUR, EASE, GrowBar, Ticker, useFirstVisit } from '../../motion'
import { usePlan } from '../../store/plan'
import { reviewStep, useUi } from '../../store/ui'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'
import { Skeleton } from '../v2/Skeleton'
import { DecisionCard } from './DecisionCard'
import { DetailModal } from './DetailModal'

const fmtGain = (v: number) => `+${usd(Math.max(0, v))}`
/** A smaller bad case: a plain amount (the word "smaller" says which way), never "+". */
const fmtSmaller = (v: number) => usd(Math.max(0, v))
const fmtLoss = (v: number) => usd(-Math.abs(v))
const pctInt = (v: number) => `${Math.round(v * 100)}%`
export const isGainStep = (s: PlanStep) => s.kind === 'bet' || s.kind === 'add' || s.kind === 'gain'

/** The steps a card shows (at most n): the top ones, with the best gain deal (a bet, an add) always among them. */
export function pickDeals(steps: PlanStep[], n = 3): PlanStep[] {
  const top = steps.slice(0, n)
  if (top.some(isGainStep)) return top
  const bet = steps.slice(n).filter(isGainStep).sort((a, b) => (b.expected_gain_usd ?? 0) - (a.expected_gain_usd ?? 0))[0]
  return bet && top.length >= n ? [...top.slice(0, n - 1), bet] : bet ? [...top, bet] : top
}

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

const finite = (v: number | null | undefined): number | null => (v != null && Number.isFinite(v) ? v : null)
/** A stack point's cumulative bad case: the backend's bad_case_usd, or the mock's cumulative_bad_case_usd. */
export const stackBad = (it: PlanStackItem) => finite(it.bad_case_usd) ?? finite(it.cumulative_bad_case_usd)
/** A stack point's cumulative certainty-equivalent gain (backend ce_gain_usd, mock cumulative_ce_gain_usd). */
export const stackCe = (it: PlanStackItem) => finite(it.ce_gain_usd) ?? finite(it.cumulative_ce_gain_usd)

/**
 * What each shown step adds to the bad case on top of the steps before it: from the plan's stack (or the steps'
 * stack_bad_case_usd) when the backend sends one, else each step's own gain scaled so the steps add up to the total.
 */
export function stackMarginals(plan: PlanResponse, steps: PlanStep[]): number[] {
  const marg = new Map<string, number>()
  const stack = plan.stack ?? []
  if (stack.some((it) => it.step_id) && stack.every((it) => stackBad(it) != null)) {
    let prev = (() => {
      const start = stack.find((it) => !it.step_id)
      return (start && stackBad(start)) ?? plan.baseline.bad_case_usd
    })()
    for (const it of stack) {
      if (!it.step_id) continue
      const cum = stackBad(it)!
      marg.set(it.step_id, cum - prev)
      prev = cum
    }
  } else if (plan.steps.length && plan.steps.every((st) => st.stack_bad_case_usd != null)) {
    let prev = plan.baseline.bad_case_usd
    for (const st of plan.steps) {
      marg.set(st.id, st.stack_bad_case_usd! - prev)
      prev = st.stack_bad_case_usd!
    }
  }
  if (steps.length && steps.every((st) => Number.isFinite(marg.get(st.id)))) return steps.map((st) => marg.get(st.id)!)
  const raw = steps.map((st) => Math.max(0, Number.isFinite(st.gain_usd) ? st.gain_usd : 0))
  const sum = raw.reduce((t, v) => t + v, 0)
  const total = Math.max(0, plan.gain_usd)
  return sum > 0 && total > 0 ? raw.map((v) => (v * total) / sum) : raw
}

/** The plan as a stack of small steps: one segment per step, each step's gain adding up to the total. */
export function PlanStack({ steps, marginals, total: planTotal, className }: { steps: PlanStep[]; marginals: number[]; total?: number; className?: string }) {
  const pos = marginals.map((v) => Math.max(0, v))
  const total = pos.reduce((t, v) => t + v, 0)
  if (!steps.length || total <= 0) return null
  // the label says what the whole plan does (the plan's own total when given; a step that adds upside but widens the
  // bad case a little has no segment, so the segments alone can sum to more than the plan)
  const label = planTotal != null && Number.isFinite(planTotal) && planTotal > 0 ? planTotal : total
  return (
    <div className={cn('flex flex-col gap-2', className)}>
      <div className="flex items-baseline justify-between font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
        <span>The deals add up</span>
        <span className="text-[12px] tracking-normal text-gold-light tabular">{fmtSmaller(label)} smaller</span>
      </div>
      <div className="flex h-2.5 gap-[3px] overflow-hidden rounded-full bg-[#2A2724]" role="img" aria-label={`The plan makes the bad case ${fmtSmaller(label)} smaller in ${steps.length} steps`}>
        {steps.map((st, i) =>
          pos[i] > 0 ? (
            <GrowBar
              key={st.id}
              value={1}
              i={i}
              delay={260}
              title={`${stepLabel(st)}: ${fmtSmaller(pos[i])} smaller bad case`}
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
  /** the accent CTA; default: open the whole plan in the centred plan modal */
  onReview?: () => void
  /** a step row tapped */
  onStep?: (step: PlanStep) => void
  ctaLabel?: string
  className?: string
}

export function PlanSummary({ plan, steps, loading, onReview, onStep, ctaLabel = 'Review the plan', className }: PlanSummaryProps) {
  const reduce = useReducedMotion()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const review = onReview ?? (() => setOpen(true))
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
  const bad = empty ? 0 : Math.max(0, plan.gain_usd)
  const avg = empty ? 0 : Math.max(0, plan.expected_gain_usd ?? 0)
  // lead with what the deals are worth: the bad case they lift, else what they add on average (bets, adds)
  const upside = !empty && bad < 0.5 && avg > 0
  const gain = upside ? avg : bad
  const marginals = empty ? [] : stackMarginals(plan, steps)
  const shown = pickDeals(steps)
  const n = steps.length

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
        className="pointer-events-none absolute top-6 -right-8 h-auto w-[170px] select-none sm:top-2 sm:-right-10 sm:w-[240px]"
      />
      <div className="relative flex max-w-[66%] flex-col gap-2">
        <span className="font-mono text-[10px] tracking-[0.08em] text-gold-light uppercase">
          Sidereon’s plan{empty ? '' : ` · ${n} best deal${n === 1 ? '' : 's'}`}
        </span>
        {empty ? (
          <span className="py-1 font-display text-[28px] leading-tight text-text-light">Your mix beats every deal today</span>
        ) : (
          <Ticker
            value={gain}
            format={upside ? fmtGain : fmtSmaller}
            memoryKey="v3-plan-gain"
            className={cn('font-display text-[40px] leading-none tabular', upside ? 'text-up' : 'text-gold-light')}
          />
        )}
        <span className="mt-1 font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
          {empty
            ? 'We check new bets and prices all day'
            : upside
              ? 'More on average'
              : avg >= 1
                ? (
                    <>
                      Smaller bad case
                      <br />
                      {fmtGain(avg)} on average
                    </>
                  )
                : 'Smaller bad case'}
        </span>
        {plan.verdict === 'act' && plan.headline && !/^\d+ (small steps?|deals?)\b/i.test(plan.headline) && (
          <span className="text-[13px] leading-snug text-[#D6D1C9]">{plan.headline}</span>
        )}
      </div>

      {!empty && <PlanStack steps={steps} marginals={marginals} total={plan.gain_usd} className="relative mt-6" />}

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
            {shown.map((s, i) => {
              const k = steps.indexOf(s)
              const avgGain = isGainStep(s) ? Math.max(0, s.expected_gain_usd ?? 0) : 0
              return (
                <li key={s.id} className="m-enter" style={{ ['--i' as string]: i, ['--m-delay' as string]: '260ms' } as CSSProperties}>
                  <button onClick={() => (onStep ? onStep(s) : review())} title={s.why ?? undefined} className="m-press flex w-full items-center gap-3 py-2 text-left">
                    <span className="h-4 w-[3px] shrink-0 rounded-full" style={{ background: STACK_TONES[k % STACK_TONES.length] }} aria-hidden />
                    <StepThumb step={s} />
                    <span className="min-w-0 flex-1 truncate text-[13.5px] text-[#D6D1C9]">{stepLabel(s)}</span>
                    <span className="font-mono text-[12px] text-text-dim tabular">{usd(s.cost_usd)}</span>
                    {avgGain > 0 ? (
                      <span className="rounded bg-up/12 px-1.5 py-0.5 font-mono text-[11px] text-up tabular">+{usd(avgGain)} avg</span>
                    ) : (
                      <span className="rounded bg-[#E3C79A]/10 px-1.5 py-0.5 font-mono text-[11px] text-gold-light tabular" title="How much smaller this makes your bad case">
                        {compactUsd(Math.max(0, marginals[k] ?? s.gain_usd))} smaller
                      </span>
                    )}
                  </button>
                </li>
              )
            })}
          </ul>
        </>
      )}

      <div className="relative mt-auto pt-5">
        <button onClick={empty ? () => navigate('/app/explore') : review} className="btn btn-lg btn-accent w-full">
          {empty ? 'Find better bets' : plan.verdict === 'act' && ctaLabel !== 'Review the plan' ? ctaLabel : `See the ${n} deal${n === 1 ? '' : 's'}`}
        </button>
      </div>
      {!empty && <PlanModal open={open} onOpenChange={setOpen} plan={plan} steps={steps} />}
    </section>
  )
}

// ------------------------------------------------------------------------------------------------ the plan modal

/** A step whose review leaves for its market in Explore (an upside bet) instead of opening a ticket. */
const leavesPage = (s: PlanStep) => (s.kind === 'bet' || s.kind === 'gain') && !!s.market_id

/**
 * "Sign all": review the steps one after another. Each step opens its own ticket (the user signs every trade); when
 * a ticket closes (signed, "Not now" or Esc) the next one opens. Steps that open their market in Explore go last.
 */
export function reviewInTurn(steps: PlanStep[]) {
  const queue = [...steps.filter((s) => !leavesPage(s)), ...steps.filter(leavesPage)]
  const next = () => {
    const s = queue.shift()
    if (!s) return
    reviewStep(s)
    const ui = useUi.getState()
    if (!ui.hedge && !ui.rebalance) return
    const off = useUi.subscribe((st) => {
      if (st.hedge || st.rebalance) return
      off()
      // let the closing ticket leave before the next one rises
      window.setTimeout(next, 260)
    })
  }
  next()
}

function PlanBar({ label, value, scale, tone, i }: { label: string; value: number; scale: number; tone: 'down' | 'gold'; i: number }) {
  return (
    <div className="grid grid-cols-[72px_minmax(0,1fr)_84px] items-center gap-3">
      <span className="truncate font-mono text-[9.5px] tracking-[0.08em] text-[#8C8880] uppercase">{label}</span>
      <div className="relative h-2 overflow-hidden rounded-full bg-[#24221F]">
        <GrowBar value={Math.min(1, Math.abs(value) / scale)} i={i} className={cn('absolute inset-0 rounded-full', tone === 'down' ? 'bg-down' : 'bg-[#E3C79A]')} />
      </div>
      <span className={cn('tabular text-right font-mono text-[12.5px]', tone === 'down' ? 'text-down' : 'text-gold-light')}>{usd(-Math.abs(value))}</span>
    </div>
  )
}

function FactRow({ k, children, sub }: { k: string; children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 px-4 py-3">
      <span className="shrink-0 font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase">{k}</span>
      <span className="min-w-0 text-right">
        <span className="tabular block truncate font-mono text-[13px] text-text-light">{children}</span>
        {sub && <span className="block truncate text-[11px] text-text-dim">{sub}</span>}
      </span>
    </div>
  )
}

const hhmm = (iso: string) => {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}

export interface PlanModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  plan: PlanResponse
  /** steps the user has not dismissed */
  steps: PlanStep[]
}

/** The whole plan in the centred detail modal: what it does to the bad case, what it costs, every move as a card. */
export function PlanModal({ open, onOpenChange, plan, steps }: PlanModalProps) {
  const dismiss = usePlan((s) => s.dismiss)
  const n = steps.length
  const smaller = Math.max(0, plan.gain_usd)
  const avg = Math.max(0, plan.expected_gain_usd ?? 0)
  const upside = smaller < 0.5 && avg > 0
  const scale = Math.max(1, Math.abs(plan.baseline.bad_case_usd), Math.abs(plan.with_plan.bad_case_usd))
  const cost = steps.reduce((t, s) => t + (Number.isFinite(s.cost_usd) ? s.cost_usd : 0), 0)
  const marginals = stackMarginals(plan, steps)
  const checked = hhmm(plan.generated_at)
  const reviewOne = (s: PlanStep) => {
    onOpenChange(false)
    reviewStep(s)
  }
  return (
    <DetailModal
      open={open}
      onOpenChange={onOpenChange}
      width={820}
      thumb={
        <span className="grid size-[52px] place-items-center overflow-hidden rounded-[10px] border border-[#3A3229] bg-[#1B1814]">
          <img src="/assets/objects/coins.webp" alt="" width={64} height={35} className="w-[64px] max-w-none" />
        </span>
      }
      eyebrow="Your plan"
      eyebrowGold={`${n} move${n === 1 ? '' : 's'}`}
      title={upside ? `${fmtGain(avg)} more on average` : `${fmtSmaller(smaller)} smaller bad case`}
      titleClassName={upside ? 'text-up' : 'text-gold-light'}
      meta={`Bad 90 days · 1 in 20 simulations${checked ? ` · checked ${checked}` : ''}`}
      left={
        <>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-4 rounded-[12px] border border-[#5A4128] bg-gradient-to-br from-[#2A1E12] to-[#1A1612] px-5 py-4">
            <div className="min-w-0">
              <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B] uppercase">Bad case now</div>
              <div className="tabular mt-1.5 truncate font-display text-[28px] leading-none text-down">{usd(-Math.abs(plan.baseline.bad_case_usd))}</div>
            </div>
            <ArrowRightIcon className="size-4 text-[#A9A49B]" />
            <div className="min-w-0 text-right">
              <div className="truncate font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B] uppercase">With all {n}</div>
              <div className="tabular mt-1.5 truncate font-display text-[28px] leading-none text-gold-light">{usd(-Math.abs(plan.with_plan.bad_case_usd))}</div>
            </div>
          </div>
          <div className="space-y-2.5">
            <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase">Bad 90 days · 1 in 20</div>
            <PlanBar label="Now" value={plan.baseline.bad_case_usd} scale={scale} tone="down" i={0} />
            <PlanBar label={`With all ${n}`} value={plan.with_plan.bad_case_usd} scale={scale} tone="gold" i={1} />
          </div>
        </>
      }
      right={
        <>
          <PlanStack steps={steps} marginals={marginals} total={plan.gain_usd} />
          <div className="divide-y divide-[#24221F] rounded-[12px] border border-[#2A2724] bg-[#151413]">
            <FactRow k="You pay" sub="One time, all moves together">
              {usd(cost)}
            </FactRow>
            <FactRow k="Chance of −10%">
              {pctInt(plan.baseline.prob_loss_10pct)} → {pctInt(plan.with_plan.prob_loss_10pct)}
            </FactRow>
            <FactRow k="Upside kept">{pctInt(plan.upside_kept)}</FactRow>
          </div>
        </>
      }
      actions={
        <Link to="/app/protect" onClick={() => onOpenChange(false)} className="inline-flex items-center gap-1.5 text-[13px] text-text-dim transition-colors hover:text-text-light">
          <ShieldCheckIcon className="size-4" />
          Open Protect
        </Link>
      }
      cta={
        <button
          className="btn btn-lg btn-accent"
          onClick={() => {
            onOpenChange(false)
            window.setTimeout(() => reviewInTurn(steps), 200)
          }}
        >
          Sign all {n} · {usd(cost)}
        </button>
      }
      fine="You sign every trade · we never hold funds · tokens can go to $0 · not advice"
    >
      <div className="flex flex-col gap-3">
        <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase">The moves · review each one on its own</div>
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-2">
          {steps.map((s, i) => (
            <DecisionCard key={s.id} step={s} scaleUsd={scale} onReview={reviewOne} onDismiss={(st) => dismiss(st.id)} className={cn('m-enter', I_VAR[Math.min(i, I_VAR.length - 1)])} />
          ))}
        </div>
      </div>
    </DetailModal>
  )
}

/** Literal classes so Tailwind emits them: CSS stagger index for the modal's cards. */
const I_VAR = ['[--i:0]', '[--i:1]', '[--i:2]', '[--i:3]'] as const

export default PlanSummary
