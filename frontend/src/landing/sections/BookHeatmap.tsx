import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion, useInView } from 'motion/react'
import { cn } from '@/lib/utils'
import { CountUp, Eyebrow, PillLink, Reveal, TextReveal } from '../components/primitives'
import { Mark, VenueMark } from '../components/Mark'
import { Tween } from '../components/scene'
import { EASE } from '../components/utils'
import { usePlaying } from '../components/inview'
import './sections.css'
import { EVENTS, HOLDINGS, IMPACT, VENUE_NAME, hedgeCost, usd } from '../data'

type Cell = { r: number; c: number }

const DEFAULT: Cell = { r: 0, c: 1 } // NVDA × AI bubble, the book's single biggest hit
const EMPTY = '#201e1b'

/** Fill strength grows with |$| (−$3,987 ≈ 90% red, −$210 ≈ 16%). */
function cellColor(v: number | null) {
  if (v == null) return EMPTY
  const a = Math.min(0.92, 0.12 + (0.78 * Math.abs(v)) / 4000)
  return v < 0 ? `rgba(181,84,60,${a.toFixed(2)})` : `rgba(95,138,87,${a.toFixed(2)})`
}

/** Diagonal wave order: cells sorted by (row + col), then row; 20ms apart. */
const RANK = (() => {
  const cells = IMPACT.flatMap((row, r) => row.map((_, c) => ({ r, c })))
  cells.sort((a, b) => a.r + a.c - (b.r + b.c) || a.r - b.r)
  const m = new Map<string, number>()
  cells.forEach((x, i) => m.set(`${x.r}-${x.c}`, i))
  return m
})()

const compact = (v: number, sign = v) => `${sign < 0 ? '−' : '+'}$${Math.abs(v)}`

function Tooltip({ cell }: { cell: Cell }) {
  const h = HOLDINGS[cell.r]
  const e = EVENTS[cell.c]
  const v = IMPACT[cell.r][cell.c]
  const side = cell.c <= 1 ? 'left-0' : cell.c === 2 ? 'left-1/2 -translate-x-1/2' : 'right-0'
  const vert = cell.r >= 4 ? 'bottom-[calc(100%+6px)]' : 'top-[calc(100%+6px)]'
  return (
    <motion.div
      layoutId="lp-hm-tip"
      initial={{ opacity: 0, scale: 0.92, y: 6 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.96, transition: { duration: 0.12 } }}
      transition={{ type: 'spring', stiffness: 420, damping: 32 }}
      role="tooltip"
      className={cn('absolute z-30 flex w-[220px] flex-col gap-2 rounded-xl bg-[#f7f5f1] p-4 text-left shadow-[0_18px_40px_rgba(0,0,0,0.5)] sm:w-[250px]', side, vert)}
    >
      <p className="font-mono text-[9.5px] tracking-[0.12em] text-bronze uppercase">
        {h.ticker} × {e.label}
      </p>
      {v == null ? (
        <>
          <p className="lp-serif text-[22px] leading-tight text-text-dark">No exposure</p>
          <p className="text-[12px] text-text-muted">
            {h.ticker} doesn’t move on this event.
          </p>
        </>
      ) : (
        <>
          <p className="lp-serif text-[22px] leading-tight text-text-dark">If YES: {usd(v)}</p>
          <p className="text-[12px] text-text-muted">
            {e.odds}% odds · {VENUE_NAME[e.venue]} · ${e.vol}M traded
          </p>
          {v < 0 ? (
            <PillLink to="/app" variant="accent" size="sm" className="mt-1 w-full">
              Hedge for ${hedgeCost(v, e.odds).toLocaleString('en-US')}
            </PillLink>
          ) : (
            <PillLink to="/app" variant="secondary" size="sm" className="mt-1 w-full">
              Track this upside
            </PillLink>
          )}
        </>
      )}
    </motion.div>
  )
}

