import { memo, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowRightIcon, ArrowUpIcon, CheckIcon, EraserIcon, SquareIcon, XIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { SUGGESTED_QUESTIONS } from '@/lib/suggested'
import { compactUsd, prob, usd, VENUE_LABEL } from '@/lib/format'
import type { EventRisk } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useChat, type ChatTurn } from '../store/chat'
import { badSide, shortQuestion, useRisk } from '../store/risk'
import { useUi } from '../store/ui'
import { Markdown } from './Markdown'
import { MarketThumb } from './v2/MarketThumb'
import { Orbit } from '../motion/Loader'
import { DUR, EASE, iVar } from '../motion/tokens'

// Chat-local motion (React hoists and dedupes this sheet by href). Typing indicator: three dots breathing in turn
// (opacity + 3 px rise, composited), mounted only while the analyst is thinking, so it never runs idle. Bubble: a new
// user message rises and settles from its bottom-right corner. Both static under reduced motion.
const CHAT_CSS = `@keyframes sd-typing{0%,60%,100%{opacity:.35;transform:none}30%{opacity:1;transform:translate3d(0,-3px,0)}}
.sd-typing>span{animation:sd-typing 1.1s var(--m-ease) infinite}
.sd-typing>span:nth-child(2){animation-delay:.15s}.sd-typing>span:nth-child(3){animation-delay:.3s}
@keyframes sd-bubble{from{opacity:0;transform:translate3d(0,8px,0) scale(.96)}}
.sd-bubble{animation:sd-bubble var(--m-ui) var(--m-ease) backwards}
@media (prefers-reduced-motion:reduce){.sd-typing>span{animation:none;opacity:.7}.sd-bubble{animation:none}}`

function Typing() {
  return (
    <div className="sd-typing m-fade-in flex h-6 items-center gap-1" role="status" aria-label="The analyst is thinking">
      <span className="size-1.5 rounded-full bg-gold/80" />
      <span className="size-1.5 rounded-full bg-gold/80" />
      <span className="size-1.5 rounded-full bg-gold/80" />
    </div>
  )
}

/** Delay offset for a stagger that starts after the drawer has mostly slid in. */
const after = (i: number, ms: number) => iVar(i, { ['--m-delay' as string]: `${ms}ms` } as CSSProperties)

function ToolChip({ name, preview, done }: { name: string; preview?: string; done: boolean }) {
  return (
    <span
      title={preview}
      className="m-enter inline-flex max-w-full items-center gap-1.5 rounded-[6px] border border-[#2A2724] bg-[#121110] px-2 py-1 font-mono text-[10.5px] text-[#A9A49B]"
    >
      {done ? <CheckIcon className="m-fade-in size-3 text-[#8C8880]" /> : <Orbit size={12} label={`Running ${name}`} />}
      <span className="truncate">{name}</span>
    </span>
  )
}

/** Compact market card shown inline when the analyst talks about an event. */
export function ChatEventCard({ e }: { e: EventRisk }) {
  const side = badSide(e)
  const hit = side === 'yes' ? e.portfolio_impact_yes_usd : e.portfolio_impact_no_usd
  return (
    <div className="m-enter">
      <Link
        to={`/app/markets/${encodeURIComponent(e.market.id)}`}
        className="m-lift m-tint m-press flex items-center gap-3 rounded-[10px] border border-[#2A2724] bg-[#121110] p-2.5"
      >
        <MarketThumb market={e.market} size={46} rounded />
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13.5px] text-text-light">{e.market.question}</div>
          <div className="mt-1 truncate font-mono text-[10px] tracking-[0.06em] text-[#8C8880] uppercase">
            {VENUE_LABEL[e.market.venue] ?? e.market.venue} · {compactUsd(e.market.volume_usd)} vol
            {hit < 0 && (
              <>
                {' '}
                · if {side} <span className="text-down">{usd(hit)}</span>
              </>
            )}
          </div>
        </div>
        <span className="shrink-0 pr-1 font-display text-[24px] leading-none text-gold-light">{prob(e.market.prob_yes)}</span>
      </Link>
    </div>
  )
}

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
    if (t.role !== 'assistant' || t.status === 'streaming') return []
    const ids = new Set(t.tools.map((x) => inputMarketId(x.input)).filter(Boolean) as string[])
    const text = t.content.toLowerCase()
    const out: EventRisk[] = []
    for (const e of events) {
      const q = e.market.question.replace(/\?$/, '').toLowerCase()
      if (ids.has(e.market.id) || (q.length > 8 && text.includes(q))) out.push(e)
    }
    return out.slice(0, 2)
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
        { label: 'Run my 90-day futures', run: () => void send('Simulate my next 90 days') },
      ]
  return (
    <div className="flex flex-col gap-2">
      {items.map((it, i) => (
        <button
          key={it.label}
          onClick={it.run}
          style={after(i, 80)}
          className="group m-enter m-press flex items-center justify-between gap-3 rounded-[8px] border border-[#2A2724] bg-[#121110] px-3 py-2.5 text-left text-[13px] text-[#D8D4CC] transition-colors hover:border-[#3A3835] hover:text-text-light"
        >
          <span className="truncate">{it.label}</span>
          <ArrowRightIcon className="size-3.5 shrink-0 text-[#6B6862] transition-[translate,color] duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:translate-x-0.5 group-hover:text-text-light" />
        </button>
      ))}
    </div>
  )
}

