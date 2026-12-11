import { useEffect, useState, type FormEvent } from 'react'
import { AnimatePresence, motion, useInView, useReducedMotion } from 'motion/react'
import { CheckIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { Reveal, TextReveal } from '../components/primitives'
import { usePlaying } from '../components/inview'
import { useTypewriter } from '../components/scene'
import { EASE } from '../components/utils'

/* Pen Gt05y (Landing v5 / MCP). Per question, numbers agree across the answer, the bars and the trace. */

const MCP_URL = 'https://sidereon.app/mcp'
type Client = 'Claude' | 'ChatGPT' | 'Cursor'
const CLIENTS: Client[] = ['Claude', 'ChatGPT', 'Cursor']

/** Two terminal lines per client (command, then the URL line); all variants share one grid cell so the card never resizes. */
const INSTALL: Record<Client, [string, string]> = {
  Claude: ['$ claude mcp add --transport http sidereon \\', `    ${MCP_URL}`],
  ChatGPT: ['# ChatGPT → Settings → Connectors → Add', `    ${MCP_URL}`],
  Cursor: ['# Cursor → Settings → MCP → New server', `    ${MCP_URL}`],
}

type Call = { name: string; ms: number; args: string; result: string }
type Bar = { label: string; value: string; pct: number }

/**
 * Canned demo questions on the demo portfolio ($124,977, 8 holdings, bad case −$20,564).
 * Protected = without + payout − cost, bar widths = value / the bigger value, `keys` pick one from a typed question.
 */
const ASKS: { q: string; keys: RegExp; answer: string; chips: [string, string]; barsLabel: string; bars: [Bar, Bar]; calls: Call[] }[] = [
  {
    q: 'What’s my biggest risk this month?',
    keys: /risk|worst|danger|recession|threat/i,
    answer: 'Recession in 2027 — 30% on Kalshi.',
    chips: ['Pay $460 → get $2,000', 'Kalshi · $1.2M traded'],
    barsLabel: 'If it happens',
    bars: [
      { label: 'Without', value: '−$5,600', pct: 1 },
      { label: 'Protected', value: '−$4,060', pct: 4060 / 5600 },
    ],
    calls: [
      { name: 'get_portfolio', ms: 42, args: '{ }', result: '8 holdings · $124,977' },
      { name: 'get_event_risks', ms: 61, args: '{ limit: 6 }', result: '6 events, biggest swing first' },
      { name: 'simulate_portfolio', ms: 9, args: '{ horizon_days: 90 }', result: '20,000 futures · bad case −$20,564' },
      { name: 'quote_hedge', ms: 180, args: '{ market_id: "recession-2027" }', result: 'Pay $460 → get $2,000' },
    ],
  },
  {
    q: 'Should I hedge NVDA?',
    keys: /nvda|nvidia|\bai\b|chip|tech|hedge|protect/i,
    answer: 'Partly — NVDA is 22% of your money.',
    chips: ['Pay $380 → get $2,300', 'Polymarket · AI crash 2027'],
    barsLabel: 'If AI stocks fall 30%',
    bars: [
      { label: 'Without', value: '−$9,800', pct: 1 },
      { label: 'Protected', value: '−$7,880', pct: 7880 / 9800 },
    ],
    calls: [
      { name: 'get_portfolio', ms: 42, args: '{ }', result: '8 holdings · $124,977' },
      { name: 'get_holding', ms: 38, args: '{ symbol: "NVDA" }', result: 'NVDA · $27,500 · 22%' },
      { name: 'simulate_shock', ms: 11, args: '{ NVDA: -0.30 }', result: 'AI stocks −30% · you −$9,800' },
      { name: 'quote_hedge', ms: 164, args: '{ market_id: "ai-crash-2027" }', result: 'Pay $380 → get $2,300' },
    ],
  },
  {
    q: 'What if BTC falls 20%?',
    keys: /btc|bitcoin|crypto|sol\b|fall|drop|crash|what.?if/i,
    answer: 'You’d lose about $3,900 — 3.1%.',
    chips: ['Pay $220 → get $1,500', 'Kalshi · Bitcoin dip 2026'],
    barsLabel: 'If BTC falls 20%',
    bars: [
      { label: 'Without', value: '−$3,900', pct: 1 },
      { label: 'Protected', value: '−$2,620', pct: 2620 / 3900 },
    ],
    calls: [
      { name: 'get_portfolio', ms: 42, args: '{ }', result: '8 holdings · $124,977' },
      { name: 'get_correlations', ms: 27, args: '{ asset: "BTC" }', result: 'SOL and COIN move with it' },
      { name: 'simulate_shock', ms: 9, args: '{ BTC: -0.20 }', result: 'You −$3,900 · SOL adds −$1,100' },
      { name: 'quote_hedge', ms: 152, args: '{ market_id: "btc-dip-2026" }', result: 'Pay $220 → get $1,500' },
    ],
  },
  {
    q: 'What’s my best mix?',
    keys: /mix|rebalanc|allocat|best|optim|improve|better/i,
    answer: 'Move $6,000 from SOL into BTC.',
    chips: ['+$1,920 a year', 'Bad case −$20,564 → −$17,900'],
    barsLabel: 'Bad case · 1 in 20',
    bars: [
      { label: 'Today', value: '−$20,564', pct: 1 },
      { label: 'New mix', value: '−$17,900', pct: 17900 / 20564 },
    ],
    calls: [
      { name: 'get_portfolio', ms: 42, args: '{ }', result: '8 holdings · $124,977' },
      { name: 'simulate_portfolio', ms: 9, args: '{ horizon_days: 90 }', result: '20,000 futures · bad case −$20,564' },
      { name: 'optimize_mix', ms: 58, args: '{ max_moves: 3 }', result: 'SOL → BTC · $6,000 · +$1,920 / yr' },
      { name: 'simulate_portfolio', ms: 9, args: '{ mix: "proposed" }', result: 'Bad case −$17,900' },
    ],
  },
]
const N_CALLS = 4

/** Bar and value colours by row: the loss without cover, then the improved one. */
const BAR_TONE = [
  { bar: '#D9775C', text: '#B4553C' },
  { bar: '#C69A5B', text: '#7A5230' },
]

/**
 * Loop stages per question: 0 intro wait (first run only) -> 1 question types -> 2..5 one tool call each ->
 * 6 answer + chips + bars, held -> 7 everything fades -> next question at stage 1.
 * Runs only while on screen; reduced motion shows stage SHOW of the current question.
 */
const SHOW = 6
const OUT = 7
const TYPE_MS = 34
const HOLD_MS = 6200
const stageMs = (stage: number, q: string) =>
  stage === 0 ? 350 : stage === 1 ? q.length * TYPE_MS + 380 : stage < SHOW ? 340 : stage === SHOW ? HOLD_MS : 650

/* answer pieces, seconds after the answer stage starts */
const A = { chips: 0.45, label: 0.55, bars: 0.65 }

const pickAsk = (text: string) => {
  const t = text.trim()
  if (!t) return 0
  const order = [1, 2, 3, 0]
  return order.find((i) => ASKS[i].keys.test(t)) ?? 0
}

/* one-shot intro, seconds after the window enters view */
const T = { input: 3.1, snippet: 3.3 }

const fadeUp = (go: boolean, delay: number, y = 10) => ({
  initial: { opacity: 0, y },
  animate: go ? { opacity: 1, y: 0 } : undefined,
  transition: { duration: 0.6, ease: EASE, delay },
})

/** Fades in (after `delay`) when `on`, out at once when not. */
const show = (on: boolean, delay: number, y = 6) => ({
  initial: { opacity: 0, y },
  animate: on ? { opacity: 1, y: 0 } : { opacity: 0, y: 0 },
  transition: { duration: on ? 0.5 : 0.35, ease: EASE, delay: on ? delay : 0 },
})

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    const ok = document.execCommand('copy')
    ta.remove()
    return ok
  }
}

