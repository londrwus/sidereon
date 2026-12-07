import { useEffect, useRef, type ReactNode } from 'react'
import { animate, motion, useInView, useReducedMotion } from 'motion/react'
import {
  ArrowsLeftRightIcon,
  CalendarBlankIcon,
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
import { EASE } from '../components/utils'

/** Sequence (s from in-view): bar fill -> first rule flips gold -> fan reveal + count -> sign sheet -> CTA pulse. */
const T = { bar: 0.15, flip: 1.1, fan: 1.4, sheet: 2.3, rows: 2.5, pulse: 3.3 }

const STEP = 'font-mono text-[10.5px] uppercase tracking-[1px] text-[#E3C79A]'
const MONO10 = 'font-mono text-[10px] uppercase tracking-[1px] text-[#8C8880]'

const RULES: { icon: Icon; when: string; then: string }[] = [
  { icon: TrendDownIcon, when: 'Recession odds pass 40%', then: 'Prepare cover · notify' },
  { icon: CpuIcon, when: 'AI-crash odds jump 10 pts', then: 'Prepare cover' },
  { icon: CalendarBlankIcon, when: 'Every Monday at 08:00', then: 'Best mix · check-up' },
]

const MOVES: { icon: Icon; label: string; value: string; tone: 'gold' | 'green' }[] = [
  { icon: ShieldCheckIcon, label: 'Protect · Recession 2027', value: '$460 → $2,600', tone: 'gold' },
  { icon: ArrowsLeftRightIcon, label: 'Better mix · SOL → BTC', value: '+$1,920 / yr', tone: 'green' },
  { icon: TrendUpIcon, label: 'Upside · Bitcoin $150k', value: '$250 → $1,610', tone: 'green' },
]

const PROOF: { icon: Icon; text: string }[] = [
  { icon: ClockIcon, text: 'Checks the odds every 10 minutes' },
  { icon: LightningIcon, text: 'Settles on Solana' },
  { icon: PenNibIcon, text: 'You sign every move' },
]

function OddsCard({ go }: { go: boolean }) {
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
        <p className="lp-serif shrink-0 text-[34px] text-[#E3C79A]">41%</p>
      </div>
      <div className="relative h-4" role="img" aria-label="Odds 41%, your line 40%">
        <div className="absolute inset-x-0 top-1 h-2 rounded-[4px] bg-[#2A2724]" />
        <motion.div
          className="absolute top-1 left-0 h-2 w-[41.13%] origin-left rounded-[4px] bg-[#E3C79A]"
          initial={{ scaleX: 0 }}
          animate={go ? { scaleX: 1 } : undefined}
          transition={{ duration: 0.9, ease: EASE, delay: T.bar }}
        />
        <div className="absolute top-0 left-[calc(40%-1px)] h-4 w-0.5 bg-[#F4F2EE]" />
      </div>
      <div className="flex justify-between gap-3">
        <span className={cn(MONO10, 'text-[#D9775C]')}>▲ 11 pts this week</span>
        <span className={MONO10}>Your line 40%</span>
      </div>
    </div>
  )
}

