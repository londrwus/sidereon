import { useRef, useSyncExternalStore, type CSSProperties, type ReactNode } from 'react'
import { motion, useReducedMotion, useScroll, useTransform } from 'motion/react'
import { BellSimpleIcon, CheckCircleIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { Tween } from '../components/scene'
import { Mark, VenueMark } from '../components/Mark'
import { EASE } from '../components/utils'
import { usePlaying } from '../components/inview'
import './sections.css'
import { BOOK_TOTAL, EVENTS, HOLDINGS, IMPACT, VENUE_NAME, usd } from '../data'

/** Simulated P&L distribution over 20,000 futures: red = losses past VaR, green = gains. */
const BARS = [6, 8, 7, 10, 14, 19, 26, 34, 46, 58, 72, 84, 96, 104, 110, 104, 96, 86, 74, 62, 50, 40, 31, 24, 18, 13, 10, 8, 6, 5, 4, 3]
const barColor = (i: number) => (i < 7 ? '#9c4e3a' : i < 19 ? '#3e3a35' : '#56704f')

/** Each holding's biggest event (largest |impact|) and each event's most exposed holding. */
const ROWS = HOLDINGS.slice(0, 4).map((h, r) => {
  const row = IMPACT[r]
  let c = 0
  row.forEach((v, j) => Math.abs(v ?? 0) > Math.abs(row[c] ?? 0) && (c = j))
  const impact = row[c] ?? 0
  return { h, ev: EVENTS[c], impact, pct: (impact / h.value) * 100 }
})
const EVENT_ROWS = EVENTS.map((e, c) => {
  let r = 0
  IMPACT.forEach((row, i) => Math.abs(row[c] ?? 0) > Math.abs(IMPACT[r][c] ?? 0) && (r = i))
  return { e, h: HOLDINGS[r], impact: IMPACT[r][c] ?? 0 }
})

/** True at Tailwind's xl breakpoint. Only the layout that is actually shown gets rendered (no hidden duplicates). */
const XL = '(min-width: 1280px)'
const subscribeXl = (cb: () => void) => {
  const m = window.matchMedia(XL)
  m.addEventListener('change', cb)
  return () => m.removeEventListener('change', cb)
}
const useXl = () => useSyncExternalStore(subscribeXl, () => window.matchMedia(XL).matches, () => false)

const lift = 'transition-[transform,border-color] duration-300 ease-out hover:-translate-y-[3px]'

/**
 * Floating card: staggered entrance, then an endless ±6px drift (6s loop). The drift is a CSS animation (compositor),
 * paused by the collage's .lp-paused while offscreen.
 */
function Float({ delay, children, className, style }: { delay: number; children: ReactNode; className?: string; style?: CSSProperties }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 24, scale: 0.96 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.8, ease: EASE, delay }}
      className={cn('z-20', className)}
      style={style}
    >
      <div className="lp-sx-loop lp-sx-bob6" style={{ animationDelay: `${delay + 0.8}s` }}>
        {children}
      </div>
    </motion.div>
  )
}

function PhantomPill() {
  return (
    <div className={cn('flex items-center gap-2.5 rounded-[10px] border border-white/12 bg-[#1e1b18] px-3.5 py-2.5 shadow-[0_14px_30px_rgba(0,0,0,0.4)] hover:border-white/25', lift)}>
      <Mark name="phantom" size={22} label="Phantom" />
      <div className="flex flex-col gap-px pr-1">
        <span className="text-[12.5px] leading-[15px] font-semibold text-text-light">Phantom connected</span>
        <span className="font-mono text-[9.5px] leading-3 text-text-dim">7xKX…9fQ2 · read-only</span>
      </div>
      <CheckCircleIcon weight="bold" className="size-4 text-up" aria-hidden />
    </div>
  )
}

