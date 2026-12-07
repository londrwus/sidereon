import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowRightIcon, ArrowUpRightIcon, InfoIcon, XIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { useWallet, walletSends } from '@/lib/wallet'
import { setDeeplinkContext } from '@/lib/walletDeeplink'
import type { Connection, Transaction, VersionedTransaction } from '@solana/web3.js'
import { Popup, PopupContent, PopupDescription, PopupTitle } from '@/components/ui/popup'
import { Slider } from '@/components/ui/slider'
import { api } from '@/lib/api'
import { num, pct, prob, shortAddress, usd, VENUE_LABEL } from '@/lib/format'
import { explorerTx } from '@/lib/solana-lite'
import type { HedgeQuote, Instrument } from '@/lib/types'
import { cn } from '@/lib/utils'
import { peekQuote, quote as cachedQuote } from '../screens/quotes'
import { refreshCoverage } from '../store/coverage'
import { shortQuestion, useRisk } from '../store/risk'
import { useUi } from '../store/ui'
import { DUR, Orbit, Reveal, riseIn, SuccessBurst } from '../motion'
import { Eyebrow, Shimmer } from './kit'
import { SegIndicator, useSegGroup } from './RiskKit'
import { useConnectWallet } from './WalletButton'
import { MarketThumb } from './v2/MarketThumb'
import { ShareProtection } from './ShareProtection'
import { outcomesFromQuote, ProtectionBars } from './v3/ProtectionBars'
import { afterPhoenixOrder, PhoenixSetup, PhoenixTermsRows } from './PhoenixSetup'

/** Token amounts: whole numbers above 100, otherwise up to 4 significant digits (0.0312 SOL, not 0 SOL). */
const qty = (x: number) => (Math.abs(x) >= 100 ? Math.round(x).toLocaleString() : Number(x.toPrecision(4)).toString())

export function useSignAndSend() {
  const { signTransaction, sendTransaction, wallet } = useWallet()
  return async (tx: Transaction | VersionedTransaction, conn: Connection) => {
    const { sendAndConfirm, waitConfirmed } = await import('@/lib/solana')
    if (signTransaction && !walletSends(wallet?.adapter, conn.rpcEndpoint)) {
      const signed = await signTransaction(tx)
      return sendAndConfirm(conn, signed.serialize())
    }
    return waitConfirmed(conn, await sendTransaction(tx, conn))
  }
}

export interface HedgeExecution {
  signature?: string
  note?: string
}

/** Builds the venue transaction (Jupiter outcome token or Phoenix perp), has the wallet sign it and records the hedge. */
export function useExecuteHedge() {
  const { publicKey, connected, wallet, signTransaction } = useWallet()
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
      const tx = await api.hedgeTransaction({
        instrument: quote.instrument,
        market_id: quote.market_id,
        side: quote.side,
        shares: quote.shares,
        wallet: publicKey.toBase58(),
        venue: quote.venue,
      })
      if (tx.transaction_b64) {
        const { decodeTransaction, mainnetConnection } = await import('@/lib/solana')
        const decoded = decodeTransaction(tx.transaction_b64)
        // a phone signing in the wallet app records the hedge on the page the wallet returns to (useDeeplinkReturn)
        const { market_id, question, side, instrument, shares, cost_usd, protected_loss_usd } = quote
        setDeeplinkContext({ kind: 'hedge', market_id, question, side, instrument, shares, cost_usd, protected_loss_usd })
        const sig = tx.venue === 'world' ? await (await import('@/lib/world')).signAndSubmitWorld(decoded, signTransaction) : await signAndSend(decoded, mainnetConnection())
        record(quote, sig)
        refreshCoverage(publicKey.toBase58())
        if (tx.venue === 'phoenix') void afterPhoenixOrder(publicKey.toBase58())
        toast.success('Protection confirmed on Solana', {
          description: shortAddress(sig, 6),
        })
        return { signature: sig, note: tx.note }
      }
      return { note: tx.note }
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Signing failed.'
      toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : msg)
      return null
    } finally {
      setDeeplinkContext(null)
      setSigning(false)
    }
  }

  return {
    execute,
    record,
    signing,
    connected: connected && !!publicKey,
    walletName: wallet?.adapter.name ?? null,
  }
}

