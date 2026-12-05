import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowUpRightIcon, InfoIcon, ShieldCheckIcon, XIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { useWallet } from '@/lib/wallet'
import type { Connection, Transaction, VersionedTransaction } from '@solana/web3.js'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { Slider } from '@/components/ui/slider'
import { api } from '@/lib/api'
import { num, pct, prob, shortAddress, usd, VENUE_LABEL } from '@/lib/format'
import { explorerTx } from '@/lib/solana-lite'
import type { HedgeQuote, Instrument } from '@/lib/types'
import { cn } from '@/lib/utils'
import { peekQuote, quote as cachedQuote } from '../screens/quotes'
import { useRisk } from '../store/risk'
import { useUi } from '../store/ui'
import { DUR, GrowBar, Orbit, Reveal, riseIn, SuccessBurst } from '../motion'
import { Eyebrow, Shimmer } from './kit'
import { SegIndicator, useSegGroup } from './RiskKit'
import { useConnectWallet } from './WalletButton'

export function useSignAndSend() {
  const { signTransaction, sendTransaction } = useWallet()
  return async (tx: Transaction | VersionedTransaction, conn: Connection) => {
    if (signTransaction) {
      const signed = await signTransaction(tx)
      const raw = signed.serialize()
      const sig = await conn.sendRawTransaction(raw, { skipPreflight: false, maxRetries: 3 })
      void conn.confirmTransaction(sig, 'confirmed').catch(() => undefined)
      return sig
    }
    return sendTransaction(tx, conn)
  }
}

export interface HedgeExecution {
  signature?: string
  note?: string
}

/** Builds the venue transaction (Jupiter outcome token or Phoenix perp), has the wallet sign it and records the hedge. */
export function useExecuteHedge() {
  const { publicKey, connected, wallet } = useWallet()
  const connectWallet = useConnectWallet()
  const signAndSend = useSignAndSend()
  const addHedge = useRisk((s) => s.addHedge)
  const [signing, setSigning] = useState(false)

  const record = (quote: HedgeQuote, signature?: string | null) =>
    addHedge({
      market_id: quote.market_id,
      question: quote.question,
      side: quote.side,
      instrument: quote.instrument,
      shares: quote.shares,
      cost_usd: quote.cost_usd,
      protected_loss_usd: quote.protected_loss_usd,
      signature: signature ?? null,
      at: new Date().toISOString(),
    })

  const execute = async (quote: HedgeQuote): Promise<HedgeExecution | null> => {
    if (!connected || !publicKey) {
      connectWallet()
      return null
    }
    setSigning(true)
    try {
      const tx = await api.hedgeTransaction({ instrument: quote.instrument, market_id: quote.market_id, side: quote.side, shares: quote.shares, wallet: publicKey.toBase58() })
      if (tx.transaction_b64) {
        const { decodeTransaction, mainnetConnection } = await import('@/lib/solana')
        const decoded = decodeTransaction(tx.transaction_b64)
        const sig = await signAndSend(decoded, mainnetConnection())
        record(quote, sig)
        toast.success('Hedge sent to Solana', { description: shortAddress(sig, 6) })
        return { signature: sig, note: tx.note }
      }
      return { note: tx.note }
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Signing failed.'
      toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : msg)
      return null
    } finally {
      setSigning(false)
    }
  }

  return { execute, record, signing, connected: connected && !!publicKey, walletName: wallet?.adapter.name ?? null }
}

/** One P&L bar (module level so a re-render never remounts it: it grows once, then eases between quotes). */
function PnlBar({ v, max, hedged }: { v: number; max: number; hedged?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <div className="relative h-2.5 flex-1 overflow-hidden rounded-full bg-[#1F1E1C]">
        <GrowBar
          value={Math.max(0.015, Math.abs(v) / max)}
          delay={hedged ? 120 : 0}
          className={cn('absolute inset-0 rounded-full', v < 0 ? (hedged ? 'bg-[#D9775C]/55' : 'bg-down') : hedged ? 'bg-[#8FBF8A]/55' : 'bg-up')}
          style={hedged ? { backgroundImage: 'repeating-linear-gradient(135deg, rgba(255,255,255,0.14) 0 3px, transparent 3px 7px)' } : undefined}
        />
      </div>
      <span className={cn('tabular w-[76px] text-right font-mono text-[12px]', v < 0 ? 'text-down' : 'text-up')}>{usd(v, { sign: true })}</span>
    </div>
  )
}

