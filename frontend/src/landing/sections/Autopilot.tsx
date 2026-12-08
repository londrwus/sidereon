import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { AnimatePresence, animate, motion, useInView, useReducedMotion } from 'motion/react'
import {
  ArrowsLeftRightIcon,
  CalendarBlankIcon,
  CheckIcon,
  ClockIcon,
  CpuIcon,
  LightningIcon,
  PenNibIcon,
  ShieldCheckIcon,
  TrendDownIcon,
  TrendUpIcon,
  type Icon,
} from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { Eyebrow, Reveal, TextReveal } from '../components/primitives'
import { usePlaying } from '../components/inview'
import { EASE } from '../components/utils'

/** Sequence (s from in-view): bar fill -> first rule flips gold -> fan reveal + count -> sign sheet -> CTA pulse. */
const T = { bar: 0.15, flip: 1.1, fan: 1.4, sheet: 2.3, rows: 2.5, pulse: 3.3 }

/**
 * Ambient "check" loop, after the intro and only while on screen: every CHECK_MS the demo clock moves on 10 minutes,
 * the watched odds and the run time update and a light sweeps through the fan. Reduced motion stays on the first check.
 */
const FIRST_CHECK_MS = 5600
const CHECK_MS = 5200
const CHECKS = [
  { odds: 41, ms: '8.6' },
  { odds: 42, ms: '8.4' },
  { odds: 42, ms: '9.1' },
  { odds: 43, ms: '8.7' },
  { odds: 42, ms: '8.3' },
  { odds: 41, ms: '8.9' },
]
const LINE = 40

const STEP = 'font-mono text-[10.5px] uppercase tracking-[1px] text-[#E3C79A]'
const MONO10 = 'font-mono text-[10px] uppercase tracking-[1px] text-[#8C8880]'
const FOCUS = 'outline-none focus-visible:ring-2 focus-visible:ring-[#C69A5B] focus-visible:ring-offset-2 focus-visible:ring-offset-[#0E0D0C]'

type Move = { icon: Icon; label: string; value: string; tone: 'gold' | 'green' }

/** `moves` = the MOVES rows this rule prepares (highlighted once a visitor trips it); `cover` swaps the protect row. */
const RULES: { icon: Icon; when: string; then: string; pill: (odds: number) => string; moves: number[]; cover?: Pick<Move, 'label' | 'value'> }[] = [
  { icon: TrendDownIcon, when: 'Recession odds pass 40%', then: 'Prepare cover · notify', pill: (o) => `NOW ${o}%`, moves: [0] },
  {
    icon: CpuIcon,
    when: 'AI-crash odds jump 10 pts',
    then: 'Prepare cover',
    pill: () => '+12 PTS',
    moves: [0],
    cover: { label: 'Protect · AI crash 2027', value: '$380 → $2,300' },
  },
  { icon: CalendarBlankIcon, when: 'Every Monday at 08:00', then: 'Best mix · check-up', pill: () => 'DUE NOW', moves: [1, 2] },
]

const MOVES: Move[] = [
  { icon: ShieldCheckIcon, label: 'Protect · Recession 2027', value: '$460 → $2,600', tone: 'gold' },
  { icon: ArrowsLeftRightIcon, label: 'Better mix · SOL → BTC', value: '+$1,920 / yr', tone: 'green' },
  { icon: TrendUpIcon, label: 'Upside · Bitcoin $150k', value: '$250 → $1,610', tone: 'green' },
]

/** Where each move's futures run in the fan (% of its height): protect = bad-case tail, mix = middle, upside = top. */
const BANDS: { top: string; height: string; color: string; lit: number }[] = [
  { top: '64%', height: '36%', color: '#F6B49C', lit: 0.7 },
  { top: '30%', height: '30%', color: '#F6E2BC', lit: 0.55 },
  { top: '0%', height: '32%', color: '#F6E2BC', lit: 0.55 },
]

const PROOF: { icon: Icon; text: string }[] = [
  { icon: ClockIcon, text: 'Checks the odds every 10 minutes' },
  { icon: LightningIcon, text: 'Settles on Solana' },
  { icon: PenNibIcon, text: 'You sign every move' },
]

const FAN_SRC = '/assets/landing/autopilot/fan.svg'
/** fan.svg with every path at full opacity: the light layer shows only where paths run. */
const FAN_MASK_URL = 'url(/assets/landing/autopilot/fan-mask.svg)'
const FAN_MASK: CSSProperties = {
  maskImage: FAN_MASK_URL,
  maskSize: '100% 100%',
  WebkitMaskImage: FAN_MASK_URL,
  WebkitMaskSize: '100% 100%',
}

