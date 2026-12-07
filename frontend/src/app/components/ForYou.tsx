// "For you" on Today (docs/ARCHITECTURE.md "For you"): the portfolio's own lens. A profile header (risk style from
// size, good / bad case at 90 days), then the parts in `profile.focus` order: upside ideas (with an optional small
// upside bet, the "boost"), the prediction book, idle money. "protect" has no UI here: Today puts the plan row first.
import { memo, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowUpRightIcon, TrendUpIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import type { Connection, Transaction, VersionedTransaction } from '@solana/web3.js'
import { api, stakeTx } from '@/lib/api'
import { compactUsd, shortAddress, shortDate, usd, usdAmount } from '@/lib/format'
import type { BookPosition, FocusKey, ForYou as ForYouData, IdleMoney, PredictionBook, RiskStyle, UpsideIdea } from '@/lib/types'
import { useWallet, walletSends } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { shortQuestion } from '../derive'
import { useConnectWallet } from './WalletButton'
import { AssetLogo } from './v2/AssetLogo'
import { MarketArt, MarketThumb, marketPath } from './v2/MarketThumb'
import { Skeleton } from './v2/Skeleton'

const I_VAR = ['[--i:0]', '[--i:1]', '[--i:2]', '[--i:3]'] as const
const pctInt = (p: number) => `${Math.round(p * 100)}%`

// ------------------------------------------------------------------------------------------------ signing

/** Wallet signs the unsigned transaction, then it is sent and re-broadcast until confirmed (same flow as HedgeTicket). */
function useSignAndSend() {
  const { signTransaction, sendTransaction, wallet } = useWallet()
  return async (tx: Transaction | VersionedTransaction, conn: Connection) => {
    const { sendAndConfirm, waitConfirmed } = await import('@/lib/solana')
    if (signTransaction && !walletSends(wallet?.adapter, conn.rpcEndpoint)) return sendAndConfirm(conn, (await signTransaction(tx)).serialize())
    return waitConfirmed(conn, await sendTransaction(tx, conn))
  }
}

const signError = (e: unknown) => {
  const msg = e instanceof Error ? e.message : 'Signing failed.'
  toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : msg)
}

/**
 * The boost: buys the idea's outcome token through the same Jupiter Prediction order the market ticket uses
 * (POST /hedge/transaction, instrument "outcome"). Not on Solana: opens the market with that side picked.
 */
function useBoost() {
  const { publicKey, connected, signTransaction } = useWallet()
  const connectWallet = useConnectWallet()
  const signAndSend = useSignAndSend()
  const navigate = useNavigate()
  const [busy, setBusy] = useState<string | null>(null)
  const boost = async (idea: UpsideIdea) => {
    const b = idea.boost
    if (!b) return
    if (!b.executable_on_solana) return navigate(`${marketPath(idea.market_id)}?side=${b.side}`)
    if (!connected || !publicKey) return void connectWallet()
    setBusy(idea.market_id)
    try {
      const tx = await api.hedgeTransaction({ instrument: 'outcome', market_id: idea.market_id, side: b.side, shares: b.shares, wallet: publicKey.toBase58(), venue: idea.venue })
      if (!tx.transaction_b64) {
        toast.message('Not executable from here', { description: tx.note })
        return
      }
      const { decodeTransaction, mainnetConnection } = await import('@/lib/solana')
      const decoded = decodeTransaction(tx.transaction_b64)
      const sig = tx.venue === 'world' ? await (await import('@/lib/world')).signAndSubmitWorld(decoded, signTransaction) : await signAndSend(decoded, mainnetConnection())
      toast.success(`Bought ${b.side.toUpperCase()} on Solana`, { description: shortAddress(sig, 6) })
    } catch (e) {
      signError(e)
    } finally {
      setBusy(null)
    }
  }
  return { boost, busy }
}

/** Idle SOL -> JupSOL (POST /foryou/stake), signed by the connected wallet. */
function useStake() {
  const { publicKey, connected } = useWallet()
  const signAndSend = useSignAndSend()
  const [busy, setBusy] = useState<string | null>(null)
  const stake = async (m: IdleMoney) => {
    if (!connected || !publicKey) return
    setBusy(m.holding_id)
    try {
      const tx = await stakeTx({ holding_id: m.holding_id, wallet: publicKey.toBase58(), amount: m.amount })
      if (!tx.transaction_b64) {
        toast.message('Not executable from here', { description: tx.note })
        return
      }
      const { decodeTransaction, mainnetConnection } = await import('@/lib/solana')
      const sig = await signAndSend(decodeTransaction(tx.transaction_b64), mainnetConnection())
      toast.success(`Staked into ${m.output_symbol}`, { description: shortAddress(sig, 6) })
    } catch (e) {
      signError(e)
    } finally {
      setBusy(null)
    }
  }
  return { stake, busy, connected: connected && !!publicKey }
}