function RuleRow({ icon: I, when, then, trips, go }: (typeof RULES)[number] & { trips: boolean; go: boolean }) {
  const watching = 'font-mono text-[9px] uppercase tracking-[0.8px] text-[#8FBF8A]'
  return (
    <li className="flex items-center gap-3 border-b border-[#2A2724] py-3">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-[#2A2724] bg-[#1D1B19]">
        <I size={16} color="#E3C79A" aria-hidden />
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-[3px]">
        <span className="text-[14px] font-medium text-[#F4F2EE]">{when}</span>
        <span className="font-mono text-[10px] uppercase tracking-[0.8px] text-[#8C8880]">{then}</span>
      </span>
      {trips ? (
        <span className="grid shrink-0 items-center justify-items-end [perspective:400px] *:[grid-area:1/1]">
          <motion.span
            className={watching}
            initial={{ opacity: 1 }}
            animate={go ? { opacity: 0, rotateX: -90 } : undefined}
            transition={{ duration: 0.3, ease: EASE, delay: T.flip }}
            aria-hidden={go}
          >
            Watching
          </motion.span>
          <motion.span
            className="flex h-[22px] items-center rounded-md bg-[#E3C79A] px-2 font-mono text-[10px] tracking-[0.8px] text-[#121110]"
            initial={{ opacity: 0, rotateX: 90 }}
            animate={go ? { opacity: 1, rotateX: 0 } : undefined}
            transition={{ duration: 0.4, ease: EASE, delay: T.flip + 0.18 }}
            aria-hidden={!go}
          >
            NOW 41%
          </motion.span>
        </span>
      ) : (
        <span className={cn(watching, 'shrink-0')}>Watching</span>
      )}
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

function Fan({ go }: { go: boolean }) {
  return (
    <div className="relative h-[300px] sm:h-[364px] xl:h-auto xl:min-h-0 xl:flex-1">
      <img
        src="/assets/landing/autopilot/fan.svg"
        alt=""
        loading="lazy"
        decoding="async"
        draggable={false}
        className="absolute inset-0 size-full select-none"
      />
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

function SignSheet({ go }: { go: boolean }) {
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
        {MOVES.map((m, i) => {
          const gold = m.tone === 'gold'
          return (
            <motion.li
              key={m.label}
              className={cn('flex items-center gap-3 py-[11px]', i > 0 && 'border-t border-[#24221F]')}
              initial={{ opacity: 0, y: 8 }}
              animate={go ? { opacity: 1, y: 0 } : undefined}
              transition={{ duration: 0.5, ease: EASE, delay: T.rows + i * 0.1 }}
            >
              <span className={cn('grid size-[30px] shrink-0 place-items-center rounded-lg', gold ? 'bg-[#E3C79A1A]' : 'bg-[#8FBF881A]')}>
                <m.icon size={15} color={gold ? '#E3C79A' : '#8FBF88'} aria-hidden />
              </span>
              <span className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <span className="text-[14px] text-[#F4F2EE]">{m.label}</span>
                <span className={cn('font-mono text-[13.5px] font-medium', gold ? 'text-[#E3C79A]' : 'text-[#8FBF88]')}>{m.value}</span>
              </span>
            </motion.li>
          )
        })}
      </ul>

      <div className="flex flex-col gap-1.5 rounded-[10px] bg-[#0E0D0C] px-4 py-3.5">
        <p className="font-mono text-[10.5px] tracking-[1px] text-[#8C8880]">EXPECTED GAIN</p>
        <p className="lp-serif text-[30px] text-[#E3C79A]">+$3,980 a year</p>
      </div>

      <div className="mt-2 flex items-center gap-2.5 xl:mt-auto">
        <div className="relative flex h-11 min-w-0 flex-1 items-center justify-center overflow-hidden rounded-lg border border-[#5A3B1F] bg-[linear-gradient(180deg,#8A5E34,#6A4626)] px-4 shadow-[inset_0_1px_0_#E3C79A55,0_4px_14px_#00000066]">
          <motion.span
            aria-hidden
            className="absolute inset-0 bg-[#E3C79A]/25"
            initial={{ opacity: 0 }}
            animate={go ? { opacity: [0, 1, 0] } : undefined}
            transition={{ duration: 1, ease: 'easeInOut', delay: T.pulse }}
          />
          <span className="relative text-[14px] font-medium text-[#FBF3E4]">Sign all 3</span>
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
  const ref = useRef<HTMLDivElement>(null)
  const go = useInView(ref, { once: true, amount: 0.3 })
  return (
    <div
      ref={ref}
      className="flex flex-col overflow-hidden rounded-[20px] border border-[#2A2724] bg-[#0E0D0C] xl:h-[560px] xl:flex-row"
    >
      <div className="flex flex-col gap-1 border-b border-[#2A2724] p-5 sm:p-7 xl:w-[370px] xl:shrink-0 xl:border-r xl:border-b-0">
        <p className={STEP}>1 · Your rule trips</p>
        <OddsCard go={go} />
        <ul className="flex flex-col">
          {RULES.map((r, i) => (
            <RuleRow key={r.when} {...r} trips={i === 0} go={go} />
          ))}
        </ul>
        <p className="mt-6 flex items-center gap-2 xl:mt-auto">
          <span className="size-[7px] shrink-0 rounded-full bg-[#8FBF8A]" />
          <span className={MONO10}>Watching · checked 08:00 · next 08:10</span>
        </p>
      </div>

      <div className="flex min-w-0 flex-col gap-1.5 border-b border-[#2A2724] p-5 sm:p-7 xl:flex-1 xl:border-b-0">
        <p className={STEP}>2 · 20,000 futures tested</p>
        <div className="flex flex-wrap items-end gap-x-3.5 gap-y-2 xl:flex-nowrap">
          <span className="lp-serif text-[72px] leading-none tracking-[-2px] text-[#F4F2EE] sm:text-[96px] xl:text-[clamp(64px,calc(20vw-192px),96px)]">
            <FuturesCount go={go} />
          </span>
          <span className="flex shrink-0 flex-col gap-1 pb-3.5 font-mono text-[11px] tracking-[1px] whitespace-nowrap">
            <span className="text-[#E3C79A]">FUTURES IN 8.6 MS</span>
            <span className="text-[#8C8880]">RIGHT IN YOUR BROWSER</span>
          </span>
        </div>
        <Fan go={go} />
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <Legend color="#C69A5B">Today → 90 days · demo portfolio</Legend>
          <Legend color="#D9775C">Bad case · 1 in 20</Legend>
        </div>
      </div>

      <div className="flex flex-col gap-4 p-5 sm:p-7 xl:w-[clamp(424px,32vw,460px)] xl:shrink-0 xl:border-l xl:border-[#2A2724]">
        <p className={STEP}>3 · Sign once, on Solana</p>
        <SignSheet go={go} />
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
