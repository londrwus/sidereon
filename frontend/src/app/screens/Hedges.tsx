import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion, MotionConfig } from 'motion/react'
import { ArrowUpRightIcon, CheckCircleIcon, InfoIcon, SlidersHorizontalIcon, StampIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { num, prob, relativeTime, shortAddress, usd, VENUE_LABEL } from '@/lib/format'
import { explorerTx } from '@/lib/solana'
import type { EventRisk, HedgeQuote } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useExecuteHedge, type HedgeExecution } from '../components/HedgeTicket'
import { Card, CardTitle, Kpi, Label, NoPortfolio, Segmented, Skel, Spinner, stagger, Tween, usePortfolioGate } from '../components/RiskKit'
import { venueLogo } from '../components/v2/AssetLogo'
import { MarketThumb } from '../components/v2/MarketThumb'
import { downside, protectedUsd, shortQuestion, useRisk } from '../store/risk'
import { useUi } from '../store/ui'

type Coverage = 0.25 | 0.5 | 1
const COVER_WORD: Record<Coverage, string> = { 0.25: 'a quarter', 0.5: 'half', 1: 'all' }

/** Outcome token on Solana when possible, else a Phoenix perp short, else the off-Solana outcome quote. */
async function bestQuote(marketId: string, coverage: number): Promise<HedgeQuote> {
  const q = await api.hedgeQuote({ market_id: marketId, coverage })
  if (q.executable_on_solana) return q
  try {
    const p = await api.hedgeQuote({ instrument: 'perp', market_id: marketId, coverage })
    if ((p.perp_notional_usd ?? 0) > 0) return p
  } catch {
    /* no perp for this event */
  }
  return q
}

const perpName = (q: HedgeQuote) => `${(q.perp_symbol ?? '').replace(/-PERP$/i, '')}-PERP`

function HedgeCell({ q }: { q?: HedgeQuote | null }) {
  if (!q) return <Skel className="h-8 w-36" />
  const perp = q.instrument === 'perp'
  const logo = venueLogo(perp ? 'phoenix' : q.executable_on_solana ? 'jupiter' : q.venue)
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      {logo ? <img src={logo} alt="" width={24} height={24} loading="lazy" decoding="async" className="size-6 shrink-0 rounded-full" /> : <span className="size-6 shrink-0 rounded-full bg-[#2A2724]" />}
      <div className="min-w-0">
        <div className="truncate font-mono text-[12.5px] text-text-light">{perp ? `Short ${perpName(q)}` : `${num(q.shares)} ${q.side.toUpperCase()}`}</div>
        <div className="truncate text-[11px] text-[#8C8880]">
          {perp ? `Phoenix · ${usd(q.perp_notional_usd ?? 0)} notional` : q.executable_on_solana ? 'Jupiter · Solana' : `${VENUE_LABEL[q.venue] ?? q.venue} · off Solana`}
        </div>
      </div>
    </div>
  )
}