export function PnlBars({ q, compact }: { q: HedgeQuote; compact?: boolean }) {
  const rows = [
    { k: 'IF YES', u: q.unhedged.yes_usd, h: q.hedged.yes_usd },
    { k: 'IF NO', u: q.unhedged.no_usd, h: q.hedged.no_usd },
  ]
  const max = Math.max(1, ...rows.flatMap((r) => [Math.abs(r.u), Math.abs(r.h)]))
  return (
    <div className={cn('space-y-3', compact && 'space-y-2')}>
      {rows.map((r) => (
        <div key={r.k} className="grid grid-cols-[52px_1fr] items-center gap-x-3 gap-y-1.5">
          <span className="eyebrow row-span-2 text-[10px] text-text-dim">{r.k}</span>
          <PnlBar v={r.u} max={max} />
          <PnlBar v={r.h} max={max} hedged />
        </div>
      ))}
      <div className="flex items-center gap-4 pl-[64px] font-mono text-[10px] tracking-wide text-[#6B6862]">
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-3 rounded-sm bg-[#8C8880]" /> UNHEDGED
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2 w-3 rounded-sm bg-[#8C8880]/55" style={{ backgroundImage: 'repeating-linear-gradient(135deg, rgba(255,255,255,0.2) 0 2px, transparent 2px 5px)' }} /> HEDGED
        </span>
      </div>
    </div>
  )
}

function Row({ k, v, sub }: { k: string; v: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-[#232323] py-3 last:border-0">
      <span className="text-[13px] text-text-dim">{k}</span>
      <span className="text-right">
        <span className="tabular font-mono text-[13px] text-text-light">{v}</span>
        {sub && <span className="block text-[11px] text-[#6B6862]">{sub}</span>}
      </span>
    </div>
  )
}

export function HedgeTicket() {
  const target = useUi((s) => s.hedge)
  const close = useUi((s) => s.closeHedge)
  const events = useRisk((s) => s.events)
  const event = useMemo(() => events.find((e) => e.market.id === target?.marketId), [events, target])
  const [instrument, setInstrument] = useState<Instrument>('outcome')
  const [coverage, setCoverage] = useState(0.5)
  const [quote, setQuote] = useState<HedgeQuote | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [perpOk, setPerpOk] = useState<boolean | null>(null)
  const [result, setResult] = useState<{ signature?: string; note?: string } | null>(null)
  const seq = useRef(0)
  const resultRef = useRef<HTMLDivElement>(null)
  const { execute, record: recordHedge, signing, connected, walletName } = useExecuteHedge()

  useEffect(() => {
    if (!target) return
    setInstrument(target.instrument ?? 'outcome')
    setCoverage(0.5)
    setQuote(null)
    setResult(null)
    setError(null)
    setPerpOk(null)
    // Shares the 45 s quote cache (and in-flight requests) with Home and Hedges.
    cachedQuote(target.marketId, 0.5, 'perp')
      .then((q) => setPerpOk(!!q && (q.perp_notional_usd ?? 0) > 0))
      .catch(() => setPerpOk(false))
  }, [target])

  useEffect(() => {
    if (!target) return
    const my = ++seq.current
    const hit = peekQuote(target.marketId, coverage, instrument)
    if (hit) {
      setQuote(hit)
      setError(null)
      setLoading(false)
      return
    }
    setLoading(true)
    const t = setTimeout(() => {
      cachedQuote(target.marketId, coverage, instrument)
        .then((q) => {
          if (my !== seq.current) return
          setQuote(q)
          setError(null)
        })
        .catch((e: unknown) => {
          if (my !== seq.current) return
          setError(e instanceof Error ? e.message : 'Could not price this hedge.')
          if (instrument === 'perp') setInstrument('outcome')
        })
        .finally(() => my === seq.current && setLoading(false))
    }, 140)
    return () => clearTimeout(t)
  }, [target, instrument, coverage])

  useEffect(() => {
    if (result) requestAnimationFrame(() => resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }))
  }, [result])

  const record = (signature?: string | null) => {
    if (quote) recordHedge(quote, signature)
  }

  const sign = async () => {
    if (!quote) return
    const r = await execute(quote)
    if (r) setResult(r)
  }

  const p = event?.market.prob_yes ?? quote?.price ?? 0
  const topSymbol = event?.exposures[0]?.symbol
  const badKey = quote ? (quote.unhedged.yes_usd < quote.unhedged.no_usd ? 'yes_usd' : 'no_usd') : 'yes_usd'
  const offset = quote && quote.unhedged[badKey] < 0 ? 1 - quote.hedged[badKey] / quote.unhedged[badKey] : 0
  const cents = quote && quote.payout_usd > 0 ? (quote.cost_usd / quote.payout_usd) * 100 : null
  const offSolana = !!quote && quote.instrument === 'outcome' && !quote.executable_on_solana
  const seg = useSegGroup()

  return (
    <Sheet open={!!target} onOpenChange={(o) => !o && close()}>
      <SheetContent side="right" showCloseButton={false} className="m-sheet flex w-full flex-col gap-0 overflow-y-auto border-line-dark bg-[#121110] p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-[480px]">
        <div className="flex items-start justify-between gap-4 px-6 pt-6">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 whitespace-nowrap">
              <Eyebrow>Hedge ticket</Eyebrow>
              <span className="eyebrow text-[10px] text-gold">{instrument === 'perp' ? 'Phoenix · perps' : offSolana ? `${VENUE_LABEL[quote.venue] ?? quote.venue} · not on Solana yet` : 'Solana · Jupiter'}</span>
            </div>
            <SheetTitle className="font-display text-[26px] leading-[1.12] font-normal text-text-light">
              {quote ? (quote.instrument === 'perp' ? `Short ${(quote.perp_symbol ?? '').replace(/-PERP$/i, '')}-PERP` : `Buy ${quote.side.toUpperCase()}`) : 'Hedge'} — {event?.market.question ?? quote?.question ?? '…'}
            </SheetTitle>
            <SheetDescription className="text-[13px] text-text-dim">
              Markets give this {prob(p)}. The hedge pays in the outcome that hurts you, so that future stops hurting as much.
            </SheetDescription>
          </div>
          <button onClick={close} className="grid size-8 shrink-0 place-items-center rounded-[8px] text-text-dim transition-colors hover:bg-white/5 hover:text-text-light" aria-label="Close">
            <XIcon className="size-4" />
          </button>
        </div>

        <div className="space-y-6 px-6 py-6">
          <div className="isolate grid grid-cols-2 gap-1 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1">
            {(['outcome', 'perp'] as const).map((k) => {
              const disabled = k === 'perp' && perpOk === false
              return (
                <button
                  key={k}
                  disabled={disabled}
                  onClick={() => setInstrument(k)}
                  title={disabled ? 'No Phoenix perp for the holdings this event moves' : undefined}
                  className={cn('relative rounded-[7px] py-2 text-[13px] transition-colors disabled:cursor-not-allowed disabled:opacity-40', instrument === k ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
                >
                  {instrument === k && <SegIndicator group={seg} />}
                  {k === 'outcome' ? 'Outcome token' : 'Perp short'}
                </button>
              )
            })}
          </div>

          <div className="space-y-3">
            <div className="flex items-baseline justify-between">
              <span className="text-[13px] text-text-dim">How much of the hit to cover</span>
              <span className="font-display text-2xl text-gold-light tabular">{Math.round(coverage * 100)}%</span>
            </div>
            <Slider className="gold-slider" min={5} max={100} step={5} value={[Math.round(coverage * 100)]} onValueChange={(v) => setCoverage(v[0] / 100)} />
            <div className="flex justify-between font-mono text-[10px] text-[#5E5B56]">
              <span>A LITTLE</span>
              <span>THE WHOLE HIT</span>
            </div>
          </div>

          <div className={cn('rounded-[10px] border border-[#262626] bg-[#171717] px-5 py-2 transition-opacity duration-[240ms]', loading && quote && 'opacity-70')}>
            <Reveal
              ready={!!quote || !!error}
              skeleton={
                <div className="space-y-3 py-3">
                  {[0, 1, 2, 3].map((i) => (
                    <Shimmer key={i} className="h-5" />
                  ))}
                </div>
              }
            >
            {quote ? (
              quote.instrument === 'perp' ? (
                <>
                  <Row k="Position" v={`Short ${usd(quote.perp_notional_usd ?? 0)}`} sub={`${(quote.perp_symbol ?? '').replace(/-PERP$/i, '')}-PERP on Phoenix`} />
                  <Row k="Est. cost (90 days)" v={usd(quote.cost_usd)} sub="funding + fees" />
                  <Row k="Protects" v={usd(quote.protected_loss_usd)} />
                  <Row k="Offsets" v={`≈ ${pct(offset, { digits: 0 })} of the bad case`} />
                </>
              ) : (
                <>
                  <Row k="Shares" v={`${num(quote.shares)} @ $${quote.price.toFixed(2)}`} />
                  <Row k="Cost" v={usd(quote.cost_usd, { cents: true })} />
                  <Row k={`Pays if ${quote.side.toUpperCase()}`} v={usd(quote.payout_usd, { cents: true })} />
                  <Row k="Offsets" v={`≈ ${pct(offset, { digits: 0 })} of the hit`} sub={topSymbol ? `mostly your ${topSymbol}` : undefined} />
                </>
              )
            ) : (
              <div className="m-fade-in py-4 text-sm text-down">{error}</div>
            )}
            </Reveal>
          </div>

          {quote && quote.instrument === 'outcome' && cents != null && (
            <div className="m-fade-in flex items-center gap-3 rounded-[10px] border border-[#5A4128] bg-gradient-to-br from-[#2A1E12] to-[#1A1612] px-5 py-4">
              <ShieldCheckIcon className="size-5 shrink-0 text-gold-light" />
              <p className="text-[13.5px] text-[#D8D4CC]">
                About <span className="font-display text-xl text-gold-light">{Math.round(cents)}¢</span> per $1 of protection. You pay {usd(quote.cost_usd)} now; if the bad outcome happens you get {usd(quote.payout_usd)}.
              </p>
            </div>
          )}

          {quote && (
            <div className="m-fade-in space-y-3">
              <Eyebrow>Your portfolio in each outcome</Eyebrow>
              <PnlBars q={quote} />
            </div>
          )}

          <div ref={resultRef} className="scroll-mb-48">
          <AnimatePresence mode="wait">
            {result ? (
              <motion.div
                key="res"
                {...riseIn}
                exit={{ opacity: 0, transition: { duration: DUR.fast } }}
                className={cn('rounded-[10px] border p-4', result.signature ? 'border-[#3E5A3B] bg-[#151B14] py-6' : 'border-[#2E2D2A] bg-[#1A1A1A]')}
              >
                {result.signature ? (
                  <SuccessBurst
                    title="Hedge executed"
                    detail={
                      <span className="inline-flex flex-col items-center gap-1.5">
                        <span>Sent to Solana · your hedged % now includes it</span>
                        <a href={explorerTx(result.signature, 'mainnet-beta')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-xs text-gold-light hover:underline">
                          {shortAddress(result.signature, 10)} <ArrowUpRightIcon className="size-3" />
                        </a>
                      </span>
                    }
                  />
                ) : (
                  <div className="space-y-3">
                    <div className="flex gap-2.5 text-[13px] text-[#D8D4CC]">
                      <InfoIcon className="mt-0.5 size-4 shrink-0 text-gold" />
                      <span>{result.note}</span>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {event?.market.url && (
                        <a href={event.market.url} target="_blank" rel="noreferrer" className="btn btn-sm btn-secondary-dark">
                          Open on {VENUE_LABEL[event.market.venue]} <ArrowUpRightIcon className="size-3.5" />
                        </a>
                      )}
                      <button
                        onClick={() => {
                          record(null)
                          toast.success('Saved to your hedges', { description: 'Tracked as planned — your hedged % now includes it.' })
                          close()
                        }}
                        className="btn btn-sm btn-ghost text-gold-light"
                      >
                        Track as planned hedge
                      </button>
                    </div>
                  </div>
                )}
              </motion.div>
            ) : null}
          </AnimatePresence>
          </div>
        </div>

        <div className="sticky bottom-0 mt-auto space-y-3 border-t border-line-dark bg-[#121110] px-6 py-5">
          {offSolana && !result && (
            <p className="flex gap-2 text-[12px] text-text-dim">
              <InfoIcon className="mt-0.5 size-3.5 shrink-0 text-gold" />
              <span>
                {quote.note}
                {perpOk ? ' A Phoenix perp short hedges the same risk on Solana.' : ''}
              </span>
            </p>
          )}
          {quote?.instrument === 'perp' && !result && <p className="text-[12px] text-text-dim">{quote.note}</p>}
          <div className="flex gap-2">
            {offSolana && !result ? (
              perpOk ? (
                <button className="btn btn-lg btn-accent flex-1" onClick={() => setInstrument('perp')}>
                  Hedge with a perp instead
                </button>
              ) : (
                <button className="btn btn-lg btn-accent flex-1" onClick={() => event?.market.url && window.open(event.market.url, '_blank', 'noopener')} disabled={!event?.market.url}>
                  Open on {event ? VENUE_LABEL[event.market.venue] : 'venue'} <ArrowUpRightIcon />
                </button>
              )
            ) : (
              <button className="btn btn-lg btn-accent flex-1" disabled={!quote || loading || signing} onClick={() => void sign()}>
                {signing && <Orbit label="Signing" className="text-current" />}
                {!connected ? 'Connect wallet to sign' : `Sign with ${walletName ?? 'wallet'}`}
              </button>
            )}
            <button className="btn btn-lg btn-secondary-dark" onClick={close}>
              Not now
            </button>
          </div>
          {offSolana && !result && (
            <button
              onClick={() => {
                record(null)
                toast.success('Saved to your hedges', { description: 'Tracked as planned — your hedged % now includes it.' })
                close()
              }}
              className="text-[12px] text-gold-light hover:underline"
            >
              Track as a planned hedge instead
            </button>
          )}
          <p className="text-[10.5px] leading-relaxed text-[#5E5B56]">
            Sized automatically so the bad outcome stops hurting. Sidereon never holds your funds or keys: your wallet shows the exact Solana mainnet transaction and nothing moves until you approve it.{' '}
            {quote?.instrument === 'perp' ? 'Perps use margin and can be liquidated if the price moves against you.' : 'Prediction-market tokens can go to $0.'} Not investment advice.
          </p>
        </div>
      </SheetContent>
    </Sheet>
  )
}
