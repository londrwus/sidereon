import { useEffect, useId, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from 'react'
import { animate, motion, useInView, useReducedMotion } from 'motion/react'
import { ArrowRightIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { usePlaying } from '../components/inview'
import { Reveal } from '../components/primitives'
import { cn } from '@/lib/utils'
import { EASE, scrollToId } from '../components/utils'
import './future.css'
import { MARK } from '../data'

type Holding = 'vwrl' | 'btc' | 'nvda' | 'tsla' | 'sol'

const ROWS: { title: string; odds: number; by: string; thumb: string; loss: number; bar: number; hits: Holding[] }[] = [
  { title: 'Recession by 2027', odds: 30, by: 'BY DEC 31', thumb: 'politics', loss: 5600, bar: 213, hits: ['vwrl', 'btc'] },
  { title: 'AI bubble bursts', odds: 23, by: 'BY MAR 1', thumb: 'tech', loss: 4000, bar: 152, hits: ['nvda', 'tsla'] },
  { title: 'Bitcoin below $45k', odds: 56, by: 'BY DEC 31', thumb: 'crypto', loss: 2200, bar: 84, hits: ['btc', 'sol'] },
  { title: 'Oil above $100 by spring', odds: 27, by: 'BY APR 30', thumb: 'economy', loss: 1500, bar: 56, hits: ['vwrl'] },
]

/**
 * Demo model behind the card: a market-only floor plus each switched-on event's share, scaled so all four at their
 * listed odds land exactly on the designed numbers (most likely −$3,140, bad case −$20,564).
 */
const MOST_LIKELY = 3140
const BAD_CASE = 20564
const FLOOR = { ml: 620, bad: 9800 }
const expected = (odds: number, i: number) => (odds / 100) * ROWS[i].loss
const tail = (odds: number, i: number) => ROWS[i].loss * (0.4 + odds / 100)
const sumOn = (f: (odds: number, i: number) => number, odds: number[], on: boolean[]) =>
  odds.reduce((n, o, i) => (on[i] ? n + f(o, i) : n), 0)
const BASE_ODDS = ROWS.map((r) => r.odds)
const ALL_ON = ROWS.map(() => true)
const ML_K = (MOST_LIKELY - FLOOR.ml) / sumOn(expected, BASE_ODDS, ALL_ON)
const BAD_K = (BAD_CASE - FLOOR.bad) / sumOn(tail, BASE_ODDS, ALL_ON)

/** Live odds drift at most this many points from the listed ones. */
const NUDGE_MAX = 2

/* Pen cone paths (viewBox 900x220, drawn at 514x224 from -150,-46), pre-mapped into the 344x200 frame. */
const CONE = {
  band95:
    'M38.5 76.2 49.3 60.8 60.2 55.2 71 51.2 81.9 48.1 92.7 45.4 103.6 43.2 114.4 41.3 125.3 39.5 136.1 37.9 147 36.6 157.8 35.3 168.7 34.1 179.5 33.1 190.4 32.2 201.2 31.3 212.1 30.5 222.9 29.8 233.8 29 244.6 28.4 255.5 27.9 266.3 27.4 277.2 26.9 288 26.5 298.9 26.1 309.7 25.7 320.6 25.4 331.4 25.1 342.3 24.8 353.1 24.6 364 24.4 364 185.7 353.1 183.3 342.3 180.7 331.4 178.2 320.6 175.7 309.7 173 298.9 170.5 288 167.8 277.2 165.2 266.3 162.4 255.5 159.7 244.6 156.9 233.8 154.2 222.9 151.3 212.1 148.4 201.2 145.4 190.4 142.5 179.5 139.4 168.7 136.3 157.8 133.1 147 129.7 136.1 126.4 125.3 122.8 114.4 119.1 103.6 115.4 92.7 111.3 81.9 107 71 102.2 60.2 96.9 49.3 90.2Z',
  band50:
    'M38.5 76.2 49.3 70.6 60.2 69.1 71 68.1 81.9 67.6 92.7 67.3 103.6 67.1 114.4 67.1 125.3 67.1 136.1 67.3 147 67.4 157.8 67.7 168.7 68 179.5 68.3 190.4 68.7 201.2 69.2 212.1 69.6 222.9 70.1 233.8 70.6 244.6 71.1 255.5 71.6 266.3 72.2 277.2 72.7 288 73.3 298.9 73.9 309.7 74.6 320.6 75.2 331.4 75.9 342.3 76.5 353.1 77.2 364 77.9 364 143.4 353.1 141.5 342.3 139.8 331.4 138 320.6 136.2 309.7 134.3 298.9 132.5 288 130.7 277.2 128.8 266.3 127 255.5 125.1 244.6 123.2 233.8 121.3 222.9 119.4 212.1 117.4 201.2 115.5 190.4 113.4 179.5 111.5 168.7 109.5 157.8 107.3 147 105.3 136.1 103.2 125.3 100.9 114.4 98.7 103.6 96.4 92.7 94 81.9 91.6 71 88.8 60.2 86 49.3 82.5Z',
  bad: 'M38.5 76.2 49.3 90.2 60.2 96.9 71 102.2 81.9 107 92.7 111.3 103.6 115.4 114.4 119.1 125.3 122.8 136.1 126.4 147 129.7 157.8 133.1 168.7 136.3 179.5 139.4 190.4 142.5 201.2 145.4 212.1 148.4 222.9 151.3 233.8 154.2 244.6 156.9 255.5 159.7 266.3 162.4 277.2 165.2 288 167.8 298.9 170.5 309.7 173 320.6 175.7 331.4 178.2 342.3 180.7 353.1 183.3 364 185.7',
  good: 'M38.5 76.2 49.3 60.8 60.2 55.2 71 51.2 81.9 48.1 92.7 45.4 103.6 43.2 114.4 41.3 125.3 39.5 136.1 37.9 147 36.6 157.8 35.3 168.7 34.1 179.5 33.1 190.4 32.2 201.2 31.3 212.1 30.5 222.9 29.8 233.8 29 244.6 28.4 255.5 27.9 266.3 27.4 277.2 26.9 288 26.5 298.9 26.1 309.7 25.7 320.6 25.4 331.4 25.1 342.3 24.8 353.1 24.6 364 24.4',
  median:
    'M38.5 76.2 49.3 77.3 60.2 78.4 71 79.5 81.9 80.7 92.7 81.8 103.6 83 114.4 84.1 125.3 85.2 136.1 86.4 147 87.5 157.8 88.6 168.7 89.7 179.5 90.8 190.4 92 201.2 93.1 212.1 94.3 222.9 95.4 233.8 96.5 244.6 97.7 255.5 98.8 266.3 99.9 277.2 101 288 102.1 298.9 103.3 309.7 104.4 320.6 105.5 331.4 106.7 342.3 107.8 353.1 109 364 110.1',
  past: 'M-4.4 87 -0.1 88.8 4.2 86.6 8.5 85.2 12.8 82.6 17.1 82.8 21.3 80.7 25.6 78.4 29.9 77.3 34.2 75.7 38.5 76.3',
}

/** Today's point on the cone: the downside stretches from here with the bad case, the upside stays put. */
const TODAY = { x: 38.47, y: 76.18 }

// Timeline (s): rows 0-0.8, bars 0.25-1.05, card 1.0, past line 1.2, cone 1.55, bad-case count 2.1, settled 3.3.
const T = { row: 0.1, bar: 0.25, card: 1.0, past: 1.2, cone: 1.55, count: 2.1, settled: 3.3 }

const usdNeg = (v: number) => `−$${Math.round(v).toLocaleString('en-US')}`

type Odds = { v: number; up: boolean; n: number }

function Logo({ name, size, className, style }: { name: string; size: number; className?: string; style?: CSSProperties }) {
  return (
    <img
      src={MARK(name)}
      alt=""
      width={size}
      height={size}
      loading="lazy"
      decoding="async"
      draggable={false}
      className={`box-border shrink-0 rounded-full border-[1.5px] border-[#121110] bg-white object-cover ${className ?? ''}`}
      style={{ width: size, height: size, ...style }}
    />
  )
}

/** One coming event. The whole row is a toggle: switched off, it leaves "All of it together" and the card re-adds. */
function EventRow({
  row,
  i,
  seen,
  settled,
  odds,
  on,
  dim,
  hintId,
  onToggle,
  onHover,
}: {
  row: (typeof ROWS)[number]
  i: number
  seen: boolean
  settled: boolean
  odds: Odds
  on: boolean
  dim: boolean
  hintId: string
  onToggle: () => void
  onHover: (hot: boolean) => void
}) {
  return (
    <motion.li
      initial={{ opacity: 0, y: 8 }}
      animate={seen ? { opacity: 1, y: 0 } : undefined}
      transition={{ duration: 0.5, ease: EASE, delay: i * T.row }}
      className="border-t border-[#2a272480]"
    >
      <button
        type="button"
        aria-pressed={on}
        aria-describedby={hintId}
        onClick={onToggle}
        onPointerEnter={(e) => e.pointerType === 'mouse' && onHover(true)}
        onPointerLeave={(e) => e.pointerType === 'mouse' && onHover(false)}
        className="lp-focus group relative grid w-full cursor-pointer grid-cols-[56px_minmax(0,1fr)] items-center gap-x-4 gap-y-3 rounded-lg pt-[15px] pb-4 text-left transition-opacity duration-300 lg:flex lg:gap-5"
        style={{ opacity: on ? (dim ? 0.45 : 1) : dim ? 0.25 : 0.4 }}
      >
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-1 -right-3 -left-3 rounded-xl bg-white/[0.035] opacity-0 transition-opacity duration-200 [@media(hover:hover)]:group-hover:opacity-100"
        />
        <img
          src={`/assets/landing/future/${row.thumb}.webp`}
          alt=""
          width={76}
          height={76}
          loading="lazy"
          decoding="async"
          draggable={false}
          className="relative row-span-2 size-14 self-start rounded-[10px] border border-white/8 object-cover lg:size-[76px] lg:self-center"
        />
        <span className="relative flex min-w-0 flex-col gap-1.5 lg:w-[230px] lg:shrink-0">
          <span className="text-[16px] leading-[1.2] font-medium text-[#f4f2ee]">{row.title}</span>
          <span className="flex items-end gap-2.5">
            <motion.span
              key={odds.n}
              initial={odds.n && settled ? { opacity: 0.2, y: odds.up ? 8 : -8 } : false}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.5, ease: EASE }}
              className="lp-serif inline-block text-[30px] leading-none text-[#e3c79a]"
            >
              {odds.v}%
            </motion.span>
            <span className="font-mono text-[10px] leading-[1.3] tracking-[0.08em] text-[#8c8880]">{row.by}</span>
          </span>
        </span>
        <span className="relative flex min-w-0 flex-wrap items-center gap-x-3.5 gap-y-2 lg:flex-1 lg:flex-nowrap">
          <motion.span
            aria-hidden
            initial={{ scaleX: 0 }}
            animate={seen ? { scaleX: on ? 1 : 0.05 } : undefined}
            transition={{ duration: settled ? 0.45 : 0.5, ease: EASE, delay: settled ? 0 : T.bar + i * T.row }}
            className="block h-3 w-[calc(var(--w)*0.6px)] shrink-0 origin-left rounded-[3px] bg-[#d9775c] lg:h-3.5 lg:w-[calc(var(--w)*1px)]"
            style={{ '--w': row.bar } as CSSProperties}
          />
          <span
            className={`lp-serif text-[24px] leading-none whitespace-nowrap text-[#d9775c] decoration-1 lg:text-[26px] ${on ? '' : 'line-through'}`}
          >
            <span className="sr-only">If it happens, to you: </span>
            {usdNeg(row.loss)}
          </span>
          <span className="flex items-center gap-1.5">
            <span className="flex">
              {row.hits.map((h, k) => (
                <Logo key={h} name={h} size={26} style={k ? { marginLeft: -7 } : undefined} />
              ))}
            </span>
            <span className="font-mono text-[12px] leading-[1.3] whitespace-nowrap text-[#8c8880]">
              your {row.hits.map((h) => h.toUpperCase()).join(' + ')}
            </span>
          </span>
        </span>
      </button>
    </motion.li>
  )
}