const clock = (min: number) => {
  const m = ((min % 1440) + 1440) % 1440
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

/** Check count: 0 until the intro has played, then +1 every CHECK_MS while `active` (timers stop offscreen). */
function useChecks(active: boolean) {
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!active) return
    const id = window.setTimeout(() => setN((v) => v + 1), n === 0 ? FIRST_CHECK_MS : CHECK_MS)
    return () => window.clearTimeout(id)
  }, [active, n])
  return n
}

/** Value that rolls up into place when it changes (both copies share one grid cell, so nothing reflows). */
function Roll({ value, className }: { value: string; className?: string }) {
  return (
    <span className={cn('inline-grid *:[grid-area:1/1]', className)}>
      <AnimatePresence initial={false}>
        <motion.span
          key={value}
          initial={{ opacity: 0, y: '0.3em' }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: '-0.3em' }}
          transition={{ duration: 0.45, ease: EASE }}
        >
          {value}
        </motion.span>
      </AnimatePresence>
    </span>
  )
}

function OddsCard({ go, odds, first }: { go: boolean; odds: number; first: boolean }) {
  return (
    <div className="flex flex-col gap-3 rounded-xl bg-[#161514] p-4">
      <div className="flex items-center gap-3">
        <img
          src="/assets/categories/sm/economy.webp"
          alt=""
          width={40}
          height={40}
          loading="lazy"
          decoding="async"
          className="size-10 shrink-0 rounded-lg object-cover"
        />
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <p className="text-[14px] text-[#F4F2EE]">US recession in 2027</p>
          <p className="flex items-center gap-1.5">
            <img
              src="/assets/venues/polymarket.webp"
              alt=""
              width={12}
              height={12}
              loading="lazy"
              decoding="async"
              className="size-3 rounded-[3px]"
            />
            <span className={MONO10}>Polymarket · live</span>
          </p>
        </div>
        <Roll value={`${odds}%`} className="lp-serif shrink-0 text-[34px] text-[#E3C79A]" />
      </div>
      <div className="relative h-4" role="img" aria-label={`Odds ${odds}%, your line ${LINE}%`}>
        <div className="absolute inset-x-0 top-1 h-2 rounded-[4px] bg-[#2A2724]" />
        <motion.div
          className="absolute top-1 left-0 h-2 w-[41.13%] origin-left rounded-[4px] bg-[#E3C79A]"
          initial={{ scaleX: 0 }}
          animate={go ? { scaleX: odds / 41 } : undefined}
          transition={{ duration: 0.9, ease: EASE, delay: first ? T.bar : 0 }}
        />
        <div className="absolute top-0 left-[calc(40%-1px)] h-4 w-0.5 bg-[#F4F2EE]" />
      </div>
      <div className="flex justify-between gap-3">
        <span className={cn(MONO10, 'text-[#D9775C]')}>▲ {odds - 30} pts this week</span>
        <span className={MONO10}>Your line {LINE}%</span>
      </div>
    </div>
  )
}

