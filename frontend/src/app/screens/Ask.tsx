import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion, MotionConfig, useReducedMotion } from 'motion/react'
import { ChartLineUpIcon, EraserIcon, ShieldCheckIcon, SparkleIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { LogoMark } from '@/components/brand/Logo'
import { api } from '@/lib/api'
import { EXAMPLE_BELIEFS } from '@/lib/fixtures'
import { compactUsd, prob, usd, VENUE_LABEL } from '@/lib/format'
import type { BeliefResult } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ChatComposer, ChatThread } from '../components/Chat'
import { Card, Label, rise, Skel, Spinner, stagger, Tween } from '../components/RiskKit'
import { MarketThumb } from '../components/v2/MarketThumb'
import { DUR, EASE, enterCls, iVar, useFirstVisit } from '../motion'
import { useChat } from '../store/chat'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'

const signedUsd = (v: number) => usd(v, { sign: true })
const evFmt = (v: number) => `${v >= 0 ? '+' : '−'}$${Math.abs(v).toFixed(2)}`
const money = (v: number) => usd(v)
/** Panel swap inside the result card: fade out fast, fade in at the UI speed */
const swap = { initial: { opacity: 0 }, animate: { opacity: 1, transition: { duration: DUR.ui, ease: EASE } }, exit: { opacity: 0, transition: { duration: DUR.fast } } } as const

const EXAMPLES = ['The Fed cuts in January', 'Bitcoin hits $120k this year', 'A SOL ETF is approved in Q1', 'Recession next year', ...EXAMPLE_BELIEFS.slice(4)]

/** Local mirror of the backend's sizing, used optimistically while a new conviction is re-priced. */
function localSizing(you: number, crowd: number, total: number) {
  const shrunk = 0.5 * you + 0.5 * crowd
  const ev = crowd > 0 ? shrunk / crowd - 1 : 0
  const kelly = crowd < 1 ? Math.max(0, (shrunk - crowd) / (1 - crowd)) / 4 : 0
  return { ev, stake: Math.min(kelly * total, total * 0.02) }
}

/** "You believe: X (about 65% likely)." -> "X" (the backend restates the claim; the mock prefixes "Not: "). */
function cleanClaim(s: string) {
  const c = s
    .replace(/^you (believe|think)[:,]?\s*/i, '')
    .replace(/\s*\(about \d+% likely\)\.?$/i, '')
    .replace(/^Not:\s*/i, 'not ')
    .replace(/[.?]$/, '')
    .trim()
  return /^[A-Z][a-z]/.test(c) ? c.charAt(0).toLowerCase() + c.slice(1) : c
}

function Scale({ crowd, you, onChange }: { crowd: number; you: number; onChange: (v: number) => void }) {
  const lo = Math.min(crowd, you)
  const hi = Math.max(crowd, you)
  const gap = Math.round((you - crowd) * 100)
  const spring = { type: 'spring', stiffness: 380, damping: 34 } as const
  return (
    <div className="-mx-3 overflow-x-clip px-3 pt-10 pb-6">
      <div className="relative h-5">
        <div className="absolute inset-x-0 top-1/2 h-[3px] -translate-y-1/2 rounded-full bg-[#2A2724]" />
        <motion.div
          className="absolute inset-x-0 top-1/2 h-[3px] origin-left -translate-y-1/2 rounded-full bg-gradient-to-r from-[#8C8880] to-[#E3C79A] will-change-transform"
          initial={{ x: `${crowd * 100}%`, scaleX: 0 }}
          animate={{ x: `${lo * 100}%`, scaleX: hi - lo }}
          transition={spring}
        />
        {[
          { k: 'Crowd', v: crowd, color: 'text-text-light', knob: 'bg-[#F4F2EE] border-[#141312]', below: false },
          { k: 'You', v: you, color: 'text-gold-light', knob: 'bg-[#E3C79A] border-[#141312]', below: Math.abs(you - crowd) < 0.1 },
        ].map((m) => (
          <motion.div key={m.k} className="pointer-events-none absolute inset-x-0 top-1/2 h-0 will-change-transform" initial={{ x: `${crowd * 100}%` }} animate={{ x: `${m.v * 100}%` }} transition={spring}>
            <div className={cn('absolute left-0 -translate-x-1/2 text-center whitespace-nowrap', m.below ? 'top-3.5' : 'bottom-3.5')}>
              <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase">{m.k}</div>
              <div className={cn('font-display text-[20px] leading-none', m.color)}>{prob(m.v)}</div>
            </div>
            <div className={cn('absolute left-0 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 shadow-[0_2px_8px_rgba(0,0,0,0.6)]', m.knob)} />
          </motion.div>
        ))}
        <input
          type="range"
          min={2}
          max={98}
          step={1}
          value={Math.round(you * 100)}
          onChange={(e) => onChange(Number(e.target.value) / 100)}
          aria-label="How sure are you"
          className="absolute inset-0 h-full w-full cursor-grab opacity-0 active:cursor-grabbing"
        />
      </div>
      <div className="relative mt-2 flex justify-between font-mono text-[10px] text-[#6B6862]">
        <span>0%</span>
        <motion.span className="pointer-events-none absolute inset-x-0 top-0 h-0 will-change-transform" initial={false} animate={{ x: `${((lo + hi) / 2) * 100}%` }} transition={spring}>
          <span className="absolute left-0 -translate-x-1/2 rounded-[5px] border border-[#3A3226] bg-[#1F1B16] px-2 py-0.5 text-[10.5px] whitespace-nowrap text-gold-light">
            {Math.abs(gap) < 3 ? 'you agree' : `${Math.abs(gap)} pts apart`}
          </span>
        </motion.span>
        <span>100%</span>
      </div>
      <p className="mt-3 font-mono text-[10px] tracking-[0.08em] text-[#6B6862]">DRAG · HOW SURE ARE YOU?</p>
    </div>
  )
}

