import { useEffect, useRef, useState, type FocusEvent, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import { motion, useInView, useReducedMotion } from 'motion/react'
import { CheckIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { usePlaying } from '../components/inview'
import { CountUp, Eyebrow, Reveal, TextReveal } from '../components/primitives'
import { EASE } from '../components/utils'
import './model.css'

const ONCE = { once: true, amount: 0.4 } as const

/** Weekly-move bars 1999–2026; crash years are tall and coral. */
const CRASH: Record<number, number> = { 2001: 0.68, 2002: 0.68, 2008: 1, 2020: 0.88, 2022: 0.68 }
const YEARS = Array.from({ length: 28 }, (_, i) => {
  const y = 1999 + i
  return { y, h: CRASH[y] ?? (30 + ((i * 37) % 55)) / 160, crash: y in CRASH }
})
const EVENTS: Record<number, string> = { 2001: 'dot-com bust', 2002: 'dot-com bust', 2008: 'financial crisis', 2020: 'Covid', 2022: 'rate shock' }

const HOLDINGS = [
  { sym: 'VWRL', val: '$52.6k', img: 'vwrl' },
  { sym: 'BTC', val: '$20.2k', img: 'btc' },
  { sym: 'NVDA', val: '$11.7k', img: 'nvda' },
  { sym: 'SOL', val: '$6.2k', img: 'sol' },
]

/** Bad weeks the model missed in each crash: a simple model = 100, ours (measured: 30–36% fewer). */
const CRASHES = [
  { y: '2020', ours: 66 },
  { y: '2022', ours: 64 },
]

/** 100 test weeks; the 5 where losses went past the bad case. */
const MISSES = new Set([12, 31, 47, 66, 88])
const WEEK_COLS = 25
const WEEK_ROWS = 4
/** The week grid's ambient wave starts once its entrance (misses land at ~1.55s) is done. */
const WAVE_START = 1.8
/** Seconds the timeline light takes per rail (model.css runs it over the first 22% of a 7.2s loop). */
const RAIL_STEP = 1.6

function Mono({ children, className, as: Tag = 'p' }: { children: ReactNode; className?: string; as?: 'p' | 'span' }) {
  return <Tag className={cn('block font-mono text-[10px] leading-[1.3] tracking-[0.12em] text-[#8C8880] uppercase', className)}>{children}</Tag>
}

const CARD = 'flex h-[116px] w-full shrink-0 flex-col justify-center gap-2.5 rounded-[12px] border border-[#2A2724] bg-[#171513] px-4 py-3.5 sm:w-[280px]'

function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn(CARD, className)}>{children}</div>
}

/**
 * Hover, tap or arrow keys pick one cell of a `cols` x `rows` strip (no element per cell needs a handler).
 * The index only changes when the pointer crosses into another cell; a touch pick clears itself after a moment.
 */
function useScrub(cols: number, rows = 1) {
  const [at, setAt] = useState<number | null>(null)
  const timer = useRef(0)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const count = cols * rows
  const clamp = (v: number, n: number) => Math.min(n - 1, Math.max(0, v))
  const track = (e: PointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    const c = clamp(Math.floor(((e.clientX - r.left) / r.width) * cols), cols)
    const row = clamp(Math.floor(((e.clientY - r.top) / r.height) * rows), rows)
    setAt(row * cols + c)
    window.clearTimeout(timer.current)
    if (e.pointerType !== 'mouse') timer.current = window.setTimeout(() => setAt(null), 2600)
  }
  const bind = {
    tabIndex: 0,
    onPointerMove: (e: PointerEvent<HTMLElement>) => void (e.pointerType === 'mouse' && track(e)),
    onPointerDown: track,
    onPointerLeave: (e: PointerEvent<HTMLElement>) => void (e.pointerType === 'mouse' && setAt(null)),
    onFocus: (e: FocusEvent<HTMLElement>) => void (e.currentTarget.matches(':focus-visible') && setAt((a) => a ?? 0)),
    onBlur: () => setAt(null),
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      if (e.key === 'Escape') return setAt(null)
      const keys: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, Home: -count, End: count }
      if (rows > 1) Object.assign(keys, { ArrowUp: -cols, ArrowDown: cols })
      const step = keys[e.key]
      if (step === undefined) return
      e.preventDefault()
      setAt((a) => clamp((a ?? 0) + step, count))
    },
  }
  return { at, bind }
}