function RuleRow({
  rule: { icon: I, when, then },
  pill,
  on,
  delay,
  onTrip,
}: {
  rule: (typeof RULES)[number]
  pill: string
  on: boolean
  delay: number
  onTrip: () => void
}) {
  return (
    <li className="border-b border-[#2A2724]">
      <button
        type="button"
        onClick={onTrip}
        aria-pressed={on}
        className={cn('group flex w-full cursor-pointer items-center gap-3 rounded-md py-3 text-left', FOCUS)}
      >
        <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-[#2A2724] bg-[#1D1B19] transition-colors duration-200 group-hover:border-[#4A4540]">
          <I size={16} color="#E3C79A" aria-hidden />
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-[3px]">
          <span className="text-[14px] font-medium text-[#F4F2EE]">{when}</span>
          <span className="font-mono text-[10px] uppercase tracking-[0.8px] text-[#8C8880]">{then}</span>
        </span>
        <span className="grid shrink-0 items-center justify-items-end [perspective:400px] *:[grid-area:1/1]">
          <motion.span
            className="font-mono text-[9px] uppercase tracking-[0.8px] text-[#8FBF8A]"
            initial={false}
            animate={on ? { opacity: 0, rotateX: -90 } : { opacity: 1, rotateX: 0 }}
            transition={{ duration: 0.3, ease: EASE, delay: on ? delay : 0 }}
            aria-hidden={on}
          >
            Watching
          </motion.span>
          <motion.span
            className="flex h-[22px] items-center rounded-md bg-[#E3C79A] px-2 font-mono text-[10px] tracking-[0.8px] text-[#121110]"
            initial={{ opacity: 0, rotateX: 90 }}
            animate={on ? { opacity: 1, rotateX: 0 } : { opacity: 0, rotateX: 90 }}
            transition={{ duration: on ? 0.4 : 0.25, ease: EASE, delay: on ? delay + 0.18 : 0 }}
            aria-hidden={!on}
          >
            {pill}
          </motion.span>
        </span>
      </button>
    </li>
  )
}

/** 20,000 counting up in sync with the fan; frames write text directly, a hidden copy holds the final width. */
function FuturesCount({ go }: { go: boolean }) {
  const ref = useRef<HTMLSpanElement>(null)
  const reduce = useReducedMotion()
  useEffect(() => {
    const el = ref.current
    if (!el || !go) return
    if (reduce) {
      el.textContent = '20,000'
      return
    }
    const c = animate(0, 20000, {
      duration: 0.9,
      delay: T.fan,
      ease: EASE,
      onUpdate: (v) => void (el.textContent = Math.round(v).toLocaleString('en-US')),
    })
    return () => c.stop()
  }, [go, reduce])
  return (
    <span className="relative inline-block">
      <span className="sr-only">20,000</span>
      <span className="invisible" aria-hidden>
        20,000
      </span>
      <span ref={ref} className="absolute inset-y-0 left-0" aria-hidden>
        {reduce ? '20,000' : '0'}
      </span>
    </span>
  )
}

/**
 * The fan image plus a light layer masked by the same SVG: a band per move (lit on hover / a tripped rule) and a
 * vertical sweep that runs once per check. Only opacity and transform animate.
 */
function Fan({ go, check, lit }: { go: boolean; check: number; lit: number[] }) {
  const sweep = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const el = sweep.current
    if (!el || check === 0) return
    const c = animate(
      el,
      { transform: ['translate3d(-100%,0,0)', 'translate3d(460%,0,0)'], opacity: [0, 0.5, 0.5, 0] },
      { duration: 2, ease: 'easeInOut' },
    )
    return () => c.stop()
  }, [check])
  return (
    <div className="relative h-[300px] sm:h-[364px] xl:h-auto xl:min-h-0 xl:flex-1">
      <img
        src={FAN_SRC}
        alt=""
        loading="lazy"
        decoding="async"
        draggable={false}
        className="absolute inset-0 size-full select-none"
      />
      <span aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden" style={FAN_MASK}>
        {BANDS.map((b, i) => (
          <motion.span
            key={i}
            className="absolute inset-x-0"
            style={{ top: b.top, height: b.height, background: `linear-gradient(180deg, transparent, ${b.color} 30%, ${b.color} 70%, transparent)` }}
            initial={false}
            animate={{ opacity: lit.includes(i) ? b.lit : 0 }}
            transition={{ duration: 0.35, ease: EASE }}
          />
        ))}
        <span
          ref={sweep}
          className="absolute inset-y-0 left-0 w-[18%] bg-[linear-gradient(90deg,transparent,#F6E2BC,transparent)] opacity-0"
        />
      </span>
      <span className="absolute top-[calc(42%-5px)] left-px z-10 size-2.5 rounded-full bg-[#F4F2EE]" />
      <span className="absolute top-[46.1%] right-0 bg-[#0E0D0C] pl-1 font-mono text-[10px] whitespace-nowrap text-[#E3C79A] sm:right-auto sm:left-[80.75%] sm:bg-transparent sm:pl-0 sm:text-[11px]">MOST LIKELY</span>
      <span className="absolute top-[84.4%] right-0 bg-[#0E0D0C] pl-1 font-mono text-[10px] whitespace-nowrap text-[#D9775C] sm:right-auto sm:left-[80.75%] sm:bg-transparent sm:pl-0 sm:text-[11px]">−$20,564</span>
      {/* Reveal: one opaque cover shrinking toward the right (transform only), the dot sits above it. */}
      <motion.span
        aria-hidden
        className="absolute inset-y-0 right-0 left-[11px] origin-right bg-[#0E0D0C]"
        initial={{ scaleX: 1 }}
        animate={go ? { scaleX: 0 } : undefined}
        transition={{ duration: 0.9, ease: EASE, delay: T.fan }}
      />
    </div>
  )
}

