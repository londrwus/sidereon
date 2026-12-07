// Today's one-word read (Pen Platform v4 / Verdict OBO1B): a dot + "Steady" / "Worth a look" / "Act soon" in green /
// amber / coral, one short line under it. Sits on the right of the greeting row. Derived from the coming events and
// the share already covered: no request of its own.
import type { TimelineEvent } from '@/lib/types'
import { cn } from '@/lib/utils'

export type VerdictState = 'steady' | 'look' | 'act'

const LOOK: Record<VerdictState, { word: string; dot: string; text: string; ring: string }> = {
  steady: { word: 'Steady', dot: 'bg-[#8FBF8A]', text: 'text-[#8FBF8A]', ring: 'ring-[#8FBF8A]/20' },
  look: { word: 'Worth a look', dot: 'bg-[#E3B46A]', text: 'text-[#E3B46A]', ring: 'ring-[#E3B46A]/20' },
  act: { word: 'Act soon', dot: 'bg-[#E58C72]', text: 'text-[#E58C72]', ring: 'ring-[#E58C72]/20' },
}

export interface VerdictProps {
  state: VerdictState
  line?: string | null
  align?: 'left' | 'right'
  className?: string
}

export function Verdict({ state, line, align = 'left', className }: VerdictProps) {
  const v = LOOK[state]
  return (
    <div className={cn('flex min-w-0 flex-col gap-1', align === 'right' && 'items-end text-right', className)} role="status" aria-label={`${v.word}${line ? `. ${line}` : ''}`}>
      <span className="inline-flex items-center gap-2.5">
        <span className={cn('size-2 shrink-0 rounded-full ring-4', v.dot, v.ring)} aria-hidden />
        <span className={cn('text-[16px] leading-none font-semibold', v.text)}>{v.word}</span>
      </span>
      {line && <span className="truncate text-[12.5px] text-text-dim">{line}</span>}
    </div>
  )
}

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`
const inDays = (d: number) => (d <= 0 ? 'today' : d === 1 ? 'tomorrow' : `in ${d} days`)

/**
 * The verdict from the coming events: "Act soon" when a high-impact risk is decided within 7 days and little is
 * covered, "Worth a look" when a risk lands within 30 days (or the plan says act), else "Steady".
 * High impact = the event's tier is "act", or the outcome that hurts would cost 3% of the portfolio or more.
 */
export function deriveVerdict({
  events,
  coverage,
  totalUsd,
  planAct = false,
}: {
  events: TimelineEvent[]
  /** 0..1 share of the big event losses already covered */
  coverage: number
  totalUsd: number
  planAct?: boolean
}): { state: VerdictState; line: string } {
  const risks = events
    .filter((e) => e.impact_usd < 0 && e.days_away != null && e.days_away >= 0 && e.materiality?.tier !== 'quiet')
    .sort((a, b) => (a.days_away ?? 0) - (b.days_away ?? 0))
  const big = (e: TimelineEvent) => e.materiality?.tier === 'act' || Math.abs(e.impact_usd) >= 0.03 * Math.max(1, totalUsd)
  // a held bet resolving is a call the user made, not a risk to protect: it makes the day worth a look, never "act"
  const urgent = risks.find((e) => !e.bet && (e.days_away ?? 99) <= 7 && big(e))
  if (urgent && coverage < 0.3) return { state: 'act', line: `${urgent.title} is decided ${inDays(urgent.days_away ?? 0)}` }
  const month = risks.filter((e) => (e.days_away ?? 99) <= 30)
  if (month.length === 1) {
    const e = month[0]
    return { state: 'look', line: e.bet ? `Your ${e.title} bet is decided ${inDays(e.days_away ?? 0)}` : `${e.title} ${inDays(e.days_away ?? 0)}` }
  }
  if (month.length > 1) {
    const bets = month.filter((e) => e.bet).length
    const other = month.length - bets
    if (!other) return { state: 'look', line: `Next 30 days: ${plural(bets, 'bet')} decided` }
    const small = !month.some((e) => !e.bet && big(e))
    return { state: 'look', line: `Next 30 days: ${plural(other, 'risk')}${small ? ', all small' : ''}${bets ? `, ${plural(bets, 'bet')}` : ''}` }
  }
  if (planAct) return { state: 'look', line: 'Your plan has a deal worth a look' }
  return { state: 'steady', line: risks.length ? `Nothing big in the next 30 days` : 'Nothing big on the horizon' }
}

export default Verdict