function History({ run }: { run: boolean }) {
  const reduce = useReducedMotion()
  const { at, bind } = useScrub(YEARS.length)
  const hover = at === null ? null : YEARS[at]
  return (
    <Card>
      <div
        {...bind}
        data-scrub="years"
        role="group"
        aria-label="Weekly market moves, 1999 to 2026. Arrow keys step through the years."
        className="lp-focus flex h-[52px] cursor-crosshair touch-pan-y items-end gap-[3px] rounded-[2px]"
      >
        {YEARS.map(({ y, h, crash }, i) => (
          <motion.span
            key={y}
            aria-hidden
            className={cn(
              'flex-1 origin-bottom rounded-[1.5px] transition-colors duration-200',
              crash ? (at === i ? 'bg-[#F2A48C]' : 'bg-[#D9775C]') : at === i ? 'bg-[#8C7A62]' : 'bg-[#3A332B]',
            )}
            style={{ height: `${Math.round(h * 100)}%` }}
            initial={{ scaleY: reduce ? 1 : 0 }}
            animate={run ? { scaleY: 1 } : undefined}
            transition={{ duration: 0.5, ease: EASE, delay: 0.15 + i * 0.02 + (crash ? 0.15 : 0) }}
          />
        ))}
      </div>
      <div className="flex items-baseline justify-between gap-2">
        <Mono>1999</Mono>
        <Mono className={cn('min-w-0 truncate transition-opacity duration-200', hover?.crash && 'text-[#E58C72]', !hover && 'opacity-0')}>
          <span aria-live="polite">{hover && (EVENTS[hover.y] ? `${hover.y} · ${EVENTS[hover.y]}` : hover.y)}</span>
        </Mono>
        <Mono>2026</Mono>
      </div>
    </Card>
  )
}

function Portfolio({ run }: { run: boolean }) {
  return (
    <Card className="gap-2">
      {[HOLDINGS.slice(0, 2), HOLDINGS.slice(2)].map((row, r) => (
        <div key={r} className="flex gap-2">
          {row.map((h, j) => (
            <motion.span
              key={h.sym}
              className="flex items-center gap-[7px] rounded-full border border-[#2F2B27] bg-[#211E1B] py-[5px] pr-2.5 pl-[5px]"
              initial={{ opacity: 0, scale: 0.92 }}
              animate={run ? { opacity: 1, scale: 1 } : undefined}
              transition={{ duration: 0.4, ease: EASE, delay: 0.2 + (r * 2 + j) * 0.08 }}
            >
              <img src={`/assets/tokens/${h.img}.webp`} alt="" width={18} height={18} loading="lazy" decoding="async" className="size-[18px] rounded-full" />
              <span className="text-[12px] font-semibold text-[#F2EFE9]">{h.sym}</span>
              <span className="font-mono text-[10px] tracking-[0.04em] text-[#8C8880]">{h.val}</span>
            </motion.span>
          ))}
        </div>
      ))}
    </Card>
  )
}

