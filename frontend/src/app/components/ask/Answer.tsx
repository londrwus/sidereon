// Ask answers (Pen "App v3r / Ask · Answer" p1ZeOn): the user's question as a bubble, then Sidereon's mark and one
// serif line, a mono meta line, market cards, "If it happens · your holdings" bars around a centre line and the
// actions. Panels are translucent ink with a static backdrop blur over the painting.
import { memo, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { ArrowClockwiseIcon, ArrowRightIcon } from '@phosphor-icons/react'
import { compactUsd, prob, usd, VENUE_LABEL } from '@/lib/format'
import type { BeliefResult, EventRisk, Holding, Market } from '@/lib/types'
import { cn } from '@/lib/utils'
import { Markdown } from '../Markdown'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'
import { DUR, EASE, iVar } from '../../motion'
import { type ChatTurn, useChat } from '../../store/chat'
import { usePortfolio } from '../../store/portfolio'
import { badSide, shortQuestion, SIM_PATHS, useRisk } from '../../store/risk'
import { useUi } from '../../store/ui'
import { cleanClaim, localSizing, useAsk, type WhatIfEntry } from './store'
import { StepList, ThinkingPill, type Step } from './Thinking'

const panel = 'border border-[#2A2724] bg-[#121110]/[0.88] backdrop-blur-[20px]'
const delay = (i: number, ms: number) => iVar(i, { ['--m-delay' as string]: `${ms}ms` })

/** Sidereon's gold mark (the logo's pixel cross with the brand gradient). */
export function GoldMark({ size = 28, className }: { size?: number; className?: string }) {
  const rows: [number, number][] = [
    [3, 1],
    [3, 1],
    [2, 3],
    [0, 7],
    [2, 3],
    [3, 1],
    [3, 1],
  ]
  return (
    <svg viewBox="0 0 28 28" width={size} height={size} className={cn('shrink-0 drop-shadow-[0_0_10px_rgba(227,199,154,0.25)]', className)} aria-hidden>
      <defs>
        <linearGradient id="sd-ask-mark" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#F2DDB5" />
          <stop offset="1" stopColor="#C69A5B" />
        </linearGradient>
      </defs>
      {rows.map(([s, w], i) => (
        <rect key={i} x={s * 4} y={i * 4} width={w * 4} height={4} fill="url(#sd-ask-mark)" />
      ))}
    </svg>
  )
}

export function UserBubble({ text, meta, fresh }: { text: string; meta?: string; fresh?: boolean }) {
  return (
    <div className={cn('flex flex-col items-end gap-1.5', fresh && 'm-fade-in')}>
      <div className="max-w-[88%] rounded-[16px] rounded-br-[4px] border border-[#2E2A26] bg-[#1E1B18]/[0.94] px-4 py-2.5 text-[14px] leading-[1.45] text-[#ECE8E1] backdrop-blur-[12px]">{text}</div>
      {meta && <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#6E6A63] uppercase">{meta}</div>}
    </div>
  )
}

/** Mark on the left, the answer column on the right (the mark sits on the first line). */
export function AssistantRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex gap-3 sm:gap-3.5', className)}>
      <GoldMark size={28} className="mt-1.5 hidden sm:block" />
      <div className="flex min-w-0 flex-1 flex-col gap-2.5">{children}</div>
    </div>
  )
}

function MarketCard({ m, i }: { m: Market; i: number }) {
  return (
    <Link
      to={`/app/explore/${encodeURIComponent(m.id)}`}
      style={delay(i, 120)}
      className={cn('m-enter m-press flex min-w-0 items-center gap-2.5 rounded-[12px] p-2.5 transition-colors hover:border-[#3A3530]', panel, 'bg-[#161412]/[0.9]')}
    >
      <MarketThumb market={m} size={44} rounded className="rounded-[8px]! ring-1 ring-[#E3C79A]/15" />
      <div className="min-w-0 flex-1">
        <div className="line-clamp-2 text-[12.5px] leading-[1.3] font-medium text-[#D6D1C9]">{shortQuestion(m.question, 70)}</div>
        <div className="mt-1 font-mono text-[10px] tracking-[0.08em] text-[#ABA59B] uppercase">{VENUE_LABEL[m.venue] ?? m.venue}</div>
      </div>
      <div className="shrink-0 font-mono text-[18px] font-medium text-gold-light tabular-nums">{prob(m.prob_yes)}</div>
    </Link>
  )
}

