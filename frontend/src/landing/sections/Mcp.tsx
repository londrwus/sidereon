import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useInView, useReducedMotion } from 'motion/react'
import { CheckIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { Reveal, TextReveal } from '../components/primitives'
import { EASE } from '../components/utils'

/* Pen Gt05y (Landing v5 / MCP). Numbers agree across the answer, the bars and the trace. */

const MCP_URL = 'https://sidereon.app/mcp'
const CLIENTS = ['Claude', 'ChatGPT', 'Cursor']
const ANSWER = 'Recession in 2027 — 30% on Kalshi.'

const CALLS = [
  { name: 'get_portfolio', ms: 42, args: '{ }', result: '8 holdings · $124,977' },
  { name: 'get_event_risks', ms: 61, args: '{ limit: 6 }', result: '6 events, biggest swing first' },
  { name: 'simulate_portfolio', ms: 9, args: '{ horizon_days: 90 }', result: '20,000 futures · bad case −$20,564' },
  { name: 'quote_hedge', ms: 180, args: '{ market_id: "recession-2027" }', result: 'Pay $460 → get $2,000' },
]

const BARS = [
  { label: 'Without', value: '−$5,600', pct: 1, bar: '#D9775C', text: '#B4553C' },
  { label: 'Protected', value: '−$4,060', pct: 377 / 520, bar: '#C69A5B', text: '#7A5230' },
]

/* one-shot scene, seconds after the window enters view */
const T = { bubble: 0.35, call0: 0.75, callGap: 0.34, answer: 2.2, chips: 2.65, bars: 2.85, input: 3.1, snippet: 3.3 }

const fadeUp = (go: boolean, delay: number, y = 10) => ({
  initial: { opacity: 0, y },
  animate: go ? { opacity: 1, y: 0 } : undefined,
  transition: { duration: 0.6, ease: EASE, delay },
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

/** Count of finished tool calls; ticks once per call after `go`, all at once with reduced motion. */
function useTicks(go: boolean, reduce: boolean | null) {
  const [done, setDone] = useState(0)
  useEffect(() => {
    if (!go || reduce) return
    const ids = CALLS.map((_, i) => window.setTimeout(() => setDone(i + 1), (T.call0 + i * T.callGap + 0.2) * 1000))
    return () => ids.forEach((id) => window.clearTimeout(id))
  }, [go, reduce])
  return reduce ? CALLS.length : done
}

function ToolCall({ call, on, last }: { call: (typeof CALLS)[number]; on: boolean; last: boolean }) {
  return (
    <motion.li
      className="flex gap-3.5 pt-[18px] lg:h-[92px]"
      initial={{ opacity: 0 }}
      animate={on ? { opacity: 1 } : undefined}
      transition={{ duration: 0.35, ease: EASE }}
      aria-label={`${call.name}, ${call.ms} ms`}
    >
      <div className="flex w-[18px] shrink-0 flex-col items-center gap-1">
        <motion.span
          className="flex size-[18px] items-center justify-center rounded-full bg-[#5F8A57]"
          initial={{ scale: 0.4 }}
          animate={on ? { scale: 1 } : undefined}
          transition={{ type: 'spring', stiffness: 520, damping: 22 }}
        >
          <CheckIcon weight="bold" className="size-2.5 text-white" />
        </motion.span>
        {!last && (
          <motion.span
            className="w-px flex-1 origin-top bg-[#D9D6CF]"
            initial={{ scaleY: 0 }}
            animate={on ? { scaleY: 1 } : undefined}
            transition={{ duration: 0.4, ease: EASE, delay: 0.1 }}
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

export function Mcp() {
  const reduce = useReducedMotion()
  const sceneRef = useRef<HTMLDivElement>(null)
  const go = useInView(sceneRef, { once: true, amount: 0.3 })
  const done = useTicks(go, reduce)
  const shownMs = CALLS.slice(0, done).reduce((s, c) => s + c.ms, 0)
  const words = ANSWER.split(' ')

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
            {CLIENTS.map((c) => (
              <span
                key={c}
                className="inline-flex h-[34px] items-center rounded-lg border border-white/18 bg-white/8 px-3.5 text-[13.5px] font-medium text-[#FBF3E4]"
              >
                {c}
              </span>
            ))}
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

              <motion.div className="flex justify-end" {...fadeUp(go, T.bubble)}>
                <p className="rounded-xl bg-[#ECEAE6] px-4 py-3 text-[15px] leading-[18px] text-[#121212]">What’s my biggest risk this month?</p>
              </motion.div>

              <div className="flex flex-col gap-3.5">
                <p className="lp-serif text-[26px] leading-[1.1] text-[#121212] sm:text-[34px]" aria-label={ANSWER}>
                  {words.map((w, i) => (
                    <motion.span
                      key={i}
                      aria-hidden
                      className="inline-block whitespace-pre"
                      initial={{ opacity: 0, y: '0.25em' }}
                      animate={go ? { opacity: 1, y: 0 } : undefined}
                      transition={{ duration: 0.45, ease: EASE, delay: T.answer + i * 0.06 }}
                    >
                      {i < words.length - 1 ? `${w} ` : w}
                    </motion.span>
                  ))}
                </p>
                <motion.div className="flex flex-wrap gap-2" {...fadeUp(go, T.chips, 6)}>
                  <span className="rounded-md border border-[#E3C79A] bg-[#F1E4CF] px-2.5 py-[6px] font-mono text-[10.5px] leading-[14px] tracking-[0.6px] text-[#6A4626]">
                    Pay $460 → get $2,000
                  </span>
                  <span className="rounded-md border border-[#E2DFD9] bg-[#F2F1EE] px-2.5 py-[6px] font-mono text-[10.5px] leading-[14px] tracking-[0.6px] text-[#57534E]">
                    Kalshi · $1.2M traded
                  </span>
                </motion.div>
              </div>

              <div className="flex flex-col justify-center gap-3.5 py-4 lg:flex-1 lg:py-0">
                <motion.p
                  className="font-mono text-[10px] leading-[13px] tracking-[1px] text-[#8C8880] uppercase"
                  initial={{ opacity: 0 }}
                  animate={go ? { opacity: 1 } : undefined}
                  transition={{ duration: 0.5, delay: T.bars - 0.1 }}
                >
                  If it happens
                </motion.p>
                {BARS.map((b, i) => (
                  <div key={b.label} className="flex items-center gap-3 sm:gap-3.5">
                    <span className="w-[68px] shrink-0 text-[13px] leading-[16px] text-[#57534E] sm:w-20">{b.label}</span>
                    <div className="h-4 max-w-[520px] min-w-0 flex-1 overflow-hidden rounded-lg bg-[#ECE9E3]">
                      <motion.div
                        className="h-full origin-left rounded-lg"
                        style={{ width: `${b.pct * 100}%`, background: b.bar }}
                        initial={{ scaleX: 0 }}
                        animate={go ? { scaleX: 1 } : undefined}
                        transition={{ duration: 1, ease: EASE, delay: T.bars + i * 0.15 }}
                      />
                    </div>
                    <motion.span
                      className="shrink-0 font-mono text-[14px] leading-[21px] tabular-nums sm:text-[16px]"
                      style={{ color: b.text }}
                      initial={{ opacity: 0 }}
                      animate={go ? { opacity: 1 } : undefined}
                      transition={{ duration: 0.4, delay: T.bars + 0.6 + i * 0.15 }}
                    >
                      {b.value}
                    </motion.span>
                  </div>
                ))}
              </div>

              <motion.div
                className="flex h-[52px] shrink-0 items-center gap-2.5 rounded-[10px] border border-[#E2DFD9] bg-white pr-1.5 pl-4"
                {...fadeUp(go, T.input, 6)}
                aria-hidden
              >
                <span className="min-w-0 flex-1 truncate text-[14px] leading-[17px] text-[#A9A49B]">Ask about a risk, protection, a what-if…</span>
                <span className="btn btn-md btn-primary pointer-events-none">Ask</span>
              </motion.div>
            </div>

            {/* Trace pane */}
            <div className="flex shrink-0 flex-col border-t border-[#E2DFD9] bg-[#F2EFE9] px-5 pt-6 pb-2 sm:px-7 sm:pt-8 lg:w-[430px] lg:border-t-0 lg:border-l lg:pb-8">
              <p className="font-mono text-[10px] leading-[13px] tracking-[1.6px] text-[#7A5230] uppercase tabular-nums" aria-live="off">
                Tool calls · {done} · {shownMs} ms
              </p>
              <ol className="flex flex-col">
                {CALLS.map((c, i) => (
                  <ToolCall key={c.name} call={c} on={done > i} last={i === CALLS.length - 1} />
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
              <span className="text-[#E3C79A]">$ claude mcp add --transport http sidereon \</span>
              <span className="text-[#F4F2EE]">{`    ${MCP_URL}`}</span>
              <span className="text-[10.5px] text-[#8FBF8A]">✓ 19 tools · 4 ready prompts</span>
            </pre>
          </motion.div>
        </div>
      </div>
    </section>
  )
}