// ------------------------------------------------------------------------------------------------ pieces

const STYLE: Record<RiskStyle, { word: string; cls: string }> = {
  growth: { word: 'Growth', cls: 'bg-up/12 text-up' },
  balanced: { word: 'Balanced', cls: 'bg-[#2E2518] text-gold-light' },
  protect: { word: 'Protect', cls: 'bg-[#232120] text-text-light' },
}

function Chip({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-[6px] bg-[#121110]/80 px-2 py-1 font-mono text-[9.5px] tracking-[0.1em] text-[#D8D4CC] uppercase ring-1 ring-white/8 backdrop-blur-[2px]', className)}>
      {children}
    </span>
  )
}

function Label({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('font-mono text-[9.5px] tracking-[0.1em] text-[#8C8880] uppercase', className)}>{children}</div>
}

function PartTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <h3 className="font-display text-[19px] leading-none text-text-light">{children}</h3>
      {right}
    </div>
  )
}

function CaseNumber({ label, v, tone }: { label: string; v: number; tone: 'up' | 'down' }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label>{label}</Label>
      <span className={cn('tabular font-display text-[30px] leading-none md:text-[34px]', tone === 'up' ? 'text-up' : 'text-down')}>
        {tone === 'up' ? usd(Math.abs(v), { sign: true }) : usd(-Math.abs(v))}
      </span>
    </div>
  )
}