function Row({ k, v, sub }: { k: string; v: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-[#232323] py-2.5 last:border-0">
      <span className="font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">{k}</span>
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
  // null = automatic, cost-aware size until the user moves the slider
  const [coverage, setCoverage] = useState<number | null>(null)
  const [quote, setQuote] = useState<HedgeQuote | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [perpOk, setPerpOk] = useState<boolean | null>(null)
  const [phoenixReady, setPhoenixReady] = useState(true)
  // a position this event hits sits in a connected Solana wallet: it can be trimmed into USDC on Jupiter
  const [trimOk, setTrimOk] = useState(false)
  const [result, setResult] = useState<{
    signature?: string
    note?: string
  } | null>(null)
  const seq = useRef(0)
  const resultRef = useRef<HTMLDivElement>(null)
  const { execute, record: recordHedge, signing, connected, walletName } = useExecuteHedge()

  useEffect(() => {
    if (!target) return
    setInstrument(target.instrument ?? 'outcome')
    setCoverage(null)
    setQuote(null)
    setResult(null)
    setError(null)
    setPerpOk(null)
    setTrimOk(false)
    // Shares the 45 s quote cache (and in-flight requests) with Home and Hedges.
    cachedQuote(target.marketId, null, 'perp')
      .then((q) => setPerpOk(!!q && (q.perp_notional_usd ?? 0) > 0))
      .catch(() => setPerpOk(false))
    cachedQuote(target.marketId, 1, 'trim')
      .then((q) => setTrimOk(!!q && (q.trim_usd ?? 0) > 0))
      .catch(() => setTrimOk(false))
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
          if (instrument !== 'outcome') setInstrument('outcome')
        })
        .finally(() => my === seq.current && setLoading(false))
    }, 140)
    return () => clearTimeout(t)
  }, [target, instrument, coverage])

  useEffect(() => {
    if (result)
      requestAnimationFrame(() =>
        resultRef.current?.scrollIntoView({
          behavior: 'smooth',
          block: 'nearest',
        }),
      )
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

  const happensProb = quote?.side === 'no' ? 1 - p : p
  // An outcome token pays its face value. A perp or a trim pays nothing out: what it does is cut the loss when the event
  // happens, so show that gain after fees (and funding) on the side the cover is for, not the full YES-vs-NO swing.
  const coverKey = quote?.side === 'no' ? 'no_usd' : 'yes_usd'
  const getUsd = !quote
    ? 0
    : quote.instrument === 'outcome'
      ? quote.payout_usd > 0
        ? quote.payout_usd
        : quote.protected_loss_usd
      : Math.max(0, quote.hedged[coverKey] - quote.unhedged[coverKey])
  const thumb = event?.market ?? (quote ? { image: null, category: null, id: quote.market_id } : null)
  const saved = () =>
    toast.success('Saved as planned protection', {
      description: 'Your covered % now includes it',
    })

  return (
    <Popup open={!!target} onOpenChange={(o) => !o && close()}>
      <PopupContent className="sm:max-w-[760px]">
        <div className="relative shrink-0 border-b border-[#221F1C] px-6 pt-6 pb-5 sm:px-7">
          <button
            onClick={close}
            className="absolute top-5 right-5 grid size-9 place-items-center rounded-[10px] border border-[#2A2724] bg-[#1C1B19] text-text-dim transition-colors hover:bg-white/5 hover:text-text-light"
            aria-label="Close"
          >
            <XIcon className="size-4" />
          </button>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pr-10 whitespace-nowrap">
            <Eyebrow>Protection</Eyebrow>
            <span className="eyebrow text-[10px] text-gold">
              {instrument === 'perp'
                ? 'Phoenix · perps'
                : instrument === 'trim'
                  ? 'Solana · Jupiter Swap'
                  : offSolana
                    ? `${VENUE_LABEL[quote.venue] ?? quote.venue} · ${quote.venue === 'world' ? 'soon' : 'not on Solana yet'}`
                    : quote?.venue === 'world'
                      ? 'Solana · World'
                      : 'Solana · Jupiter'}
            </span>
          </div>
          <div className="mt-3 flex items-center gap-3.5 pr-10">
            {thumb ? <MarketThumb market={thumb} size={52} rounded /> : <span className="size-[52px] shrink-0 rounded-[8px] bg-[#1C1B19]" />}
            <div className="min-w-0">
              <PopupTitle className="line-clamp-2 font-display text-[23px] leading-[1.15] font-normal text-text-light">
                {shortQuestion(event?.market.question ?? quote?.question ?? '…', 60)}
              </PopupTitle>
              <PopupDescription className="mt-1 font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">
                {event ? `${VENUE_LABEL[event.market.venue] ?? event.market.venue} · ` : ''}
                {prob(happensProb)} likely
                {topSymbol ? ` · hits ${topSymbol}` : ''}
              </PopupDescription>
            </div>
          </div>
        </div>

        <div className="grid shrink-0 gap-6 px-6 py-6 sm:px-7 md:grid-cols-2 md:gap-7">
          <div className="min-w-0 space-y-6">
            <Reveal ready={!!quote || !!error} skeleton={<Shimmer className="h-[84px] rounded-[12px]" />}>
              {quote ? (
                <div
                  className={cn(
                    'grid grid-cols-[auto_auto_minmax(0,1fr)] items-center gap-4 rounded-[12px] border border-[#5A4128] bg-gradient-to-br from-[#2A1E12] to-[#1A1612] px-5 py-4 transition-opacity duration-[240ms]',
                    loading && 'opacity-70',
                  )}
                >
                  <div className="min-w-0">
                    <div className="font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B]">{quote.phoenix ? 'MARGIN · STAYS YOURS' : 'YOU PAY'}</div>
                    <div className="tabular mt-1.5 truncate font-display text-[30px] leading-none text-text-light">{usd(quote.phoenix ? quote.phoenix.margin_usd : quote.cost_usd)}</div>
                  </div>
                  <ArrowRightIcon className="size-4 text-[#A9A49B]" />
                  <div className="min-w-0 text-right">
                    <div className="truncate font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B]">{quote.instrument === 'outcome' ? 'YOU GET IF IT HAPPENS' : 'CUTS THE LOSS BY'}</div>
                    <div className="tabular mt-1.5 truncate font-display text-[30px] leading-none text-gold-light">{usd(getUsd)}</div>
                  </div>
                </div>
              ) : (
                <div className="m-fade-in rounded-[12px] border border-[#2A2724] px-5 py-4 text-sm text-down">{error}</div>
              )}
            </Reveal>

            <div className={cn('isolate grid gap-1 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1', trimOk ? 'grid-cols-3' : 'grid-cols-2')}>
              {(trimOk ? (['outcome', 'perp', 'trim'] as const) : (['outcome', 'perp'] as const)).map((k) => {
                const disabled = k === 'perp' && perpOk === false
                return (
                  <button
                    key={k}
                    disabled={disabled}
                    onClick={() => setInstrument(k)}
                    title={disabled ? 'No Phoenix perp for what this event moves' : undefined}
                    className={cn(
                      'relative rounded-[7px] py-2 text-[13px] transition-colors disabled:cursor-not-allowed disabled:opacity-40',
                      instrument === k ? 'text-text-light' : 'text-text-dim hover:text-text-light',
                    )}
                  >
                    {instrument === k && <SegIndicator group={seg} />}
                    {k === 'outcome' ? 'Event token' : k === 'perp' ? 'Perp short' : 'Sell part'}
                  </button>
                )
              })}
            </div>

            <div className="space-y-3">
              <div className="flex items-baseline justify-between">
                <span className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">COVER OF THE HIT</span>
                <span className="font-display text-2xl text-gold-light tabular">{coverage == null ? `AUTO · ${Math.round((quote?.coverage ?? 0) * 100)}%` : `${Math.round(coverage * 100)}%`}</span>
              </div>
              <Slider
                className="gold-slider"
                min={5}
                max={100}
                step={5}
                value={[Math.round((coverage ?? quote?.coverage ?? 0.5) * 100)]}
                onValueChange={(v) => setCoverage(v[0] / 100)}
                aria-label="Cover"
              />
              <div className="flex justify-between font-mono text-[10px] text-[#5E5B56]">
                <span>A LITTLE</span>
                <span>THE WHOLE HIT</span>
              </div>
            </div>
          </div>

          <div className="min-w-0 space-y-4">
            {quote && (
              <div className="m-fade-in space-y-3">
                <div className="font-mono text-[10px] tracking-[0.1em] text-[#8C8880]">YOUR MONEY IN EACH OUTCOME</div>
                <ProtectionBars {...outcomesFromQuote(quote)} compact />
              </div>
            )}

            {quote && (
              <div className={cn('rounded-[10px] border border-[#262626] bg-[#171717] px-4 py-1 transition-opacity duration-[240ms]', loading && 'opacity-70')}>
                {quote.instrument === 'trim' ? (
                  <>
                    <Row k="Sell" v={`${qty(quote.shares)} ${quote.trim_symbol ?? ''}`} sub={`${usd(quote.trim_usd ?? 0)} → USDC · from your Solana wallet`} />
                    <Row k="Swap cost" v={quote.cost_usd < 0.01 ? '< $0.01' : usd(quote.cost_usd)} sub="Jupiter · fees included" />
                    <Row k="Takes off the hit" v={`≈ ${pct(offset, { digits: 0 })}`} sub={/x$/.test(quote.trim_symbol ?? '') ? 'xStock · not for US persons' : undefined} />
                  </>
                ) : quote.instrument === 'perp' ? (
                  <>
                    <Row
                      k="Position"
                      v={`${quote.phoenix?.side === 'long' ? 'Long' : 'Short'} ${usd(quote.perp_notional_usd ?? 0)}`}
                      sub={`${(quote.perp_symbol ?? '').replace(/-PERP$/i, '')}-PERP · Phoenix`}
                    />
                    {quote.phoenix ? <PhoenixTermsRows terms={quote.phoenix} /> : <Row k="Cost · 90 days" v={usd(quote.cost_usd)} sub="funding + fees" />}
                    <Row k="Takes off the bad case" v={`≈ ${pct(offset, { digits: 0 })}`} />
                  </>
                ) : (
                  <>
                    <Row k="Tokens" v={`${num(quote.shares)} ${quote.side.toUpperCase()} @ $${quote.price.toFixed(2)}`} />
                    {cents != null && <Row k="Per $1 of cover" v={`${Math.round(cents)}¢`} />}
                    <Row k="Takes off the hit" v={`≈ ${pct(offset, { digits: 0 })}`} sub={topSymbol ? `mostly your ${topSymbol}` : undefined} />
                  </>
                )}
              </div>
            )}

            {quote?.instrument === 'perp' && quote.phoenix && !result?.signature && <PhoenixSetup terms={quote.phoenix} onReady={setPhoenixReady} />}

            {quote && quote.instrument === 'outcome' && quote.executable_on_solana && quote.shares > 0 && !result?.signature && (
              <ShareProtection marketId={quote.market_id} side={quote.side} amountUsd={quote.cost_usd} question={quote.question} />
            )}
          </div>

          <div ref={resultRef} className="scroll-mb-48 empty:hidden md:col-span-2">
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
                      title="You’re protected"
                      detail={
                        <span className="inline-flex flex-col items-center gap-1.5">
                          <span>Confirmed on Solana · covered % updated</span>
                          <a
                            href={explorerTx(result.signature, 'mainnet-beta')}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 font-mono text-xs text-gold-light hover:underline"
                          >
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
                            saved()
                            close()
                          }}
                          className="btn btn-sm btn-ghost text-gold-light"
                        >
                          Save as planned
                        </button>
                      </div>
                    </div>
                  )}
                </motion.div>
              ) : null}
            </AnimatePresence>
          </div>
        </div>

        <div className="sticky bottom-0 mt-auto space-y-3 border-t border-[#221F1C] bg-[#0F0E0D] px-6 py-4 sm:px-7">
          {offSolana && !result && (
            <p className="flex items-center gap-2 font-mono text-[10.5px] tracking-[0.06em] text-text-dim uppercase">
              <InfoIcon className="size-3.5 shrink-0 text-gold" />
              Not on Solana yet{perpOk ? ' · a perp short covers it' : ''}
            </p>
          )}
          <div className="flex gap-2 md:justify-end">
            {offSolana && !result ? (
              perpOk ? (
                <button className="btn btn-lg btn-accent flex-1 md:order-last md:min-w-[260px] md:flex-none" onClick={() => setInstrument('perp')}>
                  Use a perp short
                </button>
              ) : (
                <button
                  className="btn btn-lg btn-accent flex-1 md:order-last md:min-w-[260px] md:flex-none"
                  onClick={() => event?.market.url && window.open(event.market.url, '_blank', 'noopener')}
                  disabled={!event?.market.url}
                >
                  Open on {event ? VENUE_LABEL[event.market.venue] : 'venue'} <ArrowUpRightIcon />
                </button>
              )
            ) : result?.signature ? (
              <button className="btn btn-lg btn-accent flex-1 md:order-last md:min-w-[260px] md:flex-none" onClick={close}>
                Done
              </button>
            ) : (
              <button
                className="btn btn-lg btn-accent flex-1 md:order-last md:min-w-[260px] md:flex-none"
                disabled={!quote || loading || signing || (quote.instrument === 'perp' && !phoenixReady)}
                onClick={() => void sign()}
              >
                {signing && <Orbit label="Signing" className="text-current" />}
                {!connected
                  ? 'Connect wallet to protect'
                  : quote?.instrument === 'trim'
                    ? `Sell ${qty(quote.shares)} ${quote.trim_symbol ?? ''}`
                    : quote?.instrument === 'perp' && quote.perp_notional_usd
                      ? `Open a ${usd(quote.perp_notional_usd)} short`
                      : quote
                      ? `Protect for ${usd(quote.cost_usd)}`
                      : `Sign with ${walletName ?? 'wallet'}`}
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
                saved()
                close()
              }}
              className="text-[12px] text-gold-light hover:underline"
            >
              Save as planned instead
            </button>
          )}
          <p className="font-mono text-[9.5px] leading-relaxed tracking-[0.06em] text-[#5E5B56] uppercase md:text-center">
            {connected ? `You sign in ${walletName ?? 'your wallet'}` : 'You sign every trade'} · we never hold funds ·{' '}
            {quote?.instrument === 'perp' ? 'perps can be liquidated' : quote?.instrument === 'trim' ? 'you give up that upside' : 'tokens can go to $0'} · not advice
          </p>
        </div>
      </PopupContent>
    </Popup>
  )
}