function SuggestedRow({ e, q, selected, onSelect, i }: { e: EventRisk; q?: HedgeQuote | null; selected: boolean; onSelect: () => void; i: number }) {
  const placed = useRisk((s) => s.hedges.find((h) => h.market_id === e.market.id))
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, delay: i * 0.06 }}
      onClick={onSelect}
      className={cn(
        'grid cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-3 rounded-[10px] border px-3 py-3 transition-colors sm:grid-cols-[minmax(0,1fr)_90px_170px_64px_92px]',
        selected ? 'border-[#5A4128] bg-[#1C1813]' : 'border-transparent hover:bg-[#1A1918]',
      )}
    >
      <div className="flex min-w-0 items-center gap-3">
        <MarketThumb market={e.market} size={40} rounded />
        <div className="min-w-0">
          <div className="truncate text-[14px] text-text-light">{shortQuestion(e.market.question, 60)}</div>
          <div className="mt-0.5 truncate font-mono text-[10px] tracking-[0.06em] text-[#8C8880] uppercase">
            {VENUE_LABEL[e.market.venue] ?? e.market.venue} · {prob(e.market.prob_yes)}
            {placed && <span className="ml-2 text-up">· {placed.signature ? 'hedged' : 'planned'}</span>}
          </div>
        </div>
      </div>
      <div className="text-right font-mono text-[13px] text-down sm:order-none">{usd(-downside(e))}</div>
      <div className="col-span-2 sm:col-span-1">
        <HedgeCell q={q} />
      </div>
      <div className="hidden text-right font-mono text-[13px] text-text-light sm:block">{q ? usd(q.cost_usd) : '—'}</div>
      <div className="col-span-2 flex items-center justify-between gap-3 sm:col-span-1 sm:justify-end">
        <span className="font-mono text-[12px] text-text-light sm:hidden">{q ? `${usd(q.cost_usd)} cost` : ''}</span>
        <button
          className={cn('btn btn-sm w-[84px]', selected ? 'btn-primary' : 'btn-secondary-dark')}
          onClick={(ev) => {
            ev.stopPropagation()
            onSelect()
          }}
        >
          {selected ? 'Selected' : 'Review'}
        </button>
      </div>
    </motion.div>
  )
}

function PayoffBars({ q }: { q: HedgeQuote }) {
  const groups = [
    { k: 'If it happens', u: q.unhedged.yes_usd, h: q.hedged.yes_usd },
    { k: 'If it doesn’t', u: q.unhedged.no_usd, h: q.hedged.no_usd },
  ]
  const max = Math.max(1, ...groups.flatMap((g) => [Math.abs(g.u), Math.abs(g.h)]))
  const bar = (v: number, hedged: boolean, key: string) => (
    <div className="relative h-3 overflow-hidden rounded-[3px] bg-[#1C1B19]">
      <motion.div
        key={key}
        className="absolute inset-0 origin-left rounded-[3px]"
        style={{ background: v < 0 ? (hedged ? '#9A5341' : '#D9775C') : hedged ? '#5F8A5B' : '#8FBF8A' }}
        initial={{ scaleX: 0 }}
        animate={{ scaleX: Math.max(0.015, Math.abs(v) / max) }}
        transition={{ type: 'spring', stiffness: 160, damping: 26, delay: hedged ? 0.12 : 0 }}
      />
    </div>
  )
  return (
    <div className="flex flex-col gap-5">
      {groups.map((g) => (
        <div key={g.k} className="grid grid-cols-[minmax(0,1fr)_140px] items-center gap-x-5 gap-y-2 sm:grid-cols-[110px_minmax(0,1fr)_150px]">
          <Label className="col-span-2 sm:col-span-1 sm:row-span-2">{g.k}</Label>
          {bar(g.u, false, `${q.market_id}-${q.coverage}-u`)}
          <div className="text-right font-mono text-[12px]">
            <span className="text-[#8C8880]">Unhedged</span> <Tween className={g.u < 0 ? 'text-down' : 'text-up'} value={g.u} format={(v) => usd(v, { sign: true })} duration={0.5} />
          </div>
          {bar(g.h, true, `${q.market_id}-${q.coverage}-h`)}
          <div className="text-right font-mono text-[12px]">
            <span className="text-[#8C8880]">Hedged</span> <Tween className={g.h < 0 ? 'text-down' : 'text-up'} value={g.h} format={(v) => usd(v, { sign: true })} duration={0.5} />
          </div>
        </div>
      ))}
    </div>
  )
}