function HoldingBars({ rows, total, scope }: { rows: { symbol: string; impact_usd: number }[]; total: number; scope: string | null }) {
  const holdings = usePortfolio((s) => s.portfolio?.holdings)
  const shown = useMemo(() => {
    const top = [...rows].sort((a, b) => Math.abs(b.impact_usd) - Math.abs(a.impact_usd)).slice(0, 6)
    const scoped = scope ? rows.find((r) => r.symbol === scope) : undefined
    if (scoped && !top.includes(scoped)) top.splice(5, 1, scoped)
    return top.sort((a, b) => (a.symbol === scope ? -1 : b.symbol === scope ? 1 : b.impact_usd - a.impact_usd))
  }, [rows, scope])
  const max = Math.max(1, ...shown.map((r) => Math.abs(r.impact_usd)))
  const find = (sym: string): Holding | undefined => holdings?.find((h) => h.symbol === sym)
  return (
    <div className={cn('m-enter flex flex-col gap-2.5 rounded-[14px] px-4 py-4 sm:px-[18px]', panel)} style={delay(0, 200)}>
      <div className="flex items-end justify-between gap-3 pb-1">
        <div className="font-mono text-[10.5px] tracking-[0.1em] text-gold uppercase">If it happens · your holdings</div>
        <div className={cn('font-mono text-[18px] leading-none font-medium tabular-nums', total > 0.5 ? 'text-[#8FBF8A]' : total < -0.5 ? 'text-[#D9775C]' : 'text-text-light')}>
          {usd(total, { sign: true })}
        </div>
      </div>
      {shown.length === 0 && <div className="py-1 text-[13px] text-[#8C8880]">None of your holdings move much on this.</div>}
      {shown.map((r, i) => {
        const h = find(r.symbol)
        const w = Math.abs(r.impact_usd) / max
        const up = r.impact_usd >= 0
        return (
          <div key={r.symbol} className={cn('flex h-6 items-center gap-3', scope === r.symbol && 'rounded-[6px] bg-[#C69A5B]/[0.06]')}>
            <div className="flex w-[118px] min-w-0 shrink-0 items-center gap-2 sm:w-[150px] sm:gap-[9px]">
              <AssetLogo symbol={r.symbol} logoUrl={h?.logo_url} assetClass={h?.asset_class} size={20} />
              <span className="truncate text-[13px] text-[#D6D1C9]">{h?.name ?? r.symbol}</span>
            </div>
            <div className="flex h-full min-w-0 flex-1 items-center">
              <div className="flex h-full flex-1 items-center justify-end">
                {!up && (
                  <motion.div
                    className="h-2 origin-right rounded-l-[4px] bg-[#D9775C]"
                    style={{ width: `${Math.max(2, w * 100)}%` }}
                    initial={{ scaleX: 0 }}
                    animate={{ scaleX: 1, transition: { duration: DUR.data, ease: EASE, delay: 0.25 + i * 0.04 } }}
                  />
                )}
              </div>
              <div className="h-6 w-px shrink-0 bg-[#3A352F]" />
              <div className="flex h-full flex-1 items-center">
                {up && (
                  <motion.div
                    className="h-2 origin-left rounded-r-[4px] bg-[linear-gradient(90deg,#5E7F5B,#8FBF8A)]"
                    style={{ width: `${Math.max(2, w * 100)}%` }}
                    initial={{ scaleX: 0 }}
                    animate={{ scaleX: 1, transition: { duration: DUR.data, ease: EASE, delay: 0.25 + i * 0.04 } }}
                  />
                )}
              </div>
            </div>
            <div className={cn('w-[64px] shrink-0 text-right font-mono text-[13px] tabular-nums', up ? 'text-[#8FBF8A]' : 'text-[#D9775C]')}>{usd(r.impact_usd, { sign: true })}</div>
          </div>
        )
      })}
    </div>
  )
}

