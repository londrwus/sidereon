import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion, useInView, useReducedMotion, useScroll, useTransform } from 'motion/react'
import { MagnifyingGlassIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { CountUp, Eyebrow, PillLink, Reveal, TextReveal } from '../components/primitives'
import { Tween } from '../components/scene'
import { ShaderBg } from '../components/ShaderBg'
import { EASE } from '../components/utils'
import { MARKETS, type Category, type Market } from '../data'

const TABS = ['Movers', 'Gaps', 'New', 'Ending soon'] as const
type Tab = (typeof TABS)[number]
const FILTERS: Category[] = ['Macro', 'Crypto', 'Tech', 'Politics']

/** Same template on the header and every row; columns drop out below lg / md. */
const COLS =
  'grid-cols-[minmax(0,1fr)_48px_48px] gap-3 sm:grid-cols-[minmax(0,1fr)_64px_64px_64px] md:grid-cols-[minmax(0,1fr)_80px_72px_72px_60px_76px] lg:grid-cols-[minmax(0,1fr)_92px_76px_76px_64px_112px_80px_132px_76px] xl:grid-cols-[minmax(0,1fr)_104px_84px_76px_70px_112px_92px_150px_84px]'

const gapOf = (m: Market) => (m.kalshi == null ? null : Math.abs(m.poly - m.kalshi))

function arrange<T extends Market>(list: T[], tab: Tab) {
  const l = [...list]
  if (tab === 'Gaps') return l.filter((m) => gapOf(m) != null).sort((a, b) => (gapOf(b) ?? 0) - (gapOf(a) ?? 0))
  if (tab === 'New') return l.sort((a, b) => a.listed - b.listed)
  if (tab === 'Ending soon') return l.sort((a, b) => a.endsIn - b.endsIn)
  return l
}

type Bar = { k: number; h: number }
type Live = Market & { bars: Bar[] }
let barKey = 0
const withBars = (m: Market): Live => ({ ...m, bars: m.spark.map((h) => ({ k: barKey++, h })) })

/** Every 2.4s (while on screen) one market's Polymarket odds move 1-2 pts; its 7D spark gets a new bar. */
function useLiveMarkets(run: boolean) {
  const reduce = useReducedMotion()
  const [markets, setMarkets] = useState(() => MARKETS.map(withBars))
  const [tick, setTick] = useState<{ id: string; n: number } | null>(null)
  useEffect(() => {
    if (!run || reduce) return
    const id = window.setInterval(() => {
      const m = MARKETS[Math.floor(Math.random() * MARKETS.length)]
      const step = (Math.random() < 0.55 ? 1 : -1) * (Math.random() < 0.7 ? 1 : 2)
      setMarkets((all) =>
        all.map((x) => {
          if (x.id !== m.id) return x
          const poly = Math.min(95, Math.max(5, x.poly + step))
          const d = poly - x.poly
          const last = x.bars[x.bars.length - 1].h
          return {
            ...x,
            poly,
            d24: x.d24 + d,
            vol: Math.round((x.vol + 0.1) * 10) / 10,
            bars: [...x.bars.slice(1), { k: barKey++, h: Math.min(26, Math.max(4, last + d * 2)) }],
          }
        }),
      )
      setTick((t) => ({ id: m.id, n: (t?.n ?? 0) + 1 }))
    }, 2400)
    return () => window.clearInterval(id)
  }, [run, reduce])
  return { markets, tick }
}

function Delta({ d, className }: { d: number; className?: string }) {
  return (
    <span className={cn('font-mono text-[12px] tabular-nums', d > 0 ? 'text-down' : d < 0 ? 'text-up' : 'text-text-dim', className)}>
      {d > 0 ? '▲' : d < 0 ? '▼' : '—'} {Math.abs(d)}
    </span>
  )
}

function GapPill({ gap }: { gap: number | null }) {
  if (gap == null) return <span className="font-mono text-[10px] tracking-[0.1em] text-[#5e5a54]">SOLO</span>
  const hot = gap >= 4
  return (
    <motion.span
      key={gap}
      initial={hot ? { scale: 1, boxShadow: '0 0 0 0 rgba(227,199,154,0.55)' } : false}
      whileInView={hot ? { scale: [1, 1.12, 1], boxShadow: ['0 0 0 0 rgba(227,199,154,0.55)', '0 0 0 6px rgba(227,199,154,0)', '0 0 0 0 rgba(227,199,154,0)'] } : undefined}
      viewport={{ once: true }}
      transition={{ duration: 0.7, ease: 'easeOut' }}
      className={cn('inline-block rounded-[5px] px-2 py-1 font-mono text-[10px] tracking-[0.1em]', hot ? 'bg-[#3a2c1c] text-gold-light' : 'bg-[#26231f] text-text-dim')}
    >
      {gap} PTS
    </motion.span>
  )
}

function Spark({ bars, hot }: { bars: Bar[]; hot: boolean }) {
  return (
    <span className="flex h-[26px] items-end gap-[3px]" aria-hidden>
      <AnimatePresence initial={false} mode="popLayout">
        {bars.map(({ k, h }, i) => (
          <motion.span
            key={k}
            layout
            initial={{ scaleY: 0, opacity: 0 }}
            animate={{ scaleY: 1, opacity: 1 }}
            exit={{ opacity: 0, width: 0 }}
            transition={{ duration: 0.4, ease: EASE }}
            className="w-[7px] origin-bottom rounded-[1px]"
            style={{ height: h, background: i < bars.length - 3 ? '#3e3a35' : hot ? '#e3c79a' : '#8c7a62' }}
          />
        ))}
      </AnimatePresence>
    </span>
  )
}

function Row({ m, i, selected, flash, onSelect }: { m: Live; i: number; selected: boolean; flash: number; onSelect: () => void }) {
  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, transition: { duration: 0.15 } }}
      transition={{ duration: 0.5, ease: EASE, delay: i * 0.06 }}
      onPointerEnter={onSelect}
      onFocus={onSelect}
      className={cn(
        'relative grid min-h-[68px] items-center border-b px-4 py-2.5 sm:py-0 transition-colors duration-300 last:border-b-0 sm:px-5',
        COLS,
        selected ? 'border-transparent bg-[#2a221a] shadow-[inset_0_0_0_1px_#c69a5b]' : 'border-white/5',
      )}
    >
      {flash > 0 && (
        <motion.span
          key={flash}
          aria-hidden
          className="pointer-events-none absolute inset-0 bg-[#c69a5b]"
          initial={{ opacity: 0.22 }}
          animate={{ opacity: 0 }}
          transition={{ duration: 0.6, ease: 'easeOut' }}
        />
      )}
      <div className="relative flex min-w-0 items-center gap-3">
        <img
          src={`/assets/categories/${m.thumb}.webp`}
          alt=""
          aria-hidden
          loading="lazy"
          className="h-10 w-[60px] shrink-0 rounded-lg border border-white/10 object-cover"
        />
        <div className="min-w-0">
          <p className="line-clamp-2 text-[13.5px] leading-[17px] font-medium text-text-light sm:truncate sm:text-[14px]">{m.title}</p>
          <p className="mt-[3px] truncate font-mono text-[9px] tracking-[0.12em] text-[#6b6862] uppercase">
            {m.category} · ends {m.ends}
          </p>
        </div>
      </div>
      <Tween value={m.poly} duration={0.4} format={(v) => `${Math.round(v)}%`} className="lp-serif text-[20px] text-[#f7f3ec] sm:text-[22px]" />
      <span className={cn('lp-serif text-[20px] tabular-nums sm:text-[22px]', m.kalshi == null ? 'text-[#5e5a54]' : 'text-[#bdb7ae]')}>
        {m.kalshi == null ? '—' : `${m.kalshi}%`}
      </span>
      <span className="hidden sm:block">
        <GapPill gap={gapOf(m)} />
      </span>
      <Delta d={m.d24} className="hidden md:block" />
      <span className="hidden lg:block">
        <Spark bars={m.bars} hot={selected} />
      </span>
      <span className="hidden font-mono text-[12px] text-[#bdb7ae] tabular-nums lg:block">${m.vol.toFixed(1)}M</span>
      <span className="hidden gap-1.5 lg:flex">
        {m.linked.map((t) => (
          <span key={t} className="rounded-[5px] border border-white/8 bg-[#24211e] px-[7px] py-1 font-mono text-[10px] text-[#d6d1c9]">
            {t}
          </span>
        ))}
      </span>
      <span className="hidden justify-end md:flex">
        <PillLink to="/app" size="sm" variant={selected ? 'accent' : 'secondary-dark'} className="h-8 px-3 text-[12.5px]" tabIndex={-1}>
          Hedge
        </PillLink>
      </span>
    </motion.li>
  )
}

