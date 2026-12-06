import { useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { SparkleIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { Reveal, TextReveal, useSceneLoop } from '../components/primitives'
import { Tween, useTypewriter } from '../components/scene'
import { EASE } from '../components/utils'
import './sections.css'

type Chip = { label: string; tone: 'light' | 'ghost' | 'gold' }

type BeliefCase = { text: string; crowd: number; you: number; chips: Chip[] }

/*
 * Stake = ¼-Kelly on the shrunk view (backend services/belief.py: p* = c + 0.3 (p − c), f = (p* − c) / (1 − c)),
 * one bankroll for all three: Fed 0.0496 B = $180, SOL (NO at 0.38) 0.0387 B = $141, AI chips 0.0430 B = $156.
 */
const BELIEFS: BeliefCase[] = [
  {
    text: 'The Fed cuts rates in January',
    crowd: 41,
    you: 80,
    chips: [
      { label: 'TLT +$1,240 if you’re right', tone: 'light' },
      { label: '2 markets · $14.8M traded', tone: 'ghost' },
      { label: '¼-Kelly stake: $180', tone: 'gold' },
    ],
  },
  {
    text: 'A SOL ETF launches this year',
    crowd: 62,
    you: 30,
    chips: [
      { label: 'SOL −$2,700 if you’re right', tone: 'light' },
      { label: '4 markets · $22.3M traded', tone: 'ghost' },
      { label: '¼-Kelly stake: $141', tone: 'gold' },
    ],
  },
  {
    text: 'AI chip stocks crash before summer',
    crowd: 18,
    you: 65,
    chips: [
      { label: 'NVDA −$3,900 if you’re right', tone: 'light' },
      { label: '3 markets · $6.1M traded', tone: 'ghost' },
      { label: '¼-Kelly stake: $156', tone: 'gold' },
    ],
  },
]

/* Pen hFmCs "ANIM (FAST)": typing 16ms/char → press 120ms → result (arcs 0.5s, chips 60ms stagger) → hold 3.2s. */
const TYPE_MS = 16
const SUBS = 3
const DURATIONS = BELIEFS.flatMap((b) => [b.text.length * TYPE_MS + 20, 100, 3200 + 600])

const CHIP_TONE: Record<Chip['tone'], string> = {
  light: 'border-white bg-[#f7f5f1] text-text-dark',
  ghost: 'border-white/12 bg-white/5 text-[#d6d1c9]',
  gold: 'border-[#5e4426] bg-[#3a2c1c] text-gold-light',
}

/* Dial geometry (viewBox 440 × 250): two concentric semicircles around (220, 230). */
const CX = 220
const CY = 230
const R_OUT = 199.5
const W_OUT = 21
const R_IN = 169.2
const W_IN = 21.6
const arc = (r: number) => `M ${CX - r} ${CY} A ${r} ${r} 0 0 1 ${CX + r} ${CY}`

const SPRING_ARC = { type: 'spring' as const, duration: 0.5, bounce: 0.12 }

/** The typed belief. Owns the typewriter state so typing re-renders only this text node, not the whole section. */
function Typed({ text, run, idle }: { text: string; run: boolean; idle: 'full' | 'empty' }) {
  const { typed } = useTypewriter(text, run, { speed: TYPE_MS, idle })
  return <>{typed}</>
}

export function Belief() {
  const reduce = useReducedMotion()
  const { ref, step: loopStep, inView } = useSceneLoop(DURATIONS)
  /* Reduced motion: the first belief's final frame. */
  const step = reduce ? SUBS - 1 : loopStep
  const bi = Math.floor(step / SUBS)
  const sub = step % SUBS
  const b = BELIEFS[bi]

  /* Before the first result the dial is empty; afterwards the previous result stays (dimmed) while the next one types. */
  const [ran, setRan] = useState(false)
  if (sub === 2 && !ran) setRan(true)
  const shownIdx = sub === 2 ? bi : ran ? (bi + BELIEFS.length - 1) % BELIEFS.length : -1
  const shown = shownIdx >= 0 ? BELIEFS[shownIdx] : null
  const live = sub === 2

  const pressed = sub === 1
  const gap = shown ? Math.abs(shown.you - shown.crowd) : 0
  const quote = shown ?? BELIEFS[0]

  return (
    <section
      id="ask"
      aria-label="Price your hunch"
      className="scroll-mt-24 px-4 pt-[clamp(72px,8.4vw,120px)] pb-[clamp(64px,7.6vw,110px)] sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))]"
    >
      <div className="grid gap-8 lg:grid-cols-[minmax(0,470px)_minmax(0,1fr)] lg:gap-12">
        {/* Painting card with the live quote */}
        <Reveal y={36} className="relative isolate h-[400px] overflow-hidden rounded-[18px] bg-[#2b241c] sm:h-[560px] lg:h-[640px]">
          <motion.img
            src="/assets/astronomer.webp"
            alt="Painting of a young astronomer reading an astrolabe"
            width={768}
            height={1376}
            loading="lazy"
            decoding="async"
            initial={{ scale: 1.08 }}
            whileInView={{ scale: 1 }}
            viewport={{ once: true }}
            transition={{ duration: 1.6, ease: EASE }}
            className="absolute inset-0 -z-20 size-full object-cover object-[50%_30%]"
          />
          <div aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(180deg,transparent_55%,rgba(14,13,12,0.8)_100%)]" />
          <div className="absolute inset-x-6 bottom-6 flex flex-col gap-2">
            <div className="relative min-h-[72px]">
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.p
                  key={quote.text}
                  // opacity + transform only: this quote sits over the painting (a blur here re-filtered it every frame)
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -8 }}
                  transition={{ duration: 0.45, ease: EASE }}
                  className="lp-serif text-[clamp(24px,2.1vw,30px)] leading-[1.1] text-[#f7f3ec]"
                >
                  “The crowd says {quote.crowd}%.
                  <br />
                  You say {quote.you}%.”
                </motion.p>
              </AnimatePresence>
            </div>
            <p className="font-mono text-[10.5px] tracking-[0.19em] text-gold-light uppercase">03 · Ask Sidereon</p>
          </div>
        </Reveal>

        <div className="flex min-w-0 flex-col gap-[26px] lg:pt-6">
          <div className="flex flex-col gap-[22px]">
            <TextReveal
              text="Price your hunch."
              className="lp-serif text-[clamp(46px,5vw,72px)] leading-none tracking-[-0.021em] text-text-dark"
            />
            <Reveal y={12} delay={0.2}>
              <p className="text-[17px] leading-[1.3] text-text-muted sm:text-[18px]">Your view vs. the crowd, instantly.</p>
            </Reveal>
          </div>

          {/* Pricer card */}
          <Reveal y={40} delay={0.1}>
            <div
              ref={ref}
              className={cn(
                'relative isolate flex flex-col gap-[22px] overflow-hidden rounded-[18px] bg-[#141210] p-4 shadow-[0_30px_60px_rgba(26,18,10,0.25)] sm:p-7',
                !inView && 'lp-paused',
              )}
            >
              {/* slow 0 -> 8° -> 0 sway (14s), CSS on the compositor; paused while the card is offscreen */}
              <img
                src="/assets/objects/astrolabe.webp"
                alt=""
                aria-hidden
                width={569}
                height={587}
                loading="lazy"
                decoding="async"
                className="lp-sx-loop lp-sx-sway8 pointer-events-none absolute inset-0 -z-20 m-auto h-full w-auto max-w-none opacity-35"
              />
              <div
                aria-hidden
                className="absolute inset-0 -z-10 bg-[radial-gradient(ellipse_62%_72%_at_50%_60%,rgba(20,18,16,0)_20%,#141210_100%)]"
              />

              {/* Input */}
              {/* near-opaque tint instead of a backdrop blur: the astrolabe behind it moves, so a blur would be redone every frame */}
              <div className="flex h-[60px] items-center gap-3 rounded-[10px] border border-white/14 bg-[#221e1b]/[0.94] pr-2 pl-[18px]">
                <SparkleIcon aria-hidden className="size-[18px] shrink-0 text-gold-light" />
                <p className="min-w-0 flex-1 truncate text-[15px] text-text-light sm:text-[17px]" aria-live="polite">
                  <Typed text={b.text} run={sub === 0 && inView} idle={sub === 0 ? 'empty' : 'full'} />
                  <span aria-hidden className="lp-caret ml-[10px] h-5 w-[2px] bg-gold-light align-[-0.22em]" />
                </p>
                <motion.span
                  aria-hidden
                  animate={pressed ? { scale: 0.94, y: 1, filter: 'brightness(0.85)' } : { scale: 1, y: 0, filter: 'brightness(1)' }}
                  transition={{ duration: 0.1 }}
                  className="btn btn-accent h-11 px-[18px]"
                >
                  Price it
                </motion.span>
              </div>

              {/* Dial + legend */}
              <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-start sm:justify-between">
                <div className="relative w-full max-w-[440px] sm:flex-1 lg:ml-[100px]">
                  <svg viewBox="0 0 440 250" className="block w-full" role="img" aria-label={shown ? `Crowd ${shown.crowd}%, you ${shown.you}%` : 'Dial'}>
                    <defs>
                      <linearGradient id="lp-you-arc" x1="0" y1="0" x2="1" y2="0">
                        <stop offset="0" stopColor="#8a5e34" />
                        <stop offset="1" stopColor="#e3c79a" />
                      </linearGradient>
                    </defs>
                    <path d={arc(R_OUT)} fill="none" stroke="#2e2a26" strokeWidth={W_OUT} />
                    <path d={arc(R_IN)} fill="none" stroke="#2a2420" strokeWidth={W_IN} />
                    <motion.path
                      d={arc(R_OUT)}
                      fill="none"
                      stroke="#f4f2ee"
                      strokeWidth={W_OUT}
                      initial={{ pathLength: 0 }}
                      animate={{ pathLength: (shown?.crowd ?? 0) / 100, opacity: live || !shown ? 1 : 0.4 }}
                      transition={SPRING_ARC}
                    />
                    <motion.path
                      d={arc(R_IN)}
                      fill="none"
                      stroke="url(#lp-you-arc)"
                      strokeWidth={W_IN}
                      initial={{ pathLength: 0 }}
                      animate={{ pathLength: (shown?.you ?? 0) / 100, opacity: live || !shown ? 1 : 0.4 }}
                      transition={{ ...SPRING_ARC, delay: 0.05 }}
                    />
                  </svg>
                  <motion.div
                    animate={{ opacity: shown ? (live ? 1 : 0.4) : 0 }}
                    transition={{ duration: 0.25 }}
                    className="absolute inset-x-0 top-[47%] flex flex-col items-center gap-1 text-center"
                  >
                    <Tween
                      value={gap}
                      from={0}
                      duration={0.5}
                      format={(v) => `${Math.round(v)} pts`}
                      className="lp-serif text-[clamp(38px,4vw,56px)] leading-none text-[#f7f3ec]"
                    />
                    <span className="font-mono text-[9.5px] tracking-[0.17em] text-text-dim uppercase">Apart from the crowd</span>
                  </motion.div>
                </div>

                <div className="flex gap-10 sm:flex-col sm:gap-[18px] sm:pt-10 sm:pr-4">
                  {[
                    { k: 'Crowd', v: shown?.crowd ?? 0, sw: 'bg-[#f4f2ee]', c: 'text-[#f4f2ee]' },
                    { k: 'You', v: shown?.you ?? 0, sw: 'bg-gold', c: 'text-gold-light' },
                  ].map((l) => (
                    <div key={l.k} className="flex flex-col gap-0.5">
                      <span className="flex items-center gap-2 font-mono text-[10px] tracking-[0.16em] text-text-dim uppercase">
                        <span aria-hidden className={cn('h-[3px] w-2.5', l.sw)} />
                        {l.k}
                      </span>
                      <Tween
                        value={l.v}
                        from={0}
                        duration={0.5}
                        format={(v) => `${Math.round(v)}%`}
                        className={cn('lp-serif text-[40px] leading-none sm:text-[44px]', l.c)}
                      />
                    </div>
                  ))}
                </div>
              </div>

              {/* Result chips */}
              <div className="relative min-h-[36px]">
                <AnimatePresence mode="popLayout" initial={false}>
                  {shown && (
                    <motion.div
                      key={shown.text}
                      className="flex flex-wrap gap-2.5"
                      initial="hidden"
                      animate={live ? 'show' : 'dim'}
                      exit={{ opacity: 0, transition: { duration: 0.15 } }}
                      variants={{
                        hidden: {},
                        show: { transition: { staggerChildren: 0.06, delayChildren: 0.05 } },
                        dim: {},
                      }}
                    >
                      {shown.chips.map((c) => (
                        <motion.span
                          key={c.label}
                          variants={{
                            hidden: { opacity: 0, y: 10 },
                            show: { opacity: 1, y: 0, transition: { duration: 0.3, ease: EASE } },
                            dim: { opacity: 0.4, y: 0, transition: { duration: 0.2 } },
                          }}
                          className={cn('inline-flex h-9 items-center rounded-lg border px-3 text-[13px] font-medium whitespace-nowrap', CHIP_TONE[c.tone])}
                        >
                          {c.label}
                        </motion.span>
                      ))}
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            </div>
          </Reveal>
        </div>
      </div>
    </section>
  )
}