/**
 * The cone is drawn twice, clipped above and below today's level. The lower copy scales from today's point with the
 * bad case, so switching events off pulls the downside in (a transform only) while the upside stays exactly as drawn.
 */
function Cone({ seen, reduce, play, depth }: { seen: boolean; reduce: boolean; play: boolean; depth: number }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const draw = (delay: number, duration: number) => ({
    initial: { pathLength: reduce ? 1 : 0 },
    animate: seen ? { pathLength: 1 } : undefined,
    transition: { duration: reduce ? 0 : duration, ease: EASE, delay: reduce ? 0 : delay },
  })
  const fade = (delay: number) => ({
    initial: { opacity: reduce ? 1 : 0 },
    animate: seen ? { opacity: 1 } : undefined,
    transition: { duration: reduce ? 0 : 0.8, ease: EASE, delay: reduce ? 0 : delay },
  })
  const shapes: ReactNode = (
    <>
      <motion.path d={CONE.band95} fill="#C69A5B1C" {...fade(T.cone)} />
      <motion.path d={CONE.band50} fill="#C69A5B33" {...fade(T.cone + 0.1)} />
      <motion.path d={CONE.bad} stroke="#D9775C" strokeWidth={1.5} {...draw(T.cone, 0.9)} />
      <motion.path d={CONE.good} stroke="#8FBF8A80" strokeWidth={1} {...draw(T.cone, 0.9)} />
      <motion.path d={CONE.median} stroke="#E3C79A" strokeWidth={1.5} {...draw(T.cone, 0.9)} />
    </>
  )
  return (
    <div className="relative" aria-hidden>
      <svg viewBox="0 0 344 200" className="block aspect-[344/200] w-full overflow-hidden" fill="none">
        <defs>
          <clipPath id={`${id}u`}>
            <rect x={-10} y={-10} width={380} height={TODAY.y + 10} />
          </clipPath>
          <clipPath id={`${id}d`}>
            <rect x={-10} y={TODAY.y} width={380} height={220} />
          </clipPath>
        </defs>
        <g clipPath={`url(#${id}u)`}>{shapes}</g>
        <g clipPath={`url(#${id}d)`}>
          <motion.g
            initial={false}
            animate={{ scaleY: depth }}
            transition={{ duration: reduce ? 0 : 0.7, ease: EASE }}
            style={{ originX: '0px', originY: `${TODAY.y}px`, transformBox: 'view-box' }}
          >
            {shapes}
          </motion.g>
        </g>
        <motion.path d={CONE.past} stroke="#E3C79A" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" {...draw(T.past, 0.45)} />
        <motion.circle cx={TODAY.x} cy={TODAY.y} r={5} fill="#E3C79A" stroke="#161514" strokeWidth={2} {...fade(T.cone - 0.05)} />
      </svg>
      {/* the today ring is an HTML span over the SVG (percent of the 344x200 viewBox), so its loop stays on the
          compositor instead of repainting the chart */}
      <span
        className={cn('fu-ring', play && seen && 'fu-ring-on')}
        style={{
          left: `${(TODAY.x / 344) * 100}%`,
          top: `${(TODAY.y / 200) * 100}%`,
          width: `${(10 / 344) * 100}%`,
          margin: `-${(5 / 344) * 100}% 0 0 -${(5 / 344) * 100}%`,
          animationDelay: `${T.cone + 0.9}s`,
        }}
      />
      <span className="absolute bottom-px left-[6.53%] font-mono text-[10px] leading-[1.3] text-[#e3c79a]">TODAY</span>
      <span className="absolute right-[3.5%] bottom-px font-mono text-[10px] leading-[1.3] text-[#8c8880]">90 DAYS</span>
    </div>
  )
}