/** Hover (mouse), tap or Enter replays the crash bars; replays closer than the bars' own run are skipped. */
function Crashes({ run }: { run: boolean }) {
  const reduce = useReducedMotion()
  const [take, setTake] = useState(0)
  const last = useRef(0)
  const replay = () => {
    if (!run || performance.now() - last.current < 1400) return
    last.current = performance.now()
    setTake((t) => t + 1)
  }
  /* replays skip the entrance wait */
  const lead = take ? -0.15 : 0
  return (
    <button
      type="button"
      onClick={replay}
      onPointerEnter={(e) => e.pointerType === 'mouse' && replay()}
      aria-label={`Bad weeks missed: ${CRASHES.map((c) => `${c.y}, ${100 - c.ours}% fewer than a simple model`).join('; ')}. Replay`}
      className={cn(CARD, 'lp-focus cursor-pointer gap-2 text-left')}
    >
      <Mono as="span">Bad weeks missed</Mono>
      {CRASHES.map(({ y, ours }, i) => (
        <span key={`${y}-${take}`} aria-hidden className="flex flex-col gap-1">
          {[
            { label: y, w: 100, cls: 'bg-[#4A4238]', note: '' },
            { label: '', w: ours, cls: 'bg-[#E3C79A]', note: `−${100 - ours}%` },
          ].map((b, k) => (
            <span key={k} className="flex items-center gap-2">
              <span className="w-[30px] font-mono text-[10px] tracking-[0.04em] text-[#8C8880]">{b.label}</span>
              <motion.span
                className={cn('block h-[7px] origin-left rounded-[3px]', b.cls)}
                style={{ width: b.w * 1.7 }}
                initial={{ scaleX: reduce ? 1 : 0 }}
                animate={run ? { scaleX: 1 } : undefined}
                transition={{ duration: 0.7, ease: EASE, delay: lead + 0.2 + i * 0.15 + k * 0.25 }}
              />
              {b.note && (
                <motion.span
                  className="font-mono text-[10px] tracking-[0.04em] text-[#E3C79A]"
                  initial={{ opacity: reduce ? 1 : 0 }}
                  animate={run ? { opacity: 1 } : undefined}
                  transition={{ duration: 0.3, delay: lead + 0.85 + i * 0.15 }}
                >
                  {b.note}
                </motion.span>
              )}
            </span>
          ))}
        </span>
      ))}
    </button>
  )
}

/**
 * 100 test weeks. After the entrance one soft band sweeps across the grid (a single compositor layer, not 100) and
 * the misses pulse; hover, tap or arrow keys name the week.
 */
function WeekGrid({ run, reduce }: { run: boolean; reduce: boolean | null }) {
  const { at, bind } = useScrub(WEEK_COLS, WEEK_ROWS)
  const col = at === null ? 0 : at % WEEK_COLS
  const row = at === null ? 0 : Math.floor(at / WEEK_COLS)
  /* the tip slides from left-aligned to right-aligned across the grid, so it never leaves the card */
  const x = (col + 0.5) / WEEK_COLS
  return (
    <div className="relative">
      <div
        {...bind}
        data-scrub="weeks"
        role="group"
        aria-label="100 test weeks; 5 losses went past the bad case. Arrow keys step through the weeks."
        className="lp-focus relative grid cursor-crosshair touch-pan-y grid-cols-[repeat(25,minmax(0,1fr))] gap-[3px] rounded-[2px]"
      >
        {Array.from({ length: WEEK_COLS * WEEK_ROWS }, (_, i) => {
          const miss = MISSES.has(i)
          const c = i % WEEK_COLS
          const r = Math.floor(i / WEEK_COLS)
          return (
            <span
              key={i}
              aria-hidden
              className={cn(
                'h-[7px] rounded-[1.5px] transition-opacity duration-[250ms]',
                miss ? 'bg-[#D9775C]' : 'bg-[#C69A5B8C]',
                run || reduce ? 'opacity-100' : 'opacity-[0.12]',
                run && miss && 'md-miss',
                at === i && 'md-cell-on',
              )}
              style={{
                transitionDelay: run && !reduce ? `${miss ? 1.3 : 0.2 + c * 0.025 + r * 0.05}s` : undefined,
                animationDelay: miss ? `${(WAVE_START + r * 0.7 + c * 0.04).toFixed(2)}s` : undefined,
              }}
            />
          )
        })}
        {run && (
          <span aria-hidden className="md-sweep" style={{ animationDelay: `${WAVE_START}s` }}>
            <span />
          </span>
        )}
      </div>
      <span
        aria-live="polite"
        className={cn(
          'pointer-events-none absolute bottom-full z-10 mb-1.5 rounded-[5px] border border-[#3A3229] bg-[#0F0E0D] px-1.5 py-[3px] font-mono text-[9px] leading-none tracking-[0.06em] whitespace-nowrap uppercase shadow-[0_4px_12px_rgba(0,0,0,0.4)] transition-opacity duration-150',
          at === null ? 'opacity-0' : 'opacity-100',
          at !== null && MISSES.has(at) ? 'text-[#E58C72]' : 'text-[#C9AE84]',
        )}
        style={{ left: `${x * 100}%`, transform: `translate(${-x * 100}%, ${row * 10}px)` }}
      >
        {at !== null && `Week ${at + 1} · ${MISSES.has(at) ? 'loss went past the bad case' : 'inside the bad case'}`}
      </span>
    </div>
  )
}

