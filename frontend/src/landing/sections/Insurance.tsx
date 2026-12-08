import { useRef, useState, type ReactNode } from 'react'
import { motion, useInView, useReducedMotion } from 'motion/react'
import { ArrowRightIcon, HandPalmIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { usePlaying } from '../components/inview'
import { TextReveal } from '../components/primitives'
import { EASE } from '../components/utils'
import { HedgeTicket } from './insurance/HedgeTicket'
import { DEFAULT_PICK } from './insurance/options'
import { ProtectOptions } from './insurance/ProtectOptions'
import { Num, VIEWPORT, loss, pct, usd } from './insurance/shared'
import './insurance/insurance.css'

/*
 * Pen DRzRb "Insurance for your portfolio / E · app shots". The plan card is the app's Protect plan card
 * (screens/Protect.tsx) rebuilt at the design's scale (the 1378px-wide app card shown 1312 wide: every size x0.952).
 */
const BAD_BASE = 21919
const BAD_AFTER = 17150
const SHRINK = BAD_AFTER / BAD_BASE
const COVER = 0.2

function Label({ children, className }: { children: string; className?: string }) {
  return <div className={cn('font-mono text-[9.5px] leading-[1.25] tracking-[0.08em] text-[#8C8880] uppercase', className)}>{children}</div>
}

/* Ring: viewBox 133, stroke 12, starts at 12 o'clock and sweeps clockwise. */
const RING = 133
const STROKE = 12
const R = (RING - STROKE) / 2
const CIRC = 2 * Math.PI * R

function Gauge({ run }: { run: boolean }) {
  const reduce = useReducedMotion()
  const end = CIRC * (1 - COVER)
  return (
    <div className="relative size-[108px] shrink-0 sm:size-[133px]" role="img" aria-label="20% covered with the plan">
      {/* soft breathing glow once the ring has drawn (.ins-glow is invisible without motion) */}
      <span aria-hidden className={cn('ins-glow absolute -inset-[14%] rounded-full', run && 'ins-glow-on')} />
      <svg viewBox={`0 0 ${RING} ${RING}`} className="relative size-full -rotate-90" aria-hidden>
        <defs>
          <linearGradient id="ins-ring" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#E3C79A" />
            <stop offset="100%" stopColor="#C69A5B" />
          </linearGradient>
        </defs>
        <circle cx={RING / 2} cy={RING / 2} r={R} fill="none" stroke="#2A2724" strokeWidth={STROKE} />
        <motion.circle
          cx={RING / 2}
          cy={RING / 2}
          r={R}
          fill="none"
          stroke="url(#ins-ring)"
          strokeWidth={STROKE}
          strokeDasharray={CIRC}
          initial={{ strokeDashoffset: reduce ? end : CIRC }}
          animate={run ? { strokeDashoffset: end } : undefined}
          transition={{ duration: 0.9, delay: 0.3, ease: EASE }}
        />
      </svg>
      <div className="absolute inset-0 grid place-content-center text-center" aria-hidden>
        <div className="font-display text-[24px] leading-none text-[#F4F2EE] sm:text-[30px]">
          <Num run={run} to={20} delay={0.3} format={pct} />
        </div>
        <div className="mt-[5px] font-mono text-[8.5px] tracking-[0.12em] text-[#8C8880] uppercase">With plan</div>
      </div>
    </div>
  )
}

function Bar({ label, value, tone, run, shrink }: { label: string; value: ReactNode; tone: string; run: boolean; shrink?: boolean }) {
  const reduce = useReducedMotion()
  return (
    <div className="flex flex-col gap-[7.5px]">
      <div className="flex items-baseline justify-between gap-3">
        <Label>{label}</Label>
        {value}
      </div>
      <div className="relative h-[7.5px] overflow-hidden rounded-full bg-[#24221F]">
        <motion.div
          className="absolute inset-0 origin-left rounded-full"
          style={{ background: tone }}
          initial={shrink ? { scaleX: reduce ? SHRINK : 1 } : false}
          animate={shrink && run ? { scaleX: SHRINK } : undefined}
          transition={{ duration: 0.7, delay: 0.35, ease: EASE }}
        />
      </div>
    </div>
  )
}

const STATS = [
  { k: 'You pay', to: 4944, f: usd, c: 'text-[#F4F2EE]' },
  { k: 'Pays back up to', to: 10596, f: usd, c: 'text-[#E3C79A]' },
  { k: 'Upside kept', to: 82, f: pct, c: 'text-[#8FBF8A]' },
] as const

function PlanCard() {
  const ref = useRef<HTMLDivElement>(null)
  const run = useInView(ref, VIEWPORT)
  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: 24 }}
      animate={run ? { opacity: 1, y: 0 } : undefined}
      transition={{ duration: 0.8, ease: EASE }}
      className="overflow-hidden rounded-[14px] border border-[#D9D4CB] px-5 py-6 shadow-[inset_0_0_0_1px_#2A2724] sm:px-[27px] sm:py-[23px]"
      style={{ background: 'radial-gradient(55% 140% at 82% 50%, rgba(122,82,48,0.22), rgba(122,82,48,0) 100%), #161514' }}
    >
      <div className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-6 gap-y-6 md:grid-cols-[auto_auto_minmax(0,1fr)] md:gap-x-[34px] xl:grid-cols-[auto_auto_minmax(0,1fr)_auto]">
        <Gauge run={run} />

        <div className="min-w-0">
          <Label>Covered</Label>
          <div className="mt-[7.5px] flex items-baseline gap-[9.5px] font-display text-[30px] leading-none whitespace-nowrap text-[#E3C79A] sm:text-[34px]">
            <span>0%</span>
            <ArrowRightIcon aria-hidden className="size-[22px] self-center text-[#E3C79A]/80" />
            <Num run={run} to={20} delay={0.3} format={pct} />
          </div>
          <Label className="mt-[11.5px]">With 1 protection</Label>
        </div>

        <div className="col-span-2 min-w-0 space-y-[15px] md:order-last md:col-span-3 xl:order-none xl:col-span-1">
          <Bar
            label="Bad case unprotected"
            tone="#D9775C"
            run={run}
            value={<span className="font-mono text-[12px] text-[#D9775C] tabular-nums">{loss(BAD_BASE)}</span>}
          />
          <Bar
            label="Bad case protected"
            tone="#E3C79A"
            run={run}
            shrink
            value={<Num run={run} from={BAD_BASE} to={BAD_AFTER} delay={0.35} duration={0.7} format={loss} className="font-mono text-[12px] text-[#E3C79A]" />}
          />
        </div>

        <div className="col-span-2 grid grid-cols-3 items-end gap-4 md:col-span-1 md:gap-[30px]">
          {STATS.map((s, i) => (
            <div key={s.k} className="flex min-w-0 flex-col">
              <Label className="sm:whitespace-nowrap">{s.k}</Label>
              <div className={cn('mt-[7.5px] font-display text-[24px] leading-none whitespace-nowrap sm:text-[30.5px]', s.c)}>
                <Num run={run} to={s.to} delay={0.4 + i * 0.06} format={s.f} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </motion.div>
  )
}

function Cap({ children }: { children: ReactNode }) {
  return <p className="font-mono text-[11px] leading-[1.35] tracking-[1px] text-[#8A6A3E] uppercase">{children}</p>
}

const CAPS = ['1 · We find what hurts your holdings, biggest first', '2 · One ticket, signed in your wallet'] as const

const PROOF = [
  { t: 'You sign every move', src: '/assets/venues/phantom.webp' },
  { t: 'Settles on Solana', src: '/assets/venues/jup.webp' },
] as const

export function Insurance() {
  const { ref, play } = usePlaying<HTMLElement>()
  /** null until a table row is clicked: the ticket then shows the default option with its entrance timing. */
  const [pick, setPick] = useState<number | null>(null)
  const shots = [
    <ProtectOptions key="options" pick={pick ?? DEFAULT_PICK} picked={pick !== null} onPick={setPick} />,
    <HedgeTicket key="ticket" pick={pick ?? DEFAULT_PICK} picked={pick !== null} />,
  ]
  return (
    <section
      ref={ref}
      id="hedge"
      aria-label="Insurance for your whole portfolio"
      className={cn(
        'scroll-mt-20 bg-[#F2F1EE] px-4 pt-[clamp(56px,5vw,72px)] pb-12 sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))]',
        !play && 'lp-paused',
      )}
    >
      <div className="flex flex-col gap-5">
        <motion.p
          initial={{ opacity: 0, y: 10 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={VIEWPORT}
          transition={{ duration: 0.6, ease: EASE }}
          className="font-mono text-[11px] leading-[1.3] tracking-[1.2px] text-[#7A5230] uppercase"
        >
          04 · Insurance
        </motion.p>
        <TextReveal
          text="Insurance for your whole portfolio."
          className="lp-serif -mb-[0.12em] text-[clamp(42px,5vw,72px)] leading-none text-[#121212]"
        />
        <motion.p
          initial={{ opacity: 0, y: 12 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={VIEWPORT}
          transition={{ duration: 0.8, ease: EASE, delay: 0.2 }}
          className="max-w-[1054px] text-[16px] leading-[1.35] text-[#6B6862] sm:text-[18px] sm:leading-[1.22]"
        >
          We find what could hurt your holdings, build the cover from Polymarket, Kalshi and Phoenix, and you sign once on Solana.
        </motion.p>
      </div>

      <div className="mt-8 flex flex-col gap-6 sm:mt-10">
        <div className="flex flex-col gap-3">
          <Cap>
            Your bad case, before and after · <span className="whitespace-nowrap">{`${loss(BAD_BASE)} → ${loss(BAD_AFTER)}`}</span>
          </Cap>
          <PlanCard />
        </div>

        <div className="grid grid-cols-1 items-stretch gap-7 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:gap-6">
          {CAPS.map((cap, i) => (
            <motion.figure
              key={cap}
              initial={{ opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={VIEWPORT}
              transition={{ duration: 0.7, ease: EASE, delay: 0.45 + i * 0.12 }}
              className="m-0 flex min-w-0 flex-col gap-3 [&>*:last-child]:flex-1"
            >
              <figcaption>
                <Cap>{cap}</Cap>
              </figcaption>
              {shots[i]}
            </motion.figure>
          ))}
        </div>
      </div>

      <ul className="mt-7 flex flex-wrap items-center gap-x-14 gap-y-4">
        {PROOF.map((p) => (
          <li key={p.t} className="flex items-center gap-2.5">
            <img src={p.src} alt="" width={22} height={22} loading="lazy" decoding="async" className="size-[22px] rounded-full" />
            <span className="text-[14px] leading-[1.2] text-[#4A4743]">{p.t}</span>
          </li>
        ))}
        <li className="flex items-center gap-2.5">
          <HandPalmIcon aria-hidden className="size-5 text-[#7A5230]" />
          <span className="text-[14px] leading-[1.2] text-[#4A4743]">We say when it isn’t worth it</span>
        </li>
      </ul>
    </section>
  )
}
