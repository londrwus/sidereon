import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { api, connectorsApi } from '@/lib/api'
import { PROVIDER_LABEL } from '@/lib/format'
import { isSolanaAddress } from '@/lib/solana-lite'
import type { Account, ConnectorKind, ConnectorSpec, Provider } from '@/lib/types'
import { cn } from '@/lib/utils'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'

export const KINDS: { key: ConnectorKind; label: string }[] = [
  { key: 'broker', label: 'Brokers' },
  { key: 'wallet', label: 'Wallets' },
  { key: 'exchange', label: 'Exchanges' },
]

/** One-line card copy per connector; falls back to the first sentence of the catalog instructions. */
const BLURB: Partial<Record<Provider, string>> = {
  trading212: 'Invest & ISA accounts',
  ibkr: 'Flex Web Service',
  alpaca: 'Live or paper',
  tradier: 'Brokerage token',
  etoro: 'Stocks, ETFs, crypto',
  solana: 'Phantom, Solflare or any address',
  evm: 'Ethereum, Base, Arbitrum +2',
  bitcoin: 'Addresses or xpub',
  polymarket: 'Open positions',
  phoenix: 'Open perp positions',
  jupiter: 'Prediction market bets',
  binance: 'Spot & Funding',
  coinbase: 'Developer Platform key',
  kraken: 'Incl. staked balances',
  okx: 'Read-only API key',
  bybit: 'Read-only API key',
}

export function blurb(spec: ConnectorSpec) {
  return BLURB[spec.key] ?? spec.instructions.split(/[.\n]/)[0]
}

/** Local logo assets (no hotlinked brand images); everything else gets a monogram tile. */
const LOCAL_LOGO: Partial<Record<string, string>> = {
  trading212: '/assets/venues/trading212.webp',
  ibkr: '/assets/venues/interactivebrokers.webp',
  coinbase: '/assets/venues/coinbase.webp',
  polymarket: '/assets/venues/polymarket.webp',
  phoenix: '/assets/venues/phoenix.webp',
  jupiter: '/assets/venues/jup.webp',
  kalshi: '/assets/venues/kalshi.webp',
  world: '/assets/venues/world.webp',
  solana: '/assets/tokens/sol.webp',
  evm: '/assets/tokens/eth.webp',
  bitcoin: '/assets/tokens/btc.webp',
  phantom: '/assets/venues/phantom.webp',
  solflare: '/assets/venues/solflare.webp',
  backpack: '/assets/venues/backpack.webp',
  csv: '/assets/venues/coinmarketcap.webp',
  alpaca: '/assets/venues/alpaca.webp',
  tradier: '/assets/venues/tradier.webp',
  etoro: '/assets/venues/etoro.webp',
  binance: '/assets/venues/binance.webp',
  kraken: '/assets/venues/kraken.webp',
  okx: '/assets/venues/okx.webp',
  bybit: '/assets/venues/bybit.webp',
}

const MONOGRAM: Partial<Record<string, [string, string]>> = {
  alpaca: ['A', '#E6CF7A'],
  tradier: ['T', '#7FC0CF'],
  etoro: ['e', '#8FBF8A'],
  binance: ['B', '#E3BE55'],
  kraken: ['K', '#A99BEA'],
  okx: ['OKX', '#E8E6E1'],
  bybit: ['By', '#E5A04C'],
  manual: ['M', '#C9C3B8'],
  demo: ['D', '#C69A5B'],
}

export const PROVIDER_NAME: Partial<Record<string, string>> = {
  ...PROVIDER_LABEL,
  polymarket: 'Polymarket',
  phoenix: 'Phoenix',
  jupiter: 'Jupiter',
  alpaca: 'Alpaca',
  tradier: 'Tradier',
  etoro: 'eToro',
  bitcoin: 'Bitcoin',
  binance: 'Binance',
  coinbase: 'Coinbase',
  kraken: 'Kraken',
  okx: 'OKX',
  bybit: 'Bybit',
}