function Scorecard({ run }: { run: boolean }) {
  const reduce = useReducedMotion()
  return (
    <Card>
      <div className="flex items-end justify-between gap-3">
        <p className="flex items-end gap-1">
          <span className="lp-serif text-[34px] leading-[0.9] text-[#E3C79A]"><CountUp from={50} to={95} duration={1.1} /></span>
          <span className="lp-serif text-[18px] leading-none text-[#8C8880]">/ 100</span>
        </p>
        <span className="flex items-center gap-1.5 rounded-full border border-[#8FBF8A40] bg-[#8FBF8A1F] px-2 py-1 font-mono text-[9px] tracking-[0.08em] whitespace-nowrap text-[#8FBF8A]">
          <CheckIcon className="size-[11px]" weight="bold" /> 16/16 PASSED
        </span>
      </div>
      <WeekGrid run={run} reduce={reduce} />
    </Card>
  )
}

const STEPS = [
  {
    n: '01',
    title: 'We taught it history',
    body: '27 years of markets and 73,635 finished prediction markets. It knows what a crash looks like.',
    Visual: History,
  },
  {
    n: '02',
    title: 'It meets your portfolio',
    body: 'It reads what you own and finds the events that move it.',
    Visual: Portfolio,
  },
  {
    n: '03',
    title: 'It got better at crashes',
    body: 'Tested on Covid and the 2022 sell-off. It missed a third fewer bad weeks than a simple model.',
    Visual: Crashes,
  },
  {
    n: '04',
    title: 'Right 95 weeks out of 100',
    body: 'Checked on 8,510 real weeks it never saw. Losses stayed inside our bad case 95 times in 100.',
    Visual: Scorecard,
  },
]

function Step({ step, index, last }: { step: (typeof STEPS)[number]; index: number; last: boolean }) {
  const ref = useRef<HTMLLIElement>(null)
  const run = useInView(ref, ONCE)
  const reduce = useReducedMotion()
  const { Visual } = step
  return (
    <li ref={ref} className="flex gap-5 sm:gap-7">
      <div aria-hidden className="flex w-7 shrink-0 flex-col items-center">
        <motion.span
          className={cn('mt-[1px] size-3 shrink-0 rounded-full border-[1.5px] border-[#C69A5B]', last ? 'bg-[#E3C79A]' : 'bg-[#121110]')}
          initial={{ scale: reduce ? 1 : 0.4, opacity: reduce ? 1 : 0 }}
          animate={run ? { scale: 1, opacity: 1 } : undefined}
          transition={{ duration: 0.4, ease: EASE }}
        />
        {!last && (
          <motion.span
            className="relative w-px flex-1 origin-top overflow-hidden bg-[#3A3229]"
            initial={{ scaleY: reduce ? 1 : 0 }}
            animate={run ? { scaleY: 1 } : undefined}
            transition={{ duration: 0.8, ease: EASE, delay: 0.3 }}
          >
            {/* a light that runs down the timeline, one rail after the other */}
            {run && <span className="md-rail-light" style={{ animationDelay: `${1.2 + index * RAIL_STEP}s` }} />}
          </motion.span>
        )}
      </div>
      <motion.div
        className={cn('flex min-w-0 flex-1 flex-col gap-5 sm:flex-row sm:items-start sm:gap-8', !last && 'pb-11')}
        initial={{ opacity: 0, y: reduce ? 0 : 14 }}
        animate={run ? { opacity: 1, y: 0 } : undefined}
        transition={{ duration: 0.6, ease: EASE }}
      >
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <Mono className="text-[#C69A5B]">{step.n}</Mono>
          <h3 className="lp-serif text-[26px] leading-[1.05] text-[#F7F3EC] sm:text-[28px]">{step.title}</h3>
          <p className="text-[15px] leading-[1.5] text-[#A9A49B]">{step.body}</p>
        </div>
        <Visual run={run} />
      </motion.div>
    </li>
  )
}