/** How sure you are vs the crowd: drag to re-price the edge and the stake, then bet from here. */
function YourOdds({ e, r }: { e: WhatIfEntry; r: BeliefResult }) {
  const navigate = useNavigate()
  const setConviction = useAsk((s) => s.setConviction)
  const total = usePortfolio((s) => s.portfolio?.total_value_usd ?? 0)
  const you = e.conviction ?? r.user_prob
  const crowd = r.market_prob
  const fresh = Math.abs(you - r.user_prob) < 0.005
  const local = localSizing(you, crowd, total)
  const ev = fresh ? r.ev_per_dollar : local.ev
  const stake = fresh ? r.kelly_stake_usd : local.stake
  const side = r.direction.toUpperCase()
  const top = r.markets[0]
  const canBuy = !!top && stake >= 1
  return (
    <div className={cn('m-enter flex flex-col gap-3 rounded-[14px] px-4 py-3.5 sm:flex-row sm:items-center sm:gap-4 sm:px-[18px]', panel)} style={delay(1, 200)}>
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <span className="shrink-0 font-mono text-[10px] tracking-[0.1em] text-[#8C8880] uppercase">You</span>
        <input
          type="range"
          min={2}
          max={98}
          step={1}
          value={Math.round(you * 100)}
          onChange={(ev2) => setConviction(e.id, Number(ev2.target.value) / 100)}
          aria-label="How sure are you"
          className="h-1 min-w-0 flex-1 cursor-grab accent-[#C69A5B] active:cursor-grabbing"
        />
        <span className="w-10 shrink-0 font-mono text-[13px] text-gold-light tabular-nums">{Math.round(you * 100)}%</span>
        <span className="hidden shrink-0 font-mono text-[11px] text-[#8C8880] sm:inline">crowd {prob(crowd)}</span>
      </div>
      <div className="flex items-center justify-between gap-3 sm:justify-end">
        <span className={cn('font-mono text-[11px] whitespace-nowrap tabular-nums transition-opacity', e.repricing && 'opacity-60', ev > 0.005 ? 'text-[#8FBF8A]' : ev < -0.005 ? 'text-[#D9775C]' : 'text-[#8C8880]')}>
          {ev >= 0 ? '+' : '−'}${Math.abs(ev).toFixed(2)} per $1 on {side}
        </span>
        {top && (
          <button
            type="button"
            onClick={() => navigate(`/app/explore/${encodeURIComponent(top.market.id)}?side=${r.direction}${canBuy ? `&amount=${Math.round(stake)}` : ''}`)}
            className="m-press flex h-8 items-center gap-1.5 rounded-[8px] border border-[#2E2A26] bg-[#1E1B18]/90 px-3 text-[12.5px] font-medium whitespace-nowrap text-[#E8E4DD] transition-colors hover:border-[#3A3530]"
          >
            {canBuy ? `Bet ${side} · ${usd(stake)}` : `Bet ${side}`}
            <ArrowRightIcon className="size-3 text-[#8C8880]" />
          </button>
        )}
      </div>
    </div>
  )
}

function useBeliefSteps(e: WhatIfEntry): { step: string; steps: Step[] } {
  const holdings = usePortfolio((s) => s.portfolio?.holdings.length ?? 0)
  const total = usePortfolio((s) => s.portfolio?.total_value_usd ?? 0)
  const [n, setN] = useState(() => Math.min(3, Math.floor((Date.now() - e.startedAt) / 1600)))
  const loading = e.status === 'loading'
  useEffect(() => {
    if (!loading || n >= 3) return
    const t = setTimeout(() => setN((x) => x + 1), 1600)
    return () => clearTimeout(t)
  }, [loading, n])
  // the belief pipeline: read the words, match live markets, move the holdings, write the answer
  const labels = ['Reading your words', 'Finding markets', 'Checking your holdings', 'Writing the answer']
  const steps: Step[] = [holdings ? { label: `Read your ${holdings} holding${holdings > 1 ? 's' : ''}`, detail: total ? usd(total) : undefined, done: true } : { label: 'Read your question', done: true }]
  for (let i = 1; i <= n && i < labels.length; i++) steps.push({ label: labels[i], done: i < n })
  return { step: labels[n], steps }
}

function WhatIfThinking({ e }: { e: WhatIfEntry }) {
  const { step, steps } = useBeliefSteps(e)
  return (
    <div className="flex flex-col gap-3.5">
      <ThinkingPill step={step} className="self-start" />
      <StepList steps={steps} className="pl-1" />
    </div>
  )
}

