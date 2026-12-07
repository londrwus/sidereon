// Ask (Pen "App v3r / Ask" A36eq, "Ask · Thinking" Yp5vo, "Ask · Answer" p1ZeOn, "Mobile Ask" qzIKg): one composer over
// the coast painting. "Ask" answers questions with the analyst (streaming chat with tools) and turns a scenario ("If
// the Fed cuts…", "BTC below $45k") into a What-if answer; "What if" always prices the words as a belief (live
// markets + what it does to each holding). Both kinds of answer share one conversation, in the order they were asked.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { MotionConfig, motion } from 'motion/react'
import { cn } from '@/lib/utils'
import { useNarrow } from '../components/kit'
import { AssistantRow, ChatAnswer, UserBubble, WhatIfAnswer } from '../components/ask/Answer'
import { AskBackdrop, useViewportFit } from '../components/ask/Backdrop'
import { Composer, HORIZON_LABEL, type AskMode } from '../components/ask/Composer'
import { Greeting, StatusLine, Suggestions, useSuggestions, type Suggestion } from '../components/ask/Hero'
import { useAsk, type WhatIfEntry } from '../components/ask/store'
import { DUR, EASE, useFirstVisit } from '../motion'
import { useChat, type ChatTurn } from '../store/chat'
import { useAutopilot } from '../store/plan'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'

/** the scope / horizon line under each question the analyst got from this page */
const chatMeta = new Map<string, string>()
/** the page's own controls survive a revisit */
const prefs: { mode: AskMode; scope: string | null; conviction: number | null } = { mode: 'ask', scope: null, conviction: null }

const Q_START = /^(what|how|why|should|which|who|whom|when|where|can|could|would|do|does|did|is|are|am|tell|explain|show|help|summari[sz]e|give|list|compare|rank|find|hedge|protect)\b/i
const SCENARIO = /^(what if|if|i think|i bet|i believe|i expect|i reckon|i guess|my bet|suppose|imagine|assume|say)\b/i

/** Ask mode: a scenario gets the What-if answer (odds + holdings), anything else goes to the analyst. */
function looksLikeScenario(text: string) {
  const t = text.trim()
  if (SCENARIO.test(t)) return true
  if (/\bif\b/i.test(t) && /\b(my money|my portfolio|my holdings|happens?|happen to me)\b/i.test(t)) return true
  return !t.includes('?') && !Q_START.test(t) && t.split(/\s+/).length <= 12
}

type Item = { kind: 'user'; t: ChatTurn } | { kind: 'bot'; t: ChatTurn } | { kind: 'whatif'; e: WhatIfEntry }

function useThread(): Item[] {
  const turns = useChat((s) => s.turns)
  const entries = useAsk((s) => s.entries)
  return useMemo(() => {
    const out: Item[] = []
    let j = 0
    for (let i = 0; i <= turns.length; i++) {
      while (j < entries.length && entries[j].at <= i) out.push({ kind: 'whatif', e: entries[j++] })
      const t = turns[i]
      if (t) out.push({ kind: t.role === 'user' ? 'user' : 'bot', t })
    }
    return out
  }, [turns, entries])
}