function Header({ d }: { d: ForYouData }) {
  const s = STYLE[d.profile.style]
  const good = d.good_case_usd
  const bad = d.bad_case_usd
  const cases = [
    good != null && <CaseNumber key="good" label="Good case · 90 days" v={good} tone="up" />,
    bad != null && <CaseNumber key="bad" label="Bad case · 90 days" v={bad} tone="down" />,
  ]
  if (d.profile.style === 'protect') cases.reverse()
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
      <div className="flex min-w-0 flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="font-display text-[24px] leading-none text-text-light">For you</h2>
          <span className={cn('rounded px-1.5 py-0.5 font-mono text-[9.5px] tracking-[0.08em] uppercase', s.cls)}>{s.word}</span>
        </div>
        <div className="truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">{d.profile.label}</div>
        <p className="text-[13px] text-text-dim">{d.profile.why}</p>
      </div>
      <div className="flex gap-8">{cases}</div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ upside

const UpsideCard = memo(function UpsideCard({ idea, onBoost, busy, className }: { idea: UpsideIdea; onBoost: (i: UpsideIdea) => void; busy: boolean; className?: string }) {
  const b = idea.boost
  return (
    <article className={cn('flex min-w-0 flex-col overflow-hidden rounded-[14px] border border-[#2A2724] bg-[#161514]', className)}>
      <Link to={marketPath(idea.market_id)} className="relative block h-[96px] shrink-0 overflow-hidden" aria-label={idea.question}>
        <MarketArt market={{ image: idea.image ?? null, category: idea.category ?? null, id: idea.market_id }} width={320} className="absolute inset-0" />
        <div className="absolute inset-0 bg-gradient-to-b from-black/10 via-transparent to-[#161514]" />
        <div className="absolute inset-x-3 top-3 flex items-start justify-between gap-2">
          <Chip>
            <TrendUpIcon className="size-3" />
            Upside
          </Chip>
          <Chip className="text-text-light">{pctInt(idea.prob)} likely</Chip>
        </div>
      </Link>
      <div className="flex flex-1 flex-col gap-3 px-4 pt-2.5 pb-4">
        <div className="min-w-0">
          <Link to={marketPath(idea.market_id)} title={idea.question} className="group flex min-w-0 items-center gap-1.5 text-text-light transition-colors hover:text-gold-light">
            <h4 className="truncate font-display text-[18px] leading-tight">{idea.short || shortQuestion(idea.question, 30)}</h4>
            <ArrowUpRightIcon className="size-3.5 shrink-0 text-[#6B6862] transition-colors group-hover:text-gold-light" />
          </Link>
          {idea.end_date && <div className="mt-1 truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">By {shortDate(idea.end_date)}</div>}
        </div>
        <div className="flex items-center justify-between gap-3">
          <span className="flex -space-x-1.5">
            {idea.symbols.slice(0, 3).map((sym, i) => (
              <AssetLogo key={sym} symbol={sym} logoUrl={idea.logos[i] ?? null} size={22} className="ring-2 ring-[#161514]" />
            ))}
          </span>
          <span className="tabular font-mono text-[13px] text-up">{usd(idea.gain_usd, { sign: true })} if it happens</span>
        </div>
        {b && (
          <div className="mt-auto flex items-center gap-3 rounded-[10px] border border-[#2A2724] bg-[#121110] px-3 py-2.5">
            <div className="min-w-0 flex-1">
              <div className="tabular truncate font-mono text-[11.5px] text-text-light">
                {usd(b.stake_usd)} → {usd(b.payout_usd)} · {b.multiple.toFixed(1)}×
              </div>
              <div className="mt-0.5 truncate text-[11px] text-[#6B6862]">
                Upside bet · {b.expected_cost_usd >= 0.5 ? `avg cost ~${usd(b.expected_cost_usd)}` : 'fair odds'}
              </div>
            </div>
            <button type="button" className="btn btn-sm btn-primary m-press shrink-0" disabled={busy} onClick={() => onBoost(idea)}>
              {busy ? 'Signing…' : b.executable_on_solana ? 'Boost' : 'Open'}
            </button>
          </div>
        )}
      </div>
    </article>
  )
})

function Upside({ ideas }: { ideas: UpsideIdea[] }) {
  const { boost, busy } = useBoost()
  return (
    <div className="flex flex-col gap-3">
      <PartTitle>Where it could grow</PartTitle>
      <div className="-mx-5 flex snap-x snap-mandatory scroll-px-5 gap-3 overflow-x-auto px-5 pb-1 [scrollbar-width:none] sm:mx-0 sm:grid sm:grid-cols-2 sm:gap-4 sm:overflow-visible sm:px-0 xl:grid-cols-4">
        {ideas.map((idea, i) => (
          <UpsideCard key={idea.market_id} idea={idea} onBoost={(x) => void boost(x)} busy={busy === idea.market_id} className={cn('w-[260px] shrink-0 snap-start sm:w-auto', 'm-enter', I_VAR[i])} />
        ))}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ prediction book

const READ: Record<BookPosition['read'], { word: string; cls: string }> = {
  hold: { word: 'Hold', cls: 'bg-up/12 text-up' },
  even: { word: 'Even', cls: 'bg-[#232120] text-text-dim' },
  sell: { word: 'Sell', cls: 'bg-gold/15 text-gold-light' },
}

function BookRow({ x }: { x: BookPosition }) {
  const r = READ[x.read]
  const body = (
    <>
      <MarketThumb market={{ image: x.image ?? null, category: x.category ?? null, id: x.market_id ?? x.holding_id }} size={36} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[13.5px] text-text-light">{shortQuestion(x.question, 46)}</span>
          <span className={cn('shrink-0 rounded px-1.5 py-0.5 font-mono text-[9.5px] tracking-[0.08em] uppercase', /^no$/i.test(x.outcome) ? 'bg-down/12 text-down' : 'bg-up/12 text-up')}>
            {x.outcome}
          </span>
        </div>
        <div className="mt-0.5 truncate text-[11.5px] text-[#6B6862]">{x.read_line}</div>
      </div>
      <div className="hidden w-[64px] shrink-0 text-right sm:block">
        <Label>Chance</Label>
        <div className="tabular mt-0.5 font-mono text-[13px] text-text-light">{pctInt(x.chance)}</div>
      </div>
      <div className="w-[84px] shrink-0 text-right">
        <Label>Pays</Label>
        <div className="tabular mt-0.5 font-mono text-[13px] text-up">{usd(x.payout_usd)}</div>
      </div>
      <span className={cn('w-[52px] shrink-0 rounded px-1.5 py-1 text-center font-mono text-[9.5px] tracking-[0.08em] uppercase', r.cls)}>{r.word}</span>
    </>
  )
  const cls = 'flex items-center gap-3 py-3'
  return x.market_id ? (
    <Link to={marketPath(x.market_id)} className={cn(cls, 'm-press')}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  )
}

function Book({ book }: { book: PredictionBook }) {
  const stats: [string, string, string][] = [
    ['Value', usdAmount(book.value_usd), 'text-text-light'],
    ['Max payout', usdAmount(book.max_payout_usd), 'text-up'],
    ['Expected', usdAmount(book.expected_usd), 'text-text-light'],
    ['Settling in 7 days', book.settling_7d ? `${book.settling_7d} · ${compactUsd(book.settling_7d_usd)}` : 'None', 'text-text-light'],
  ]
  return (
    <div className="flex flex-col gap-3">
      <PartTitle right={<span className="text-[12.5px] text-text-dim">{book.headline}</span>}>Your bets</PartTitle>
      <div className="grid grid-cols-2 gap-x-5 gap-y-4 rounded-[10px] border border-[#2A2724] bg-[#121110] px-4 py-3.5 md:grid-cols-4">
        {stats.map(([k, v, tone]) => (
          <div key={k} className="flex min-w-0 flex-col gap-1.5">
            <Label>{k}</Label>
            <span className={cn('tabular truncate font-display text-[22px] leading-none', tone)}>{v}</span>
          </div>
        ))}
      </div>
      <div className="flex flex-col divide-y divide-[#211F1D]">
        {book.positions.slice(0, 6).map((x) => (
          <BookRow key={x.holding_id} x={x} />
        ))}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ idle money

function Idle({ items }: { items: IdleMoney[] }) {
  const { stake, busy, connected } = useStake()
  const connectWallet = useConnectWallet()
  return (
    <div className="flex flex-col gap-3">
      <PartTitle>Idle money</PartTitle>
      <div className="flex flex-col divide-y divide-[#211F1D] rounded-[10px] border border-[#2A2724] bg-[#121110] px-4">
        {items.map((m) => (
          <div key={m.holding_id} className="flex items-center gap-3 py-3">
            <AssetLogo symbol={m.symbol} assetClass="crypto" size={36} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13.5px] text-text-light">{m.line}</div>
              <div className="tabular mt-0.5 truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">
                {m.symbol} → {m.output_symbol} · ~{(m.apy * 100).toFixed(1)}% a year
              </div>
            </div>
            <span className="tabular hidden shrink-0 font-mono text-[13px] text-up sm:inline">+{usd(m.yearly_usd)}/yr</span>
            {connected ? (
              <button type="button" className="btn btn-sm btn-primary m-press shrink-0" disabled={busy === m.holding_id} onClick={() => void stake(m)}>
                {busy === m.holding_id ? 'Signing…' : 'Stake'}
              </button>
            ) : (
              <button type="button" className="btn btn-sm btn-secondary-dark m-press shrink-0" onClick={() => void connectWallet()}>
                Connect wallet
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ card

export function ForYouCard({ data, loading, className, hide = [] }: { data: ForYouData | null; loading: boolean; className?: string; hide?: FocusKey[] }) {
  if (!data)
    return loading ? (
      <section className={cn('flex flex-col gap-5 rounded-xl border border-[#2A2724] bg-[#161514] p-5 md:p-6', className)}>
        <Skeleton className="h-6 w-56" />
        <Skeleton className="h-[200px] w-full rounded-[14px]" />
      </section>
    ) : null

  const parts: Record<Exclude<FocusKey, 'protect'>, ReactNode> = {
    upside: data.upside.length ? <Upside ideas={data.upside} /> : null,
    book: data.book?.positions.length ? <Book book={data.book} /> : null,
    idle: data.idle.length ? <Idle items={data.idle} /> : null,
  }
  const order = data.profile.focus.filter((k): k is Exclude<FocusKey, 'protect'> => k !== 'protect' && !hide.includes(k) && !!parts[k as Exclude<FocusKey, 'protect'>])
  const hasCases = data.good_case_usd != null || data.bad_case_usd != null
  if (!order.length && !hasCases) return null

  return (
    <section aria-label="For you" className={cn('flex flex-col gap-6 rounded-xl border border-[#2A2724] bg-[#161514] p-5 md:p-6', className)}>
      <Header d={data} />
      {order.map((k) => (
        <div key={k} className="border-t border-[#2A2724] pt-5">
          {parts[k]}
        </div>
      ))}
    </section>
  )
}

export default ForYouCard
