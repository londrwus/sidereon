import { useRef, type CSSProperties } from 'react'
import { motion, useInView, useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { EASE } from '../../components/utils'
import { Num, VIEWPORT, loss, usd } from './shared'

/*
 * The app's "Protection options" card (screens/Protect.tsx, OptionRow) rebuilt as markup so it stays sharp at any
 * width. Same columns as the app; under 600px of card width the row folds into two lines (event + hit, cover + cost).
 */
type Tier = 'watch' | 'act'

interface Row {
  title: string
  thumb: { src: string; bg?: string; style?: CSSProperties }
  tier: Tier
  venue: string
  odds: number
  note?: string
  hit: number
  get: string
  via: string
  logo: string
  pay: number
}

const JUP = '/assets/venues/jup.webp'

const ROWS: Row[] = [
  {
    title: 'China invades Taiwan by 2027',
    thumb: { src: '/assets/landing/insurance/taiwan.webp' },
    tier: 'watch',
    venue: 'Polymarket',
    odds: 9,
    note: 'Matters above 23%',
    hit: 16435,
    get: '15,999 YES',
    via: 'Jupiter · Solana',
    logo: JUP,
    pay: 1440,
  },
  {
    title: 'Bitcoin hits $100k by 2027',
    thumb: { src: '/assets/tokens/btc.webp', bg: '#F7931A' },
    tier: 'watch',
    venue: 'Polymarket',
    odds: 28,
    note: 'Worth keeping an eye on',
    hit: 11845,
    get: '3,475 NO',
    via: 'Jupiter · Solana',
    logo: JUP,
    pay: 2502,
  },
  {
    title: 'Recession in 2027',
    thumb: { src: '/assets/categories/sm/economy.webp', style: { objectPosition: '88% 70%', transform: 'scale(1.5)', transformOrigin: '88% 70%' } },
    tier: 'watch',
    venue: 'Kalshi',
    odds: 26,
    note: 'Large, but the estimate is uncertain',
    hit: 9957,
    get: 'Short SOL-PERP',
    via: 'Phoenix · $20,249 notional',
    logo: '/assets/venues/phoenix.webp',
    pay: 14,
  },
  {
    title: 'AI bubble burst in 2026',
    thumb: { src: '/assets/landing/insurance/ai-bubble.webp' },
    tier: 'act',
    venue: 'Polymarket',
    odds: 35,
    hit: 7882,
    get: '6,780 YES',
    via: 'Jupiter · Solana',
    logo: JUP,
    pay: 2502,
  },
]

const TIER: Record<Tier, string> = {
  act: 'bg-[#D9775C]/14 text-[#E58C72]',
  watch: 'bg-[#E3C79A]/12 text-[#E3C79A]',
}

/** Same grid on the column labels and the rows. */
const COLS = '@min-[600px]:grid-cols-[minmax(0,1fr)_84px_minmax(0,150px)_60px_86px] @min-[760px]:grid-cols-[minmax(0,1fr)_96px_170px_64px_86px]'

const ROW_DELAY = 0.25
const ROW_STEP = 0.08
/** The first row gets picked once every row is in. */
const PICK_DELAY = ROW_DELAY + ROWS.length * ROW_STEP + 0.35

function ColLabel({ children, className }: { children: string; className?: string }) {
  return <div className={cn('font-mono text-[10px] leading-none tracking-[0.08em] whitespace-nowrap text-[#8C8880] uppercase', className)}>{children}</div>
}

function Thumb({ thumb }: { thumb: Row['thumb'] }) {
  return (
    <span
      className="relative inline-block size-9 shrink-0 overflow-hidden rounded-[8px] ring-1 ring-white/8 @min-[600px]:size-10"
      style={{ background: thumb.bg ?? '#1C1B19' }}
    >
      <img src={thumb.src} alt="" width={40} height={40} loading="lazy" decoding="async" className="size-full object-cover" style={thumb.style} />
    </span>
  )
}

const BTN = 'col-start-1 row-start-1 grid h-9 w-[86px] place-items-center rounded-[8px] border font-sans text-[13px] leading-none font-medium'

function PickButton({ selected, run, reduce }: { selected: boolean; run: boolean; reduce: boolean | null }) {
  return (
    <span aria-hidden className="relative hidden @min-[600px]:grid">
      <span className={cn(BTN, 'border-[#34312e] bg-[#2a2826] text-[#d6d1c9]')}>Review</span>
      {selected && (
        <motion.span
          className={cn(BTN, 'border-[#bdb6a8] text-[#141312] shadow-[inset_0_1px_0_rgba(255,255,255,0.7),0_1px_2px_rgba(0,0,0,0.35)]')}
          style={{ background: 'linear-gradient(180deg, #f4f1ea, #d9d3c7)' }}
          initial={{ opacity: reduce ? 1 : 0 }}
          animate={run ? { opacity: 1 } : undefined}
          transition={{ duration: 0.35, delay: PICK_DELAY, ease: EASE }}
        >
          Selected
        </motion.span>
      )}
    </span>
  )
}

function OptionRow({ r, i, run, selected }: { r: Row; i: number; run: boolean; selected: boolean }) {
  const reduce = useReducedMotion()
  const delay = ROW_DELAY + i * ROW_STEP
  return (
    <motion.li
      initial={reduce ? false : { opacity: 0, y: 10 }}
      animate={run ? { opacity: 1, y: 0 } : undefined}
      transition={{ duration: 0.55, delay, ease: EASE }}
      className={cn('relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-3 rounded-[10px] px-3 py-3 @min-[760px]:gap-x-4', COLS)}
    >
      {selected && (
        <motion.span
          aria-hidden
          className="pointer-events-none absolute inset-0 rounded-[10px] border border-[#5A4128] bg-[#1C1813]"
          initial={{ opacity: reduce ? 1 : 0 }}
          animate={run ? { opacity: 1 } : undefined}
          transition={{ duration: 0.45, delay: PICK_DELAY, ease: EASE }}
        />
      )}

      <div className="relative flex min-w-0 items-center gap-3">
        <Thumb thumb={r.thumb} />
        <div className="min-w-0">
          <div className="line-clamp-2 font-sans text-[14px] leading-[1.3] text-[#F4F2EE]">{r.title}</div>
          <div className="mt-1 flex min-w-0 items-center gap-1.5 font-mono text-[10px] leading-none tracking-[0.06em] whitespace-nowrap text-[#8C8880] uppercase">
            <span className={cn('inline-flex h-[18px] shrink-0 items-center rounded-[4px] px-1.5 tracking-[0.1em]', TIER[r.tier])}>{r.tier}</span>
            <span className="shrink-0">
              {r.venue} · {r.odds}%
            </span>
            {r.note && <span className="hidden truncate text-[#C9AE84] @min-[480px]:inline">· {r.note}</span>}
          </div>
        </div>
      </div>

      <Num
        run={run}
        from={0}
        to={r.hit}
        delay={delay + 0.1}
        duration={0.8}
        format={loss}
        className="relative self-start pt-0.5 text-right font-mono text-[13px] text-[#D9775C] @min-[600px]:self-center @min-[600px]:pt-0"
      />

      <div className="relative flex min-w-0 items-center gap-2.5">
        <img src={r.logo} alt="" width={24} height={24} loading="lazy" decoding="async" className="size-6 shrink-0 rounded-full" />
        <div className="min-w-0">
          <div className="truncate font-mono text-[12.5px] text-[#F4F2EE]">{r.get}</div>
          <div className="truncate font-sans text-[11px] text-[#8C8880]">{r.via}</div>
        </div>
      </div>

      <div className="relative text-right">
        <ColLabel className="mb-1 @min-[600px]:hidden">You pay</ColLabel>
        <Num run={run} to={r.pay} delay={delay + 0.15} duration={0.8} format={usd} className="font-mono text-[13px] text-[#F4F2EE]" />
      </div>

      <PickButton selected={selected} run={run} reduce={reduce} />
    </motion.li>
  )
}

export function ProtectOptions() {
  const ref = useRef<HTMLDivElement>(null)
  const run = useInView(ref, VIEWPORT)
  return (
    <div ref={ref} className="@container h-full">
      <div
        role="img"
        aria-label="Protection options, biggest risk first: China invades Taiwan, Bitcoin hits $100k, recession in 2027, AI bubble bursts, each with its cost and payout"
        className="flex h-full flex-col rounded-[14px] border border-[#D9D4CB] bg-[#161514] px-3 pt-5 pb-3 shadow-[inset_0_0_0_1px_#2A2724] @min-[600px]:px-6 @min-[600px]:pt-6 @min-[600px]:pb-5"
      >
        <div className="flex items-start justify-between gap-4 px-2 @min-[600px]:px-0">
          <h3 className="font-display text-[22px] leading-tight font-normal text-[#F4F2EE]">Protection options</h3>
          <ColLabel className="pt-2.5">Biggest risk first</ColLabel>
        </div>

        <div aria-hidden className={cn('mt-3 hidden gap-x-3 px-3 pt-2 pb-1 @min-[600px]:grid @min-[760px]:gap-x-4', COLS)}>
          <ColLabel>Event</ColLabel>
          <ColLabel className="text-right">If it happens</ColLabel>
          <ColLabel>You get</ColLabel>
          <ColLabel className="text-right">You pay</ColLabel>
          <span />
        </div>

        <ul aria-hidden className="mt-2 flex flex-1 flex-col justify-around gap-1 @min-[600px]:mt-1">
          {ROWS.map((r, i) => (
            <OptionRow key={r.title} r={r} i={i} run={run} selected={i === 0} />
          ))}
        </ul>
      </div>
    </div>
  )
}