function Result({ r, conviction, setConviction, busy }: { r: BeliefResult; conviction: number; setConviction: (v: number) => void; busy: boolean }) {
  const navigate = useNavigate()
  const total = usePortfolio((s) => s.portfolio?.total_value_usd ?? 0)
  const top = r.markets[0]
  const crowd = r.market_prob
  const fresh = Math.abs(conviction - r.user_prob) < 0.005
  const local = localSizing(conviction, crowd, total)
  const ev = fresh ? r.ev_per_dollar : local.ev
  const stake = fresh ? r.kelly_stake_usd : local.stake
  const side = r.direction.toUpperCase()
  const totalVol = r.markets.reduce((s, m) => s + m.market.volume_usd, 0)
  const hurt = [...r.holdings_affected].sort((a, b) => a.impact_usd - b.impact_usd)
  const worst = hurt[0] && hurt[0].impact_usd < 0 ? hurt[0] : null
  const exposureSyms = hurt.filter((h) => Math.abs(h.impact_usd) >= 1).slice(0, 2).map((h) => h.symbol)
  const interp = cleanClaim(r.interpretation)
  const canBuy = !!top && stake >= 1
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0, transition: { duration: DUR.enter, ease: EASE } }}
      exit={{ opacity: 0, transition: { duration: DUR.fast } }}
      className={cn('flex flex-col gap-6 transition-opacity duration-[240ms]', busy && 'opacity-80')}
    >
      <p className="font-display text-[22px] leading-[1.3] text-text-light sm:text-[24px]">
        You believe <span className="text-gold-light">{interp}</span>, about {Math.round(conviction * 100)}% likely.{' '}
        {r.markets.length ? <>The market says {prob(crowd)}.</> : <span className="text-[#8C8880]">No live market prices this yet.</span>}
      </p>
      {!r.markets.length && (
        <div className="flex items-start gap-3 rounded-[10px] border border-[#2A2724] bg-[#121110] p-4 text-[13px] text-[#A9A49B]">
          <img src="/assets/objects/telescope.webp" alt="" width={48} height={48} loading="lazy" decoding="async" className="h-12 w-auto shrink-0 object-contain" />
          <span>{r.narrative} Try naming the event more directly (“Nvidia below $100 by June”), or ask the analyst on the right.</span>
        </div>
      )}

      {r.markets.length > 0 && <Scale crowd={crowd} you={conviction} onChange={setConviction} />}

      {r.markets.length > 0 && (
        <div>
          <Label>
            {r.markets.length} market{r.markets.length > 1 ? 's' : ''} price this · {compactUsd(totalVol)} traded
          </Label>
          <div className="mt-2 divide-y divide-[#24221F]">
            {r.markets.map((m, i) => (
              <div key={m.market.id} className={enterCls(i, 8)} style={iVar(i, { ['--m-delay' as string]: '100ms' })}>
                <Link to={`/app/explore/${encodeURIComponent(m.market.id)}`} className="group m-press -mx-2 flex items-center gap-3.5 rounded-[8px] px-2 py-3 transition-colors hover:bg-[#1A1918]">
                  <MarketThumb market={m.market} size={44} rounded />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[14px] text-[#E4E0D8] transition-colors group-hover:text-text-light">{m.market.question}</div>
                    <div className="mt-1 font-mono text-[10px] tracking-[0.06em] text-[#8C8880] uppercase">
                      {VENUE_LABEL[m.market.venue] ?? m.market.venue} · match {m.relevance.toFixed(2)}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="font-display text-[24px] leading-none text-text-light">{prob(m.market.prob_yes)}</div>
                    <div className="mt-1 font-mono text-[9.5px] tracking-[0.08em] text-[#6B6862]">MARKET</div>
                  </div>
                </Link>
              </div>
            ))}
          </div>
        </div>
      )}

      {r.markets.length > 0 && (
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="m-enter rounded-[12px] border border-[#2A2724] bg-[#121110] p-4" style={iVar(0, { ['--m-delay' as string]: '180ms' })}>
          <Label>Your exposure</Label>
          <div className={cn('mt-2 font-display text-[28px] leading-none', r.portfolio_impact_usd < 0 ? 'text-down' : r.portfolio_impact_usd > 0 ? 'text-up' : 'text-text-light')}>
            <Tween value={r.portfolio_impact_usd} format={signedUsd} duration={0.5} enter={0.8} delay={0.2} />
          </div>
          <div className="mt-2 truncate text-[11.5px] text-[#8C8880]">{exposureSyms.length ? `${exposureSyms.join(' + ')} if you’re right` : 'Your holdings barely move on this'}</div>
        </div>
        <div className="m-enter rounded-[12px] border border-[#2A2724] bg-[#121110] p-4" style={iVar(1, { ['--m-delay' as string]: '180ms' })}>
          <Label>Your edge · per $1 on {side}</Label>
          <div className={cn('mt-2 font-display text-[28px] leading-none transition-colors duration-[240ms]', ev > 0.005 ? 'text-up' : ev < -0.005 ? 'text-down' : 'text-text-light')}>
            <Tween value={ev} format={evFmt} duration={0.12} enter={0.8} delay={0.24} />
          </div>
          <div className="mt-2 truncate text-[11.5px] text-[#8C8880]">
            You {Math.round(conviction * 100)}% · crowd {prob(crowd)}
          </div>
        </div>
        <div className="m-enter rounded-[12px] border border-[#2A2724] bg-[#121110] p-4" style={iVar(2, { ['--m-delay' as string]: '180ms' })}>
          <Label>Suggested stake</Label>
          <div className="mt-2 font-display text-[28px] leading-none text-gold-light">
            <Tween value={stake} format={money} duration={0.12} enter={0.8} delay={0.28} />
          </div>
          <div className="mt-2 truncate text-[11.5px] text-[#8C8880]">{stake >= 1 ? 'Max 2% of your portfolio' : 'No edge at your odds'}</div>
        </div>
      </div>
      )}

      <div className="flex flex-wrap items-center gap-2.5">
        {top && (
          <button
            className={cn('btn btn-lg', canBuy ? 'btn-primary' : 'btn-secondary-dark')}
            onClick={() => navigate(`/app/explore/${encodeURIComponent(top.market.id)}?side=${r.direction}${canBuy ? `&amount=${Math.round(stake)}` : ''}`)}
          >
            <span className="tabular">{canBuy ? `Buy ${side} · ${usd(stake)}` : `Buy ${side}`}</span>
          </button>
        )}
        {top && (
          <button className="btn btn-lg btn-secondary-dark" onClick={() => navigate(`/app/future?belief=${encodeURIComponent(`${top.market.id}:${r.direction}`)}`)}>
            <ChartLineUpIcon /> See my future
          </button>
        )}
        {worst && (
          <button className="btn btn-lg btn-secondary-dark" onClick={() => navigate(`/app/protect?symbol=${encodeURIComponent(worst.symbol)}`)}>
            <ShieldCheckIcon /> Protect my {worst.symbol} instead
          </button>
        )}
        <span className="font-mono text-[10px] tracking-[0.08em] text-[#6B6862]">NOT ADVICE · YOU SIGN EVERY TRADE</span>
      </div>
    </motion.div>
  )
}