/** 02 · How we see ahead (Pen A7337): how the forecasting model was built, trained and tested. */
export function Model() {
  const { ref, play } = usePlaying<HTMLElement>()
  return (
    <section
      ref={ref}
      id="model"
      aria-label="We predict your portfolio’s future"
      className={cn('scroll-mt-20 bg-[#121110] leading-[normal]', !play && 'lp-paused')}
    >
      <div className="mx-auto grid max-w-[1440px] gap-12 px-4 pt-[clamp(72px,7.8vw,112px)] pb-[clamp(64px,7.2vw,104px)] sm:px-10 xl:grid-cols-[500px_minmax(0,1fr)] xl:gap-[72px] xl:px-16">
        <div className="flex flex-col gap-10">
          <div className="flex flex-col gap-[18px]">
            <Eyebrow className="tracking-[0.11em] text-[#E3C79A]">02 · How we see ahead</Eyebrow>
            <TextReveal
              as="h2"
              text={'We predict your\nportfolio’s future.'}
              className="lp-serif text-[44px] leading-none text-[#F7F3EC] sm:text-[clamp(52px,5vw,64px)]"
            />
            <Reveal delay={0.2} y={12}>
              <p className="text-[17px] leading-[1.4] text-[#A9A49B] sm:text-[18px]">A weather forecast for your money.</p>
            </Reveal>
          </div>
          <Reveal delay={0.15} y={24}>
            <figure className="relative m-0 max-w-[520px] overflow-hidden rounded-[16px] border border-[#3A3229] xl:max-w-none">
              <img
                src="/assets/landing/model/astronomer-500.webp"
                srcSet="/assets/landing/model/astronomer-500.webp 500w, /assets/landing/model/astronomer-768.webp 768w"
                sizes="(min-width: 640px) 520px, 100vw"
                alt="An astronomer holding an astrolabe"
                width={500}
                height={440}
                loading="lazy"
                decoding="async"
                className="md-drift aspect-[500/440] w-full object-cover"
              />
              <figcaption className="absolute inset-x-0 bottom-0 flex flex-col gap-2.5 bg-gradient-to-t from-[#121110F2] via-[#121110B0] to-transparent px-7 pt-24 pb-7">
                <p className="lp-serif text-[22px] leading-[1.15] text-[#F7F3EC] sm:text-[26px]">“Nobody knows the future. You can know the odds.”</p>
                <Mono className="text-[#E3C79A]">The Sidereon model</Mono>
              </figcaption>
            </figure>
          </Reveal>
        </div>

        <ol className="m-0 flex list-none flex-col p-0 xl:pt-6">
          {STEPS.map((s, i) => (
            <Step key={s.n} step={s} index={i} last={i === STEPS.length - 1} />
          ))}
        </ol>
      </div>
    </section>
  )
}