function Heatmap() {
  const ref = useRef<HTMLDivElement>(null)
  const seen = useInView(ref, { once: true, amount: 0.3 })
  const [active, setActive] = useState<Cell>(DEFAULT)
  const [hover, setHover] = useState<Cell | null>(null)
  const [tipReady, setTipReady] = useState(false)
  // the wave takes ~0.75s; the tooltip pops on the highlighted cell 0.8s after it lands
  useEffect(() => {
    if (!seen) return
    const t = window.setTimeout(() => setTipReady(true), 1550)
    return () => window.clearTimeout(t)
  }, [seen])

  const dim = (r: number | null, c: number | null) =>
    hover != null && !(r != null && r === hover.r) && !(c != null && c === hover.c) ? 'opacity-40' : 'opacity-100'

  return (
    <div
      ref={ref}
      className="relative rounded-2xl border border-white/8 bg-[#191715] p-3 shadow-[0_30px_70px_rgba(0,0,0,0.5)] sm:p-5"
      onPointerLeave={() => setHover(null)}
    >
      <div className="grid grid-cols-[30px_repeat(5,minmax(0,1fr))] gap-1 sm:grid-cols-[104px_repeat(5,minmax(0,1fr))] sm:gap-1.5 xl:grid-cols-[150px_repeat(5,minmax(0,1fr))]">
        <p className="hidden pt-0.5 font-mono text-[9.5px] tracking-[0.12em] text-[#6b6862] sm:block">IF YES, IN $</p>
        <span className="sm:hidden" />
        {EVENTS.map((e, c) => (
          <div key={e.id} className={cn('flex min-w-0 flex-col gap-1.5 px-0.5 pb-2 transition-opacity duration-300 sm:px-1', dim(null, c))}>
            <span className="flex items-center gap-1 sm:gap-1.5">
              <VenueMark venue={e.venue} size={14} className="max-sm:hidden" />
              <span className="lp-serif text-[16px] leading-none text-gold-light sm:text-[20px]">
                {seen ? <Tween value={e.odds} from={0} format={(v) => `${Math.round(v)}%`} /> : '0%'}
              </span>
            </span>
            <span className="text-[10px] leading-tight text-[#bdb7ae] sm:text-[12.5px]">{e.label}</span>
          </div>
        ))}

        {HOLDINGS.map((h, r) => (
          <div key={h.ticker} className="contents">
            <div className={cn('flex items-center gap-2.5 transition-opacity duration-300', dim(r, null))}>
              <Mark name={h.mark} size={26} label={h.name} />
              <span className="hidden text-[14px] font-medium text-text-light sm:inline">{h.ticker}</span>
            </div>
            {IMPACT[r].map((v, c) => {
              const isActive = active.r === r && active.c === c
              const delay = (RANK.get(`${r}-${c}`) ?? 0) * 0.02
              return (
                <div key={c} className={cn('relative transition-opacity duration-300', dim(r, c), isActive && 'z-20 opacity-100')}>
                  <motion.button
                    type="button"
                    aria-label={`${h.ticker} if ${EVENTS[c].label} resolves yes: ${v == null ? 'no exposure' : usd(v)}`}
                    aria-pressed={isActive}
                    onPointerEnter={() => {
                      setHover({ r, c })
                      setActive({ r, c })
                      setTipReady(true)
                    }}
                    onFocus={() => {
                      setActive({ r, c })
                      setTipReady(true)
                    }}
                    onClick={() => {
                      setActive({ r, c })
                      setTipReady(true)
                    }}
                    style={{ backgroundColor: EMPTY }}
                    className={cn(
                      'lp-focus relative isolate grid h-11 w-full place-items-center overflow-hidden rounded-md font-mono text-[9.5px] tabular-nums sm:h-[62px] sm:rounded-lg sm:text-[12px]',
                      isActive && tipReady ? 'shadow-[inset_0_0_0_1.5px_#e3c79a]' : 'shadow-[inset_0_0_0_1px_transparent]',
                      v == null ? 'text-[#4a4640]' : v < 0 ? 'text-[#f3d6cb]' : 'text-[#d3e6cd]',
                    )}
                  >
                    {v != null && (
                      <motion.span
                        aria-hidden
                        className="absolute inset-0 -z-10"
                        style={{ backgroundColor: cellColor(v) }}
                        initial={{ opacity: 0 }}
                        animate={seen ? { opacity: 1 } : undefined}
                        transition={{ duration: 0.5, ease: 'easeOut', delay: 0.15 + delay }}
                      />
                    )}
                    {v == null ? '·' : seen ? <Tween value={v} from={0} duration={0.9} delay={0.15 + delay} format={(x) => compact(Math.round(x), v)} /> : ''}
                  </motion.button>
                  <AnimatePresence>{isActive && tipReady && <Tooltip cell={{ r, c }} />}</AnimatePresence>
                </div>
              )
            })}
          </div>
        ))}
      </div>
    </div>
  )
}

