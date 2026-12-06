import { useEffect, useState, type ReactNode } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import {
  ArrowRightIcon,
  ArrowUpRightIcon,
  CircleNotchIcon,
  EyeIcon,
  HandPointingIcon,
  LightningIcon,
  ReceiptIcon,
} from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { Reveal, Stagger, StaggerItem, TextReveal, useSceneLoop } from '../components/primitives'
import { SPRING, Tween } from '../components/scene'
import { ShaderBg } from '../components/ShaderBg'
import { isSoftwareGl } from '../components/gpu'
import { EASE } from '../components/utils'
import './sections.css'

const STEPS = ['Odds jump', 'Ticket', 'Sign', 'Settled', 'Protected']
const STEP_MS = 1400
const DURATIONS = STEPS.map(() => STEP_MS)

/*
 * One scenario, two instruments. NVDA exposure loses $1,410 if chip export limits happen (NVDA −12%).
 * Jupiter: 2,000 YES @ $0.44 = $880, pays $2,000 → −1,410 + 2,000 − 880 = −$290.
 * Phoenix: short $9,330 NVDA-PERP, +12% of 9,330 = +$1,120 → −1,410 + 1,120 = −$290.
 */
const UNHEDGED = 1410
const HEDGED = 290
const BAR_MAX = 0.734 // unhedged bar width (Pen 260 / 354)

type Instrument = 'jupiter' | 'phoenix'

const TICKETS: Record<Instrument, { venue: string; title: string; rows: [string, string][] }> = {
  jupiter: {
    venue: 'Solana · Jupiter',
    title: 'Buy YES · Chip export limits',
    rows: [
      ['Shares', '2,000 @ $0.44'],
      ['Cost', '$880'],
      ['Pays if YES', '$2,000'],
      ['Network fee', '$0.0004'],
    ],
  },
  phoenix: {
    venue: 'Solana · Phoenix',
    title: 'Short NVDA-PERP',
    rows: [
      ['Notional', '$9,330'],
      ['Margin', '$933 · 10×'],
      ['Gains if NVDA −12%', '+$1,120'],
      ['Network fee', '$0.0004'],
    ],
  },
}

const PROOF = [
  { icon: EyeIcon, t: 'Read-only', d: 'Keys never leave your wallet.' },
  { icon: ReceiptIcon, t: 'Receipts on-chain', d: 'Risk snapshots stamped on Solana.' },
  { icon: LightningIcon, t: 'Rust-fast', d: '20,000 futures in 3 ms.' },
]

/** Panel wrapper: all panels stay visible; the active one is opaque, bronze-bordered and lifted 6px. */
function Panel({ active, className, children }: { active: boolean; className?: string; children: ReactNode }) {
  return (
    <motion.div
      animate={{ opacity: active ? 1 : 0.62, y: active ? -6 : 0 }}
      transition={{ duration: 0.4, ease: EASE }}
      className={cn('relative w-full', className)}
    >
      {children}
    </motion.div>
  )
}

function FlowArrow({ lit }: { lit: boolean }) {
  return (
    <motion.span
      aria-hidden
      animate={{ borderColor: lit ? 'rgba(227,199,154,0.55)' : 'rgba(255,255,255,0.14)', color: lit ? '#e3c79a' : '#a9a49b' }}
      transition={{ duration: 0.3 }}
      className="flex size-9 shrink-0 rotate-90 items-center justify-center self-center rounded-full border lg:rotate-0"
    >
      <ArrowRightIcon className="size-[15px]" />
    </motion.span>
  )
}