function headline(r: BeliefResult): string {
  const claim = cleanClaim(r.interpretation)
  const v = r.portfolio_impact_usd
  const neg = /^not /.test(claim)
  const iff = neg ? `If ${claim.slice(4)} doesn’t happen` : `If ${claim}`
  if (Math.abs(v) < 1) return `${iff}, your money barely moves.`
  return `${iff}, you’d ${v > 0 ? 'gain' : 'lose'} about ${usd(Math.abs(v))}.`
}

export const WhatIfAnswer = memo(function WhatIfAnswer({ e, scope, fresh }: { e: WhatIfEntry; scope: string | null; fresh: boolean }) {
  const navigate = useNavigate()
  const openHedge = useUi((s) => s.openHedge)
  const retry = useAsk((s) => s.retry)
  const [all, setAll] = useState(false)
  const r = e.result
  if (e.status === 'loading' && !r) return <WhatIfThinking e={e} />
  if (e.status === 'stopped' && !r) return <div className="m-fade-in font-mono text-[11px] tracking-[0.06em] text-[#8C8880] uppercase">Stopped</div>
  if (e.status === 'error' || !r)
    return (
      <div className="m-fade-in flex flex-wrap items-center gap-3 text-[13.5px] text-[#D9775C]">
        {e.error ?? 'Could not price that.'}
        <button type="button" onClick={() => retry(e.id)} className="m-press flex h-8 items-center gap-1.5 rounded-[8px] border border-[#2E2A26] bg-[#1E1B18]/90 px-3 text-[12.5px] text-[#E8E4DD]">
          <ArrowClockwiseIcon className="size-3.5" /> Try again
        </button>
      </div>
    )
  const top = r.markets[0]
  const totalVol = r.markets.reduce((s, m) => s + m.market.volume_usd, 0)
  const worst = [...r.holdings_affected].sort((a, b) => a.impact_usd - b.impact_usd)[0]
  const markets = all ? r.markets : r.markets.slice(0, 3)
  return (
    <div className={cn('flex flex-col gap-2.5', fresh && 'm-fade-in', e.repricing && 'transition-opacity duration-[240ms]')}>
      <h2 className="font-display text-[24px] leading-[1.2] font-medium text-text-light sm:text-[30px]">{headline(r)}</h2>
      <div className="font-mono text-[10.5px] leading-[1.6] tracking-[0.1em] text-[#8C8880] uppercase sm:text-[11px]">
        {r.markets.length ? (
          <>
            Markets say {prob(r.market_prob)} likely · {r.markets.length} market{r.markets.length > 1 ? 's' : ''} · {compactUsd(totalVol)} traded
          </>
        ) : (
          'No live market prices this yet'
        )}
      </div>

      {!r.markets.length && (
        <div className={cn('mt-2 flex items-start gap-3 rounded-[12px] p-4 text-[13px] leading-[1.5] text-[#B5AFA6]', panel)}>
          <img src="/assets/objects/telescope.webp" alt="" width={48} height={48} loading="lazy" decoding="async" className="h-12 w-auto shrink-0 object-contain" />
          <span>{r.narrative} Try naming the event more directly (“Nvidia below $100 by June”), or switch to Ask.</span>
        </div>
      )}

      {r.markets.length > 0 && (
        <>
          <div className="grid gap-2.5 pt-3.5 pb-1.5 sm:grid-cols-3">
            {markets.map((m, i) => (
              <MarketCard key={m.market.id} m={m.market} i={i} />
            ))}
          </div>
          {r.markets.length > 3 && (
            <button type="button" onClick={() => setAll((x) => !x)} className="-mt-1 self-start font-mono text-[10.5px] tracking-[0.08em] text-[#8C8880] uppercase transition-colors hover:text-[#D6D1C9]">
              {all ? 'Fewer markets' : `${r.markets.length - 3} more market${r.markets.length - 3 > 1 ? 's' : ''}`}
            </button>
          )}
          <HoldingBars rows={r.holdings_affected} total={r.portfolio_impact_usd} scope={scope} />
          <YourOdds e={e} r={r} />
        </>
      )}

      {r.narrative && r.markets.length > 0 && (
        <p className="m-enter rounded-[14px] border border-[#2A2724] bg-[#0E0D0C]/[0.86] px-4 py-3.5 text-[14px] leading-[1.6] text-[#D6D1C9] backdrop-blur-[8px] sm:px-[18px]" style={delay(2, 200)}>
          {r.narrative}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2.5 pt-1.5">
        {top && (
          <button type="button" className="btn btn-md btn-accent m-press" onClick={() => navigate(`/app/future?belief=${encodeURIComponent(`${top.market.id}:${r.direction}`)}`)}>
            Try on my money
          </button>
        )}
        {(worst?.impact_usd ?? 0) < 0 ? (
          <button type="button" className="btn btn-md m-press border border-[#2E2A26] bg-[#1E1B18]/90 text-[#E8E4DD] hover:bg-[#26221E]" onClick={() => navigate(`/app/protect?symbol=${encodeURIComponent(worst.symbol)}`)}>
            Protect against this
          </button>
        ) : (
          top && (
            <button type="button" className="btn btn-md m-press border border-[#2E2A26] bg-[#1E1B18]/90 text-[#E8E4DD] hover:bg-[#26221E]" onClick={() => openHedge(top.market.id)}>
              Protect against this
            </button>
          )
        )}
        <span className="text-[12px] text-[#B5AFA6]">Nothing moves until you sign.</span>
      </div>
    </div>
  )
})

// ------------------------------------------------------------------------------------------------- analyst turns

const TOOL_STEPS: Record<string, [doing: string, done: string]> = {
  get_portfolio: ['Reading your holdings', 'Read your holdings'],
  get_event_risks: ['Finding the events that move you', 'Found the events that move you'],
  get_holding_events: ['Checking events for a holding', 'Checked events for a holding'],
  search_markets: ['Finding markets', 'Searched live markets'],
  get_market: ['Reading a market', 'Read a market'],
  simulate_portfolio: [`Running ${SIM_PATHS.toLocaleString('en-US')} simulations`, `Ran ${SIM_PATHS.toLocaleString('en-US')} simulations`],
  get_for_you: ['Looking for ideas for you', 'Looked for ideas'],
  get_allocation_suggestions: ['Checking your mix', 'Checked your mix'],
  quote_hedge: ['Pricing protection', 'Priced protection'],
  web_search: ['Searching the web', 'Searched the web'],
  web_fetch: ['Reading a page', 'Read a page'],
  analyze_belief: ['Pricing your view', 'Priced your view'],
}
const toolStep = (name: string, done: boolean) => TOOL_STEPS[name]?.[done ? 1 : 0] ?? name.replace(/_/g, ' ')

function inputMarketId(input: unknown): string | null {
  if (input && typeof input === 'object' && 'market_id' in input) {
    const v = (input as { market_id?: unknown }).market_id
    return typeof v === 'string' ? v : null
  }
  return null
}

/** Events the analyst referenced: tool inputs first, then questions quoted in the answer. */
function useMentioned(t: ChatTurn): EventRisk[] {
  const events = useRisk((s) => s.events)
  return useMemo(() => {
    if (t.status === 'streaming') return []
    const ids = new Set(t.tools.map((x) => inputMarketId(x.input)).filter(Boolean) as string[])
    const text = t.content.toLowerCase()
    const out: EventRisk[] = []
    for (const e of events) {
      const q = e.market.question.replace(/\?$/, '').toLowerCase()
      if (ids.has(e.market.id) || (q.length > 8 && text.includes(q))) out.push(e)
    }
    return out.slice(0, 3)
  }, [events, t])
}

function FollowUps({ e }: { e?: EventRisk }) {
  const openHedge = useUi((s) => s.openHedge)
  const send = useChat((s) => s.send)
  const items = e
    ? [
        { label: 'Open the hedge ticket', run: () => openHedge(e.market.id) },
        { label: 'Compare with a perp short', run: () => openHedge(e.market.id, 'perp') },
        { label: `What if “${shortQuestion(e.market.question, 30)}” hits 50%?`, run: () => void send(`What if the odds of "${e.market.question}" hit 50%?`) },
      ]
    : [
        { label: 'Should I hedge my biggest risk?', run: () => void send('Should I hedge my biggest risk?') },
        { label: 'Run my 90-day simulations', run: () => void send('Simulate my next 90 days') },
      ]
  return (
    <div className="flex flex-wrap gap-2 pt-1">
      {items.map((it, i) => (
        <button
          key={it.label}
          type="button"
          onClick={it.run}
          style={delay(i, 80)}
          className="m-enter m-press flex h-[34px] max-w-full items-center gap-2 rounded-full border border-[#2E2A26] bg-[#121110]/70 px-3.5 text-[13px] text-[#D6D1C9] backdrop-blur-[12px] transition-colors hover:border-[#3A3530] hover:text-text-light"
        >
          <span className="truncate">{it.label}</span>
          <ArrowRightIcon className="size-3 shrink-0 text-[#6B6862]" />
        </button>
      ))}
    </div>
  )
}

export const ChatAnswer = memo(function ChatAnswer({ t, last, fresh }: { t: ChatTurn; last: boolean; fresh: boolean }) {
  const mentioned = useMentioned(t)
  const streaming = useChat((s) => s.streaming)
  const holdings = usePortfolio((s) => s.portfolio?.holdings.length ?? 0)
  const total = usePortfolio((s) => s.portfolio?.total_value_usd ?? 0)
  const isStreaming = t.status === 'streaming'
  const steps: Step[] = t.tools.map((x, i) => {
    const done = !isStreaming || i < t.tools.length - 1 || !!t.content
    return { label: toolStep(x.name, done), detail: x.name === 'get_portfolio' && done && holdings ? `${holdings} holdings · ${usd(total)}` : undefined, done }
  })
  const current = !isStreaming ? null : t.content ? 'Writing the answer' : t.tools.length ? toolStep(t.tools[t.tools.length - 1].name, false) : 'Reading your question'
  return (
    <div className={cn('flex flex-col gap-3', fresh && 'm-fade-in')}>
      {current && <ThinkingPill step={current} className="self-start" />}
      {steps.length > 0 && <StepList steps={steps} className="pl-1" />}
      {t.content && (
        <div className="rounded-[14px] border border-[#2A2724] bg-[#0E0D0C]/[0.86] px-5 py-4 backdrop-blur-[8px] sm:px-6 sm:py-5">
          <div
            className={cn(
              'max-w-[72ch] space-y-3 text-[15px] leading-[1.6] text-[#E8E4DC] [&_li]:leading-[1.55] [&_strong]:font-semibold [&_strong]:text-gold-light',
              isStreaming && last && 'stream-caret',
            )}
          >
            <Markdown text={t.content} />
          </div>
        </div>
      )}
      {mentioned.length > 0 && (
        <div className="grid gap-2.5 sm:grid-cols-3">
          {mentioned.map((e, i) => (
            <EventCard key={e.market.id} e={e} i={i} />
          ))}
        </div>
      )}
      {t.status === 'error' && <div className="m-fade-in text-[13.5px] text-[#D9775C]">{t.error ?? 'Something went wrong.'}</div>}
      {last && t.status === 'done' && !streaming && <FollowUps e={mentioned[0]} />}
    </div>
  )
})

function EventCard({ e, i }: { e: EventRisk; i: number }) {
  const side = badSide(e)
  const hit = side === 'yes' ? e.portfolio_impact_yes_usd : e.portfolio_impact_no_usd
  return (
    <Link
      to={`/app/explore/${encodeURIComponent(e.market.id)}`}
      style={delay(i, 80)}
      className={cn('m-enter m-press flex min-w-0 items-center gap-2.5 rounded-[12px] p-2.5 transition-colors hover:border-[#3A3530]', panel, 'bg-[#161412]/[0.9]')}
    >
      <MarketThumb market={e.market} size={44} rounded className="rounded-[8px]! ring-1 ring-[#E3C79A]/15" />
      <div className="min-w-0 flex-1">
        <div className="line-clamp-2 text-[12.5px] leading-[1.3] font-medium text-[#D6D1C9]">{shortQuestion(e.market.question, 70)}</div>
        <div className="mt-1 truncate font-mono text-[10px] tracking-[0.08em] text-[#ABA59B] uppercase">
          {VENUE_LABEL[e.market.venue] ?? e.market.venue}
          {hit < 0 && <span className="text-[#D9775C]"> · {usd(hit)}</span>}
        </div>
      </div>
      <div className="shrink-0 font-mono text-[18px] font-medium text-gold-light tabular-nums">{prob(e.market.prob_yes)}</div>
    </Link>
  )
}