function AlertCard() {
  return (
    <div className={cn('flex w-[262px] items-center gap-2.5 rounded-xl border border-white bg-[#f7f5f1] p-4 shadow-[0_18px_40px_rgba(0,0,0,0.4)] hover:border-gold', lift)}>
      <span className="lp-sx-loop lp-sx-wiggle grid size-[30px] shrink-0 place-items-center rounded-lg bg-[#141210] text-gold-light">
        <BellSimpleIcon weight="fill" className="size-4" aria-hidden />
      </span>
      <div className="flex flex-col gap-0.5">
        <span className="text-[13.5px] leading-4 font-semibold text-text-dark">Fed cut odds +12 pts</span>
        <span className="font-mono text-[9.5px] leading-3 tracking-[0.06em] text-bronze">QQQ +$1,240 · JUST NOW</span>
      </div>
    </div>
  )
}

function GapCard() {
  return (
    <div className={cn('flex w-[244px] flex-col gap-2 rounded-xl border border-white/12 bg-[#1e1b18] p-4 shadow-[0_18px_40px_rgba(0,0,0,0.4)] hover:border-white/25', lift)}>
      <span className="font-mono text-[9.5px] tracking-[0.12em] text-gold-light">CROSS-VENUE GAP</span>
      <span className="text-[14px] leading-[17px] font-medium text-text-light">Fed cuts in January?</span>
      {(
        [
          ['polymarket', 41],
          ['kalshi', 36],
        ] as const
      ).map(([v, p]) => (
        <div key={v} className="flex h-[31px] items-center gap-2">
          <VenueMark venue={v} />
          <span className="flex-1 text-[12.5px] text-[#bdb7ae]">{VENUE_NAME[v]}</span>
          <span className="lp-serif text-[20px] text-[#f7f3ec] tabular-nums">{p}%</span>
        </div>
      ))}
      <span className="rounded-md bg-[#3a2c1c] px-2 py-[5px] font-mono text-[9.5px] tracking-[0.06em] text-gold-light">5 PTS APART · LINKED: QQQ TLT</span>
    </div>
  )
}

/**
 * Gold coins rocking ±10° (4.5s). The rock is a CSS animation on a promoted wrapper and the drop shadow sits on the
 * static img inside it, so the shadow is rasterized once and the compositor only rotates the layer.
 * Below the fold at desktop sizes: lazy and low priority so it never competes with the hero painting.
 */
function Coins({ className, style }: { className?: string; style?: CSSProperties }) {
  return (
    <motion.div
      aria-hidden
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 1, delay: 1, scale: { duration: 1, delay: 1, ease: EASE } }}
      style={style}
      className={cn('pointer-events-none select-none', className)}
    >
      <div className="lp-sx-loop lp-sx-rock10">
        <img
          src="/assets/objects/coins.webp"
          alt=""
          draggable={false}
          width={1000}
          height={546}
          loading="lazy"
          fetchPriority="low"
          decoding="async"
          className="block h-auto w-full object-contain drop-shadow-[0_24px_30px_rgba(0,0,0,0.55)]"
        />
      </div>
    </motion.div>
  )
}

function TitleBar() {
  return (
    <div className="flex h-11 items-center gap-4 border-b border-white/6 bg-[#1c1a17] px-[18px]">
      <div className="flex gap-[7px]" aria-hidden>
        {[0, 1, 2].map((i) => (
          <span key={i} className="size-2.5 rounded-full bg-[#3a3631]" />
        ))}
      </div>
      <span className="truncate font-mono text-[11px] text-text-dim">app.sidereon.xyz / portfolio</span>
      <ul className="ml-auto hidden items-center gap-4 text-[12.5px] font-medium sm:flex">
        {['Portfolio', 'Scanner', 'Hedges', 'Ask'].map((t, i) => (
          <li key={t} className={i === 0 ? 'text-text-light' : 'text-text-dim'}>
            {t}
          </li>
        ))}
      </ul>
    </div>
  )
}