export function ConnectorLogo({ id, label, size = 40, className }: { id: string; label?: string; size?: number; className?: string }) {
  const src = LOCAL_LOGO[id]
  const [broken, setBroken] = useState(false)
  const [letters, color] = MONOGRAM[id] ?? [(label ?? id).replace(/[^A-Za-z0-9]/g, '').slice(0, 2) || '?', '#C9C3B8']
  return (
    <span
      className={cn('relative inline-grid shrink-0 place-items-center overflow-hidden rounded-[10px] bg-[#1F1D1B] ring-1 ring-white/8', className)}
      style={{ width: size, height: size, ...(src && !broken ? null : { background: `linear-gradient(160deg, ${color}2E, ${color}12)`, boxShadow: `inset 0 0 0 1px ${color}33` }) }}
      aria-hidden
    >
      {src && !broken ? (
        <img src={src} alt="" width={size} height={size} loading="lazy" decoding="async" onError={() => setBroken(true)} className="size-full object-cover" />
      ) : (
        <span
          className={cn('leading-none font-semibold', letters.length > 2 ? 'font-mono tracking-tight' : 'tracking-[-0.02em]')}
          style={{ color, fontSize: size * (letters.length > 2 ? 0.27 : letters.length === 2 ? 0.38 : 0.46) }}
        >
          {letters}
        </span>
      )}
    </span>
  )
}

/** Small "Free · read-only" mark shown on every connector. */
export function FreeBadge({ className }: { className?: string }) {
  return (
    <span className={cn('eyebrow inline-flex items-center gap-1.5 text-[9.5px] leading-none text-[#8FA58A]', className)}>
      <span className="size-1 rounded-full bg-up/70" />
      Free · read-only
    </span>
  )
}

// ------------------------------------------------------------------------------------------------ catalog

let cache: ConnectorSpec[] | null = null
let inflight: Promise<ConnectorSpec[]> | null = null

export function useConnectorCatalog() {
  const [list, setList] = useState<ConnectorSpec[] | null>(cache)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (cache) return
    let alive = true
    inflight ??= connectorsApi.providers().then((c) => (cache = c))
    inflight.then(
      (c) => alive && setList(c),
      (e: unknown) => {
        inflight = null
        if (alive) setError(e instanceof Error ? e.message : 'Could not load the connectors.')
      },
    )
    return () => {
      alive = false
    }
  }, [attempt])
  const retry = useCallback(() => {
    setError(null)
    setAttempt((n) => n + 1)
  }, [])
  return { list, error, retry }
}

// ------------------------------------------------------------------------------------------------ connect

/** Drops the exception class names the backend appends ("… (AuthenticationError)"). */
export function cleanError(msg?: string | null) {
  return (msg ?? '').replace(/\s*\((?:[A-Z][A-Za-z]*(?:Error|Exception)|Error)\)/g, '').trim() || 'Something went wrong.'
}

async function refreshPortfolio() {
  const p = await usePortfolio.getState().load({ silent: true })
  if (p?.holdings.length) void useRisk.getState().refresh()
}

/**
 * Generic connect ({provider, credentials}). A connection whose first sync fails is removed again and its error
 * returned, so a wrong key never leaves a broken account behind. Returns the account or an error message.
 */
export async function connectAccount(provider: Provider, credentials: Record<string, string>, label?: string): Promise<{ account?: Account; error?: string }> {
  try {
    const account = await connectorsApi.connect({ provider, credentials, label })
    if (account.status === 'error') {
      await api.deleteAccount(account.id).catch(() => undefined)
      return { error: cleanError(account.error) }
    }
    toast.success(`${account.label} connected`, { description: account.note ? `${account.holdings_count} holdings · ${account.note}` : `${account.holdings_count} holdings` })
    await refreshPortfolio()
    return { account }
  } catch (e) {
    return { error: cleanError(e instanceof Error ? e.message : null) }
  }
}

// ------------------------------------------------------------------------------------------------ watch field

const EVM = /^0x[0-9a-fA-F]{40}$/
const BTC = /^(bc1[02-9ac-hj-np-z]{11,87}|[13][1-9A-HJ-NP-Za-km-z]{25,33}|[xyz]pub[1-9A-HJ-NP-Za-km-z]{100,112})$/

/** Which wallet connector a pasted public address belongs to. */
export function addressKind(a: string): 'evm' | 'bitcoin' | 'solana' | null {
  if (EVM.test(a)) return 'evm'
  if (BTC.test(a)) return 'bitcoin'
  if (isSolanaAddress(a)) return 'solana'
  return null
}

export function splitAddresses(raw: string) {
  return [...new Set(raw.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean))]
}
