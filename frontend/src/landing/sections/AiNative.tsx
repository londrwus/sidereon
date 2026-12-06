import { useEffect, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { CheckIcon, CircleNotchIcon, CopyIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { Reveal, TextReveal } from '../components/primitives'
import { Tween, useSeenOnce, useTypewriter } from '../components/scene'
import { EASE } from '../components/utils'
import { usePlaying } from '../components/inview'
import './sections.css'

/*
 * Real MCP tool names (backend/app/ai/tools.py, 9 tools). Numbers agree with the answer:
 * quote_hedge sizes h = coverage × |swing| = 0.5 × $5,600 = 2,800 YES @ $0.30 = $840. 42 + 61 + 3 + 180 = 286 ms.
 */
const CALLS = [
  { name: 'get_portfolio', args: '{ limit: 15 }', out: '8 holdings · $124,977', ms: 42 },
  { name: 'get_event_risks', args: '{ limit: 6 }', out: 'Recession 2027 tops the list · −$5,600', ms: 61 },
  { name: 'simulate_portfolio', args: '{ horizon_days: 30 }', out: 'Rust engine · 20,000 paths · VaR −$20,564', ms: 3 },
  { name: 'quote_hedge', args: '{ coverage: 0.5 }', out: '2,800 YES @ $0.30 · $840', ms: 180 },
]
const TOTAL_MS = CALLS.reduce((a, c) => a + c.ms, 0)

const ANSWER_BODY =
  'If it happens, your VWRL and BTC lose about $5,600. A $840 YES position covers half of it, and it settles on Solana.'
const CHIPS = [
  { label: '−$5,600 if YES', gold: false },
  { label: 'Hedge $840 → covers 50%', gold: true },
  { label: 'Kalshi · $1.2M traded', gold: false },
]
const CLIENTS = ['Claude', 'ChatGPT', 'Cursor']

/* Timeline (ms after the window is 35% in view), Pen T76sG "ANIM". */
const T = { bubble: 250, dots: 550, call0: 650, callGap: 150, answer: 1350, body: 1550, chips: 2000, snippet: 1300 }
const CLOCK_END = 6000
/** Every time at which some part of the scene changes; the clock only ticks (and the section only re-renders) here. */
const MARKS = [
  T.bubble,
  T.dots,
  ...CALLS.flatMap((_, i) => [T.call0 + i * T.callGap, T.call0 + (i + 1) * T.callGap]),
  T.snippet,
  T.answer,
  T.body,
  T.chips,
]
const SNIPPET_SPEED = 20

function mcpUrl() {
  return typeof window === 'undefined' ? 'https://sidereon.app/mcp' : `${window.location.origin}/mcp`
}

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

/**
 * Elapsed-time clock for a one-shot scene: ms since `start` turned true, but it only advances at the given `marks`
 * (one timeout each), so the section renders once per scene change instead of every frame. Reduced motion: `end`.
 */
function useClock(start: boolean, marks: readonly number[], end: number) {
  const reduce = useReducedMotion()
  const [t, setT] = useState(0)
  useEffect(() => {
    if (!start || reduce) return
    const ids = marks.map((m) => window.setTimeout(() => setT((p) => Math.max(p, m)), m))
    return () => ids.forEach((id) => window.clearTimeout(id))
  }, [start, marks, reduce])
  return reduce ? end : t
}

/** The CLI snippet typing out. Owns the typewriter state so only these lines re-render per character. */
function Snippet({ text, run }: { text: string; run: boolean }) {
  const { typed, done } = useTypewriter(text, run, { speed: SNIPPET_SPEED, idle: 'empty' })
  return (
    <>
      <span className="min-h-[34px] break-all whitespace-pre-wrap text-gold-light">
        {typed.split('\n').map((line, i) => (
          <span key={i} className={cn('block', i === 1 && 'text-text-light')}>
            {line}
          </span>
        ))}
      </span>
      <motion.span animate={{ opacity: done ? 1 : 0 }} transition={{ duration: 0.3 }} className="truncate text-[10.5px] text-up">
        ✓ 9 tools: get_portfolio · get_event_risks · simulate_portfolio · quote_hedge …
      </motion.span>
    </>
  )
}

function useCopied() {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const id = window.setTimeout(() => setCopied(false), 1400)
    return () => window.clearTimeout(id)
  }, [copied])
  return [copied, setCopied] as const
}