/**
 * A dollar loss that tweens to every new value (text written straight to the node, no re-render per frame).
 * `intro` counts it up from $0 the first time the card shows.
 */
function Money({ value, seen, reduce, intro, className }: { value: number; seen: boolean; reduce: boolean; intro?: boolean; className: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  const [first] = useState(() => (intro && !reduce ? 0 : value))
  const shown = useRef(first)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const write = (v: number) => {
      shown.current = v
      el.textContent = usdNeg(v)
    }
    if (reduce) return write(value)
    if (!seen || Math.round(shown.current) === Math.round(value)) return
    const counting = intro && shown.current === 0
    const c = animate(shown.current, value, {
      delay: counting ? T.count : 0,
      duration: counting ? 1.1 : 0.7,
      ease: EASE,
      onUpdate: write,
    })
    return () => c.stop()
  }, [value, seen, reduce, intro])
  return (
    <dd className={className}>
      <span ref={ref} aria-hidden>
        {usdNeg(first)}
      </span>
      <span className="sr-only">{usdNeg(value)}</span>
    </dd>
  )
}

function ConeCard({
  seen,
  reduce,
  play,
  ml,
  bad,
  count,
}: {
  seen: boolean
  reduce: boolean
  play: boolean
  ml: number
  bad: number
  count: number
}) {
  const protect = (e: MouseEvent<HTMLAnchorElement>) => {
    if (!document.getElementById('hedge')) return
    e.preventDefault()
    scrollToId('hedge')
  }
  const label = count === ROWS.length ? 'ALL OF IT TOGETHER' : count ? `${count} OF ${ROWS.length} EVENTS` : 'NO EVENTS, MARKET ONLY'
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={seen ? { opacity: 1 } : undefined}
      transition={{ duration: 0.6, ease: EASE, delay: T.card }}
      className="flex w-full flex-col gap-5 rounded-2xl border border-[#2a2724] bg-[#161514e6] p-5 sm:p-7 xl:w-[400px] xl:shrink-0"
    >
      <p className="font-mono text-[10px] leading-[1.3] tracking-[0.1em] text-[#8c8880]" aria-live="polite">
        {label} · NEXT 90 DAYS
      </p>
      <Cone seen={seen} reduce={reduce} play={play} depth={bad / BAD_CASE} />
      <dl className="flex flex-col gap-3.5">
        <div className="flex items-end justify-between gap-4">
          <dt className="font-mono text-[10px] leading-[1.3] tracking-[0.1em] text-[#8c8880]">MOST LIKELY</dt>
          <Money value={ml} seen={seen} reduce={reduce} className="lp-serif text-[28px] leading-none text-[#d9775c]" />
        </div>
        <div className="flex items-end justify-between gap-4">
          <dt className="font-mono text-[10px] leading-[1.3] tracking-[0.1em] whitespace-nowrap text-[#8c8880]">BAD CASE · 1 IN 20</dt>
          <Money
            value={bad}
            seen={seen}
            reduce={reduce}
            intro
            className="lp-serif text-[40px] leading-none text-[#d9775c] tabular-nums sm:text-[44px]"
          />
        </div>
      </dl>
      <a
        href="#hedge"
        onClick={protect}
        className="lp-focus flex h-11 items-center justify-center gap-2 rounded-lg bg-[#c69a5b] text-[14px] font-semibold text-[#121110] transition-colors duration-150 hover:bg-[#d2a868]"
      >
        <ShieldCheckIcon size={16} />
        See how to protect it
      </a>
    </motion.div>
  )
}