function Legend({ color, children }: { color: string; children: ReactNode }) {
  return (
    <span className="flex items-center gap-2">
      <span className="h-[3px] w-3.5 shrink-0 rounded-sm" style={{ backgroundColor: color }} />
      <span className={MONO10}>{children}</span>
    </span>
  )
}

type SignState = 'idle' | 'signing' | 'signed'

/** Demo only: plays signing -> signed, then resets. No wallet is touched. */
function SignButton() {
  const [state, setState] = useState<SignState>('idle')
  useEffect(() => {
    if (state === 'idle') return
    const id = window.setTimeout(() => setState(state === 'signing' ? 'signed' : 'idle'), state === 'signing' ? 1100 : 2600)
    return () => window.clearTimeout(id)
  }, [state])
  return (
    <button
      type="button"
      onClick={() => state === 'idle' && setState('signing')}
      aria-label={state === 'idle' ? 'Sign all 3 moves (demo)' : undefined}
      className={cn(
        'relative flex h-11 min-w-0 flex-1 cursor-pointer items-center justify-center overflow-hidden rounded-lg border border-[#5A3B1F] bg-[linear-gradient(180deg,#8A5E34,#6A4626)] px-4 shadow-[inset_0_1px_0_#E3C79A55,0_4px_14px_#00000066] transition-[filter] duration-200 hover:brightness-110',
        FOCUS,
        'focus-visible:ring-offset-[#161514]',
      )}
    >
      <span aria-hidden className="lp-metal-sheen" />
      <span className="relative grid place-items-center text-[14px] font-medium text-[#FBF3E4] *:[grid-area:1/1]">
        <AnimatePresence initial={false}>
          <motion.span
            key={state}
            className="inline-flex items-center gap-2 whitespace-nowrap"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.22, ease: EASE }}
          >
            {state === 'idle' && 'Sign all 3'}
            {state === 'signing' && (
              <>
                <span aria-hidden className="size-3.5 animate-spin rounded-full border-[1.5px] border-[#FBF3E4]/30 border-t-[#FBF3E4]" />
                Signing…
              </>
            )}
            {state === 'signed' && (
              <>
                Signed <CheckIcon weight="bold" className="text-[#BFE3B8]" aria-hidden /> · 3 moves
              </>
            )}
          </motion.span>
        </AnimatePresence>
      </span>
      <span className="sr-only" aria-live="polite">
        {state === 'signing' ? 'Signing (demo)' : state === 'signed' ? 'Signed 3 moves (demo)' : ''}
      </span>
    </button>
  )
}