function MainPane() {
  const reduce = useReducedMotion()
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-2.5">
      <p className="font-mono text-[10.5px] tracking-[0.12em] text-text-dim">PORTFOLIO VALUE</p>
      <p className="lp-serif flex items-baseline gap-0.5 text-[clamp(40px,5vw,58px)] leading-none text-[#f7f3ec]">
        <Tween value={Math.floor(BOOK_TOTAL)} from={118000} duration={1.6} delay={0.9} format={(v) => `$${Math.round(v).toLocaleString('en-US')}`} />
        <span className="text-[#5e5a54]">.07</span>
      </p>
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="text-[13px] text-up tabular-nums">+$2,246.24 today</span>
        <span className="rounded-md border border-[#3a342c] bg-[#2a2622] px-2.5 py-1.5 font-mono text-[10px] tracking-[0.08em] text-gold-light">EVENT RISK · MODERATE</span>
        <span className="rounded-md border border-[#3a2c28] bg-[#2a2220] px-2.5 py-1.5 font-mono text-[10px] tracking-[0.08em] text-down">90D VAR −$20,564</span>
      </div>
      <div className="flex h-[130px] items-end gap-[3px] pt-3.5" aria-hidden>
        {BARS.map((h, i) => (
          <motion.span
            key={i}
            className="min-w-0 flex-1 origin-bottom rounded-t-[2px]"
            style={{ height: `${(h / 110) * 100}%`, background: barColor(i) }}
            initial={reduce ? false : { scaleY: 0 }}
            animate={{ scaleY: 1 }}
            transition={{ duration: 0.6, ease: EASE, delay: 0.9 + i * 0.02 }}
          />
        ))}
      </div>
      <p className="font-mono text-[10px] tracking-[0.08em] text-[#5e5a54]">20,000 FUTURES · RUST ENGINE · 3 MS</p>

      <table className="mt-2 w-full table-fixed border-collapse text-left">
        <thead>
          <tr className="border-b border-white/7 font-mono text-[9.5px] tracking-[0.1em] text-[#5e5a54]">
            <th className="pb-2 font-normal">POSITION</th>
            <th className="hidden w-[16%] pb-2 font-normal sm:table-cell">VALUE</th>
            <th className="hidden w-[43%] pb-2 font-normal md:table-cell">BIGGEST EVENT</th>
            <th className="w-[72px] pb-2 text-right font-normal">IF YES</th>
          </tr>
        </thead>
        <tbody>
          {ROWS.map(({ h, ev, pct }, i) => (
            <motion.tr
              key={h.ticker}
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.6, ease: EASE, delay: 1.2 + i * 0.08 }}
              className="h-[46px] border-b border-white/5"
            >
              <td>
                <div className="flex items-center gap-2.5">
                  <Mark name={h.mark} size={24} label={h.name} eager />
                  <div className="min-w-0">
                    <p className="text-[13px] leading-4 font-semibold text-text-light">{h.ticker}</p>
                    <p className="truncate text-[10.5px] text-text-dim">
                      {h.name} · {h.where}
                    </p>
                  </div>
                </div>
              </td>
              <td className="hidden text-[13px] text-[#d6d1c9] tabular-nums sm:table-cell">${h.value.toLocaleString('en-US')}</td>
              <td className="hidden truncate pr-3 text-[12.5px] text-[#bdb7ae] md:table-cell">
                {ev.question.replace('?', '')} · {ev.odds}%
              </td>
              <td className={cn('text-right font-mono text-[12px] tabular-nums', pct < 0 ? 'text-down' : 'text-up')}>
                {pct > 0 ? '+' : '−'}
                {Math.abs(pct).toFixed(1)}%
              </td>
            </motion.tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function EventsPane() {
  return (
    <div className="flex flex-col gap-1 rounded-xl border border-white/6 bg-[#1c1a17] p-[18px] lg:w-[300px] lg:shrink-0 xl:w-[330px]">
      <div className="flex items-center justify-between pb-2.5 font-mono text-[10px] tracking-[0.1em]">
        <span className="text-text-dim">EVENTS THAT MOVE YOU</span>
        <span className="flex items-center gap-1.5 text-up">
          <span className="lp-ping size-1.5 rounded-full bg-up" aria-hidden />
          LIVE
        </span>
      </div>
      <ul className="grid gap-x-6 md:grid-cols-2 lg:grid-cols-1">
        {EVENT_ROWS.map(({ e, h, impact }, i) => (
          <li key={e.id} className={cn('flex flex-col gap-[7px] border-b border-white/5 py-2.5 last:border-b-0', i > 2 && 'max-sm:hidden')}>
            <div className="flex items-center gap-2">
              <VenueMark venue={e.venue} />
              <span className="min-w-0 flex-1 truncate text-[12.5px] text-text-light">{e.question}</span>
              <span className="lp-serif text-[20px] leading-none text-gold-light tabular-nums">{e.odds}%</span>
            </div>
            <div className="h-[3px] overflow-hidden rounded-full bg-[#2e2a26]">
              <motion.div
                className="h-full origin-left rounded-full bg-gradient-to-r from-[#8a5e34] to-[#e3c79a]"
                style={{ width: `${e.odds}%` }}
                initial={{ scaleX: 0 }}
                animate={{ scaleX: 1 }}
                transition={{ duration: 0.9, ease: EASE, delay: 1.3 + i * 0.1 }}
              />
            </div>
            <span className={cn('font-mono text-[9.5px] tracking-[0.06em]', impact < 0 ? 'text-[#b98a7a]' : 'text-up')}>
              {h.ticker} · IF YES {usd(impact)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Product collage under the hero copy (Pen raZE8): app window + floating alert / gap / wallet cards + gold coins. */
export function HeroVisual() {
  const stage = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({ target: stage, offset: ['start end', 'start 25%'] })
  const rotateX = useTransform(scrollYProgress, [0, 1], [6, 0])
  const y = useTransform(scrollYProgress, [0, 1], [60, 0])
  const { ref, play } = usePlaying()
  const xl = useXl()

  return (
    <div ref={ref} id="product" className={cn('relative px-4 sm:px-8', !play && 'lp-paused')}>
      {/* below xl the floating cards sit in a row that overlaps the window's top edge */}
      {!xl && (
        <div className="relative z-20 -mb-6 flex flex-wrap items-center justify-center gap-3 xl:hidden">
          <Float delay={0.9}>
            <PhantomPill />
          </Float>
          <Float delay={1.1}>
            <AlertCard />
          </Float>
          <Float delay={1.3} className="hidden lg:block">
            <GapCard />
          </Float>
        </div>
      )}

      <div
        ref={stage}
        className="relative mx-auto max-w-[1100px] [--side:clamp(0px,calc((100vw-1100px)/2),170px)] [perspective:1800px]"
      >
        {xl && (
          <>
            <Float delay={0.9} className="absolute top-[26px] hidden xl:block" style={{ left: 'calc(56px - var(--side))' }}>
              <PhantomPill />
            </Float>
            <Float delay={1.1} className="absolute top-[300px] hidden xl:block" style={{ left: 'calc(30px - var(--side))' }}>
              <AlertCard />
            </Float>
            <Float delay={1.3} className="absolute top-[80px] hidden xl:block" style={{ right: 'calc(16px - var(--side))' }}>
              <GapCard />
            </Float>
            <Coins className="absolute top-[370px] z-20 hidden w-[290px] xl:block" style={{ right: 'calc(-40px - var(--side))' }} />
          </>
        )}

        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 1, ease: EASE, delay: 0.5 }}
          style={{ rotateX, y, transformOrigin: '50% 0%' }}
          className="relative z-10 overflow-hidden rounded-t-[14px] will-change-transform border border-b-0 border-white/12 bg-[#161412] shadow-[0_40px_90px_rgba(0,0,0,0.65)]"
        >
          <div aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-[18%] bg-gradient-to-b from-transparent to-[#121110]" />
          <TitleBar />
          <div className="flex flex-col gap-7 p-4 pb-10 sm:p-7 sm:pb-16 lg:flex-row">
            <MainPane />
            <EventsPane />
          </div>
        </motion.div>
      </div>
      {!xl && <Coins className="absolute -right-6 -bottom-2 z-20 w-[140px] sm:w-[200px] xl:hidden" />}
    </div>
  )
}
