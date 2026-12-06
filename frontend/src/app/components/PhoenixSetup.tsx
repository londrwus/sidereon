import { useCallback, useEffect, useState } from 'react'
import { CheckCircleIcon, ClockIcon, ShieldCheckIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { useWallet } from '@/lib/wallet'
import { ApiError, phoenixApi } from '@/lib/api'
import { usd } from '@/lib/format'
import type { PhoenixAccount, PhoenixTerms } from '@/lib/types'
import { cn } from '@/lib/utils'
import { usePortfolio } from '../store/portfolio'
import { Orbit } from '../motion'
import { useSignAndSend } from './HedgeTicket'

const MARGIN_BUFFER = 1.02
const MIN_SOL_TO_OPEN = 0.03

function TermRow({ k, v, sub }: { k: string; v: React.ReactNode; sub?: React.ReactNode }) {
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

const price = (v?: number | null) => (v == null ? '—' : v >= 100 ? usd(v) : usd(v, { cents: true }))

/** Funding, margin and the automatic close of a Phoenix perp protection, in the quote's rows. */
export function PhoenixTermsRows({ terms }: { terms: PhoenixTerms }) {
  const perDay = terms.funding_usd_per_day
  const tiny = Math.abs(perDay) < 0.01
  const sym = terms.symbol
  const up = terms.side === 'short'
  return (
    <>
      <TermRow
        k="While open"
        v={tiny ? 'About $0 a day' : perDay > 0 ? `Costs ${usd(perDay, { cents: true })}/day` : `Earns ${usd(-perDay, { cents: true })}/day`}
        sub={`funding at last week’s rate · fees ${usd(terms.fees_usd, { cents: true })}`}
      />
      <TermRow k="Margin" v={usd(terms.margin_usd, { cents: terms.margin_usd < 100 })} sub={`USDC at ${terms.leverage}x · stays yours`} />
      {terms.stop_price != null && (
        <TermRow
          k="Closes itself"
          v={
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheckIcon className="size-3.5 text-gold" weight="fill" />
              {terms.take_profit_price != null ? `${price(terms.take_profit_price)} · ${price(terms.stop_price)}` : price(terms.stop_price)}
            </span>
          }
          sub={
            terms.take_profit_price != null
              ? `when ${sym} ${up ? 'falls' : 'rises'} to the first, or ${up ? 'rises' : 'falls'} to the second before liquidation`
              : `if ${sym} ${up ? 'rises' : 'falls'} that far, before liquidation`
          }
        />
      )}
      {!terms.market_open && (
        <div className="flex gap-2 py-2.5 text-[12px] leading-snug text-[#D8C9A8]">
          <ClockIcon className="mt-0.5 size-3.5 shrink-0 text-gold" />
          <span>{terms.market_note ?? `The ${sym} market is closed right now.`}</span>
        </div>
      )}
    </>
  )
}

/** Links the wallet's Phoenix account into the portfolio after a perp order, so the new short counts at once. */
export async function afterPhoenixOrder(wallet: string) {
  try {
    await phoenixApi.link(wallet)
    await usePortfolio.getState().load({ silent: true })
  } catch {
    // the next wallet sync links it anyway
  }
}

type Step = 'checking' | 'open' | 'fund' | 'ready' | 'unknown'

function stepOf(acc: PhoenixAccount | null, need: number): Step {
  if (!acc) return 'unknown'
  if (!acc.registered) return 'open'
  return acc.free_usd + 1e-6 >= need ? 'ready' : 'fund'
}

const b64 = (bytes: Uint8Array) => btoa(Array.from(bytes, (c) => String.fromCharCode(c)).join(''))

/**
 * The steps before a perp protection can be placed, inside the ticket: open the Phoenix account (one signature,
 * Phoenix co-signs) and move enough USDC margin in. `onReady(false)` holds the Protect button until both are done.
 */
export function PhoenixSetup({ terms, onReady }: { terms: PhoenixTerms; onReady: (ready: boolean) => void }) {
  const { publicKey, connected, signTransaction } = useWallet()
  const signAndSend = useSignAndSend()
  const wallet = connected && publicKey ? publicKey.toBase58() : null
  const [acc, setAcc] = useState<PhoenixAccount | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const need = terms.margin_usd * MARGIN_BUFFER + terms.fees_usd
  const step: Step = !loaded ? 'checking' : stepOf(acc, need)

  const refresh = useCallback(
    async (fresh = false) => {
      if (!wallet) return
      try {
        setAcc(await phoenixApi.account(wallet, fresh))
      } catch {
        setAcc(null)
      } finally {
        setLoaded(true)
      }
    },
    [wallet],
  )

  useEffect(() => {
    setLoaded(false)
    setAcc(null)
    void refresh()
  }, [refresh])

  useEffect(() => {
    // unknown (offline, Phoenix down) never blocks: the order builder still answers with the missing step
    onReady(!wallet || step === 'ready' || step === 'unknown')
    return () => onReady(true)
  }, [wallet, step, onReady])

  if (!wallet) return null

  const confirmAndRefresh = async (sig: string) => {
    const { mainnetConnection } = await import('@/lib/solana')
    await mainnetConnection().confirmTransaction(sig, 'confirmed').catch(() => undefined)
    await refresh(true)
  }

  const fail = (e: unknown, fallback: string) => {
    const msg = e instanceof ApiError || e instanceof Error ? e.message : fallback
    toast.error(/reject|cancel|denied/i.test(msg) ? 'You cancelled the signature.' : msg)
  }

  const openAccount = async () => {
    if (!signTransaction) return toast.error('This wallet cannot sign here. Try Phantom or Solflare.')
    setBusy(true)
    try {
      const { transaction_b64 } = await phoenixApi.register(wallet)
      const { decodeTransaction } = await import('@/lib/solana')
      const signed = await signTransaction(decodeTransaction(transaction_b64))
      const raw = 'version' in signed ? signed.serialize() : signed.serialize({ requireAllSignatures: false, verifySignatures: false })
      const { signature } = await phoenixApi.submitRegister(wallet, b64(raw))
      toast.success('Phoenix account opened')
      await confirmAndRefresh(signature)
    } catch (e) {
      fail(e, 'Could not open the account.')
    } finally {
      setBusy(false)
    }
  }

  const short = Math.max(0, need - (acc?.free_usd ?? 0))
  const amount = Math.ceil(short * 100) / 100
  const walletUsdc = acc?.wallet_usdc ?? null
  const tooLittleUsdc = walletUsdc != null && walletUsdc < amount

  const addMargin = async () => {
    setBusy(true)
    try {
      const { transaction_b64 } = await phoenixApi.deposit(wallet, amount)
      const { decodeTransaction, mainnetConnection } = await import('@/lib/solana')
      const sig = await signAndSend(decodeTransaction(transaction_b64), mainnetConnection())
      toast.success(`${usd(amount, { cents: true })} USDC moved to Phoenix`)
      await confirmAndRefresh(sig)
    } catch (e) {
      fail(e, 'Could not move the USDC.')
    } finally {
      setBusy(false)
    }
  }

  if (step === 'checking' || step === 'unknown') return null

  if (step === 'ready') {
    return (
      <div className="m-fade-in flex items-center gap-2.5 rounded-[10px] border border-[#2F3A2C] bg-[#141812] px-4 py-3 text-[13px] text-[#CFE0C8]">
        <CheckCircleIcon className="size-4 shrink-0 text-up" weight="fill" />
        <span>
          Phoenix account ready · {usd(acc?.free_usd ?? 0, { cents: (acc?.free_usd ?? 0) < 100 })} USDC margin free
        </span>
      </div>
    )
  }

  const lowSol = step === 'open' && acc?.wallet_sol != null && acc.wallet_sol < MIN_SOL_TO_OPEN
  const steps = [
    { key: 'open', label: 'Open your Phoenix account', done: step !== 'open' },
    { key: 'fund', label: `Add ${usd(amount, { cents: true })} USDC margin`, done: false },
  ]

  return (
    <div className="m-fade-in space-y-3 rounded-[10px] border border-[#3A3226] bg-[#17140F] p-4">
      <div className="flex items-center gap-3">
        <img src="/assets/venues/phoenix.webp" alt="" className="size-6 rounded-[6px]" />
        <span className="text-[13px] text-text-light">Before the first perp protection</span>
      </div>
      <ol className="space-y-1.5">
        {steps.map((s, i) => (
          <li key={s.key} className={cn('flex items-center gap-2.5 text-[12.5px]', s.done ? 'text-[#7F9A78]' : s.key === step ? 'text-text-light' : 'text-text-dim')}>
            {s.done ? (
              <CheckCircleIcon className="size-4 shrink-0 text-up" weight="fill" />
            ) : (
              <span className={cn('grid size-4 shrink-0 place-items-center rounded-full border font-mono text-[9px]', s.key === step ? 'border-gold text-gold' : 'border-[#3A3836] text-text-dim')}>{i + 1}</span>
            )}
            {s.label}
          </li>
        ))}
      </ol>
      {step === 'open' ? (
        <>
          <p className="text-[12px] leading-snug text-[#A9A49B]">
            One signature. Phoenix co-signs it; your wallet pays about {(acc?.register_rent_sol ?? 0.028).toFixed(3)} SOL to store the account on Solana.
            {lowSol && <span className="text-down"> Your wallet has {acc?.wallet_sol?.toFixed(3)} SOL: add a little first.</span>}
          </p>
          <button className="btn btn-sm btn-accent w-full" disabled={busy || lowSol} onClick={() => void openAccount()}>
            {busy && <Orbit label="Signing" className="text-current" />}
            Open account
          </button>
        </>
      ) : (
        <>
          <p className="text-[12px] leading-snug text-[#A9A49B]">
            The position needs {usd(need, { cents: true })} of margin and {usd(acc?.free_usd ?? 0, { cents: true })} is free in Phoenix.
            {walletUsdc != null && ` Your wallet holds ${usd(walletUsdc, { cents: true })} USDC.`}
            {tooLittleUsdc && <span className="text-down"> Not enough USDC: lower the cover or add USDC to the wallet.</span>}
          </p>
          <button className="btn btn-sm btn-accent w-full" disabled={busy || tooLittleUsdc || amount <= 0} onClick={() => void addMargin()}>
            {busy && <Orbit label="Signing" className="text-current" />}
            Add {usd(amount, { cents: true })} USDC
          </button>
        </>
      )}
    </div>
  )
}