function ResultSkeleton() {
  return (
    <motion.div key="loading" {...swap} className="space-y-6">
      <Skel className="h-7 w-11/12" />
      <Skel className="h-7 w-2/3" />
      <Skel className="mt-10 h-1 w-full" />
      <div className="space-y-3 pt-4">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-3">
            <Skel className="size-11" />
            <Skel className="h-4 flex-1" />
            <Skel className="h-6 w-12" />
          </div>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <Skel key={i} className="h-[104px] rounded-[12px]" />
        ))}
      </div>
    </motion.div>
  )
}

// Visual-first: one picture per step, a 2-line caption. No paragraphs.
function HowItWorks() {
  const steps: { n: string; t: string; c: string; art: string; obj?: boolean }[] = [
    { n: '01', t: 'Say it', c: '“The Fed cuts in January”', art: '/assets/categories/md/economy.webp' },
    { n: '02', t: 'See the crowd’s odds', c: 'Live Polymarket · Kalshi', art: '/assets/objects/telescope.webp', obj: true },
    { n: '03', t: 'Back it or protect', c: 'You sign every trade', art: '/assets/objects/coins.webp', obj: true },
  ]
  return (
    <motion.div key="empty" {...swap} className="grid gap-3 sm:grid-cols-3">
      {steps.map(({ n, t, c, art, obj }, i) => (
        <div key={n} className="m-enter overflow-hidden rounded-[12px] border border-[#2A2724] bg-[#121110]" style={iVar(i, { ['--m-delay' as string]: '200ms' })}>
          <div className="relative grid h-[104px] place-items-center overflow-hidden bg-[#161514]">
            {obj ? (
              <img src={art} alt="" width={96} height={96} loading="lazy" decoding="async" className="h-[84px] w-auto object-contain drop-shadow-[0_10px_18px_rgba(0,0,0,0.6)]" />
            ) : (
              <img src={art} alt="" loading="lazy" decoding="async" className="absolute inset-0 size-full object-cover opacity-80" />
            )}
            <span className="absolute top-2.5 left-2.5 rounded-[5px] bg-[#121110]/80 px-1.5 py-0.5 font-mono text-[10px] text-gold">{n}</span>
          </div>
          <div className="p-4">
            <div className="font-display text-[18px] leading-tight text-text-light">{t}</div>
            <div className="mt-1 truncate font-mono text-[10.5px] tracking-[0.06em] text-[#8C8880] uppercase">{c}</div>
          </div>
        </div>
      ))}
    </motion.div>
  )
}