// Memoised: during streaming only the last turn's object changes, so earlier turns skip re-render and Markdown parsing.
// `fresh`: the turn arrived while the thread was open (it rises in); turns already there when the drawer opens are static.
const Turn = memo(function Turn({ t, last, fresh }: { t: ChatTurn; last: boolean; fresh: boolean }) {
  const mentioned = useMentioned(t)
  const streaming = useChat((s) => s.streaming)
  if (t.role === 'user')
    return (
      <div className="flex justify-end">
        <div className={cn('max-w-[88%] origin-bottom-right rounded-[10px] bg-[#242220] px-3.5 py-2.5 text-[14px] text-text-light', fresh && 'sd-bubble')}>{t.content}</div>
      </div>
    )
  const isStreaming = t.status === 'streaming'
  return (
    <div className={cn('min-w-0 space-y-3', fresh && 'm-fade-in')}>
      {t.tools.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {t.tools.map((x, i) => (
            <ToolChip key={i} name={x.name} preview={x.preview} done={!isStreaming || i < t.tools.length - 1 || !!t.content} />
          ))}
        </div>
      )}
      {t.content ? (
        <div className={cn(isStreaming && last && 'stream-caret')}>
          <Markdown text={t.content} />
        </div>
      ) : isStreaming ? (
        <Typing />
      ) : null}
      {mentioned.map((e) => (
        <ChatEventCard key={e.market.id} e={e} />
      ))}
      {t.status === 'error' && <div className="m-fade-in text-sm text-down">{t.error ?? 'Something went wrong.'}</div>}
      {last && t.status === 'done' && !streaming && <FollowUps e={mentioned[0]} />}
    </div>
  )
})