function ScannerWindow() {
  const ref = useRef<HTMLDivElement>(null)
  const inView = useInView(ref, { amount: 0.3 })
  const seen = useInView(ref, { once: true, amount: 0.15 })
  const { markets, tick } = useLiveMarkets(inView)
  const [tab, setTab] = useState<Tab>('Movers')
  const [filter, setFilter] = useState<Category | null>(null)
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<string | null>(null)

  const rows = useMemo(() => {
    const s = q.trim().toLowerCase()
    const base = markets.filter(
      (m) =>
        (!filter || m.category === filter) &&
        (!s || m.title.toLowerCase().includes(s) || m.linked.some((t) => t.toLowerCase().includes(s)) || m.category.toLowerCase().includes(s)),
    )
    const out = arrange(base, tab)
    // the default Movers view is the six biggest-interest markets; the politics one shows when filtered or searched
    return (!filter && !s && tab === 'Movers' ? out.filter((m) => m.category !== 'Politics') : out).slice(0, 6)
  }, [markets, tab, filter, q])

  const selected = rows.find((r) => r.id === sel)?.id ?? rows[0]?.id

  return (
    <div ref={ref} className="overflow-hidden rounded-[14px] border border-[#0b0a09] bg-[#161412] shadow-[0_30px_60px_-20px_rgba(18,17,16,0.45)]">
      <div className="flex flex-col gap-3 border-b border-white/6 bg-[#1c1a17] px-3 py-3 sm:px-5 md:h-[60px] md:flex-row md:items-center md:gap-2 md:py-0">
        <div role="tablist" aria-label="Scanner views" className="flex gap-1 overflow-x-auto">
          {TABS.map((t) => (
            <button
              key={t}
              role="tab"
              type="button"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={cn(
                'lp-focus relative shrink-0 rounded-[7px] px-3 py-[7px] text-[13px] font-medium whitespace-nowrap transition-colors',
                tab === t ? 'text-text-light' : 'text-text-dim hover:text-[#d6d1c9]',
              )}
            >
              {tab === t && (
                <motion.span layoutId="lp-scan-tab" className="absolute inset-0 rounded-[7px] border border-white/10 bg-[#2e2a26]" transition={{ type: 'spring', stiffness: 400, damping: 34 }} />
              )}
              <span className="relative">{t}</span>
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2 md:ml-auto">
          <div className="hidden gap-2 lg:flex">
            {FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                aria-pressed={filter === f}
                onClick={() => setFilter((x) => (x === f ? null : f))}
                className={cn(
                  'lp-focus rounded-md border px-2.5 py-1.5 text-[12px] transition-colors',
                  filter === f ? 'border-gold/60 bg-[#3a2c1c] text-gold-light' : 'border-white/10 text-[#bdb7ae] hover:border-white/25 hover:text-text-light',
                )}
              >
                {f}
              </button>
            ))}
          </div>
          <label className="flex h-9 w-full items-center gap-2 rounded-lg border border-white/8 bg-[#121110] px-3 focus-within:border-gold/50 md:w-[260px]">
            <MagnifyingGlassIcon className="size-[15px] shrink-0 text-text-dim" aria-hidden />
            <span className="sr-only">Search markets or tickers</span>
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search markets or tickers…"
              className="min-w-0 flex-1 bg-transparent text-[12.5px] text-text-light outline-none placeholder:text-[#6b6862]"
            />
            <span className="hidden font-mono text-[10px] text-[#6b6862] sm:inline">⌘K</span>
          </label>
        </div>
      </div>

      <div className={cn('grid h-9 items-center border-b border-white/6 px-4 font-mono text-[9.5px] tracking-[0.12em] text-[#6b6862] sm:px-5', COLS)}>
        <span>MARKET</span>
        <span>
          <span className="sm:hidden">POLY</span>
          <span className="hidden sm:inline">POLYMARKET</span>
        </span>
        <span>KALSHI</span>
        <span className="hidden sm:block">GAP</span>
        <span className="hidden md:block">24H</span>
        <span className="hidden lg:block">7D</span>
        <span className="hidden lg:block">VOLUME</span>
        <span className="hidden lg:block">LINKED</span>
        <span className="hidden md:block" />
      </div>

      <ul className="min-h-[420px] sm:min-h-[408px]" aria-live="off">
        {seen && (
          <AnimatePresence initial mode="popLayout">
            {rows.map((m, i) => (
              <Row key={m.id} m={m} i={i} selected={m.id === selected} flash={tick?.id === m.id ? tick.n : 0} onSelect={() => setSel(m.id)} />
            ))}
          </AnimatePresence>
        )}
        {seen && rows.length === 0 && <li className="grid h-[136px] place-items-center text-[13px] text-text-dim">No markets match “{q || filter}”.</li>}
      </ul>
    </div>
  )
}

function ScopeCard() {
  const ref = useRef<HTMLDivElement>(null)
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start end', 'end start'] })
  const y = useTransform(scrollYProgress, [0, 1], [12, -12])
  return (
    <div ref={ref} className="relative isolate h-[260px] overflow-hidden rounded-2xl bg-[#0b0a09] sm:h-[300px]">
      <ShaderBg variant="stage" seed={2} className="opacity-70" />
      <div aria-hidden className="absolute inset-0 bg-[radial-gradient(60%_70%_at_50%_35%,rgba(138,94,52,0.35),transparent)]" />
      <motion.img
        src="/assets/objects/telescope.webp"
        alt="Antique brass telescope"
        style={{ y }}
        className="absolute inset-x-0 top-0 mx-auto h-[92%] w-auto object-contain drop-shadow-[0_20px_30px_rgba(0,0,0,0.6)]"
      />
      <div aria-hidden className="absolute inset-0 bg-[linear-gradient(180deg,transparent_50%,rgba(11,10,9,0.9))]" />
      <div className="absolute inset-x-[22px] bottom-[22px] flex flex-col gap-1.5">
        <p className="flex items-center gap-2 font-mono text-[10.5px] tracking-[0.12em] text-gold-light">
          <span className="lp-live-dot size-1.5 rounded-full bg-up" aria-hidden />
          WATCHING <CountUp to={1462} from={1200} />
          MARKETS
        </p>
        <p className="text-[14px] font-medium text-text-light">
          Top mover: Fed cuts in January <span className="text-gold-light">▲ 12 pts</span>
        </p>
      </div>
    </div>
  )
}

const STATS: { to?: number; text?: string; fmt?: (v: number) => string; label: string }[] = [
  { to: 1462, label: 'live markets, refreshed every minute' },
  { to: 147, label: 'tickers linked to events' },
  { to: 2, fmt: (v) => `${Math.round(v)} venues`, label: 'Polymarket + Kalshi, one view' },
  { text: '< 1s', label: 'from odds move to your P&L' },
]

/** 01 · Market scanner (Pen CRhPU). */
export function Scanner() {
  return (
    <section id="scanner" aria-label="Market scanner" className="scroll-mt-20 bg-paper">
      <div className="mx-auto max-w-[1440px] px-4 pt-[clamp(72px,7.8vw,112px)] pb-[clamp(64px,7.2vw,104px)] sm:px-10 lg:px-16">
        <div className="grid items-end gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,520px)]">
          <div className="flex flex-col gap-[18px]">
            <Eyebrow>01 · Market scanner</Eyebrow>
            <TextReveal
              as="h2"
              text={'Find the gap\nbefore it closes.'}
              className="lp-serif text-[44px] leading-[0.98] tracking-[-0.02em] text-text-dark sm:text-[clamp(52px,5vw,72px)]"
            />
            <Reveal delay={0.25}>
              <p className="text-[17px] text-text-muted sm:text-[18px]">Movers and cross-venue gaps, linked to tickers.</p>
            </Reveal>
          </div>
          <Reveal delay={0.1}>
            <ScopeCard />
          </Reveal>
        </div>

        <Reveal className="mt-10" y={40}>
          <ScannerWindow />
        </Reveal>

        <div className="mt-10 grid grid-cols-2 gap-y-6 pt-2 lg:grid-cols-4">
          {STATS.map((s, i) => (
            <Reveal key={s.label} delay={i * 0.08} className="flex flex-col gap-1.5 border-l border-line-light pt-[18px] pl-4 sm:pl-5">
              <p className="lp-serif text-[34px] leading-none text-text-dark sm:text-[44px]">
                {s.to != null ? <CountUp to={s.to} format={s.fmt} /> : s.text}
              </p>
              <p className="text-[13px] text-text-muted sm:text-[13.5px]">{s.label}</p>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  )
}