function Belief() {
  const [params, setParams] = useSearchParams()
  const [text, setText] = useState(params.get('belief') ?? params.get('q') ?? '')
  const [res, setRes] = useState<BeliefResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [conviction, setConviction] = useState<number | null>(null)
  const lastText = useRef('')
  const seq = useRef(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const first = useFirstVisit('ask-examples')

  const run = async (t: string, c?: number | null) => {
    const v = t.trim()
    if (!v) return
    const my = ++seq.current
    lastText.current = v
    setBusy(true)
    try {
      const r = await api.belief({ text: v, conviction: c ?? undefined })
      if (my !== seq.current) return
      setRes(r)
      if (c == null) setConviction(r.user_prob)
    } catch (e) {
      if (my === seq.current) toast.error(e instanceof Error ? e.message : 'Could not price that hunch.')
    } finally {
      if (my === seq.current) setBusy(false)
    }
  }

  useEffect(() => {
    const b = params.get('belief') ?? params.get('q')
    if (b) {
      setText(b)
      void run(b)
      setParams({}, { replace: true })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (conviction == null || !res || !lastText.current) return
    if (Math.abs(conviction - res.user_prob) < 0.005) return
    const t = setTimeout(() => void run(lastText.current, conviction), 260)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conviction])

  const submit = (t: string) => {
    setText(t)
    setConviction(null)
    setRes(null)
    void run(t)
  }

  return (
    <>
      <Card className="relative overflow-hidden">
        <div className="absolute inset-0 bg-cover bg-center opacity-55" style={{ backgroundImage: 'url(/assets/paintings/foresight-1280.webp)' }} aria-hidden />
        <div className="absolute inset-0 bg-gradient-to-b from-[#0E0D0C]/40 via-[#0E0D0C]/75 to-[#0E0D0C]/95" aria-hidden />
        <div className="relative flex flex-col gap-5 p-5 sm:p-7">
          <div className="space-y-2">
            <div className="font-mono text-[10px] tracking-[0.1em] text-gold-light uppercase">Ask · beliefs vs the market</div>
            <h1 className="font-display text-[38px] leading-none text-text-light sm:text-[44px]">Price your hunch.</h1>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              submit(text)
            }}
            className="flex items-center gap-3 rounded-[10px] border border-[#5A4128] bg-[#0E0D0C]/90 py-1.5 pr-1.5 pl-4 transition-colors duration-[240ms] focus-within:border-[#8A5E34]"
          >
            <SparkleIcon className="size-4 shrink-0 text-gold" />
            <input
              ref={inputRef}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="I think AI chip stocks crash before summer"
              aria-label="Your hunch"
              className="min-w-0 flex-1 bg-transparent py-2 text-[15px] text-text-light outline-none placeholder:text-[#6B6862]"
            />
            <button type="submit" className="btn btn-md btn-accent" disabled={!text.trim() || (busy && !res)}>
              {busy && !res && <Spinner label="Pricing" className="text-current" />}
              Price it
            </button>
          </form>
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((b, i) => (
              <button key={b} onClick={() => submit(b)} className={cn('btn btn-sm btn-secondary-dark h-8 px-3 text-[12.5px] font-normal', first && enterCls(i))} style={iVar(i, { ['--m-delay' as string]: '160ms' })}>
                {b}
              </button>
            ))}
          </div>
        </div>
      </Card>

      <Card className="p-5 sm:p-7">
        <AnimatePresence mode="wait">
          {res && conviction != null ? (
            <Result key={res.interpretation} r={res} conviction={conviction} setConviction={setConviction} busy={busy} />
          ) : busy ? (
            <ResultSkeleton />
          ) : (
            <HowItWorks />
          )}
        </AnimatePresence>
      </Card>
    </>
  )
}

