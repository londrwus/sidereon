// Ask empty state (Pen "App v3r / Ask" A36eq): gold mark + serif greeting, a mono status line from real data (events
// coming up, notifications waiting) and suggestion chips (Pen "v3r / Suggestion" cgcVu) built from the events that
// move this portfolio, with the category paintings as thumbnails.
import { memo, useMemo } from 'react'
import type { EventRisk, Market } from '@/lib/types'
import { cn } from '@/lib/utils'
import { MarketThumb } from '../v2/MarketThumb'
import { unreadCount, useAutopilot } from '../../store/plan'
import { personaName, usePortfolio } from '../../store/portfolio'
import { downside, shortQuestion, useRisk } from '../../store/risk'
import { GoldMark } from './Answer'
import type { AskMode } from './Composer'

export function greeting(d = new Date()) {
  const h = d.getHours()
  return h < 5 ? 'Good evening' : h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}

export function Greeting({ narrow }: { narrow: boolean }) {
  const isDemo = usePortfolio((s) => s.isDemo)
  const persona = usePortfolio((s) => s.demoPersona)
  const text = `${greeting()}${isDemo ? `, ${personaName(persona)}` : ''}`
  return (
    <div className={cn('flex items-center justify-center', narrow ? 'flex-col gap-5' : 'gap-3.5')}>
      <GoldMark size={narrow ? 28 : 24} className={narrow ? '' : 'mt-1.5'} />
      <h1 className={cn('text-center font-display leading-[1.05] font-medium tracking-[-0.01em] text-text-light', narrow ? 'text-[34px]' : 'text-[46px]')}>{text}</h1>
    </div>
  )
}

const WEEK = 7 * 86_400_000

export function StatusLine() {
  const events = useRisk((s) => s.events)
  const status = useRisk((s) => s.eventsStatus)
  const notes = useAutopilot((s) => s.notifications)
  const notesStatus = useAutopilot((s) => s.status)
  const unread = unreadCount(notes)
  const items = useMemo(() => {
    const now = Date.now()
    const week = events.filter((e) => {
      const t = e.market.end_date ? Date.parse(e.market.end_date) : NaN
      return t > now && t - now <= WEEK
    }).length
    const out: { text: string; strong: boolean }[] = []
    if (status === 'ready' || events.length) {
      if (week) out.push({ text: `${week} event${week > 1 ? 's' : ''} this week`, strong: true })
      else out.push({ text: events.length ? `${events.length} event${events.length > 1 ? 's' : ''} to watch` : 'No events to watch', strong: events.length > 0 })
    }
    if (notesStatus === 'ready') out.push({ text: unread ? `${unread} need${unread > 1 ? '' : 's'} you` : 'Nothing needs you', strong: false })
    return out
  }, [events, status, notesStatus, unread])
  return (
    <div className="flex h-[18px] items-center justify-center gap-[18px] font-mono text-[12px] whitespace-nowrap" aria-live="polite">
      {items.map((it) => (
        <span key={it.text} className="m-fade-in flex items-center gap-[7px]">
          <span className={cn('size-1.5 rounded-[1.5px]', it.strong ? 'bg-[#E0A458]' : 'bg-[#E0A458]/40')} />
          <span className={it.strong ? 'text-[#F0C27F]' : 'text-[#8C8880]'}>{it.text}</span>
        </span>
      ))}
    </div>
  )
}

export interface Suggestion {
  label: string
  /** what gets asked */
  text: string
  mode: AskMode
  thumb: Pick<Market, 'image' | 'category'> & Partial<Pick<Market, 'id' | 'question'>>
}

const FALLBACK: Suggestion[] = [
  { label: 'Fed cuts in January', text: 'The Fed cuts rates in January', mode: 'whatif', thumb: { image: null, category: 'economy' } },
  { label: 'Recession in 2027', text: 'A US recession in 2027', mode: 'whatif', thumb: { image: null, category: 'politics' } },
  { label: 'BTC below $45k', text: 'Bitcoin falls below $45k this year', mode: 'whatif', thumb: { image: null, category: 'crypto' } },
]
const HURT: Omit<Suggestion, 'label'> = { text: 'What could hurt my money most?', mode: 'ask', thumb: { image: '/assets/coast.webp', category: 'other' } }

/** "Will China invade Taiwan by 2027?" -> "China invade Taiwan" when the full label would not fit a chip. */
function chipLabel(q: string, max = 22) {
  const s = shortQuestion(q, 80)
  if (s.length <= max) return s
  const core = s.replace(/\s+(by|before|in|on|after|this|next)\s+.*$/i, '')
  return core.length >= 8 && core.length <= max ? core : shortQuestion(q, max)
}

/** Three events that move this portfolio most (biggest downside first), then "What could hurt me most?". */
export function useSuggestions(narrow: boolean): Suggestion[] {
  const events = useRisk((s) => s.events)
  return useMemo(() => {
    const now = Date.now()
    const live = events
      .filter((e: EventRisk) => !e.market.end_date || Date.parse(e.market.end_date) > now)
      .sort((a, b) => downside(b) - downside(a))
      .slice(0, 3)
      .map<Suggestion>((e) => ({ label: chipLabel(e.market.question), text: e.market.question, mode: 'whatif', thumb: e.market }))
    const base = live.length >= 2 ? live : FALLBACK
    return [...base, { ...HURT, label: narrow ? 'What hurts me most?' : 'What could hurt me most?' }]
  }, [events, narrow])
}

export const Suggestions = memo(function Suggestions({ items, onPick, animate }: { items: Suggestion[]; onPick: (s: Suggestion) => void; animate: boolean }) {
  return (
    <div className="flex flex-wrap justify-center gap-2.5">
      {items.map((s, i) => (
        <button
          key={s.label}
          type="button"
          onClick={() => onPick(s)}
          title={s.text}
          style={{ ['--i' as string]: i, ['--m-delay' as string]: '160ms' }}
          className={cn(
            'm-press flex h-[34px] max-w-full items-center gap-[9px] rounded-full border border-[#2E2A26] bg-[#121110]/70 pr-3.5 pl-[5px] text-[13px] text-[#D6D1C9] backdrop-blur-[12px] transition-colors hover:border-[#3A3530] hover:text-text-light',
            animate && 'm-enter',
          )}
        >
          <MarketThumb market={s.thumb} size={24} rounded className="rounded-full! ring-1 ring-[#E3C79A]/20" />
          <span className="truncate">{s.label}</span>
        </button>
      ))}
    </div>
  )
})
