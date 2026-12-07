import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { ArrowRightIcon, ArrowUpRightIcon, CaretRightIcon, InfoIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { Slider } from '@/components/ui/slider'
import { api } from '@/lib/api'
import { compactUsd, num, pct, prob, shortAddress, usd, VENUE_LABEL } from '@/lib/format'
import { explorerTx } from '@/lib/solana-lite'
import { useWallet, walletSends } from '@/lib/wallet'
import { setDeeplinkContext } from '@/lib/walletDeeplink'
import type { Connection, Transaction, VersionedTransaction } from '@solana/web3.js'
import { FULL_PATHS } from '@/lib/engine'
import type { EventRisk, HedgeQuote, Market, PricePoint } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useConnectWallet } from '../components/WalletButton'
import { DUR, EASE, GrowBar, iVar, Orbit, Reveal, Stagger, StaggerItem, staggerDelay, SuccessBurst, Ticker } from '../motion'
import { AssetLogo } from '../components/v2/AssetLogo'
import { cents, cleanQuestion, deltaLabel, deltaTone, endsLabel, flashClass, marketPath, MarketArt, MarketThumb, noPrice, useFlash, VenueMark, yesPrice } from '../components/v2/MarketThumb'
import { OddsChart } from '../components/v2/OddsChart'
import { usePortfolio } from '../store/portfolio'
import { useDragFlag, useWhatIf } from '../hooks/useWhatIf'
import { peekWideRiskEvents, useRisk, wideRiskEvents } from '../store/risk'
import { useUi } from '../store/ui'

type ExposureWithLogo = EventRisk['exposures'][number] & { logo_url?: string | null }
type Side = 'yes' | 'no'
const RANGES = [
  { k: '1D', interval: '1d' },
  { k: '1W', interval: '1w' },
  { k: '1M', interval: '1m' },
  { k: 'ALL', interval: 'max' },
] as const

const STOP = new Set('will the a an be by in on of to for at before after end than more less any is are does do this that market price yes no'.split(' '))
function similarity(a: string, b: string) {
  const tok = (q: string) => new Set(q.toLowerCase().replace(/\*\*/g, '').replace(/[^a-z0-9$%. ]+/g, ' ').split(/\s+/).filter((w) => w.length > 1 && !STOP.has(w)))
  const A = tok(a)
  const B = tok(b)
  if (!A.size || !B.size) return 0
  let i = 0
  for (const t of A) if (B.has(t)) i++
  return i / (A.size + B.size - i)
}

/** Same flow as the hedge ticket: sign with the wallet, send raw, confirm in the background. */
function useSignAndSend() {
  const { signTransaction, sendTransaction, wallet } = useWallet()
  return async (tx: Transaction | VersionedTransaction, conn: Connection) => {
    if (signTransaction && !walletSends(wallet?.adapter, conn.rpcEndpoint)) {
      const signed = await signTransaction(tx)
      const sig = await conn.sendRawTransaction(signed.serialize(), { skipPreflight: false, maxRetries: 3 })
      void conn.confirmTransaction(sig, 'confirmed').catch(() => undefined)
      return sig
    }
    return sendTransaction(tx, conn)
  }
}

function Panel({ className, children }: { className?: string; children: ReactNode }) {
  return <section className={cn('rounded-xl border border-[#2A2724] bg-[#161514]', className)}>{children}</section>
}

function H2({ children, sub, right }: { children: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="font-display text-[24px] leading-tight text-text-light">{children}</h2>
        {sub && <p className="mt-1 text-[13px] text-text-dim">{sub}</p>}
      </div>
      {right}
    </div>
  )
}

function Tag({ children, gold, href, title }: { children: ReactNode; gold?: boolean; href?: string; title?: string }) {
  const cls = cn(
    'inline-flex h-[22px] items-center rounded-[5px] border px-2 font-mono text-[10px] tracking-[0.08em] whitespace-nowrap uppercase',
    gold ? 'border-[#5A4128] bg-[#2A1E12]/60 text-gold-light' : 'border-[#2E2B28] bg-[#0E0D0C]/60 text-text-dim',
  )
  if (href)
    return (
      <a href={href} target="_blank" rel="noreferrer" title={title} className={cn(cls, 'gap-1 transition-colors hover:border-[#8A6A3F] hover:text-gold-light')}>
        {children}
        <ArrowUpRightIcon className="size-3" />
      </a>
    )
  return <span className={cls}>{children}</span>
}

/** Selected-segment pill that slides between options (shared layout on one small element). */
function SegPill({ id, dep }: { id: string; dep: unknown }) {
  return <motion.span layoutId={id} layoutDependency={dep} transition={{ duration: DUR.ui, ease: EASE }} className="absolute inset-0 rounded-md bg-[#2A2724]" />
}

const fmtSignedUsd = (v: number) => usd(v, { sign: true })

// ------------------------------------------------------------------------------------------- odds chart