/** Live odds: every few seconds one event moves a point, never more than NUDGE_MAX from its listed odds. */
function useLiveOdds(running: boolean) {
  const [odds, setOdds] = useState<Odds[]>(() => ROWS.map((r) => ({ v: r.odds, up: false, n: 0 })))
  useEffect(() => {
    if (!running) return
    let t = 0
    const next = () => {
      t = window.setTimeout(() => {
        const i = Math.floor(Math.random() * ROWS.length)
        const step = Math.random() < 0.5 ? -1 : 1
        setOdds((prev) =>
          prev.map((o, k) => {
            if (k !== i) return o
            const d = Math.abs(o.v + step - ROWS[k].odds) > NUDGE_MAX ? -step : step
            return { v: o.v + d, up: d > 0, n: o.n + 1 }
          }),
        )
        next()
      }, 2600 + Math.random() * 2600)
    }
    next()
    return () => clearTimeout(t)
  }, [running])
  return odds
}

/** Landing v5 "Future" (Pen UrDJh): coming events in dollars, then the 90-day cone they add up to. */
export function Future() {
  const visualRef = useRef<HTMLDivElement>(null)
  const seen = useInView(visualRef, { once: true, amount: 0.25 })
  const reduce = useReducedMotion() ?? false
  const { ref: playRef, play } = usePlaying<HTMLElement>()
  const hintId = useId()

  const [settled, setSettled] = useState(false)
  useEffect(() => {
    if (!seen) return
    const t = window.setTimeout(() => setSettled(true), reduce ? 0 : T.settled * 1000)
    return () => clearTimeout(t)
  }, [seen, reduce])

  const [on, setOn] = useState(ALL_ON)
  const [hot, setHot] = useState<number | null>(null)
  const odds = useLiveOdds(play && settled)
  const v = odds.map((o) => o.v)
  const ml = FLOOR.ml + ML_K * sumOn(expected, v, on)
  const bad = FLOOR.bad + BAD_K * sumOn(tail, v, on)
  const count = on.filter(Boolean).length

  return (
    <section
      ref={playRef}
      id="future"
      aria-label="What could pull your money down"
      className="relative isolate scroll-mt-20 overflow-hidden bg-[#121110]"
    >
      <img
        src="/assets/landing/future/storm.webp"
        alt=""
        aria-hidden
        width={1600}
        height={900}
        loading="lazy"
        decoding="async"
        draggable={false}
        className="pointer-events-none absolute inset-0 -z-10 size-full object-cover opacity-30"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 -z-10 bg-[linear-gradient(to_top,rgba(18,17,16,0.35)_0%,rgba(18,17,16,0.72)_22%,rgba(18,17,16,0.92)_42%,#121110_62%)]"
      />

      <div className="mx-auto flex max-w-[1440px] flex-col gap-12 px-5 pt-[clamp(72px,7.8vw,112px)] pb-[clamp(72px,9.8vw,141px)] sm:px-10 lg:gap-14 lg:px-16">
        <Reveal y={16} className="flex flex-col gap-[18px]">
          <p className="font-mono text-[11px] leading-[1.3] tracking-[0.11em] text-[#e3c79a]">03 · YOUR PORTFOLIO’S FUTURE</p>
          <h2 className="lp-serif text-[44px] leading-none text-[#f7f3ec] sm:text-[clamp(52px,4.45vw,64px)]">What could pull your money down.</h2>
          <p className="text-[17px] leading-[1.2] text-[#a9a49b] sm:text-[18px]">Coming events, live odds, in your dollars. Most of them point down.</p>
        </Reveal>

        <div ref={visualRef} className="flex flex-col gap-10 xl:flex-row xl:items-center xl:gap-7">
          <div className="min-w-0 flex-1">
            <div className="flex justify-between gap-4 pb-3 font-mono text-[10px] leading-[1.3] tracking-[0.1em] text-[#8c8880]">
              <span>
                COMING UP
                <span id={hintId} className="text-[#6b6862]">
                  {' · '}
                  <span className="[@media(hover:hover)]:hidden">TAP</span>
                  <span className="hidden [@media(hover:hover)]:inline">CLICK</span>
                  {count < ROWS.length ? ' AGAIN TO ADD IT BACK' : ' ONE TO SWITCH IT OFF'}
                </span>
              </span>
              <span className="max-lg:hidden">IF IT HAPPENS, TO YOU</span>
            </div>
            <ul>
              {ROWS.map((row, i) => (
                <EventRow
                  key={row.title}
                  row={row}
                  i={i}
                  seen={seen}
                  settled={settled}
                  odds={odds[i]}
                  on={on[i]}
                  dim={hot !== null && hot !== i}
                  hintId={hintId}
                  onToggle={() => setOn((prev) => prev.map((x, k) => (k === i ? !x : x)))}
                  onHover={(h) => setHot((prev) => (h ? i : prev === i ? null : prev))}
                />
              ))}
            </ul>
          </div>
          <motion.div
            aria-hidden
            initial={{ opacity: 0 }}
            animate={seen ? { opacity: 1 } : undefined}
            transition={{ duration: 0.5, ease: EASE, delay: T.card - 0.1 }}
            className="hidden size-10 shrink-0 items-center justify-center rounded-full border border-[#3a3229] text-[#e3c79a] xl:flex"
          >
            <ArrowRightIcon size={18} />
          </motion.div>
          <ConeCard seen={seen} reduce={reduce} play={play} ml={ml} bad={bad} count={count} />
        </div>

        <div className="flex items-center gap-2 border-t border-[#2a2724] pt-6">
          <span className="flex shrink-0">
            <Logo name="polymarket" size={20} />
            <Logo name="kalshi" size={20} style={{ marginLeft: -5 }} />
          </span>
          <p className="font-mono text-[11px] leading-[1.3] text-[#8c8880]">Live odds · Polymarket + Kalshi · demo portfolio</p>
        </div>
      </div>
    </section>
  )
}