/** Gold pocket compass: sways slowly on its bail (a full turn would spin the bail too). */
function Compass({ className }: { className?: string }) {
  const { ref, play } = usePlaying()
  return (
    <motion.div
      ref={ref}
      initial={{ opacity: 0, y: 30 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true }}
      transition={{ duration: 1.1, ease: EASE }}
      className={cn(className, !play && 'lp-paused')}
    >
      {/* CSS sway on a promoted wrapper (compositor); the shadowed img inside is rasterized once, not re-blurred per frame */}
      <div className="lp-sx-loop lp-sx-sway7">
        <img
          src="/assets/objects/compass.webp"
          alt=""
          aria-hidden
          draggable={false}
          width={533}
          height={698}
          loading="lazy"
          decoding="async"
          className="pointer-events-none block h-auto w-full drop-shadow-[0_30px_40px_rgba(0,0,0,0.55)] select-none"
        />
      </div>
    </motion.div>
  )
}

const FIGURES = [
  { label: '90-day value at risk', value: <CountUp to={-20564} from={0} duration={1.2} format={(v) => usd(Math.round(v))} />, cls: 'text-down' },
  { label: 'Biggest driver', value: 'Recession 2027', cls: 'text-[#f4f2ee]' },
  { label: 'Best hedge / $1', value: 'AI bubble · 23¢', cls: 'text-gold-light' },
]

/** 02 · Your book × the odds (Pen eY63q): every holding against every event, in dollars. */
export function BookHeatmap() {
  return (
    <section id="portfolio" aria-label="Your book against the odds" className="relative scroll-mt-20 overflow-hidden bg-[#121110]">
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(110%_130%_at_15%_85%,rgba(122,82,48,0.25),transparent_70%)]" />
      <div className="relative mx-auto grid max-w-[1440px] gap-10 px-4 pt-[clamp(72px,8.3vw,120px)] pb-[clamp(64px,8vw,120px)] sm:px-10 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)] lg:gap-14 lg:px-16 xl:grid-cols-[400px_minmax(0,1fr)]">
        <div className="flex flex-col gap-5">
          <Eyebrow className="text-gold-light">02 · Your book × the odds</Eyebrow>
          <TextReveal
            as="h2"
            text={'See what moves\nyour book.'}
            className="lp-serif text-[44px] leading-[1] tracking-[-0.02em] text-[#f7f3ec] sm:text-[clamp(52px,4.45vw,64px)]"
          />
          <Reveal delay={0.2}>
            <p className="text-[17px] text-[#a9a49b] sm:text-[18px]">Every position, every event, in dollars.</p>
          </Reveal>
          <dl className="pt-[22px]">
            {FIGURES.map((f, i) => (
              <Reveal key={f.label} delay={0.25 + i * 0.08} className="flex items-center justify-between gap-4 border-t border-white/8 py-3.5">
                <dt className="font-mono text-[10px] tracking-[0.12em] text-text-dim uppercase">{f.label}</dt>
                <dd className={cn('lp-serif text-[20px] sm:text-[22px]', f.cls)}>{f.value}</dd>
              </Reveal>
            ))}
          </dl>
          <Compass className="mx-auto hidden w-[200px] pt-4 lg:block xl:w-[260px]" />
        </div>
        <div className="relative">
          <Reveal y={40}>
            <Heatmap />
          </Reveal>
          <Compass className="mx-auto mt-8 w-[130px] sm:w-[170px] lg:hidden" />
        </div>
      </div>
    </section>
  )
}