function SignSheet({
  go,
  moves,
  lit,
  pinned,
  onMove,
  onPin,
}: {
  go: boolean
  moves: Move[]
  lit: number[]
  pinned: number | null
  onMove: (i: number | null) => void
  onPin: (i: number) => void
}) {
  return (
    <motion.div
      className="flex flex-col gap-4 rounded-[14px] border border-[#2A2724] bg-[#161514] p-5 xl:flex-1"
      initial={{ opacity: 0, y: 16 }}
      animate={go ? { opacity: 1, y: 0 } : undefined}
      transition={{ duration: 0.6, ease: EASE, delay: T.sheet }}
    >
      <div className="flex items-center gap-3">
        <img
          src="/assets/venues/phantom.webp"
          alt=""
          width={32}
          height={32}
          loading="lazy"
          decoding="async"
          className="size-8 shrink-0 rounded-[9px]"
        />
        <div className="flex min-w-0 flex-1 flex-col gap-[3px]">
          <p className="text-[15px] font-medium text-[#F4F2EE]">Sign in Phantom</p>
          <p className="text-[12px] text-[#8C8880]">sidereon.app · Solana</p>
        </div>
        <span className="shrink-0 rounded-md bg-[#E3C79A1F] px-[9px] py-[5px] font-mono text-[10.5px] tracking-[1px] text-[#E3C79A]">
          3 MOVES
        </span>
      </div>

      <ul className="flex flex-col">
        {moves.map((m, i) => {
          const gold = m.tone === 'gold'
          return (
            <motion.li
              key={i}
              className={cn('relative', i > 0 && 'border-t border-[#24221F]')}
              initial={{ opacity: 0, y: 8 }}
              animate={go ? { opacity: 1, y: 0 } : undefined}
              transition={{ duration: 0.5, ease: EASE, delay: T.rows + i * 0.1 }}
            >
              <motion.span
                aria-hidden
                className="pointer-events-none absolute -inset-x-2 inset-y-1 rounded-lg bg-[#E3C79A12] ring-1 ring-[#E3C79A2E]"
                initial={false}
                animate={{ opacity: lit.includes(i) ? 1 : 0 }}
                transition={{ duration: 0.3, ease: EASE }}
              />
              <button
                type="button"
                onPointerEnter={(e) => e.pointerType === 'mouse' && onMove(i)}
                onPointerLeave={(e) => e.pointerType === 'mouse' && onMove(null)}
                onFocus={(e) => e.currentTarget.matches(':focus-visible') && onMove(i)}
                onBlur={() => onMove(null)}
                onClick={() => onPin(i)}
                aria-pressed={pinned === i}
                className={cn('relative flex w-full cursor-pointer items-center gap-3 rounded-md py-[11px] text-left', FOCUS, 'focus-visible:ring-offset-[#161514]')}
              >
                <span className={cn('grid size-[30px] shrink-0 place-items-center rounded-lg', gold ? 'bg-[#E3C79A1A]' : 'bg-[#8FBF881A]')}>
                  <m.icon size={15} color={gold ? '#E3C79A' : '#8FBF88'} aria-hidden />
                </span>
                <span className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5">
                  <Roll value={m.label} className="text-[14px] text-[#F4F2EE]" />
                  <Roll value={m.value} className={cn('font-mono text-[13.5px] font-medium', gold ? 'text-[#E3C79A]' : 'text-[#8FBF88]')} />
                </span>
              </button>
            </motion.li>
          )
        })}
      </ul>

      <div className="flex flex-col gap-1.5 rounded-[10px] bg-[#0E0D0C] px-4 py-3.5">
        <p className="font-mono text-[10.5px] tracking-[1px] text-[#8C8880]">EXPECTED GAIN</p>
        <p className="lp-serif text-[30px] text-[#E3C79A]">+$3,980 a year</p>
      </div>

      <div className="mt-2 flex items-center gap-2.5 xl:mt-auto">
        <div className="relative flex min-w-0 flex-1">
          <SignButton />
          <motion.span
            aria-hidden
            className="pointer-events-none absolute inset-0 rounded-lg bg-[#E3C79A]/25"
            initial={{ opacity: 0 }}
            animate={go ? { opacity: [0, 1, 0] } : undefined}
            transition={{ duration: 1, ease: 'easeInOut', delay: T.pulse }}
          />
        </div>
        <div className="flex h-11 shrink-0 items-center justify-center rounded-lg border border-[#2A2826] bg-[#2A2826] px-4 text-[14px] font-medium text-[#D6D1C9]">
          Not now
        </div>
      </div>
      <p className="text-[12px] text-[#6B6862]">Network fee ≈ $0.0004 · settles in under a second</p>
    </motion.div>
  )
}