function CopyUrlButton() {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const id = window.setTimeout(() => setCopied(false), 1600)
    return () => window.clearTimeout(id)
  }, [copied])
  return (
    <button
      type="button"
      onClick={async () => setCopied(await copyText(MCP_URL))}
      className="btn btn-lg btn-primary min-w-[143px]"
      aria-label={copied ? 'MCP URL copied' : `Copy MCP URL (${MCP_URL})`}
    >
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={copied ? 'ok' : 'idle'}
          className="inline-flex items-center gap-2"
          initial={{ opacity: 0, y: 4 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -4 }}
          transition={{ duration: 0.16 }}
        >
          {copied && <CheckIcon weight="bold" className="text-[#8FBF8A]" />}
          {copied ? 'Copied' : 'Copy MCP URL'}
        </motion.span>
      </AnimatePresence>
      <span className="sr-only" aria-live="polite">
        {copied ? 'Copied' : ''}
      </span>
    </button>
  )
}


/** Current question + loop stage (see SHOW/OUT). Advances on timers only while `active`; `ask` jumps to a question. */
function useAskLoop(active: boolean, reduce: boolean | null) {
  const [s, setS] = useState({ q: 0, stage: 0 })
  useEffect(() => {
    if (!active || reduce) return
    const id = window.setTimeout(
      () => setS(({ q, stage }) => (stage >= OUT ? { q: (q + 1) % ASKS.length, stage: 1 } : { q, stage: stage + 1 })),
      stageMs(s.stage, ASKS[s.q].q),
    )
    return () => window.clearTimeout(id)
  }, [active, reduce, s])
  const ask = (q: number) => setS({ q, stage: reduce ? SHOW : 1 })
  return { q: s.q, stage: reduce ? SHOW : s.stage, ask }
}