/** `side`: the outcome the page is looking at (outcome rows, ticket, this panel's toggle); NO plots 1 - P(YES) */
function OddsPanel({ market, twin, side, onSide }: { market: Market; twin: Market | null; side: Side; onSide: (s: Side) => void }) {
  const [range, setRange] = useState<(typeof RANGES)[number]>(RANGES[2])
  const [data, setData] = useState<PricePoint[] | null>(null)
  const [twinData, setTwinData] = useState<PricePoint[] | null>(null)
  useEffect(() => {
    let alive = true
    setData(null)
    api
      .history(market.id, range.interval, market.prob_yes)
      .then((d) => alive && setData(d))
      .catch(() => alive && setData([]))
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [market.id, range])
  useEffect(() => {
    if (!twin) return
    let alive = true
    api
      .history(twin.id, range.interval, twin.prob_yes)
      .then((d) => alive && setTwinData(d))
      .catch(() => alive && setTwinData(null))
    return () => {
      alive = false
    }
  }, [twin, range])
  const flip = side === 'no'
  const shown = useMemo(() => (data && flip ? data.map((pt) => ({ ...pt, p: 1 - pt.p })) : data), [data, flip])
  const twinShown = useMemo(() => (twinData && flip ? twinData.map((pt) => ({ ...pt, p: 1 - pt.p })) : twinData), [twinData, flip])
  const now = flip ? 1 - market.prob_yes : market.prob_yes
  const first = shown?.[0]?.p
  const move = shown?.length && first != null ? now - first : null
  return (
    <Panel className="p-5 md:p-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
          <h2 className="font-display text-[24px] leading-tight text-text-light">How the odds moved</h2>
          <span className="flex items-center gap-2 font-mono text-[11px] text-text-light">
            <span className={cn('h-0.5 w-3.5 rounded', flip ? 'bg-down' : 'bg-gold-light')} /> {VENUE_LABEL[market.venue]} {side.toUpperCase()} {prob(now)}
          </span>
          {twin && (
            <span className="flex items-center gap-2 font-mono text-[11px] text-text-light">
              <span className="h-0.5 w-3.5 rounded bg-[#8C8880]" /> {VENUE_LABEL[twin.venue]} {side.toUpperCase()} {prob(flip ? 1 - twin.prob_yes : twin.prob_yes)}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <div className="flex gap-0.5 rounded-lg border border-[#2A2724] bg-[#121110] p-0.5" role="tablist" aria-label="Outcome">
            {(['yes', 'no'] as const).map((s) => (
              <button
                key={s}
                role="tab"
                aria-selected={side === s}
                onClick={() => onSide(s)}
                className={cn(
                  'm-press h-7 rounded-md px-2.5 font-mono text-[10.5px] transition-colors duration-200',
                  side === s ? (s === 'yes' ? 'bg-up/12 text-up' : 'bg-down/12 text-down') : 'text-text-dim hover:text-text-light',
                )}
              >
                {s.toUpperCase()}
              </button>
            ))}
          </div>
          <div className="flex gap-0.5 rounded-lg border border-[#2A2724] bg-[#121110] p-0.5" role="tablist">
            {RANGES.map((r) => (
              <button
                key={r.k}
                role="tab"
                aria-selected={range.k === r.k}
                onClick={() => setRange(r)}
                className={cn('m-press relative h-7 rounded-md px-2.5 font-mono text-[10.5px] transition-colors duration-200', range.k === r.k ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
              >
                {range.k === r.k && <SegPill id="md-range" dep={range.k} />}
                <span className="relative">{r.k}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
      {move != null && Math.abs(move) >= 0.005 && (
        <p key={range.k} className="m-fade-in mb-2 font-mono text-[11px] text-text-dim">
          {side.toUpperCase()} {prob(first)} → {prob(now)} <span className={deltaTone(move * 100)}>({deltaLabel(move * 100)})</span> over {range.k === 'ALL' ? 'its life' : range.k}
        </p>
      )}
      {/* skeleton -> chart crossfade in one grid cell, then the line draws in (again on each range switch) */}
      <Reveal ready={data !== null} skeleton={<div className="h-[240px] rounded-lg bg-white/[0.03]" />}>
        {shown !== null && (
          <OddsChart
            data={shown}
            compare={twin && twinShown ? { label: VENUE_LABEL[twin.venue], data: twinShown } : null}
            label={`${VENUE_LABEL[market.venue]} ${side.toUpperCase()}`}
            tone={flip ? 'down' : 'gold'}
            height={240}
            replayKey={range.k}
            drawDelay={0.1}
          />
        )}
      </Reveal>
    </Panel>
  )
}

// ------------------------------------------------------------------------------------------- what it means

function MeaningPanel({ risk, hasPortfolio }: { risk: EventRisk | null | undefined; hasPortfolio: boolean }) {
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const rows = useMemo(
    () => [...((risk?.exposures ?? []) as ExposureWithLogo[])].sort((a, b) => Math.max(Math.abs(b.impact_yes_usd), Math.abs(b.impact_no_usd)) - Math.max(Math.abs(a.impact_yes_usd), Math.abs(a.impact_no_usd))),
    [risk],
  )
  const holdings = usePortfolio((s) => s.portfolio?.holdings)
  const classOf = (sym: string) => holdings?.find((h) => h.symbol === sym)?.asset_class
  return (
    <Panel className="p-5 md:p-6">
      <H2 sub="Estimated move in each holding if this resolves">What it means for you</H2>
      {risk === undefined ? (
        <div className="space-y-3">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-11 rounded-lg bg-white/[0.03]" />
          ))}
        </div>
      ) : !hasPortfolio ? (
        <div className="m-fade-in flex flex-col items-start gap-3 rounded-lg border border-dashed border-[#2E2B28] p-5 sm:flex-row sm:items-center">
          <img src="/assets/objects/astrolabe.webp" alt="" className="size-14 object-contain" />
          <p className="flex-1 text-[13.5px] text-text-dim">Connect your accounts or load the demo portfolio to see what this outcome does to each holding, in dollars.</p>
          <button className="btn btn-sm btn-primary" onClick={() => void loadDemo()} disabled={demoLoading}>
            {demoLoading && <Orbit className="text-current" label="Loading the demo portfolio" />} Load demo
          </button>
        </div>
      ) : !rows.length ? (
        <p className="m-fade-in rounded-lg border border-[#2A2724] px-4 py-5 text-[13.5px] text-text-dim">None of your holdings moves with this market in a way we can measure. Trade it on its own merits.</p>
      ) : (
        // rows stagger in once when the impacts land (40 ms steps, capped); a refresh with the same holdings never replays
        <Stagger className="m-fade-in">
          <div className="grid grid-cols-[minmax(0,1fr)_76px_76px] gap-3 border-b border-[#2A2724] pb-2 font-mono text-[10px] tracking-[0.1em] text-text-dim sm:grid-cols-[minmax(0,1fr)_110px_110px]">
            <span />
            <span className="text-right">IF YES</span>
            <span className="text-right">IF NO</span>
          </div>
          {rows.map((x, i) => (
            <StaggerItem
              key={x.holding_id}
              i={i}
              className="grid grid-cols-[minmax(0,1fr)_76px_76px] items-center gap-3 border-b border-[#232120] py-3 sm:grid-cols-[minmax(0,1fr)_110px_110px]"
            >
              <div className="flex min-w-0 items-center gap-3">
                <AssetLogo symbol={x.symbol} logoUrl={x.logo_url} assetClass={classOf(x.symbol)} size={30} />
                <div className="min-w-0">
                  <div className="text-[14px] font-medium text-text-light">{x.symbol}</div>
                  <div className="truncate text-[12.5px] text-text-dim" title={x.rationale}>
                    {x.rationale}
                  </div>
                </div>
              </div>
              <span className={cn('text-right font-mono text-[13px] tabular', x.impact_yes_usd < 0 ? 'text-down' : 'text-up')}>{usd(x.impact_yes_usd, { sign: true })}</span>
              <span className={cn('text-right font-mono text-[13px] tabular', x.impact_no_usd < 0 ? 'text-down' : 'text-up')}>{usd(x.impact_no_usd, { sign: true })}</span>
            </StaggerItem>
          ))}
          {risk && (
            <StaggerItem i={rows.length} className="grid grid-cols-[minmax(0,1fr)_76px_76px] items-center gap-3 pt-3 sm:grid-cols-[minmax(0,1fr)_110px_110px]">
              <span className="font-mono text-[10px] tracking-[0.1em] text-text-dim">WHOLE PORTFOLIO</span>
              <Ticker
                value={risk.portfolio_impact_yes_usd}
                format={fmtSignedUsd}
                from={0}
                delay={staggerDelay(rows.length)}
                className={cn('text-right font-mono text-[14px] font-medium', risk.portfolio_impact_yes_usd < 0 ? 'text-down' : 'text-up')}
              />
              <Ticker
                value={risk.portfolio_impact_no_usd}
                format={fmtSignedUsd}
                from={0}
                delay={staggerDelay(rows.length)}
                className={cn('text-right font-mono text-[14px] font-medium', risk.portfolio_impact_no_usd < 0 ? 'text-down' : 'text-up')}
              />
            </StaggerItem>
          )}
        </Stagger>
      )}
    </Panel>
  )
}

// ------------------------------------------------------------------------------------------- what-if

function Kpi({ label, base, cur, fmt, goodWhenUp, live, sub, signTone }: { label: string; base: number | null; cur: number | null; fmt: (v: number) => string; goodWhenUp: boolean; live?: boolean; sub?: ReactNode; signTone?: boolean }) {
  const changed = base != null && cur != null && Math.abs(cur - base) > Math.max(1e-4, Math.abs(base) * 0.002)
  const better = changed && (cur! > base! ? goodWhenUp : !goodWhenUp)
  const tone = signTone && cur != null ? (cur > 0.5 ? 'text-up' : cur < -0.5 ? 'text-down' : 'text-text-light') : !changed ? 'text-text-light' : better ? 'text-up' : 'text-down'
  return (
    <div className="rounded-lg border border-[#2A2724] bg-[#121110] p-4">
      <div className="font-mono text-[10px] tracking-[0.1em] text-text-dim">{label}</div>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        {changed && <span className="m-fade-in font-mono text-[12px] text-[#6B6862] tabular line-through decoration-[#4A4844]">{fmt(base!)}</span>}
        {cur == null ? (
          <span className="h-7 w-24 rounded bg-white/[0.04]" />
        ) : (
          // motion-value text: follows the slider (short tween while dragging), zero React renders per frame
          <Ticker value={cur} format={fmt} from={false} duration={live ? 0.18 : 0.7} className={cn('m-fade-in font-display text-[26px] leading-none transition-colors duration-300', tone)} />
        )}
      </div>
      {sub && <div className="mt-1.5 truncate text-[11.5px] text-[#6B6862]">{sub}</div>}
    </div>
  )
}

const horizonTag = (h: number) => (h >= 365 ? '1Y' : h % 30 === 0 ? `${h / 30}M` : `${h}D`)

/**
 * "What if this resolves YES / the odds were x%": the portfolio's futures re-run in the browser (WebAssembly on the
 * cached risk model) on every slider step, no server round trip. Markets outside the portfolio's top events are
 * modelled as an extra event (one GET /risk/model?market_ids= per market, cached).
 */
function WhatIf({ market }: { market: Market }) {
  const [q, setQ] = useState(market.prob_yes)
  const [dragging, startDrag] = useDragFlag()
  const horizon = useRisk((s) => s.horizon)
  useEffect(() => setQ(market.prob_yes), [market.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const atMarket = Math.abs(q - market.prob_yes) < 0.005
  const overrides = useMemo(() => (atMarket ? undefined : { [market.id]: q }), [atMarket, market.id, q])
  const wi = useWhatIf({ horizon, overrides, marketId: market.id, preview: dragging })
  const base = wi.base
  const cur = atMarket ? base : wi.sim
  const pnl = cur && base ? cur.expected_usd - base.expected_usd : null
  const tag = horizonTag(horizon)
  const resolved = q >= 0.995 ? 'YES' : q <= 0.005 ? 'NO' : null

  const presets = [
    { label: 'Resolves NO', v: 0 },
    { label: '1 in 4', v: 0.25 },
    { label: `Market · ${prob(market.prob_yes)}`, v: market.prob_yes },
    { label: 'Likely', v: 0.75 },
    { label: 'Resolves YES', v: 1 },
  ]
  const marketPos = Math.round(market.prob_yes * 100)
  return (
    <Panel className="p-5 md:p-6">
      <H2
        sub={
          wi.source === 'wasm'
            ? `Drag: ${num(FULL_PATHS)} futures of your portfolio re-run on this device at every step`
            : `Drag to re-run ${num(FULL_PATHS)} futures of your portfolio at any probability`
        }
        right={
          <div className="flex items-center gap-3">
            {wi.pending && <Orbit size={16} label="Re-running your futures" />}
            <span className="font-display text-[26px] text-text-dim tabular">{prob(market.prob_yes)}</span>
            <ArrowRightIcon className="size-4 text-text-dim" />
            <span className="font-display text-[34px] leading-none text-gold-light tabular" data-testid="whatif-prob">
              {resolved ?? prob(q)}
            </span>
          </div>
        }
      >
        {resolved ? `What if this resolves ${resolved}?` : 'What if the odds were different?'}
      </H2>
      <div className="relative py-3">
        <Slider
          className="gold-slider"
          min={0}
          max={100}
          step={1}
          value={[Math.round(q * 100)]}
          onPointerDown={startDrag}
          onValueChange={(v) => setQ(v[0] / 100)}
          aria-label="What-if probability"
        />
        <span className="pointer-events-none absolute top-1/2 h-4 w-px -translate-y-1/2 bg-[#8C8880]" style={{ left: `${marketPos}%` }} title="Market odds" />
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {presets.map((p) => {
          const on = Math.abs(q - p.v) < 0.005
          return (
            <button key={p.label} onClick={() => setQ(p.v)} className={cn('m-press h-8 rounded-lg border px-3 text-[12.5px] transition-colors duration-200', on ? 'border-transparent bg-[#2A2724] text-text-light' : 'border-[#2A2724] text-text-dim hover:text-text-light')}>
              {p.label}
            </button>
          )
        })}
      </div>
      <div className="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4" data-testid="whatif-kpis" data-var95={cur?.var95_usd} data-pnl={pnl ?? undefined}>
        <Kpi
          label={`EXPECTED P&L · ${tag}`}
          base={null}
          cur={pnl}
          fmt={(v) => usd(Math.abs(v) < 0.5 ? 0 : v, { sign: true })}
          goodWhenUp
          signTone
          live={dragging}
          sub={atMarket ? 'At today’s odds' : base && pnl != null ? pct(pnl / base.start_value_usd, { sign: true }) + ' of your portfolio' : undefined}
        />
        <Kpi label={`${tag} VALUE AT RISK`} base={base ? -base.var95_usd : null} cur={cur ? -cur.var95_usd : null} fmt={(v) => usd(v)} goodWhenUp live={dragging} />
        <Kpi label="CHANCE OF −10%" base={base?.prob_loss_10pct ?? null} cur={cur?.prob_loss_10pct ?? null} fmt={(v) => pct(v, { digits: 0 })} goodWhenUp={false} live={dragging} />
        <Kpi label={`EXPECTED IN ${tag}`} base={base?.expected_usd ?? null} cur={cur?.expected_usd ?? null} fmt={(v) => usd(v)} goodWhenUp live={dragging} />
      </div>
      {!wi.covered && !wi.pending && <p className="m-fade-in mt-3 text-[12px] text-[#6B6862]">This market barely moves your holdings in our model, so its odds hardly change your futures.</p>}
      <div className="mt-4 flex justify-end border-t border-[#24221F] pt-4">
        <Link
          to={`/app/future?belief=${encodeURIComponent(`${market.id}:${q < market.prob_yes - 0.005 ? 'no' : 'yes'}`)}`}
          className="group inline-flex items-center gap-2 font-mono text-[11px] tracking-[0.08em] text-gold-light transition-colors hover:text-text-light"
        >
          <img src="/assets/objects/astrolabe.webp" alt="" width={22} height={22} loading="lazy" decoding="async" className="size-[22px] object-contain" />
          SEE IT IN FUTURE
          <ArrowRightIcon className="size-3.5 transition-transform duration-[240ms] group-hover:translate-x-0.5" />
        </Link>
      </div>
    </Panel>
  )
}

// ------------------------------------------------------------------------------------------- ticket

function TicketRow({ k, v, tone }: { k: string; v: ReactNode; tone?: 'up' | 'down' }) {
  return (
    <div className="flex items-baseline justify-between py-1">
      <span className="text-[13px] text-text-dim">{k}</span>
      <span className={cn('font-mono text-[13px] tabular', tone === 'up' ? 'text-up' : tone === 'down' ? 'text-down' : 'text-text-light')}>{v}</span>
    </div>
  )
}

/** `pick`: the side chosen outside the ticket (outcome rows, mobile buy bar, ?side=); a new object per click */
function Ticket({ market: m, risk, pick, onSide }: { market: Market; risk: EventRisk | null | undefined; pick: { side: Side; n: number; trade?: boolean }; onSide?: (s: Side) => void }) {
  const [tab, setTab] = useState<'trade' | 'protect'>('trade')
  const [side, setSide] = useState<Side>(pick.side)
  const [amount, setAmount] = useState('250')
  const [quote, setQuote] = useState<HedgeQuote | null>(null)
  const [quoteErr, setQuoteErr] = useState<string | null>(null)
  const [quoting, setQuoting] = useState(false)
  const [signing, setSigning] = useState(false)
  const [result, setResult] = useState<{ signature?: string; note?: string } | null>(null)
  const { publicKey, connected, wallet, signTransaction } = useWallet()
  const connectWallet = useConnectWallet()
  const signAndSend = useSignAndSend()
  const addHedge = useRisk((s) => s.addHedge)
  useEffect(() => {
    setSide(pick.side)
    if (pick.trade) setTab('trade')
  }, [pick])
  useEffect(() => onSide?.(side), [side, onSide])
  useEffect(() => setResult(null), [tab, side, m.id])

  const usdAmt = Math.max(0, Number(amount.replace(/[^0-9.]/g, '')) || 0)
  const price = side === 'yes' ? yesPrice(m) : noPrice(m)
  const shares = price > 0 ? usdAmt / price : 0
  const tradable = !!m.solana?.tradable
  const gainYes = risk?.portfolio_impact_yes_usd ?? 0
  const gainNo = risk?.portfolio_impact_no_usd ?? 0

  useEffect(() => {
    if (tab !== 'protect') return
    let alive = true
    setQuoting(true)
    const t = setTimeout(() => {
      api
        .hedgeQuote({ instrument: 'outcome', market_id: m.id, budget_usd: usdAmt > 0 ? usdAmt : null })
        .then((q) => alive && (setQuote(q), setQuoteErr(null)))
        .catch((e: unknown) => alive && setQuoteErr(e instanceof Error ? e.message : 'Could not price protection.'))
        .finally(() => alive && setQuoting(false))
    }, 260)
    return () => {
      alive = false
      clearTimeout(t)
    }
  }, [tab, m.id, usdAmt])

  const execSide: Side = tab === 'protect' && quote ? quote.side : side
  const execShares = tab === 'protect' && quote ? quote.shares : shares
  const minOrder = m.venue === 'world' ? 1 : 5
  const minOk = (tab === 'protect' ? (quote?.cost_usd ?? 0) : usdAmt) >= minOrder

  const buy = async () => {
    if (!connected || !publicKey) {
      connectWallet()
      return
    }
    setSigning(true)
    try {
      const tx = await api.hedgeTransaction({ instrument: 'outcome', market_id: m.id, side: execSide, shares: execShares, wallet: publicKey.toBase58(), venue: tab === 'protect' && quote ? quote.venue : m.venue })
      if (tx.transaction_b64) {
        // web3.js loads only when a trade is actually signed, never with the screen.
        const { decodeTransaction, mainnetConnection } = await import('@/lib/solana')
        const decoded = decodeTransaction(tx.transaction_b64)
        // a phone signing in the wallet app finishes this on the page the wallet returns to (useDeeplinkReturn)
        setDeeplinkContext(
          tab === 'protect' && quote
            ? { kind: 'hedge', market_id: m.id, question: m.question, side: quote.side, instrument: 'outcome', shares: quote.shares, cost_usd: quote.cost_usd, protected_loss_usd: quote.protected_loss_usd }
            : { kind: 'tx', label: `Bought ${execSide.toUpperCase()}` },
        )
        const sig =
          tx.venue === 'world'
            ? await (await import('@/lib/world')).signAndSubmitWorld(decoded, signTransaction)
            : await signAndSend(decoded, mainnetConnection())
        setResult({ signature: sig, note: tx.note })
        if (tab === 'protect' && quote)
          addHedge({ market_id: m.id, question: m.question, side: quote.side, instrument: 'outcome', shares: quote.shares, cost_usd: quote.cost_usd, protected_loss_usd: quote.protected_loss_usd, signature: sig, at: new Date().toISOString() })
        toast.success(`Bought ${execSide.toUpperCase()} on Solana`, { description: shortAddress(sig, 6) })
      } else {
        setResult({ note: tx.note })
        toast.message('Not executable from here', { description: tx.note })
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Signing failed.'
      toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : msg)
    } finally {
      setDeeplinkContext(null)
      setSigning(false)
    }
  }

  const venueName = VENUE_LABEL[m.venue] ?? m.venue
  const nudge =
    risk && tab === 'trade' && Math.abs(side === 'yes' ? gainYes : gainNo) >= 50 && (side === 'yes' ? gainYes : gainNo) > 0
      ? `Your holdings already gain ${usd(side === 'yes' ? gainYes : gainNo)} if ${side.toUpperCase()}. Buying ${side === 'yes' ? 'NO' : 'YES'} would hedge them instead.`
      : risk && tab === 'trade' && (side === 'yes' ? gainYes : gainNo) < -50
        ? `This also hedges you: your holdings lose ${usd(Math.abs(side === 'yes' ? gainYes : gainNo))} if ${side.toUpperCase()}.`
        : null

  return (
    <Panel className="p-5">
      <div className="grid grid-cols-2 gap-1 rounded-lg border border-[#2A2724] bg-[#121110] p-1" role="tablist">
        {(['trade', 'protect'] as const).map((k) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            onClick={() => setTab(k)}
            className={cn('m-press relative h-9 rounded-md text-[13.5px] transition-colors duration-200', tab === k ? 'font-medium text-text-light' : 'text-text-dim hover:text-text-light')}
          >
            {tab === k && <SegPill id="md-ticket-tab" dep={tab} />}
            <span className="relative">{k === 'trade' ? 'Trade' : 'Protect my portfolio'}</span>
          </button>
        ))}
      </div>

      <div className="mt-4 flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-[13px] text-text-light">
          {tradable ? (
            <>
              <img src="/assets/marks/sol.webp" alt="" className="size-5 rounded-full" />
              {m.venue === 'world' ? 'World' : 'Jupiter Prediction'} · Solana
            </>
          ) : (
            <>
              <VenueMark venue={m.venue} size={20} /> {venueName}
            </>
          )}
        </span>
        <span className="font-mono text-[9.5px] tracking-[0.1em] text-text-dim uppercase">{tradable ? `${m.venue}-backed` : 'not on Solana'}</span>
      </div>

      {tab === 'trade' ? (
        <div key="trade" className="m-fade-in mt-4 grid grid-cols-2 gap-2">
          {(['yes', 'no'] as const).map((s) => (
            <button
              key={s}
              onClick={() => setSide(s)}
              className={cn(
                'm-press h-12 rounded-lg border text-[15px] font-medium transition-colors duration-200',
                s === 'yes' ? 'text-up' : 'text-down',
                side === s ? (s === 'yes' ? 'border-up/60 bg-up/12' : 'border-down/60 bg-down/12') : 'border-transparent bg-white/[0.03] hover:bg-white/[0.06]',
              )}
            >
              {s === 'yes' ? 'Yes' : 'No'} {cents(s === 'yes' ? yesPrice(m) : noPrice(m))}
            </button>
          ))}
        </div>
      ) : (
        <p key="protect" className="m-fade-in mt-4 text-[13px] text-text-dim">
          {risk && Math.min(gainYes, gainNo) < 0 ? (
            <>
              Your holdings lose <span className="text-down">{usd(Math.abs(Math.min(gainYes, gainNo)))}</span> if {gainYes < gainNo ? 'YES' : 'NO'}. Sidereon sizes a position that pays in exactly that outcome.
            </>
          ) : (
            'Sidereon sizes a position that pays in the outcome that hurts your holdings.'
          )}
        </p>
      )}

      <div className="mt-4">
        <div className="mb-1.5 flex justify-between font-mono text-[10px] tracking-[0.1em] text-text-dim">
          <span>{tab === 'trade' ? 'AMOUNT' : 'BUDGET'}</span>
          <span>USDC</span>
        </div>
        <label className="flex h-14 items-center gap-1 rounded-lg border border-[#3A3632] bg-[#121110] px-4 focus-within:border-gold/70">
          <span className="font-display text-[26px] text-text-dim">$</span>
          <input
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value.replace(/[^0-9.]/g, '').slice(0, 9))}
            className="w-full bg-transparent font-display text-[26px] text-text-light tabular outline-none"
            aria-label="Amount in USDC"
          />
        </label>
        <div className="mt-2 grid grid-cols-4 gap-1.5">
          {['50', '100', '250', '1000'].map((v) => (
            <button key={v} onClick={() => setAmount(v)} className={cn('m-press h-8 rounded-md font-mono text-[11px] transition-colors duration-200', amount === v ? 'bg-[#2A2724] text-text-light' : 'bg-white/[0.03] text-text-dim hover:text-text-light')}>
              ${num(Number(v))}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 border-t border-[#2A2724] pt-3">
        {tab === 'trade' ? (
          <div key="trade" className="m-fade-in">
            <TicketRow k="Shares" v={`${num(shares, 1)} ${side.toUpperCase()}`} />
            <TicketRow k="Avg price" v={`${(price * 100).toFixed(1)}¢`} />
            <TicketRow k={`Pays if ${side.toUpperCase()}`} v={usd(shares, { cents: true })} tone="up" />
            <TicketRow k="Max profit" v={`${usd(shares - usdAmt, { sign: true, cents: true })}${usdAmt > 0 ? ` (${pct((shares - usdAmt) / usdAmt, { sign: true, digits: 0 })})` : ''}`} tone="up" />
          </div>
        ) : quoteErr ? (
          <p className="m-fade-in py-2 text-[13px] text-down">{quoteErr}</p>
        ) : !quote ? (
          <div className="space-y-2 py-1">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-5 rounded bg-white/[0.04]" />
            ))}
          </div>
        ) : (
          // fades in when the first quote lands; a re-quote dims it instead of swapping in a skeleton
          <div className={cn('m-fade-in transition-opacity duration-200', quoting && 'opacity-60')}>
            <TicketRow k="Buys" v={`${num(quote.shares, 1)} ${quote.side.toUpperCase()} @ ${(quote.price * 100).toFixed(1)}¢`} />
            <TicketRow k="Cost" v={usd(quote.cost_usd, { cents: true })} />
            <TicketRow k={`Pays if ${quote.side.toUpperCase()}`} v={usd(quote.payout_usd, { cents: true })} tone="up" />
            <TicketRow k="Covers" v={`${pct(quote.coverage, { digits: 0 })} of the hit`} />
            <TicketRow k="Bad case after" v={`${usd(quote.unhedged[quote.side === 'yes' ? 'yes_usd' : 'no_usd'], { sign: true })} → ${usd(quote.hedged[quote.side === 'yes' ? 'yes_usd' : 'no_usd'], { sign: true })}`} />
          </div>
        )}
      </div>

      {nudge && (
        <div className="m-fade-in mt-3 flex gap-2.5 rounded-lg bg-white/[0.03] px-3.5 py-3 text-[12.5px] text-[#D8D4CC]">
          <InfoIcon className="mt-0.5 size-4 shrink-0 text-gold" /> {nudge}
        </div>
      )}

      <AnimatePresence>
        {result && (
          <motion.div
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0, transition: { duration: DUR.ui, ease: EASE } }}
            exit={{ opacity: 0, transition: { duration: DUR.fast } }}
            className={cn('mt-3 rounded-lg border p-3.5 text-[12.5px]', result.signature ? 'border-[#3E5A3B] bg-[#151B14]' : 'border-[#2E2B28] bg-white/[0.02]')}
          >
            {result.signature ? (
              // success moment: the check draws, one ring expands once, then the text rises (CSS, plays once)
              <SuccessBurst
                size={44}
                className="py-1 [&>div:first-of-type]:text-[19px]"
                title="Order sent to Solana"
                detail={
                  <a href={explorerTx(result.signature, 'mainnet-beta')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-[11px] text-gold-light hover:underline">
                    {shortAddress(result.signature, 10)} <ArrowUpRightIcon className="size-3" />
                  </a>
                }
              />
            ) : (
              <div className="flex gap-2 text-[#D8D4CC]">
                <InfoIcon className="mt-0.5 size-4 shrink-0 text-gold" /> {result.note}
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      <div className="mt-4">
        {tradable ? (
          <button className="btn btn-lg btn-accent w-full" disabled={signing || !minOk || (tab === 'protect' && !quote)} onClick={() => void buy()}>
            {signing && <Orbit className="text-current" label="Waiting for your signature" />}
            {!connected ? (
              'Connect wallet to buy'
            ) : (
              <>
                {tab === 'protect' && <ShieldCheckIcon />} Buy {execSide.toUpperCase()} on Solana
              </>
            )}
          </button>
        ) : (
          <a href={m.url} target="_blank" rel="noreferrer" className="btn btn-lg btn-accent w-full">
            Open on {venueName} <ArrowUpRightIcon />
          </a>
        )}
        <p className="mt-2.5 text-center text-[11px] leading-relaxed text-[#6B6862]">
          {tradable
            ? `${connected ? `Signed in ${wallet?.adapter.name ?? 'your wallet'}` : 'Signed in your wallet'} · min ${usd(minOrder)} · settles on Solana mainnet. Outcome tokens can go to $0.`
            : `${venueName} markets are not buyable on Solana yet. A Phoenix perp can hedge the same risk on-chain.`}
          {!minOk && tradable && <span className="block text-down">Minimum order is {usd(minOrder)}.</span>}
        </p>
      </div>
    </Panel>
  )
}

function PerpAlternative({ market, risk }: { market: Market; risk: EventRisk | null | undefined }) {
  const [q, setQ] = useState<HedgeQuote | null | undefined>(undefined)
  const openHedge = useUi((s) => s.openHedge)
  const hasRisk = !!risk && Math.min(risk.portfolio_impact_yes_usd, risk.portfolio_impact_no_usd) < 0
  useEffect(() => {
    if (!hasRisk) return
    let alive = true
    api
      .hedgeQuote({ instrument: 'perp', market_id: market.id, coverage: 0.5 })
      .then((r) => alive && setQ(r && (r.perp_notional_usd ?? 0) > 0 ? r : null))
      .catch(() => alive && setQ(null))
    return () => {
      alive = false
    }
  }, [market.id, hasRisk])
  if (!hasRisk || !q) return null
  const sym = (q.perp_symbol ?? '').replace(/-PERP$/i, '')
  const bad = q.unhedged.yes_usd < q.unhedged.no_usd ? { k: 'YES', v: q.unhedged.yes_usd } : { k: 'NO', v: q.unhedged.no_usd }
  return (
    // lands after its quote: rises in once (CSS)
    <Panel className="m-enter p-5">
      <div className="flex items-start gap-3">
        <img src="/assets/marks/phoenix.webp" alt="" className="size-8 rounded-md object-cover" />
        <div className="min-w-0">
          <div className="text-[14px] font-medium text-text-light">Hedge with a perp instead</div>
          <div className="mt-0.5 text-[12.5px] text-text-dim">
            Short {sym}-PERP on Phoenix ({compactUsd(q.perp_notional_usd)}) · covers the {usd(bad.v)} if {bad.k}
          </div>
        </div>
      </div>
      <button className="btn btn-md btn-secondary mt-4 w-full" onClick={() => openHedge(market.id, 'perp')}>
        Open perp ticket
      </button>
      {/* Solflare's own perps run on Phoenix's order book */}
      <a href="https://www.solflare.com/perps/" target="_blank" rel="noreferrer noopener" className="mt-3 flex items-center justify-center gap-1.5 text-[12px] text-text-dim hover:text-text-light">
        <img src="/assets/venues/solflare.webp" alt="" className="size-4 rounded-[4px]" />
        Also in Solflare Perps <ArrowUpRightIcon className="size-3" />
      </a>
    </Panel>
  )
}

function Related({ items }: { items: Market[] | null }) {
  if (items && !items.length) return null
  return (
    <Panel className="px-5 pt-5 pb-2">
      <h2 className="mb-1 font-display text-[22px] text-text-light">Related markets</h2>
      {items === null
        ? [0, 1, 2].map((i) => <div key={i} className="my-3 h-11 rounded-lg bg-white/[0.03]" />)
        : items.map((r, i) => (
            // rows rise in as they land (CSS, once per row; the class never toggles)
            <Link key={r.id} to={marketPath(r.id)} className="m-enter group flex items-center gap-3 border-b border-[#2A2724] py-3 last:border-0" style={iVar(i)}>
              <MarketThumb market={r} size={40} />
              <div className="min-w-0 flex-1">
                <div className="line-clamp-2 text-[13px] font-medium text-text-light transition-colors duration-200 group-hover:text-white">{cleanQuestion(r.question)}</div>
                <div className="mt-0.5 font-mono text-[10px] tracking-[0.06em] text-text-dim uppercase">
                  {VENUE_LABEL[r.venue]} · {compactUsd(r.volume_usd)} vol
                </div>
              </div>
              <div className="flex shrink-0 flex-col items-end">
                <span className="font-display text-[20px] leading-none text-text-light tabular">{prob(r.prob_yes)}</span>
                <span className={cn('font-mono text-[10px]', deltaTone(r.change_24h))}>{deltaLabel(r.change_24h)}</span>
              </div>
            </Link>
          ))}
    </Panel>
  )
}

// ------------------------------------------------------------------------------------------- screen

export default function MarketDetail() {
  const { marketId: raw = '' } = useParams()
  const id = useMemo(() => {
    try {
      return decodeURIComponent(raw)
    } catch {
      return raw
    }
  }, [raw])
  const [params] = useSearchParams()
  const urlSide: Side = params.get('side') === 'no' ? 'no' : 'yes'
  const [pick, setPick] = useState<{ side: Side; n: number; trade?: boolean }>({ side: urlSide, n: 0 })
  useEffect(() => setPick((p) => ({ side: urlSide, n: p.n })), [urlSide])
  /** the side the page shows (chart, ticket): follows the ticket's own Yes / No buttons too */
  const [side, setSide] = useState<Side>(urlSide)
  /** the chart's toggle: pick the side in the ticket too, without scrolling */
  const chooseSide = useCallback((s: Side) => setPick((p) => ({ side: s, n: p.n })), [])
  const ticketRef = useRef<HTMLDivElement>(null)
  /** select a side in the ticket and bring it into view ('nearest': no jump when the sticky desktop ticket is visible) */
  const jumpToTicket = (s: Side, block: ScrollLogicalPosition = 'start') => {
    setPick((p) => ({ side: s, n: p.n + 1, trade: true }))
    ticketRef.current?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block })
  }
  const [market, setMarket] = useState<Market | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [risk, setRisk] = useState<EventRisk | null | undefined>(undefined)
  const [search, setSearch] = useState<Market[] | null>(null)
  const [related, setRelated] = useState<Market[] | null>(null)
  const holdings = usePortfolio((s) => s.portfolio?.holdings.length ?? 0)
  const flash = useFlash(market?.prob_yes)
  const reduce = useReducedMotion()

  useEffect(() => {
    let alive = true
    setMarket(null)
    setError(null)
    setSearch(null)
    setRelated(null)
    api
      .market(id)
      .then((m) => alive && setMarket(m))
      .catch((e: unknown) => alive && setError(e instanceof Error ? e.message : 'Market not found.'))
    const t = setInterval(() => {
      if (document.hidden) return
      api
        .market(id)
        .then((m) => alive && setMarket((prev) => (prev && prev.prob_yes === m.prob_yes && prev.change_24h === m.change_24h ? prev : m)))
        .catch(() => undefined)
    }, 15000)
    window.scrollTo({ top: 0 })
    return () => {
      alive = false
      clearInterval(t)
    }
  }, [id])

  useEffect(() => {
    let alive = true
    // shared top-30 cache (Markets warms it): a cached list paints this market's risk at once
    const cached = peekWideRiskEvents() ?? useRisk.getState().events
    setRisk(cached.find((e) => e.market.id === id))
    wideRiskEvents()
      .then((r) => alive && setRisk(r.find((e) => e.market.id === id) ?? null))
      .catch(() => alive && setRisk(null))
    return () => {
      alive = false
    }
  }, [id, holdings])

  const question = market?.question
  const category = market?.category
  useEffect(() => {
    if (!question) return
    let alive = true
    api
      .searchMarkets(question, 10)
      .then((r) => alive && setSearch(r.filter((m) => m.id !== id)))
      .catch(() => alive && setSearch([]))
    api
      .explore({ category: category ?? undefined, sort: 'trending', limit: 10 })
      .then((r) => {
        if (!alive) return
        setRelated(r.markets.filter((m) => m.id !== id))
      })
      .catch(() => alive && setRelated([]))
    return () => {
      alive = false
    }
  }, [question, category, id])

  const twin = useMemo(() => {
    if (!market || !search) return null
    const other = search.filter((m) => (m.venue === 'kalshi' || m.venue === 'dflow') !== (market.venue === 'kalshi' || market.venue === 'dflow'))
    let best: Market | null = null
    let bs = 0
    for (const m of other) {
      const s = similarity(m.question, market.question)
      if (s > bs) {
        bs = s
        best = m
      }
    }
    return bs >= 0.5 ? best : null
  }, [market, search])

  const siblings = useMemo(() => (market?.event_id && search ? search.filter((m) => m.event_id === market.event_id) : []), [market, search])
  const relatedList = useMemo(() => {
    if (!search && !related) return null
    const seen = new Set<string>([id, ...(twin ? [twin.id] : [])])
    const out: Market[] = []
    for (const m of [...(search ?? []).filter((x) => x.event_id !== market?.event_id || !market?.event_id), ...(related ?? [])]) {
      if (seen.has(m.id)) continue
      seen.add(m.id)
      out.push(m)
      if (out.length >= 4) break
    }
    return out
  }, [search, related, id, twin, market])

  if (error) {
    return (
      <div className="m-enter mx-auto flex max-w-md flex-col items-center gap-4 py-24 text-center">
        <img src="/assets/objects/telescope.webp" alt="" className="h-28 w-28 object-contain" />
        <div className="font-display text-3xl text-text-light">We could not find that market.</div>
        <p className="text-sm text-text-dim">It may have resolved or been delisted. {error}</p>
        <Link to="/app/explore" className="btn btn-md btn-primary">
          Back to Explore
        </Link>
      </div>
    )
  }

  if (!market) {
    return (
      <div className="space-y-6">
        <div className="h-4 w-56 rounded bg-white/[0.04]" />
        <div className="h-[200px] rounded-xl border border-[#2A2724] bg-[#161514]" />
        <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
          <div className="h-[340px] rounded-xl border border-[#2A2724] bg-[#161514]" />
          <div className="h-[520px] rounded-xl border border-[#2A2724] bg-[#161514]" />
        </div>
      </div>
    )
  }

  const m = market
  const ends = endsLabel(m.end_date)
  const conf = m.confidence >= 0.8 ? 'high' : m.confidence >= 0.5 ? 'medium' : 'low'
  const outcomeRows = siblings.length > 0 && m.mutually_exclusive ? [m, ...siblings].sort((a, b) => b.prob_yes - a.prob_yes).slice(0, 6) : null
  // screen entrance (Pen "App motion v1", row 02): header -> chart + ticket -> panels, 40 ms steps. Plays when the
  // market lands (skeleton -> content) and never on the 15 s re-price (same elements, no remount).
  const enter = (i: number) => (reduce ? {} : { initial: { opacity: 0, y: 12 }, animate: { opacity: 1, y: 0 }, transition: { duration: DUR.enter, delay: staggerDelay(i), ease: EASE } })

  return (
    <div className="space-y-5 pb-28 md:space-y-6 lg:pb-10">
      <nav className="m-fade-in flex min-w-0 items-center gap-1.5 text-[13px] text-text-dim" aria-label="Breadcrumb">
        <Link to="/app/explore" className="hover:text-text-light">
          Explore
        </Link>
        {m.category && (
          <>
            <CaretRightIcon className="size-3 shrink-0 text-[#4A4844]" />
            <Link to={`/app/explore?category=${m.category}`} className="capitalize hover:text-text-light">
              {m.category === 'tech' ? 'Tech & AI' : m.category}
            </Link>
          </>
        )}
        <CaretRightIcon className="size-3 shrink-0 text-[#4A4844]" />
        <span className="truncate text-text-light">{cleanQuestion(m.event_title && m.outcome_label ? m.event_title : m.question)}</span>
      </nav>

      <motion.header {...enter(0)} className="relative overflow-hidden rounded-xl border border-[#2A2724] bg-[#141312]">
        <MarketArt market={m} className="absolute inset-0 opacity-30" imgClassName="scale-110 blur-[2px]" />
        <div className="absolute inset-0 bg-gradient-to-r from-[#121110] via-[#121110]/88 to-[#121110]/50" />
        <div className="relative flex flex-col gap-5 p-5 md:flex-row md:items-center md:p-8">
          <MarketThumb market={m} size={96} className="hidden rounded-xl shadow-[0_10px_30px_rgba(0,0,0,0.5)] md:inline-block" />
          <div className="min-w-0 flex-1 space-y-3">
            <div className="flex flex-wrap gap-1.5">
              {m.category && <Tag>{m.category === 'tech' ? 'Tech & AI' : m.category}</Tag>}
              {/* the original market on its venue (and its twin's, when the same question trades on both) */}
              {[m, ...(twin ? [twin] : [])].map((x) => (
                <Tag key={x.id} href={x.url} title={`Open this market on ${VENUE_LABEL[x.venue]}`}>
                  {VENUE_LABEL[x.venue]}
                </Tag>
              ))}
              {ends && <Tag>Ends {ends}</Tag>}
              {m.solana?.tradable && <Tag gold>Tradable on Solana</Tag>}
            </div>
            <div className="flex items-start gap-3">
              <MarketThumb market={m} size={52} className="md:hidden" />
              <h1 className="font-display text-[28px] leading-[1.1] text-text-light md:text-[40px]">{cleanQuestion(m.question)}</h1>
            </div>
            <p className="text-[13.5px] text-[#C9C3B8]">
              {compactUsd(m.volume_usd)} volume · {compactUsd(m.liquidity_usd)} liquidity
              {m.volume_24h_usd ? ` · ${compactUsd(m.volume_24h_usd)} today` : ''} · Confidence {conf}
            </p>
          </div>
          <div className="flex shrink-0 items-end justify-between gap-4 md:flex-col md:items-end md:gap-2">
            {/* counts in once per market (a revisit starts from the last shown value), tint flash on a live re-price */}
            <Ticker value={m.prob_yes} format={prob} flash memoryKey={`md-prob|${m.id}`} delay={0.1} className="font-display text-[56px] leading-none text-gold-light md:text-[72px]" />
            <span className={cn('font-mono text-[12px]', deltaTone(m.change_24h))}>{deltaLabel(m.change_24h)} today</span>
          </div>
        </div>
      </motion.header>

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="min-w-0 space-y-5">
          <motion.div {...enter(1)}>
            <OddsPanel market={m} twin={twin} side={side} onSide={chooseSide} />
          </motion.div>

          <motion.div {...enter(2)}>
            <Panel className="p-5 md:p-6">
              <H2 sub={outcomeRows ? `${m.event_title ?? 'This event'}: one of these happens` : 'Price of each side right now'}>Outcomes</H2>
              <div className="space-y-2">
                {(outcomeRows ?? [
                  { ...m, id: `${m.id}#yes`, outcome_label: 'Yes', prob_yes: yesPrice(m) },
                  { ...m, id: `${m.id}#no`, outcome_label: 'No', prob_yes: noPrice(m) },
                ]).map((o, oi) => {
                  const self = o.id === m.id || o.id.startsWith(`${m.id}#`)
                  const inner = (
                    <>
                      {/* CSS scaleX from the left, staggered after the panel's rise; a re-price eases to the new width */}
                      <GrowBar
                        value={Math.max(0.01, o.prob_yes)}
                        i={oi}
                        delay={260}
                        className={cn('absolute inset-0 rounded-lg', o.outcome_label === 'No' && !outcomeRows ? 'bg-down/10' : 'bg-gold/12')}
                      />
                      <span className={cn('relative truncate text-[14px]', self && outcomeRows ? 'font-medium text-text-light' : 'text-[#D8D4CC]')}>{o.outcome_label ?? cleanQuestion(o.question)}</span>
                      <span className="relative font-mono text-[13px] text-text-light tabular">{outcomeRows ? prob(o.prob_yes) : cents(o.prob_yes)}</span>
                    </>
                  )
                  const cls = 'relative flex h-11 items-center justify-between gap-3 overflow-hidden rounded-lg border border-[#2A2724] px-4'
                  if (!outcomeRows) {
                    // a yes/no market: each row picks that side in the ticket
                    const s: Side = o.outcome_label === 'No' ? 'no' : 'yes'
                    return (
                      <button
                        key={o.id}
                        type="button"
                        onClick={() => jumpToTicket(s, 'nearest')}
                        title={`Buy ${s.toUpperCase()} at ${cents(o.prob_yes)}`}
                        className={cn(cls, 'm-tint m-press w-full text-left transition-colors hover:border-[#4A3B2A]')}
                      >
                        {inner}
                      </button>
                    )
                  }
                  return o.id !== m.id ? (
                    <Link key={o.id} to={marketPath(o.id)} className={cn(cls, 'm-tint m-press')}>
                      {inner}
                    </Link>
                  ) : (
                    <div key={o.id} className={cn(cls, self && outcomeRows && 'border-gold/40')}>
                      {inner}
                    </div>
                  )
                })}
              </div>
            </Panel>
          </motion.div>

          <motion.div {...enter(3)}>
            <MeaningPanel risk={risk} hasPortfolio={holdings > 0} />
          </motion.div>

          {holdings > 0 && (
            <motion.div {...enter(4)}>
              <WhatIf market={m} />
            </motion.div>
          )}

          {m.description && (
            <motion.div {...enter(5)}>
            <Panel className="p-5 md:p-6">
              <div className="mb-2 font-mono text-[10px] tracking-[0.1em] text-text-dim">HOW IT RESOLVES</div>
              <p className="line-clamp-6 text-[13.5px] leading-relaxed whitespace-pre-line text-[#C9C3B8]">{m.description}</p>
              <a href={m.url} target="_blank" rel="noreferrer" className="mt-3 inline-flex items-center gap-1 text-[13px] text-gold-light hover:underline">
                Read the full rules on {VENUE_LABEL[m.venue]} <ArrowUpRightIcon className="size-3.5" />
              </a>
            </Panel>
            </motion.div>
          )}
        </div>

        <aside className="space-y-5 lg:sticky lg:top-20">
          <motion.div {...enter(1)} ref={ticketRef} className="scroll-mt-20">
            <Ticket market={m} risk={risk} pick={pick} onSide={setSide} />
          </motion.div>
          <PerpAlternative market={m} risk={risk} />
          <Related items={relatedList} />
        </aside>
      </div>

      <motion.div
        // mobile buy bar slides up once the market is on screen (transform only)
        initial={reduce ? false : { y: '100%' }}
        animate={{ y: 0 }}
        transition={{ duration: DUR.sheet, ease: EASE, delay: 0.25 }}
        className="fixed inset-x-0 bottom-[calc(57px+env(safe-area-inset-bottom))] z-30 border-t border-[#2A2724] bg-[#121110]/97 px-4 py-2.5 md:bottom-0 lg:hidden"
      >
        <div className="mx-auto flex max-w-xl items-center gap-2">
          <span className={cn('mr-1 font-display text-[26px] leading-none text-gold-light tabular', flashClass(flash))}>{prob(m.prob_yes)}</span>
          <button onClick={() => jumpToTicket('yes')} className="m-press h-10 flex-1 rounded-lg bg-up/12 text-[14px] font-medium text-up">
            Buy Yes {cents(yesPrice(m))}
          </button>
          <button onClick={() => jumpToTicket('no')} className="m-press h-10 flex-1 rounded-lg bg-down/12 text-[14px] font-medium text-down">
            Buy No {cents(noPrice(m))}
          </button>
        </div>
      </motion.div>
    </div>
  )
}