function Payoff({ e, q }: { e: EventRisk; q?: HedgeQuote | null }) {
  const openHedge = useUi((s) => s.openHedge)
  const { execute, record, signing, connected, walletName } = useExecuteHedge()
  const [result, setResult] = useState<HedgeExecution | null>(null)
  useEffect(() => setResult(null), [e.market.id])
  const perp = q?.instrument === 'perp'
  const offSolana = !!q && !perp && !q.executable_on_solana
  const cents = q && q.price ? Math.round(q.price * 100) : null
  const title = !q
    ? null
    : perp
      ? `Short ${usd(q.perp_notional_usd ?? 0)} of ${perpName(q)}. About ${usd(q.cost_usd)} over 90 days, protects ${usd(q.protected_loss_usd)}.`
      : `Buy ${num(q.shares)} ${q.side.toUpperCase()} at ${cents}¢. Costs ${usd(q.cost_usd)}, pays ${usd(q.payout_usd)} if it ${q.side === 'yes' ? 'happens' : 'doesn’t'}.`
  const save = () => {
    if (!q) return
    record(q, null)
    toast.success('Saved to your hedges', { description: 'Tracked as planned. Your protected total now includes it.' })
  }
  const buy = async () => {
    if (!q) return
    if (offSolana) {
      window.open(e.market.url, '_blank', 'noopener')
      return
    }
    const r = await execute(q)
    if (r) setResult(r)
  }
  return (
    <Card className="flex flex-col gap-6 p-5 sm:p-6">
      <div className="space-y-2">
        <Label className="text-gold">Selected · {shortQuestion(e.market.question, 48)}</Label>
        {title ? <h3 className="font-display text-[22px] leading-snug text-text-light sm:text-[24px]">{title}</h3> : <Skel className="h-8 w-3/4" />}
      </div>
      {q ? <PayoffBars q={q} /> : <Skel className="h-28" />}
      <AnimatePresence>
        {result && (
          <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className={cn('rounded-[10px] border p-3.5 text-[13px]', result.signature ? 'border-[#3E5A3B] bg-[#141A14]' : 'border-[#2A2724] bg-[#121110]')}>
            {result.signature ? (
              <div className="flex flex-wrap items-center gap-2 text-up">
                <CheckCircleIcon weight="fill" className="size-4" /> Hedge submitted
                <a href={explorerTx(result.signature, 'mainnet-beta')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-[11.5px] text-gold-light hover:underline">
                  {shortAddress(result.signature, 8)} <ArrowUpRightIcon className="size-3" />
                </a>
              </div>
            ) : (
              <div className="flex gap-2.5 text-[#D8D4CC]">
                <InfoIcon className="mt-0.5 size-4 shrink-0 text-gold" />
                <span>{result.note}</span>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
      <div className="flex flex-wrap items-center gap-2.5">
        <button className="btn btn-lg btn-accent" disabled={!q || signing} onClick={() => void buy()}>
          {signing && <Spinner />}
          {!q
            ? 'Pricing…'
            : offSolana
              ? `Open on ${VENUE_LABEL[q.venue] ?? q.venue}`
              : !connected
                ? 'Connect wallet to hedge'
                : perp
                  ? `Short ${perpName(q)} on Phoenix · ${usd(q.cost_usd)}`
                  : `Buy ${num(q.shares)} ${q.side.toUpperCase()} on Solana · ${usd(q.cost_usd)}`}
          {offSolana && <ArrowUpRightIcon />}
        </button>
        <button className="btn btn-lg btn-secondary-dark" disabled={!q} onClick={save}>
          Save as planned hedge
        </button>
        <button className="btn btn-lg btn-ghost text-[#A9A49B]" onClick={() => openHedge(e.market.id, q?.instrument)}>
          <SlidersHorizontalIcon /> Fine-tune
        </button>
        <span className="text-[11.5px] text-[#6B6862]">
          {offSolana ? 'Not buyable on Solana yet; track it as planned or buy on the venue.' : connected ? `Signed in ${walletName ?? 'your wallet'} · fee ≈ $0.0004` : 'You review and sign every trade in your wallet.'}
        </span>
      </div>
    </Card>
  )
}

function YourHedges() {
  const hedges = useRisk((s) => s.hedges)
  return (
    <Card className="flex flex-col gap-4 p-5 sm:p-6">
      <CardTitle title="Your hedges" right={<Label className="pt-2">{hedges.filter((h) => h.signature).length} active</Label>} />
      {hedges.length ? (
        <div className="-my-1 divide-y divide-[#24221F]">
          {hedges.map((h) => (
            <div key={h.market_id} className="flex items-start gap-3 py-3">
              <div className="min-w-0 flex-1">
                <Link to={`/app/markets/${encodeURIComponent(h.market_id)}`} className="block truncate text-[13.5px] text-text-light hover:underline">
                  {shortQuestion(h.question, 52)}
                </Link>
                <div className="mt-1 truncate font-mono text-[10.5px] text-[#8C8880]">
                  {h.instrument === 'perp' ? 'PERP SHORT' : `${num(h.shares)} ${h.side.toUpperCase()}`} · {usd(h.cost_usd)} · protects {usd(h.protected_loss_usd)} · {relativeTime(h.at)}
                </div>
              </div>
              {h.signature ? (
                <a href={explorerTx(h.signature, 'mainnet-beta')} target="_blank" rel="noreferrer" className="inline-flex shrink-0 items-center gap-1 text-[12px] text-gold-light hover:underline">
                  Solscan <ArrowUpRightIcon className="size-3" />
                </a>
              ) : (
                <span className="shrink-0 font-mono text-[10px] tracking-[0.08em] text-[#8C8880]">PLANNED</span>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="flex flex-col items-center gap-3 pb-2 text-center">
          <motion.img
            src="/assets/objects/telescope.webp"
            width={150}
            height={150}
            loading="lazy"
            decoding="async"
            alt=""
            className="h-[150px] w-auto object-contain drop-shadow-[0_18px_30px_rgba(0,0,0,0.55)]"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
          />
          <div className="font-display text-[20px] text-text-light">Nothing protected yet</div>
          <p className="max-w-[300px] text-[12.5px] leading-relaxed text-[#8C8880]">Your first hedge takes under a minute and settles on Solana in about 0.4 seconds.</p>
        </div>
      )}
    </Card>
  )
}

function Receipts() {
  const receipts = useRisk((s) => s.receipts)
  const setAttest = useUi((s) => s.setAttest)
  return (
    <Card className="flex flex-col overflow-hidden">
      <div className="relative min-h-[150px] p-5 pr-36 sm:p-6 sm:pr-40" style={{ background: 'radial-gradient(60% 120% at 85% 40%, rgba(122,82,48,0.32), rgba(122,82,48,0) 100%)' }}>
        <img src="/assets/objects/compass.webp" alt="" aria-hidden width={130} height={130} loading="lazy" decoding="async" className="pointer-events-none absolute top-3 right-3 h-[130px] w-auto object-contain drop-shadow-[0_16px_28px_rgba(0,0,0,0.6)]" />
        <Label className="text-gold">Risk receipts</Label>
        <h3 className="mt-2 font-display text-[22px] leading-tight text-text-light">Stamp today’s risk on Solana</h3>
        <p className="mt-1.5 text-[12.5px] text-[#8C8880]">A public, timestamped hash of what you knew.</p>
      </div>
      <div className="flex flex-col gap-1 px-5 pb-5 sm:px-6 sm:pb-6">
        {receipts.length ? (
          <div className="divide-y divide-[#24221F]">
            {receipts.slice(0, 4).map((r) => (
              <div key={r.signature} className="flex items-center gap-3 py-3">
                <CheckCircleIcon className="size-4 shrink-0 text-gold" />
                <div className="min-w-0 flex-1">
                  <div className="font-mono text-[12px] text-text-light">{shortAddress(r.hash, 4)}</div>
                  <div className="mt-0.5 truncate text-[11px] text-[#8C8880]">
                    {new Date(r.at).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })}
                    {r.var95_usd != null && ` · VaR ${usd(-r.var95_usd)}`}
                  </div>
                </div>
                <a href={explorerTx(r.signature, r.cluster)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] text-gold-light hover:underline">
                  Explorer <ArrowUpRightIcon className="size-3" />
                </a>
              </div>
            ))}
          </div>
        ) : (
          <p className="py-3 text-[12.5px] text-[#6B6862]">No receipts yet. Each one hashes your value, VaR and top events into a Solana memo; your holdings stay private.</p>
        )}
        <button className="btn btn-md btn-secondary-dark mt-2 w-full" onClick={() => setAttest(true)}>
          <StampIcon /> Stamp today’s receipt · devnet
        </button>
      </div>
    </Card>
  )
}

export default function Hedges() {
  const gate = usePortfolioGate()
  const [params] = useSearchParams()
  const symbol = params.get('symbol')?.toUpperCase() ?? null
  const preset = useMemo(() => (params.get('markets') ?? params.get('market') ?? '').split(',').filter(Boolean), [params])
  const events = useRisk((s) => s.events)
  const status = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const hedges = useRisk((s) => s.hedges)
  const [coverage, setCoverage] = useState<Coverage>(0.5)
  const [quotes, setQuotes] = useState<Record<string, Record<string, HedgeQuote | null>>>({})
  const [selected, setSelected] = useState<string | null>(null)
  const [pricing, setPricing] = useState(false)
  const seq = useRef(0)

  useEffect(() => {
    if (gate.ready && status === 'idle') void loadEvents()
  }, [gate.ready, status, loadEvents])

  const ranked = useMemo(() => {
    const touches = (e: EventRisk) => (symbol ? e.exposures.some((x) => x.symbol === symbol && Math.min(x.impact_yes_usd, x.impact_no_usd) < 0) : false)
    const score = (e: EventRisk) => (preset.includes(e.market.id) ? 2 : 0) + (touches(e) ? 1 : 0)
    return [...events]
      .filter((e) => downside(e) > 1)
      .sort((a, b) => score(b) - score(a) || downside(b) - downside(a))
      .slice(0, 5)
  }, [events, symbol, preset])

  const ids = ranked.map((e) => e.market.id).join('|')
  useEffect(() => {
    if (!ranked.length) return
    const key = String(coverage)
    const my = ++seq.current
    setPricing(true)
    Promise.all(
      ranked.map((e, i) =>
        new Promise<void>((resolve) => setTimeout(resolve, i * 40))
          .then(() => bestQuote(e.market.id, coverage))
          .then((q) => {
            setQuotes((s) => ({ ...s, [key]: { ...s[key], [e.market.id]: q } }))
          })
          .catch(() => setQuotes((s) => ({ ...s, [key]: { ...s[key], [e.market.id]: null } }))),
      ),
    ).finally(() => my === seq.current && setPricing(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids, coverage])

  useEffect(() => {
    if (!ranked.length) return
    if (!selected || !ranked.some((e) => e.market.id === selected)) setSelected(ranked[0].market.id)
  }, [ranked, selected])

  // Show the previous coverage's quotes (dimmed) until the new ones land.
  const cur = quotes[String(coverage)] ?? {}
  const shown = (id: string) => (id in cur ? cur[id] : Object.values(quotes).find((m) => m[id])?.[id])
  const list = ranked.map((e) => shown(e.market.id)).filter(Boolean) as HedgeQuote[]
  const totalDown = ranked.reduce((s, e) => s + downside(e), 0)
  const prot = protectedUsd(events, hedges)
  const cost = list.reduce((s, q) => s + q.cost_usd, 0)
  const outcomes = list.filter((q) => q.instrument === 'outcome' && q.payout_usd > 0)
  const perDollar = outcomes.length ? outcomes.reduce((s, q) => s + q.cost_usd, 0) / outcomes.reduce((s, q) => s + q.payout_usd, 0) : 0
  const sel = ranked.find((e) => e.market.id === selected) ?? ranked[0]
  const loadingEvents = (status === 'loading' || status === 'idle') && !events.length

  return (
    <MotionConfig reducedMotion="user">
      <motion.div className="flex flex-col gap-5" variants={stagger} initial="hidden" animate="show">
        <motion.div variants={{ hidden: { opacity: 0, y: 8 }, show: { opacity: 1, y: 0 } }} className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="space-y-2">
            <h1 className="font-display text-[40px] leading-none text-text-light">Hedges</h1>
            <p className="text-[13.5px] text-[#A9A49B]">Each hedge is sized so the bad outcome stops hurting. You sign every trade in your own wallet.</p>
          </div>
          {gate.ready && (
            <Segmented<Coverage>
              label="Cover"
              value={coverage}
              onChange={setCoverage}
              options={[
                { value: 0.25, label: '25%' },
                { value: 0.5, label: '50%' },
                { value: 1, label: '100%' },
              ]}
            />
          )}
        </motion.div>

        {gate.loading ? (
          <Skel className="h-[420px] rounded-[14px]" />
        ) : !gate.ready ? (
          <NoPortfolio what="what to hedge and what it costs" image="/assets/objects/telescope.webp" />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Kpi label="Downside across top events" tone="down" loading={loadingEvents} value={<Tween value={-totalDown} format={(v) => usd(v)} />} sub="If each went against you" />
              <Kpi label="Protected so far" tone={prot > 0 ? 'up' : 'dim'} value={<Tween value={prot} format={(v) => usd(v)} />} sub={`${hedges.length} hedge${hedges.length === 1 ? '' : 's'} placed or planned`} />
              <Kpi
                label={`Cost to cover ${COVER_WORD[coverage]}`}
                tone="gold"
                loading={!list.length}
                value={<Tween value={cost} format={(v) => usd(v)} />}
                sub={`${list.length} hedge${list.length === 1 ? '' : 's'} · fees < $0.01`}
              />
              <Kpi label="Average cost per $1" loading={!list.length} value={<Tween value={perDollar * 100} format={(v) => `${Math.round(v)}¢`} />} sub="Outcome tokens, excluding perp margin" />
            </div>

            <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <div className="flex min-w-0 flex-col gap-5">
                <Card className="flex flex-col gap-3 p-5 sm:p-6">
                  <CardTitle
                    title="Suggested hedges"
                    sub={symbol ? `Events that hurt your ${symbol} first` : undefined}
                    right={
                      <Label className="flex items-center gap-2 pt-2">
                        {pricing && <Spinner className="size-3" />} Sorted by dollars at risk
                      </Label>
                    }
                  />
                  <div className="hidden grid-cols-[minmax(0,1fr)_90px_170px_64px_92px] gap-x-4 px-3 pt-2 sm:grid">
                    <Label>Event</Label>
                    <Label className="text-right">Downside</Label>
                    <Label>Hedge</Label>
                    <Label className="text-right">Cost</Label>
                    <span />
                  </div>
                  {loadingEvents ? (
                    <div className="space-y-2">
                      {[0, 1, 2, 3].map((i) => (
                        <Skel key={i} className="h-16" />
                      ))}
                    </div>
                  ) : ranked.length ? (
                    <div className={cn('flex flex-col gap-1 transition-opacity', pricing && 'opacity-90')}>
                      {ranked.map((e, i) => (
                        <SuggestedRow key={e.market.id} e={e} q={shown(e.market.id)} selected={sel?.market.id === e.market.id} onSelect={() => setSelected(e.market.id)} i={i} />
                      ))}
                    </div>
                  ) : (
                    <p className="py-6 text-center text-[13px] text-[#8C8880]">None of the events we track would hurt your portfolio much. We’ll flag it here when that changes.</p>
                  )}
                </Card>
                {sel && <Payoff e={sel} q={shown(sel.market.id)} />}
              </div>
              <div className="flex flex-col gap-5">
                <YourHedges />
                <Receipts />
              </div>
            </div>
            <p className="text-[11.5px] leading-relaxed text-[#5E5B56]">
              An outcome token pays $1 if the event happens and $0 if not; buying the side that pays when you lose turns a scary scenario into a known, small cost. Prediction-market tokens can go to $0 and perps can be liquidated. Not investment advice.
            </p>
          </>
        )}
      </motion.div>
    </MotionConfig>
  )
}