function ToolCall({ call, on, last }: { call: Call; on: boolean; last: boolean }) {
  return (
    <motion.li
      className="flex gap-3.5 pt-[18px] lg:h-[92px]"
      initial={{ opacity: 0 }}
      animate={on ? { opacity: 1 } : { opacity: 0 }}
      transition={{ duration: on ? 0.35 : 0.3, ease: EASE }}
      aria-hidden={!on}
      aria-label={`${call.name}, ${call.ms} ms`}
    >
      <div className="flex w-[18px] shrink-0 flex-col items-center gap-1">
        <motion.span
          className="flex size-[18px] items-center justify-center rounded-full bg-[#5F8A57]"
          initial={{ scale: 0.4 }}
          animate={on ? { scale: 1 } : { scale: 0.4 }}
          transition={on ? { type: 'spring', stiffness: 520, damping: 22 } : { duration: 0.3 }}
        >
          <CheckIcon weight="bold" className="size-2.5 text-white" />
        </motion.span>
        {!last && (
          <motion.span
            className="w-px flex-1 origin-top bg-[#D9D6CF]"
            initial={{ scaleY: 0 }}
            animate={on ? { scaleY: 1 } : { scaleY: 0 }}
            transition={{ duration: on ? 0.4 : 0.3, ease: EASE, delay: on ? 0.1 : 0 }}
          />
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-[5px] pb-5 lg:pb-0">
        <div className="flex items-baseline justify-between gap-3">
          <span className="truncate font-mono text-[12.5px] leading-[16px] font-semibold tracking-[0.2px] text-[#121212]">{call.name}</span>
          <span className="shrink-0 font-mono text-[10.5px] leading-[14px] tracking-[1px] text-[#8C8880] tabular-nums">{call.ms} ms</span>
        </div>
        <span className="font-mono text-[10.5px] leading-[14px] tracking-[0.2px] break-words text-[#7A5230]">{call.args}</span>
        <span className="text-[12.5px] leading-[15px] text-[#57534E]">{call.result}</span>
      </div>
    </motion.li>
  )
}

/** The visitor's question box: runs the canned answer that best matches (demo, nothing is sent anywhere). */
function AskForm({ go, onAsk }: { go: boolean; onAsk: (q: number) => void }) {
  const [text, setText] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    onAsk(pickAsk(text))
    setText('')
  }
  return (
    <motion.form
      onSubmit={submit}
      className="flex h-[52px] shrink-0 items-center gap-2.5 rounded-[10px] border border-[#E2DFD9] bg-white pr-1.5 pl-4 transition-colors duration-200 focus-within:border-[#C69A5B]"
      {...fadeUp(go, T.input, 6)}
    >
      <label htmlFor="mcp-ask" className="sr-only">
        Ask the demo analyst
      </label>
      <input
        id="mcp-ask"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Ask about a risk, protection, a what-if…"
        autoComplete="off"
        enterKeyHint="send"
        className="min-w-0 flex-1 truncate bg-transparent text-[14px] leading-[17px] text-[#121212] outline-none placeholder:text-[#A9A49B]"
      />
      <button type="submit" className="btn btn-md btn-primary">
        Ask
      </button>
    </motion.form>
  )
}

export function Mcp() {
  const reduce = useReducedMotion()
  const { ref: sceneRef, play } = usePlaying()
  const go = useInView(sceneRef, { once: true, amount: 0.3 })
  const { q, stage, ask } = useAskLoop(go && play, reduce)
  const cur = ASKS[q]
  const [client, setClient] = useState<Client>('Claude')

  const done = stage >= OUT ? 0 : Math.min(Math.max(stage - 1, 0), N_CALLS)
  const shownMs = cur.calls.slice(0, done).reduce((s, c) => s + c.ms, 0)
  const answerOn = go && stage === SHOW
  const { typed } = useTypewriter(cur.q, go && stage === 1, { speed: TYPE_MS })

  return (
    <section
      id="developers"
      aria-label="Your analyst, in any AI"
      className="relative isolate scroll-mt-20 overflow-hidden px-4 pt-[clamp(72px,7.6vw,110px)] pb-[clamp(72px,7.6vw,110px)] sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))]"
      style={{
        background:
          'radial-gradient(90% 90% at 85% 10%, rgba(227,199,154,0.25), rgba(227,199,154,0) 100%), linear-gradient(160deg, #6e4a2a 0%, #4a3018 60%, #2e1e10 100%)',
      }}
    >
      <div className="flex flex-col gap-11">
        <div className="flex flex-col gap-8 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-col gap-4">
            <Reveal y={10}>
              <p className="font-mono text-[11px] leading-[14px] tracking-[2px] text-[#F1D9AA] uppercase">06 · MCP server</p>
            </Reveal>
            <TextReveal
              text={'Your analyst,\nin any AI.'}
              className="lp-serif text-[clamp(46px,5vw,72px)] leading-[0.98] tracking-[-0.021em] text-[#FBF3E4] [&>span]:-mb-[0.12em]"
            />
            <Reveal y={10} delay={0.25}>
              <p className="text-[17px] leading-[22px] text-[#E8D6BC] sm:text-[18px]">Claude, ChatGPT, Cursor. One line to connect.</p>
            </Reveal>
          </div>
          <Reveal y={14} delay={0.3} className="flex flex-wrap items-center gap-2.5">
            <div role="group" aria-label="Show the setup for" className="contents">
              {CLIENTS.map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setClient(c)}
                  aria-pressed={client === c}
                  className={cn(
                    'inline-flex h-[34px] cursor-pointer items-center rounded-lg border px-3.5 text-[13.5px] font-medium text-[#FBF3E4] transition-colors duration-200 outline-none focus-visible:ring-2 focus-visible:ring-[#F1D9AA] focus-visible:ring-offset-2 focus-visible:ring-offset-[#5a3c21]',
                    client === c ? 'border-white/45 bg-white/18' : 'border-white/18 bg-white/8 hover:border-white/30 hover:bg-white/12',
                  )}
                >
                  {c}
                </button>
              ))}
            </div>
            <CopyUrlButton />
          </Reveal>
        </div>

        <div ref={sceneRef} className="relative">
          <motion.div
            className="flex flex-col overflow-hidden rounded-2xl border border-white bg-[#FBFAF7] shadow-[0_40px_80px_rgba(26,15,6,0.6)] lg:h-[540px] lg:flex-row"
            initial={{ opacity: 0, y: 32 }}
            animate={go ? { opacity: 1, y: 0 } : undefined}
            transition={{ duration: 0.9, ease: EASE }}
          >
            {/* Chat pane */}
            <div className="flex min-w-0 flex-1 flex-col gap-[22px] px-5 py-6 sm:px-10 sm:py-8">
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-2">
                <LogoMark size={28} className="text-[#7A5230]" />
                <span className="text-[15px] leading-[18px] font-semibold text-[#121212]">Sidereon Analyst</span>
                <span className="ml-auto font-mono text-[9.5px] leading-[12px] tracking-[1.4px] text-[#7A5230] uppercase">
                  Live odds · demo portfolio
                </span>
              </div>

              {/* Question: the full text holds the bubble's size while the typed copy is drawn over it. */}
              <motion.div className="flex justify-end" {...show(go && stage >= 1 && stage < OUT, 0, 10)}>
                <p className="relative rounded-xl bg-[#ECEAE6] px-4 py-3 text-[15px] leading-[18px] text-[#121212]" aria-label={cur.q}>
                  <span className="invisible" aria-hidden>
                    {cur.q}
                  </span>
                  <span className="absolute inset-x-4 top-3 whitespace-nowrap" aria-hidden>
                    {typed}
                  </span>
                </p>
              </motion.div>

              {/* Every answer is laid out in one grid cell, so the tallest one reserves the height. */}
              <div className="flex flex-col gap-3.5">
                <p
                  className="lp-serif grid text-[26px] leading-[1.1] text-[#121212] *:[grid-area:1/1] sm:text-[34px]"
                  aria-label={cur.answer}
                >
                  {ASKS.map((a, ai) =>
                    ai === q ? (
                      <span key={`on-${ai}`} aria-hidden>
                        {a.answer.split(' ').map((w, i, all) => (
                          <motion.span
                            key={i}
                            className="inline-block whitespace-pre"
                            initial={{ opacity: 0, y: '0.25em' }}
                            animate={answerOn ? { opacity: 1, y: 0 } : { opacity: 0, y: 0 }}
                            transition={{ duration: answerOn ? 0.45 : 0.35, ease: EASE, delay: answerOn ? i * 0.06 : 0 }}
                          >
                            {i < all.length - 1 ? `${w} ` : w}
                          </motion.span>
                        ))}
                      </span>
                    ) : (
                      <span key={ai} className="invisible" aria-hidden>
                        {a.answer}
                      </span>
                    ),
                  )}
                </p>
                <div className="grid *:[grid-area:1/1]">
                  {ASKS.map((a, ai) => (
                    <motion.div
                      key={ai}
                      className={cn('flex flex-wrap gap-2', ai !== q && 'invisible')}
                      aria-hidden={ai !== q}
                      {...show(answerOn && ai === q, A.chips)}
                    >
                      <span className="rounded-md border border-[#E3C79A] bg-[#F1E4CF] px-2.5 py-[6px] font-mono text-[10.5px] leading-[14px] tracking-[0.6px] text-[#6A4626]">
                        {a.chips[0]}
                      </span>
                      <span className="rounded-md border border-[#E2DFD9] bg-[#F2F1EE] px-2.5 py-[6px] font-mono text-[10.5px] leading-[14px] tracking-[0.6px] text-[#57534E]">
                        {a.chips[1]}
                      </span>
                    </motion.div>
                  ))}
                </div>
              </div>

              <div className="flex flex-col justify-center gap-3.5 py-4 lg:flex-1 lg:py-0">
                <motion.p
                  className="font-mono text-[10px] leading-[13px] tracking-[1px] text-[#8C8880] uppercase"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: answerOn ? 1 : 0 }}
                  transition={{ duration: answerOn ? 0.5 : 0.3, delay: answerOn ? A.label : 0 }}
                >
                  {cur.barsLabel}
                </motion.p>
                {cur.bars.map((b, i) => (
                  <div key={i} className="flex items-center gap-3 sm:gap-3.5">
                    <span className="w-[68px] shrink-0 text-[13px] leading-[16px] text-[#57534E] sm:w-20">{b.label}</span>
                    <div className="h-4 max-w-[520px] min-w-0 flex-1 overflow-hidden rounded-lg bg-[#ECE9E3]">
                      <motion.div
                        className="h-full origin-left rounded-lg"
                        style={{ width: `${b.pct * 100}%`, background: BAR_TONE[i].bar }}
                        initial={{ scaleX: 0 }}
                        animate={{ scaleX: answerOn ? 1 : 0 }}
                        transition={{ duration: answerOn ? 1 : 0.4, ease: EASE, delay: answerOn ? A.bars + i * 0.15 : 0 }}
                      />
                    </div>
                    <motion.span
                      className="min-w-[4.6em] shrink-0 text-right font-mono text-[14px] leading-[21px] tabular-nums sm:text-[16px]"
                      style={{ color: BAR_TONE[i].text }}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: answerOn ? 1 : 0 }}
                      transition={{ duration: answerOn ? 0.4 : 0.3, delay: answerOn ? A.bars + 0.6 + i * 0.15 : 0 }}
                    >
                      {b.value}
                    </motion.span>
                  </div>
                ))}
              </div>

              <AskForm go={go} onAsk={ask} />
            </div>

            {/* Trace pane */}
            <div className="flex shrink-0 flex-col border-t border-[#E2DFD9] bg-[#F2EFE9] px-5 pt-6 pb-2 sm:px-7 sm:pt-8 lg:w-[430px] lg:border-t-0 lg:border-l lg:pb-8">
              <p className="font-mono text-[10px] leading-[13px] tracking-[1.6px] text-[#7A5230] uppercase tabular-nums" aria-live="off">
                Tool calls · {done} · {shownMs} ms
              </p>
              <ol className="flex flex-col">
                {cur.calls.map((c, i) => (
                  <ToolCall key={i} call={c} on={done > i} last={i === N_CALLS - 1} />
                ))}
              </ol>
            </div>
          </motion.div>

          {/* Install snippet: overlaps the window's bottom-right on desktop, sits below it on mobile */}
          <motion.div
            className="relative mt-4 rounded-xl border border-white/10 bg-[#121110] px-[18px] py-4 shadow-[0_20px_40px_rgba(0,0,0,0.5)] lg:absolute lg:-right-1 lg:-bottom-[45px] lg:mt-0 lg:w-[480px]"
            initial={{ opacity: 0, y: 24 }}
            animate={go ? { opacity: 1, y: 0 } : undefined}
            transition={{ duration: 0.7, ease: EASE, delay: T.snippet }}
          >
            <pre className="flex flex-col gap-1.5 font-mono text-[11.5px] leading-[15px] tracking-[0.2px] whitespace-pre-wrap">
              {/* every client's lines share one grid cell, so switching never resizes the card */}
              <span className="grid *:[grid-area:1/1]">
                {CLIENTS.map((c) => (
                  <motion.span
                    key={c}
                    className={cn('flex flex-col gap-1.5', c !== client && 'pointer-events-none select-none')}
                    initial={false}
                    animate={{ opacity: c === client ? 1 : 0 }}
                    transition={{ duration: 0.25, ease: EASE }}
                    aria-hidden={c !== client}
                  >
                    <span className="text-[#E3C79A]">{INSTALL[c][0]}</span>
                    <span className="text-[#F4F2EE]">{INSTALL[c][1]}</span>
                  </motion.span>
                ))}
              </span>
              <span className="text-[10.5px] text-[#8FBF8A]">✓ 20 tools · 4 ready prompts</span>
            </pre>
          </motion.div>
        </div>
      </div>
    </section>
  )
}