export default function Ask() {
  const [params, setParams] = useSearchParams()
  const narrow = useNarrow(640)
  const root = useRef<HTMLDivElement>(null)
  useViewportFit(root)

  // data the page reads: events (status line, suggestions, + menu) and notifications, both cached by their stores
  const ready = usePortfolio((s) => !!s.portfolio?.holdings.length)
  const holdings = usePortfolio((s) => s.portfolio?.holdings)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const events = useRisk((s) => s.events)
  const horizon = useRisk((s) => s.horizon)
  const setHorizon = useRisk((s) => s.setHorizon)
  const notesStatus = useAutopilot((s) => s.status)
  const loadNotes = useAutopilot((s) => s.load)
  useEffect(() => {
    if (ready && eventsStatus === 'idle') void loadEvents()
  }, [ready, eventsStatus, loadEvents])
  useEffect(() => {
    if (ready && notesStatus === 'idle') void loadNotes()
  }, [ready, notesStatus, loadNotes])

  const [mode, setModeState] = useState<AskMode>(prefs.mode)
  const [scope, setScopeState] = useState<string | null>(prefs.scope)
  const [conviction, setConvictionState] = useState<number | null>(prefs.conviction)
  const setMode = useCallback((m: AskMode) => setModeState((prefs.mode = m)), [])
  const setScope = useCallback((s: string | null) => setScopeState((prefs.scope = s)), [])
  const setConviction = useCallback((v: number | null) => setConvictionState((prefs.conviction = v)), [])

  const send = useChat((s) => s.send)
  const stopChat = useChat((s) => s.stop)
  const clearChat = useChat((s) => s.clear)
  const streaming = useChat((s) => s.streaming)
  const draft = useChat((s) => s.draft)
  const setDraft = useChat((s) => s.setDraft)
  const askWhatIf = useAsk((s) => s.ask)
  const stopWhatIf = useAsk((s) => s.stop)
  const clearWhatIf = useAsk((s) => s.clear)
  const pricing = useAsk((s) => s.entries.some((e) => e.status === 'loading'))
  const busy = streaming || pricing

  const items = useThread()
  const empty = items.length === 0
  const [initial] = useState(() => new Set(items.map((x) => (x.kind === 'whatif' ? x.e.id : x.t.id))))

  const scopeHolding = holdings?.find((h) => h.symbol === scope)
  const meta = `${scopeHolding ? `My ${scopeHolding.symbol}` : 'My portfolio'} · ${HORIZON_LABEL[horizon] ?? `Next ${horizon} days`}`

  const submit = useCallback(
    (text: string, forced?: AskMode) => {
      const m = forced ?? (mode === 'whatif' || looksLikeScenario(text) ? 'whatif' : 'ask')
      if (m === 'whatif') {
        askWhatIf(text, { conviction, meta })
        return
      }
      // the analyst reads the scope and horizon from the words
      const ctx = [scopeHolding ? `about my ${scopeHolding.name} (${scopeHolding.symbol})` : '', horizon !== 90 ? `over the ${(HORIZON_LABEL[horizon] ?? `next ${horizon} days`).toLowerCase()}` : '']
        .filter(Boolean)
        .join(', ')
      void send(ctx ? `${text} (${ctx})` : text)
      const user = useChat.getState().turns.at(-2)
      if (user?.role === 'user') chatMeta.set(user.id, meta)
    },
    [mode, conviction, meta, scopeHolding, horizon, askWhatIf, send],
  )
  const stop = useCallback(() => {
    stopChat()
    stopWhatIf()
  }, [stopChat, stopWhatIf])
  const clear = useCallback(() => {
    clearChat()
    clearWhatIf()
    chatMeta.clear()
  }, [clearChat, clearWhatIf])
  const pick = useCallback((s: Suggestion) => submit(s.text, s.mode), [submit])
  const takeDraft = useCallback(() => setDraft(''), [setDraft])

  // ?belief= / ?q= from other screens: price it once, then drop the param
  useEffect(() => {
    const b = params.get('belief') ?? params.get('q')
    if (b) {
      submit(b, 'whatif')
      setParams({}, { replace: true })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // follow the conversation while the reader is at the bottom; a scroll up unpins until they come back
  const thread = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)
  const last = items.at(-1)
  const lastLen = last && last.kind !== 'whatif' ? last.t.content.length + last.t.tools.length : last?.kind === 'whatif' ? (last.e.status === 'done' ? 1 : 0) : 0
  useLayoutEffect(() => {
    pinned.current = true
    const el = thread.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: initial.size && items.length === initial.size ? 'auto' : 'smooth' })
  }, [items.length, initial])
  useEffect(() => {
    const el = thread.current
    if (!el || !pinned.current) return
    // a finished What-if answer: show it from its question down rather than from its last line
    const node = last?.kind === 'whatif' && last.e.status === 'done' ? el.querySelector<HTMLElement>(`[data-ask-item="${last.e.id}"]`) : null
    if (node) el.scrollTo({ top: Math.min(el.scrollHeight, node.offsetTop - 16), behavior: 'smooth' })
    else if (streaming) el.scrollTop = el.scrollHeight
    else el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [lastLen, streaming])

  const suggestions = useSuggestions(narrow)
  const firstVisit = useFirstVisit('ask-v4')
  const placeholder = empty
    ? 'Ask about your money, or say what you think will happen…'
    : busy || narrow
      ? 'Ask a follow-up…'
      : 'Ask a follow-up, or say what else you think will happen…'
  const column = 'mx-auto w-full max-w-[760px] min-[1800px]:max-w-[840px]'

  return (
    <MotionConfig reducedMotion="user">
      <div ref={root} className="relative isolate flex flex-col" style={{ height: 'var(--ask-h, calc(100dvh - 120px))' }}>
        <AskBackdrop veiled={!empty} />
        <div className="relative z-[1] flex min-h-0 flex-1 flex-col">
          {empty ? (
            <div className="min-h-4 grow-[1]" />
          ) : (
            <div
              ref={thread}
              onScroll={(e) => {
                const el = e.currentTarget
                pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
              }}
              className="relative -mx-4 min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8"
            >
              <div className={cn(column, 'flex flex-col gap-[22px] pt-4 pb-8 sm:pt-10')}>
                {items.map((x) => {
                  const id = x.kind === 'whatif' ? x.e.id : x.t.id
                  const fresh = !initial.has(id)
                  if (x.kind === 'user') return <UserBubble key={id} text={x.t.content} meta={chatMeta.get(id)} fresh={fresh} />
                  if (x.kind === 'bot')
                    return (
                      <AssistantRow key={id}>
                        <ChatAnswer t={x.t} last={x === last} fresh={fresh} />
                      </AssistantRow>
                    )
                  return (
                    <div key={id} data-ask-item={id} className="flex flex-col gap-[22px]">
                      <UserBubble text={x.e.text} meta={x.e.meta} fresh={fresh} />
                      <AssistantRow>
                        <WhatIfAnswer e={x.e} scope={scope} fresh={fresh} />
                      </AssistantRow>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {empty && (
            <div className={cn(column, 'flex flex-col items-center', firstVisit && 'm-enter')}>
              <Greeting narrow={narrow} />
              <div className="pt-2.5 pb-6 sm:pb-7">
                <StatusLine />
              </div>
            </div>
          )}

          <motion.div layout="position" layoutDependency={empty} transition={{ duration: DUR.sheet, ease: EASE }} className={cn(column, 'shrink-0', !empty && 'pb-4 sm:pb-6')}>
            <Composer
              placeholder={placeholder}
              busy={busy}
              onSend={submit}
              onStop={stop}
              mode={mode}
              setMode={setMode}
              scope={scope}
              setScope={setScope}
              holdings={holdings ?? []}
              horizon={horizon}
              setHorizon={setHorizon}
              conviction={conviction}
              setConviction={setConviction}
              events={events}
              canClear={!empty}
              onClear={clear}
              draft={draft}
              onDraftTaken={takeDraft}
              autoFocus={empty}
              narrow={narrow}
              compact={!empty}
            />
          </motion.div>

          {empty && (
            <>
              <div className={cn(column, 'pt-4 sm:pt-5')}>
                <Suggestions items={suggestions} onPick={pick} animate={firstVisit} />
              </div>
              <div className="min-h-4 grow-[2]" />
            </>
          )}
        </div>
      </div>
    </MotionConfig>
  )
}