export function ChatThread({ className, emptyTitle = 'An analyst that knows your portfolio.' }: { className?: string; emptyTitle?: string }) {
  const turns = useChat((s) => s.turns)
  const send = useChat((s) => s.send)
  const ref = useRef<HTMLDivElement>(null)
  const [initialIds] = useState(() => new Set(turns.map((t) => t.id)))
  const lastLen = turns.at(-1)?.content.length ?? 0
  const lastStatus = turns.at(-1)?.status
  // Follow the answer only while the reader is at the bottom; a user scroll up unpins until they come back.
  const pinned = useRef(true)
  const userInputAt = useRef(0)
  const markUser = () => {
    userInputAt.current = performance.now()
  }
  const onScroll = () => {
    const el = ref.current
    if (!el || performance.now() - userInputAt.current > 500) return
    pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
  }
  useEffect(() => {
    pinned.current = true
    const el = ref.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [turns.length])
  useEffect(() => {
    const el = ref.current
    if (!el || !pinned.current) return
    // Instant while streaming: one smooth scroll per token would keep cancelling and restarting itself.
    if (lastStatus === 'streaming') el.scrollTop = el.scrollHeight
    else el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [lastLen, lastStatus])

  return (
    <div
      ref={ref}
      onScroll={onScroll}
      onWheel={markUser}
      onTouchMove={markUser}
      onPointerDown={markUser}
      onKeyDown={markUser}
      className={cn('flex-1 overflow-y-auto overscroll-contain', className)}
    >
      <style href="sd-chat-motion" precedence="default">
        {CHAT_CSS}
      </style>
      {turns.length === 0 ? (
        <div className="flex h-full flex-col justify-end gap-5 pb-2">
          <img
            src="/assets/objects/astrolabe.webp"
            alt=""
            width={120}
            height={120}
            loading="lazy"
            decoding="async"
            className="m-enter mx-auto h-[112px] w-auto object-contain opacity-90 drop-shadow-[0_14px_24px_rgba(0,0,0,0.6)]"
            style={after(0, 60)}
          />
          <div className="space-y-2">
            <div className="m-enter font-mono text-[10px] tracking-[0.08em] text-gold-light uppercase" style={after(0, 100)}>
              AI analyst · grounded in live odds
            </div>
            <div className="m-enter font-display text-[26px] leading-tight text-text-light" style={after(1, 100)}>
              {emptyTitle}
            </div>
            <p className="m-enter font-mono text-[10.5px] tracking-[0.06em] text-[#8C8880] uppercase" style={after(2, 100)}>
              Your holdings · live odds · no guesses
            </p>
          </div>
          <div className="flex flex-col gap-2">
            {SUGGESTED_QUESTIONS.map((q, i) => (
              <button
                key={q}
                onClick={() => void send(q)}
                style={after(i + 3, 100)}
                className="group m-enter m-press flex items-center justify-between gap-3 rounded-[8px] border border-[#2A2724] bg-[#121110] px-3.5 py-2.5 text-left text-[13px] text-[#D8D4CC] transition-colors hover:border-[#3A3835] hover:text-text-light"
              >
                <span>{q}</span>
                <ArrowRightIcon className="size-3.5 shrink-0 text-[#6B6862] transition-[translate,color] duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)] group-hover:translate-x-0.5 group-hover:text-text-light" />
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div className="space-y-6 pb-2">
          {turns.map((t, i) => (
            <Turn key={t.id} t={t} last={i === turns.length - 1} fresh={!initialIds.has(t.id)} />
          ))}
        </div>
      )}
    </div>
  )
}

export function ChatComposer({ autoFocus, className }: { autoFocus?: boolean; className?: string }) {
  const draft = useChat((s) => s.draft)
  const setDraft = useChat((s) => s.setDraft)
  const [text, setText] = useState('')
  const streaming = useChat((s) => s.streaming)
  const send = useChat((s) => s.send)
  const stop = useChat((s) => s.stop)
  const ta = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (autoFocus) setTimeout(() => ta.current?.focus(), 120)
  }, [autoFocus])
  useEffect(() => {
    if (!draft) return
    setText(draft)
    setDraft('')
    ta.current?.focus()
  }, [draft, setDraft])
  const submit = () => {
    if (!text.trim() || streaming) return
    void send(text)
    setText('')
    if (ta.current) ta.current.style.height = 'auto'
  }
  return (
    <div className={cn('flex items-end gap-2 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1.5 pl-3.5 focus-within:border-[#4A3A2A]', className)}>
      <textarea
        ref={ta}
        value={text}
        rows={1}
        aria-label="Message the analyst"
        onChange={(e) => {
          setText(e.target.value)
          e.target.style.height = 'auto'
          e.target.style.height = `${Math.min(140, e.target.scrollHeight)}px`
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            submit()
          }
        }}
        placeholder="Ask about a risk, a hedge, a what-if…"
        className="max-h-36 min-h-9 flex-1 resize-none bg-transparent py-2 text-[14px] text-text-light outline-none placeholder:text-[#6B6862]"
      />
      {streaming ? (
        <button onClick={stop} aria-label="Stop" className="m-fade-in btn btn-sm btn-secondary-dark size-9 px-0">
          <SquareIcon weight="fill" className="!size-3" />
        </button>
      ) : (
        <button onClick={submit} disabled={!text.trim()} aria-label="Send" className="m-fade-in btn btn-sm btn-secondary-dark size-9 px-0">
          <ArrowUpIcon weight="bold" />
        </button>
      )}
    </div>
  )
}

export function ChatDrawer() {
  const open = useUi((s) => s.chatOpen)
  const setOpen = useUi((s) => s.setChat)
  const clear = useChat((s) => s.clear)
  const hasTurns = useChat((s) => s.turns.length > 0)
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent side="right" showCloseButton={false} className="flex w-full flex-col gap-0 border-[#2A2724] bg-[#141312] p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-[460px]">
        <div className="flex items-center justify-between border-b border-[#2A2724] px-5 py-4">
          <div className="flex items-center gap-3">
            <div className="grid size-9 place-items-center rounded-[8px] border border-[#2A2724] bg-[#1A1918] text-gold-light">
              <LogoMark size={16} />
            </div>
            <div>
              <SheetTitle className="font-display text-lg leading-tight font-normal text-text-light">Analyst</SheetTitle>
              <SheetDescription className="text-[12px] text-[#8C8880]">Grounded in your holdings and live odds</SheetDescription>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <AnimatePresence>
              {hasTurns && (
                <motion.button initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.9 }} transition={{ duration: DUR.fast, ease: EASE }} onClick={clear} className="btn btn-sm btn-ghost size-8 px-0 text-[#8C8880]" aria-label="Clear chat">
                  <EraserIcon />
                </motion.button>
              )}
            </AnimatePresence>
            <button onClick={() => setOpen(false)} className="btn btn-sm btn-ghost size-8 px-0 text-[#8C8880]" aria-label="Close">
              <XIcon />
            </button>
          </div>
        </div>
        <ChatThread className="px-5 pt-5" />
        <div className="border-t border-[#2A2724] p-4">
          <ChatComposer autoFocus={open} />
          <p className="mt-2 text-center text-[10.5px] text-[#5E5B56]">AI can make mistakes. Odds come from live markets. Not investment advice.</p>
        </div>
      </SheetContent>
    </Sheet>
  )
}