function Analyst() {
  const clear = useChat((s) => s.clear)
  const has = useChat((s) => s.turns.length > 0)
  return (
    <Card className="flex h-[640px] flex-col overflow-hidden lg:sticky lg:top-[84px] lg:h-[calc(100dvh-120px)] lg:min-h-[600px]">
      <div className="flex items-center justify-between gap-3 border-b border-[#2A2724] px-5 py-4">
        <div className="flex min-w-0 items-center gap-3">
          <div className="grid size-10 shrink-0 place-items-center rounded-full border border-[#2A2724] bg-[#1A1918] text-gold-light">
            <LogoMark size={18} />
          </div>
          <div className="min-w-0">
            <div className="font-display text-[19px] leading-tight text-text-light">Analyst</div>
            <div className="truncate text-[12px] text-[#8C8880]">Grounded in your holdings and live odds</div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {has && (
            <button onClick={clear} className="m-fade-in btn btn-sm btn-ghost size-7 px-0 text-[#8C8880]" aria-label="New chat" title="New chat">
              <EraserIcon />
            </button>
          )}
          <span className="rounded-[6px] border border-[#3A3226] px-2 py-1 font-mono text-[9.5px] tracking-[0.1em] text-gold-light">CLAUDE · MCP</span>
        </div>
      </div>
      <ChatThread className="px-5 pt-5" emptyTitle="Ask anything about your money." />
      <div className="border-t border-[#2A2724] p-4">
        <ChatComposer />
      </div>
    </Card>
  )
}

export default function Ask() {
  const ready = usePortfolio((s) => !!s.portfolio?.holdings.length)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  useEffect(() => {
    if (ready && eventsStatus === 'idle') void loadEvents()
  }, [ready, eventsStatus, loadEvents])
  const reduceMotion = useReducedMotion()
  // first visit only (revisits get the route rise); reduced motion: everything is simply there
  const firstVisit = useFirstVisit('ask') && !reduceMotion
  return (
    <MotionConfig reducedMotion="user">
      <motion.div variants={stagger} initial={firstVisit ? 'hidden' : false} animate="show" className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_460px]">
        <motion.div variants={rise} className="flex min-w-0 flex-col gap-5">
          <Belief />
        </motion.div>
        <Analyst />
      </motion.div>
    </MotionConfig>
  )
}