function Stage() {
  const { ref, play } = usePlaying()
  const go = useInView(ref, { once: true, amount: 0.3 })
  const n = useChecks(go && play)
  const check = CHECKS[n % CHECKS.length]
  const at = 8 * 60 + n * 10

  /** Which rule is tripped; `picked` once a visitor chose one (from then on, its moves are highlighted). */
  const [trip, setTrip] = useState({ i: 0, picked: false })
  const [hover, setHover] = useState<number | null>(null)
  const [pin, setPin] = useState<number | null>(null)
  const rule = RULES[trip.i]
  const moves = rule.cover ? MOVES.map((m, i) => (i === 0 ? { ...m, ...rule.cover } : m)) : MOVES
  const focus = hover ?? pin
  const lit = focus !== null ? [focus] : trip.picked ? rule.moves : []

  return (
    <div
      ref={ref}
      className={cn(
        'flex flex-col overflow-hidden rounded-[20px] border border-[#2A2724] bg-[#0E0D0C] xl:h-[560px] xl:flex-row',
        !play && 'lp-paused',
      )}
    >
      <div className="flex flex-col gap-1 border-b border-[#2A2724] p-5 sm:p-7 xl:w-[370px] xl:shrink-0 xl:border-r xl:border-b-0">
        <p className={STEP}>1 · Your rule trips</p>
        <OddsCard go={go} odds={check.odds} first={n === 0} />
        <ul className="flex flex-col">
          {RULES.map((r, i) => (
            <RuleRow
              key={r.when}
              rule={r}
              pill={r.pill(check.odds)}
              on={go && trip.i === i}
              delay={trip.picked ? 0 : T.flip}
              onTrip={() => {
                setTrip({ i, picked: true })
                setPin(null)
              }}
            />
          ))}
        </ul>
        <p className="mt-6 flex items-center gap-2 xl:mt-auto">
          <span className="relative size-[7px] shrink-0">
            <span className="absolute inset-0 rounded-full bg-[#8FBF8A]" />
            {n > 0 && (
              <motion.span
                key={n}
                aria-hidden
                className="absolute inset-0 rounded-full bg-[#8FBF8A]"
                initial={{ scale: 1, opacity: 0.6 }}
                animate={{ scale: 2.8, opacity: 0 }}
                transition={{ duration: 1.3, ease: 'easeOut' }}
              />
            )}
          </span>
          <span className={cn(MONO10, 'tabular-nums')}>
            Watching · checked {clock(at)} · next {clock(at + 10)}
          </span>
        </p>
      </div>

      <div className="flex min-w-0 flex-col gap-1.5 border-b border-[#2A2724] p-5 sm:p-7 xl:flex-1 xl:border-b-0">
        <p className={STEP}>2 · 20,000 futures tested</p>
        <div className="flex flex-wrap items-end gap-x-3.5 gap-y-2 xl:flex-nowrap">
          <span className="lp-serif text-[72px] leading-none tracking-[-2px] text-[#F4F2EE] sm:text-[96px] xl:text-[clamp(64px,calc(20vw-192px),96px)]">
            <FuturesCount go={go} />
          </span>
          <span className="flex shrink-0 flex-col gap-1 pb-3.5 font-mono text-[11px] tracking-[1px] whitespace-nowrap">
            <span className="text-[#E3C79A]">FUTURES IN {check.ms} MS</span>
            <span className="text-[#8C8880]">RIGHT IN YOUR BROWSER</span>
          </span>
        </div>
        <Fan go={go} check={n} lit={lit} />
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <Legend color="#C69A5B">Today → 90 days · demo portfolio</Legend>
          <Legend color="#D9775C">Bad case · 1 in 20</Legend>
        </div>
      </div>

      <div className="flex flex-col gap-4 p-5 sm:p-7 xl:w-[clamp(424px,32vw,460px)] xl:shrink-0 xl:border-l xl:border-[#2A2724]">
        <p className={STEP}>3 · Sign once, on Solana</p>
        <SignSheet go={go} moves={moves} lit={lit} pinned={pin} onMove={setHover} onPin={(i) => setPin((p) => (p === i ? null : i))} />
      </div>
    </div>
  )
}

/** 05 · Autopilot (Pen EQa8r): a rule trips, 20,000 futures are tested, you sign once on Solana. */
export function Autopilot() {
  return (
    <section id="autopilot" aria-label="Your portfolio, on autopilot" className="scroll-mt-20 bg-[#121110] leading-[normal]">
      <div className="mx-auto max-w-[1440px] px-4 pt-[clamp(72px,8.3vw,120px)] pb-[clamp(64px,7.8vw,112px)] sm:px-10 xl:px-[clamp(32px,calc(50vw-656px),64px)]">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between lg:gap-10">
          <div className="flex flex-col gap-5">
            <Eyebrow className="tracking-[2px] text-[#C69A5B]">05 · Autopilot</Eyebrow>
            <TextReveal
              as="h2"
              text="Your portfolio, on autopilot."
              className="lp-serif text-[44px] leading-none tracking-[-1.5px] text-[#F4F2EE] sm:text-[clamp(52px,5vw,72px)]"
            />
          </div>
          <Reveal delay={0.2} y={16}>
            <p className="text-[17px] leading-[1.5] text-[#8C8880] sm:text-[18px] lg:text-right">
              It watches the odds and prepares better moves.
              <br />
              You sign.
            </p>
          </Reveal>
        </div>

        <div className="mt-10 sm:mt-12">
          <Stage />
        </div>

        <Reveal delay={0.1} y={12} className="mt-8 flex flex-wrap items-center gap-x-12 gap-y-3">
          {PROOF.map((p) => (
            <span key={p.text} className="flex items-center gap-2.5">
              <p.icon size={18} color="#C69A5B" aria-hidden />
              <span className="text-[15px] text-[#BDB8AF]">{p.text}</span>
            </span>
          ))}
        </Reveal>
      </div>
    </section>
  )
}