export function SolanaBento() {
  const reduce = useReducedMotion()
  const { ref, step, inView, setStep } = useSceneLoop(DURATIONS)
  // software rendering (no GPU): the infinite decorative loops (live-dot halo, coin bob) stay on their first frame
  const [lowGpu, setLowGpu] = useState(false)
  useEffect(() => {
    if (inView && !lowGpu && isSoftwareGl()) setLowGpu(true)
  }, [inView, lowGpu])
  const paused = !inView || lowGpu
  const [inst, setInst] = useState<Instrument>('jupiter')
  const ticket = TICKETS[inst]

  const ticketActive = step === 1 || step === 2
  const settled = step >= 3
  const protectedOn = step >= 4

  return (
    <section
      id="solana"
      aria-label="Hedge on Solana"
      className={cn(
        'relative isolate scroll-mt-24 overflow-hidden bg-[#0e0d0c] px-4 pt-[clamp(72px,8.4vw,120px)] pb-[clamp(64px,7vw,100px)] sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))]',
        // every CSS loop in the bento (live-dot halo, coin bob) stops while the scene is not in view
        paused && 'lp-paused',
      )}
    >
      <ShaderBg variant="stage" seed={2} />
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(55%_45%_at_50%_62%,rgba(138,94,52,0.22),transparent_100%)]" />

      <div className="relative flex flex-col gap-9">
        {/* Header */}
        <div className="mx-auto flex max-w-[760px] flex-col items-center gap-4 text-center">
          <Reveal y={10}>
            <p className="font-mono text-[11px] tracking-[0.18em] text-gold-light uppercase">04 · Hedge on Solana</p>
          </Reveal>
          <TextReveal
            text="From what-if to hedged."
            className="lp-serif text-[clamp(44px,5vw,72px)] leading-none tracking-[-0.021em] text-[#f7f3ec]"
          />
          <Reveal y={10} delay={0.25}>
            <p className="text-[17px] text-[#a9a49b] sm:text-[18px]">One signature on Solana. Under a second.</p>
          </Reveal>
        </div>

        <div ref={ref} className="flex flex-col gap-9">
          {/* Step bar */}
          <Reveal y={16} delay={0.1}>
            <ol className="grid grid-cols-5 gap-2 sm:gap-3.5" aria-label="Hedge steps">
              {STEPS.map((s, i) => {
                const done = i < step
                const cur = i === step
                return (
                  <li key={s}>
                    <button
                      type="button"
                      onClick={() => setStep(i)}
                      aria-current={cur ? 'step' : undefined}
                      className="lp-focus group flex w-full flex-col gap-2.5 rounded-sm pb-1 text-left"
                    >
                      <span className="relative block h-[3px] w-full overflow-hidden rounded-[2px] bg-white/10">
                        <motion.span
                          key={cur ? `run-${step}` : 'idle'}
                          className="absolute inset-y-0 left-0 w-full origin-left rounded-[2px] bg-gold-light"
                          initial={{ scaleX: done ? 1 : 0 }}
                          animate={{ scaleX: done || cur ? 1 : 0 }}
                          transition={cur && !reduce && inView ? { duration: STEP_MS / 1000, ease: 'linear' } : { duration: 0.2 }}
                        />
                      </span>
                      <span className="flex items-baseline gap-2">
                        <span className={cn('font-mono text-[10.5px] tracking-[0.1em] transition-colors', i <= step ? 'text-gold-light' : 'text-[#5e5a54]')}>
                          0{i + 1}
                        </span>
                        <span
                          className={cn(
                            'hidden text-[13.5px] font-medium transition-colors sm:inline',
                            i <= step ? 'text-text-light' : 'text-text-muted group-hover:text-[#a9a49b]',
                          )}
                        >
                          {s}
                        </span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ol>
            <p className="mt-2 text-[13.5px] font-medium text-text-light sm:hidden" aria-hidden>
              {STEPS[step]}
            </p>
          </Reveal>

          {/* Stage: every panel visible, the active one highlighted */}
          <div className="flex flex-col items-stretch gap-5 lg:min-h-[389px] lg:flex-row lg:items-center">
            {/* 1 · Odds jump */}
            <Panel active={step === 0} className="lg:w-[390px] lg:shrink-0">
              <div
                className={cn(
                  'flex flex-col gap-3 rounded-[14px] border bg-[#f7f5f1] p-5 transition-colors duration-300',
                  step === 0 ? 'border-gold shadow-[0_24px_60px_rgba(198,154,91,0.2)]' : 'border-transparent',
                )}
              >
                <div className="flex items-center justify-between font-mono text-[9.5px] tracking-[0.1em] uppercase">
                  <span className="text-text-muted">Polymarket</span>
                  <span className="flex items-center gap-1.5 text-down">
                    <span className="lp-live-dot size-1.5 rounded-full bg-down" />
                    Moving
                  </span>
                </div>
                <p className="text-[15px] font-medium text-text-dark">Chip export limits by June?</p>
                <div className="flex items-center gap-2.5">
                  <span className="relative lp-serif text-[24px] leading-none text-[#a9a49b]">
                    31%
                    <motion.span
                      aria-hidden
                      key={step === 0 ? 'strike-run' : 'strike'}
                      initial={{ scaleX: step === 0 && !reduce ? 0 : 1 }}
                      animate={{ scaleX: 1 }}
                      transition={{ duration: 0.35, ease: EASE, delay: 0.5 }}
                      className="absolute top-1/2 -right-0.5 -left-0.5 h-px origin-left bg-[#a9a49b]"
                    />
                  </span>
                  <ArrowRightIcon aria-hidden className="size-3.5 text-text-muted" />
                  <Tween
                    key={step === 0 && inView ? 'jump' : 'static'}
                    value={44}
                    from={step === 0 && inView ? 31 : 44}
                    duration={0.8}
                    format={(v) => `${Math.round(v)}%`}
                    className="lp-serif text-[44px] leading-none text-bronze"
                  />
                </div>
                <div className="flex items-center justify-between rounded-lg bg-[#f5e3dc] px-2.5 py-2">
                  <span className="text-[12.5px] text-text-dark">Your NVDA if yes</span>
                  <span className="font-mono text-[12px] tracking-[0.08em] text-[#b5543c]">−$1,410</span>
                </div>
              </div>
            </Panel>

            <FlowArrow lit={step >= 1} />

            {/* 2 + 3 · Ticket and signature */}
            <div className="relative lg:w-[380px] lg:shrink-0">
              {/*
                tumbling gold coins: the idle 4px bob (6s) is a CSS loop that stops during the tumble and while the scene is
                offscreen; the one-shot tumble is motion on a promoted layer; the drop shadow sits on the static img inside,
                so it is rasterized once rather than re-blurred every frame.
              */}
              <div
                aria-hidden
                className={cn(
                  'pointer-events-none absolute -top-[66px] -right-1 z-10 w-[112px] sm:-top-[60px] sm:w-[180px] lg:-right-[204px] lg:w-[220px]',
                  paused && 'lp-paused',
                )}
              >
                <div className={cn('lp-sx-loop', step !== 1 && 'lp-sx-bob4')}>
                  <motion.div
                    className="will-change-transform"
                    initial={{ rotate: -8, y: 0 }}
                    animate={step === 1 && !reduce ? { rotate: [-8, 4, -12, -8], y: [0, -10, 0, -4] } : { rotate: -8, y: 0 }}
                    transition={step === 1 ? { duration: 1.3, ease: 'easeInOut' } : { duration: 0.6, ease: 'easeInOut' }}
                  >
                    <img
                      src="/assets/objects/coins.webp"
                      alt=""
                      width={1000}
                      height={546}
                      loading="lazy"
                      decoding="async"
                      className="block h-auto w-full drop-shadow-[0_14px_20px_rgba(0,0,0,0.5)]"
                    />
                  </motion.div>
                </div>
              </div>

              <Panel active={ticketActive}>
                <div className="flex flex-col gap-2.5">
                  <div role="tablist" aria-label="Hedge instrument" className="relative flex gap-1 rounded-[9px] border border-white/8 bg-[#1c1a17] p-1">
                    {(['jupiter', 'phoenix'] as const).map((k) => (
                      <button
                        key={k}
                        type="button"
                        role="tab"
                        aria-selected={inst === k}
                        onClick={() => setInst(k)}
                        className={cn(
                          'lp-focus relative h-8 flex-1 rounded-md text-[12px] font-medium transition-colors',
                          inst === k ? 'text-text-light' : 'text-text-dim hover:text-[#d6d1c9]',
                        )}
                      >
                        {inst === k && (
                          <motion.span layoutId="lp-inst-pill" transition={SPRING} className="absolute inset-0 rounded-md bg-[#2e2a26]" />
                        )}
                        <span className="relative">{k === 'jupiter' ? 'Outcome token · Jupiter' : 'Perp short · Phoenix'}</span>
                      </button>
                    ))}
                  </div>

                  <div
                    className={cn(
                      'relative flex flex-col gap-3 overflow-hidden rounded-[14px] border bg-[#1c1a17] p-[22px] transition-[border-color,box-shadow] duration-300',
                      ticketActive ? 'border-gold shadow-[0_24px_60px_rgba(198,154,91,0.2)]' : 'border-white/8',
                    )}
                  >
                    <div className="flex items-center justify-between font-mono text-[9.5px] tracking-[0.1em] uppercase">
                      <span className="text-text-dim">Hedge ticket</span>
                      <span className="text-gold-light">{ticket.venue}</span>
                    </div>
                    <AnimatePresence mode="popLayout" initial={false}>
                      <motion.div
                        key={inst}
                        initial={{ opacity: 0, x: 12 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0, x: -12 }}
                        transition={{ duration: 0.3, ease: EASE }}
                        className="flex flex-col gap-3"
                      >
                        <p className="lp-serif text-[22px] leading-tight text-[#f7f3ec]">{ticket.title}</p>
                        <dl className="flex flex-col">
                          {ticket.rows.map(([k, v]) => (
                            <div key={k} className="flex items-center justify-between border-b border-white/6 py-2 first:pt-0">
                              <dt className="text-[13px] text-text-dim">{k}</dt>
                              <dd className="font-mono text-[12px] tracking-[0.08em] text-text-light">{v}</dd>
                            </div>
                          ))}
                        </dl>
                      </motion.div>
                    </AnimatePresence>
                    <div className="relative flex gap-2.5 pt-1">
                      <motion.span
                        aria-hidden
                        animate={step === 2 && !reduce ? { scale: [1, 1, 0.95, 1] } : { scale: 1 }}
                        transition={{ duration: 0.75, times: [0, 0.8, 0.88, 1] }}
                        className="btn btn-lg btn-accent relative flex-1 overflow-hidden"
                      >
                        {step === 2 && !reduce && (
                          <motion.span
                            className="absolute top-1/2 left-[56%] size-10 -translate-1/2 rounded-full bg-[#fbf3e4]/40"
                            initial={{ scale: 0, opacity: 0 }}
                            animate={{ scale: [0, 0, 4.5], opacity: [0, 0.8, 0] }}
                            transition={{ duration: 1.05, times: [0, 0.57, 1], ease: 'easeOut' }}
                          />
                        )}
                        <span className="relative">{inst === 'jupiter' ? 'Sign with Phantom' : 'Sign short'}</span>
                      </motion.span>
                      <span aria-hidden className="btn btn-lg btn-secondary-dark">
                        Cancel
                      </span>
                      {/* cursor glides to Sign (0.5s), presses, then rests */}
                      <motion.span
                        aria-hidden
                        className="pointer-events-none absolute top-0 left-0 z-10 text-white drop-shadow-[0_2px_6px_rgba(0,0,0,0.6)]"
                        initial={false}
                        animate={
                          step === 2 && !reduce
                            ? { x: [170, 120, 120, 120], y: [80, 26, 30, 26], opacity: 1, scale: [1, 1, 0.88, 1] }
                            : step > 2
                              ? { x: 120, y: 26, opacity: 1, scale: 1 }
                              : { x: 200, y: 90, opacity: 0, scale: 1 }
                        }
                        transition={step === 2 ? { duration: 0.75, times: [0, 0.66, 0.82, 1], ease: EASE } : { duration: 0.3 }}
                      >
                        <HandPointingIcon weight="fill" className="size-[30px]" />
                      </motion.span>
                    </div>
                  </div>
                </div>
              </Panel>
            </div>

            <FlowArrow lit={settled} />

            {/* 4 + 5 · Settled and protected */}
            <Panel active={settled} className="lg:w-[390px] lg:shrink-0">
              <div className="flex flex-col gap-3">
                <motion.div
                  key={step === 3 ? 'drop' : 'rest'}
                  initial={step === 3 && !reduce ? { y: -14, opacity: 0.4 } : false}
                  animate={{ y: 0, opacity: 1 }}
                  transition={SPRING}
                  className={cn(
                    'flex items-center gap-3 rounded-xl border bg-[#f7f5f1] p-4 transition-colors duration-300',
                    step === 3 ? 'border-gold' : 'border-transparent',
                  )}
                >
                  <span
                    className={cn(
                      'flex size-8 shrink-0 items-center justify-center rounded-full transition-colors duration-300',
                      settled ? 'bg-[#5f8a57]' : 'bg-[#e8e6e1]',
                    )}
                  >
                    {settled ? (
                      <svg viewBox="0 0 16 16" className="size-4" aria-hidden>
                        <motion.path
                          d="M3.5 8.5 L6.5 11.5 L12.5 4.5"
                          fill="none"
                          stroke="#fff"
                          strokeWidth={2}
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          initial={{ pathLength: step === 3 && !reduce ? 0 : 1 }}
                          animate={{ pathLength: 1 }}
                          transition={{ duration: 0.3, delay: 0.15 }}
                        />
                      </svg>
                    ) : (
                      <CircleNotchIcon className={cn('size-4 text-text-muted', !reduce && 'animate-spin')} />
                    )}
                  </span>
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <p className="text-[15px] font-semibold text-text-dark">{settled ? 'Settled in 0.4s' : 'Waiting for signature'}</p>
                    <p className="flex items-center gap-1 font-mono text-[9.5px] tracking-[0.1em] text-bronze uppercase">
                      {settled ? (
                        <>
                          Fee $0.0004 · Solscan <ArrowUpRightIcon className="size-2.5" />
                        </>
                      ) : (
                        'Solana · ~0.4s to settle'
                      )}
                    </p>
                  </div>
                </motion.div>

                <div
                  className={cn(
                    'flex flex-col gap-3 rounded-xl border bg-[#1c1a17] p-[18px] transition-colors duration-300',
                    step === 4 ? 'border-gold shadow-[0_24px_60px_rgba(198,154,91,0.2)]' : 'border-white/8',
                  )}
                >
                  <p className="font-mono text-[9.5px] tracking-[0.1em] text-text-dim uppercase">If chip limits happen</p>
                  <div className="flex flex-col gap-1.5">
                    <div className="flex items-center justify-between text-[13px]">
                      <span className="text-[#d6d1c9]">Unhedged</span>
                      <span className="font-mono text-[12px] tracking-[0.08em] text-[#b5543c]">−$1,410</span>
                    </div>
                    <div className="h-2 overflow-hidden rounded bg-[#2e2a26]">
                      <div className="h-full rounded bg-[#b5543c]" style={{ width: `${BAR_MAX * 100}%` }} />
                    </div>
                  </div>
                  <div className="flex flex-col gap-1.5">
                    <div className="flex items-center justify-between text-[13px]">
                      <span className="text-[#d6d1c9]">Hedged</span>
                      <Tween
                        value={protectedOn ? -HEDGED : -UNHEDGED}
                        duration={0.9}
                        format={(v) => `−$${Math.abs(Math.round(v)).toLocaleString('en-US')}`}
                        className={cn('font-mono text-[12px] tracking-[0.08em] transition-colors', protectedOn ? 'text-gold-light' : 'text-[#b5543c]')}
                      />
                    </div>
                    <div className="h-2 overflow-hidden rounded bg-[#2e2a26]">
                      <motion.div
                        className="h-full rounded"
                        initial={false}
                        animate={{
                          width: `${(protectedOn ? (HEDGED / UNHEDGED) * BAR_MAX : BAR_MAX) * 100}%`,
                          backgroundColor: protectedOn ? '#e3c79a' : '#5e3a2c',
                        }}
                        transition={{ duration: 0.9, ease: EASE }}
                      />
                    </div>
                  </div>
                </div>
              </div>
            </Panel>
          </div>
        </div>

        {/* Proof row */}
        <Stagger className="grid gap-6 border-t border-white/8 pt-7 sm:grid-cols-3" gap={0.08}>
          {PROOF.map(({ icon: Icon, t, d }) => (
            <StaggerItem key={t} y={16} className="flex items-start gap-3.5">
              <span className="mt-[3px] flex size-10 shrink-0 items-center justify-center rounded-lg border border-[#5e4426] bg-[#2a2420] text-gold-light">
                <Icon className="size-[19px]" />
              </span>
              <span className="flex flex-col gap-[3px]">
                <span className="lp-serif text-[17px] leading-[1.55] text-text-light">{t}</span>
                <span className="text-[12.5px] text-text-dim">{d}</span>
              </span>
            </StaggerItem>
          ))}
        </Stagger>
      </div>
    </section>
  )
}