export function AiNative() {
  const reduce = useReducedMotion()
  const { ref, seen } = useSeenOnce(0.35)
  const t = useClock(seen, MARKS, CLOCK_END)
  const { ref: sectionRef, play } = usePlaying<HTMLElement>()
  const url = mcpUrl()
  const [urlCopied, setUrlCopied] = useCopied()
  const [cmdCopied, setCmdCopied] = useCopied()

  const cmd = `claude mcp add --transport http sidereon ${url}`
  const snippet = `$ claude mcp add --transport http sidereon \\\n    ${url}`

  const bodyWords = ANSWER_BODY.split(' ')
  /* body words fade in one after another (12ms apart) through CSS transition delays, not per-word renders */
  const bodyOn = reduce || t >= T.body
  const callState = (i: number) => {
    const s = T.call0 + i * T.callGap
    return t < s ? 'idle' : t < s + T.callGap ? 'run' : 'done'
  }
  const doneCalls = CALLS.filter((_, i) => callState(i) === 'done').length
  const thinking = t >= T.dots && t < T.answer

  return (
    <section
      ref={sectionRef}
      id="developers"
      aria-label="AI-native: your analyst in any AI"
      className={cn(
        'relative isolate scroll-mt-24 overflow-hidden px-4 pt-[clamp(72px,7.6vw,110px)] pb-[clamp(72px,7.6vw,110px)] sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))]',
        !play && 'lp-paused',
      )}
      style={{
        background:
          'radial-gradient(90% 90% at 85% 10%, rgba(227,199,154,0.25), rgba(227,199,154,0) 100%), linear-gradient(170deg, #6e4a2a 0%, #4a3018 60%, #2e1e10 100%)',
      }}
    >
      {/* drifting light on the bronze canvas: CSS transform loop on its own layer (gradient rasterized once), paused offscreen */}
      <div
        aria-hidden
        className="lp-sx-loop lp-sx-drift pointer-events-none absolute -top-1/3 right-[-10%] -z-10 size-[70vw] max-w-[900px] rounded-full bg-[radial-gradient(circle,rgba(241,217,170,0.18),transparent_65%)]"
      />

      <div className="flex flex-col gap-11">
        {/* Header */}
        <div className="flex flex-col gap-8 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-col gap-4">
            <Reveal y={10}>
              <p className="font-mono text-[11px] tracking-[0.18em] text-[#f1d9aa] uppercase">05 · AI-native</p>
            </Reveal>
            <TextReveal
              text={'Your analyst,\nin any AI.'}
              className="lp-serif text-[clamp(46px,5vw,72px)] leading-[0.98] tracking-[-0.021em] text-[#fbf3e4]"
            />
            <Reveal y={10} delay={0.25}>
              <p className="text-[17px] text-[#e8d6bc] sm:text-[18px]">Claude, ChatGPT, Cursor — through MCP.</p>
            </Reveal>
          </div>
          <Reveal y={14} delay={0.3} className="flex flex-wrap items-center gap-2.5">
            {CLIENTS.map((c) => (
              <span
                key={c}
                className="inline-flex h-[34px] items-center rounded-lg border border-white/18 bg-white/12 px-3.5 text-[13.5px] font-medium text-[#fbf3e4]"
              >
                {c}
              </span>
            ))}
            <button
              type="button"
              onClick={async () => setUrlCopied(await copyText(url))}
              className="btn btn-lg btn-primary min-w-[150px]"
              aria-live="polite"
            >
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.span
                  key={urlCopied ? 'ok' : 'idle'}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.18 }}
                  className="flex items-center gap-2"
                >
                  {urlCopied ? <CheckIcon className="text-up" /> : <CopyIcon className="opacity-80" />}
                  {urlCopied ? 'Copied' : 'Copy MCP URL'}
                </motion.span>
              </AnimatePresence>
            </button>
          </Reveal>
        </div>

        {/* Analyst window + CLI snippet */}
        <div ref={ref} className="relative lg:pb-11">
          <motion.div
            initial={{ opacity: 0, y: 40 }}
            animate={seen ? { opacity: 1, y: 0 } : undefined}
            transition={{ duration: 0.8, ease: EASE }}
            className="grid overflow-hidden rounded-2xl border border-white bg-[#fbfaf7] shadow-[0_40px_80px_rgba(30,18,8,0.35)] lg:min-h-[540px] lg:grid-cols-[minmax(0,1fr)_430px]"
          >
            {/* Chat */}
            <div className="flex min-w-0 flex-col gap-[22px] px-5 py-6 sm:px-10 sm:py-8">
              <div className="flex items-center gap-2.5">
                <LogoMark size={20} className="text-bronze" />
                <span className="text-[15px] font-semibold text-text-dark">Sidereon Analyst</span>
                <span className="ml-auto hidden font-mono text-[9.5px] tracking-[0.15em] text-bronze uppercase sm:inline">Grounded in live odds</span>
              </div>

              <motion.div
                className="flex justify-end"
                initial={{ opacity: 0, x: 24 }}
                animate={t >= T.bubble ? { opacity: 1, x: 0 } : undefined}
                transition={{ duration: 0.45, ease: EASE }}
              >
                <p className="rounded-xl bg-[#eceae6] px-4 py-3 text-[15px] text-text-dark">What’s my biggest risk this month?</p>
              </motion.div>

              <div className="relative flex min-h-[150px] flex-col gap-3.5">
                <AnimatePresence>
                  {thinking && (
                    <motion.div
                      key="dots"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      className="absolute top-2 left-0 flex gap-1.5"
                      aria-label="Thinking"
                    >
                      {[0, 1, 2].map((i) => (
                        <motion.span
                          key={i}
                          className="size-2 rounded-full bg-[#c9c4bb]"
                          animate={{ y: [0, -4, 0], opacity: [0.5, 1, 0.5] }}
                          transition={{ duration: 0.6, repeat: Infinity, delay: i * 0.12 }}
                        />
                      ))}
                    </motion.div>
                  )}
                </AnimatePresence>
                {t >= T.answer && (
                  <>
                    <p className="lp-serif text-[clamp(26px,2.4vw,34px)] leading-[1.1] text-text-dark">
                      {'Recession in 2027 — 30% on Kalshi.'.split(' ').map((w, i) => (
                        <motion.span
                          key={i}
                          className="inline-block"
                          initial={{ opacity: 0, y: 8, filter: 'blur(3px)' }}
                          animate={{ opacity: 1, y: 0, filter: 'blur(0px)', transitionEnd: { filter: 'none' } }}
                          transition={{ duration: 0.4, ease: EASE, delay: i * 0.04 }}
                        >
                          {w}&nbsp;
                        </motion.span>
                      ))}
                    </p>
                    <p className="max-w-[720px] text-[15px] leading-[1.55] text-[#57534e] sm:text-[16px]">
                      {bodyWords.map((w, i) => (
                        <span
                          key={i}
                          className={cn('transition-opacity duration-200', bodyOn ? 'opacity-100' : 'opacity-0')}
                          style={bodyOn && !reduce ? { transitionDelay: `${(i + 1) * 12}ms` } : undefined}
                        >
                          {w}{' '}
                        </span>
                      ))}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      {CHIPS.map((c, i) => (
                        <motion.span
                          key={c.label}
                          initial={{ opacity: 0, y: 8 }}
                          animate={t >= T.chips ? { opacity: 1, y: 0 } : undefined}
                          transition={{ duration: 0.35, ease: EASE, delay: i * 0.07 }}
                          className={cn(
                            'inline-flex h-7 items-center rounded-md border px-2.5 font-mono text-[10.5px] tracking-[0.06em]',
                            c.gold ? 'border-gold-light bg-[#f1e4cf] text-[#6a4626]' : 'border-[#e2dfd9] bg-paper text-[#57534e]',
                          )}
                        >
                          {c.label}
                        </motion.span>
                      ))}
                    </div>
                  </>
                )}
              </div>

              <div className="mt-auto flex h-[52px] items-center gap-2.5 rounded-[10px] border border-[#e2dfd9] bg-white pr-1.5 pl-4">
                <span className="min-w-0 flex-1 truncate text-[14px] text-[#a9a49b]">Ask about a risk, a hedge, a what-if…</span>
                <span aria-hidden className="btn btn-md btn-primary">
                  Ask
                </span>
              </div>
            </div>

            {/* Tool-call trace */}
            <div className="flex flex-col border-t border-[#e2dfd9] bg-[#f2efe9] px-5 py-6 sm:px-7 sm:py-8 lg:border-t-0 lg:border-l">
              <p className="font-mono text-[10px] tracking-[0.16em] text-bronze uppercase">
                Tool calls · {doneCalls} ·{' '}
                <Tween value={doneCalls === CALLS.length ? TOTAL_MS : CALLS.slice(0, doneCalls).reduce((a, c) => a + c.ms, 0)} from={0} duration={0.3} /> ms
              </p>
              <ol className="mt-1">
                {CALLS.map((c, i) => {
                  const st = callState(i)
                  const last = i === CALLS.length - 1
                  return (
                    <motion.li
                      key={c.name}
                      initial={{ opacity: 0, x: 10 }}
                      animate={st !== 'idle' ? { opacity: 1, x: 0 } : { opacity: 0.35, x: 0 }}
                      transition={{ duration: 0.3, ease: EASE }}
                      className="flex gap-3.5 pt-[18px]"
                    >
                      <span className="flex w-[18px] shrink-0 flex-col items-center gap-1">
                        <span
                          className={cn(
                            'flex size-[18px] items-center justify-center rounded-full transition-colors duration-200',
                            st === 'done' ? 'bg-[#5f8a57]' : 'bg-[#e2dfd9]',
                          )}
                        >
                          {st === 'done' ? (
                            <CheckIcon weight="bold" className="size-2.5 text-white" />
                          ) : st === 'run' ? (
                            <CircleNotchIcon className="size-3 animate-spin text-bronze" />
                          ) : null}
                        </span>
                        {!last && <span className="min-h-[52px] w-px flex-1 bg-[#d9d6cf]" />}
                      </span>
                      <span className="flex min-w-0 flex-1 flex-col gap-[5px]">
                        <span className="flex items-baseline justify-between gap-3">
                          <span className="truncate font-mono text-[12.5px] font-semibold tracking-[0.02em] text-text-dark">{c.name}</span>
                          <span className="shrink-0 font-mono text-[10.5px] tracking-[0.1em] text-text-dim">
                            {st === 'done' ? <Tween value={c.ms} from={0} duration={0.35} /> : '–'} ms
                          </span>
                        </span>
                        <span className="truncate font-mono text-[10.5px] tracking-[0.02em] text-bronze">{c.args}</span>
                        <span className="text-[12.5px] text-[#57534e]">{c.out}</span>
                      </span>
                    </motion.li>
                  )
                })}
              </ol>
            </div>
          </motion.div>

          {/* CLI snippet overlapping the window corner */}
          <motion.button
            type="button"
            onClick={async () => setCmdCopied(await copyText(cmd))}
            initial={{ opacity: 0, y: 16 }}
            animate={seen ? { opacity: 1, y: 0 } : undefined}
            transition={{ duration: 0.6, ease: EASE, delay: 1.1 }}
            aria-label="Copy the Claude Code install command"
            className="lp-focus relative mt-4 flex w-full flex-col gap-1.5 rounded-xl border border-white/10 bg-[#121110] px-[18px] py-4 text-left font-mono text-[11px] tracking-[0.02em] shadow-[0_24px_50px_rgba(0,0,0,0.4)] sm:text-[11.5px] lg:absolute lg:right-[-4px] lg:bottom-0 lg:mt-0 lg:w-[480px]"
          >
            <Snippet text={snippet} run={seen && t >= T.snippet} />
            <AnimatePresence>
              {cmdCopied && (
                <motion.span
                  initial={{ opacity: 0, scale: 0.9 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0 }}
                  className="absolute top-3 right-3 rounded-md bg-gold-light px-2 py-1 text-[10px] tracking-[0.12em] text-[#1e140a] uppercase"
                >
                  Copied
                </motion.span>
              )}
            </AnimatePresence>
          </motion.button>
        </div>
      </div>
    </section>
  )
}
