import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { CheckIcon, CircleNotchIcon, EyeIcon, KeyIcon, PlusIcon, TrashIcon, UploadSimpleIcon, XIcon } from '@phosphor-icons/react'
import type { WalletName } from '@solana/wallet-adapter-base'
import { toast } from 'sonner'
import type { Account } from '@/lib/types'
import { isSolanaAddress } from '@/lib/solana-lite'
import { requestWalletRuntime, useWallet, whenWalletReady } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { usePortfolio } from '../store/portfolio'
import { useUi } from '../store/ui'
import { GhostButton } from './kit'

const input =
  'h-10 w-full rounded-lg border border-[#2A2724] bg-[#121110] px-3 text-[13.5px] text-text-light outline-none transition-colors placeholder:text-[#5E5B56] focus:border-[#5A4128]'

const NO_ACCOUNTS: Account[] = []
const EVM = /^0x[0-9a-fA-F]{40}$/

type Panel = 'trading212' | 'csv' | 'polymarket' | 'manual'

function Logo({ src, alt }: { src: string; alt: string }) {
  return <img src={src} alt={alt} className="size-8 shrink-0 rounded-lg object-cover ring-1 ring-white/8" loading="lazy" />
}

function Tile({
  logo,
  title,
  sub,
  action,
  onClick,
  active,
  done,
  busy,
  disabled,
}: {
  logo: ReactNode
  title: string
  sub: string
  action: string
  onClick?: () => void
  active?: boolean
  done?: boolean
  busy?: boolean
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || busy}
      aria-pressed={active}
      className={cn(
        'group flex min-h-14 w-full items-center gap-3 rounded-[10px] border px-3 py-3 text-left transition-colors',
        active ? 'border-[#8A6A3E] bg-[#1C1915]' : 'border-[#2A2724] bg-[#161514] hover:border-[#3A3835] hover:bg-[#1A1917]',
        disabled && 'opacity-55',
      )}
    >
      {logo}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[14px] font-medium text-text-light">{title}</span>
        <span className="block truncate text-[11.5px] text-text-dim">{sub}</span>
      </span>
      <span className={cn('shrink-0 text-[12.5px] font-medium', disabled ? 'text-[#5E5A54]' : done ? 'text-up' : 'text-gold-light group-hover:text-[#F3DDB5]')}>
        {busy ? <CircleNotchIcon className="size-4 animate-spin" /> : done ? <CheckIcon className="size-4" weight="bold" /> : action}
      </span>
    </button>
  )
}

function Group({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className="flex flex-col gap-2.5">
      <div className="eyebrow text-[10px] text-text-dim">{label}</div>
      <div className={cn('grid grid-cols-1 gap-2.5', className)}>{children}</div>
    </div>
  )
}

function Expand({ open, children }: { open: boolean; children: ReactNode }) {
  return (
    <AnimatePresence initial={false}>
      {open && (
        <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.28, ease: [0.16, 1, 0.3, 1] }} className="overflow-hidden">
          <div className="rounded-[10px] border border-[#2A2724] bg-[#121110] p-4">{children}</div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

// ------------------------------------------------------------------------------------------------ forms

function T212Form({ onDone }: { onDone: () => void }) {
  const connect = usePortfolio((s) => s.connect)
  const busy = usePortfolio((s) => !!s.busy['connect:trading212'])
  const [key, setKey] = useState('')
  const [secret, setSecret] = useState('')
  return (
    <form
      className="flex flex-col gap-2.5"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!key.trim()) return
        const acc = await connect({ provider: 'trading212', api_key: key.trim(), api_secret: secret.trim() || undefined, label: 'Trading 212' })
        if (acc) onDone()
      }}
    >
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <input className={input} value={key} onChange={(e) => setKey(e.target.value)} placeholder="API key" autoComplete="off" spellCheck={false} autoFocus />
        <input className={input} value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="API secret (if your key has one)" type="password" autoComplete="off" />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[12px] text-[#6B6862]">Trading 212 → Settings → API. Tick only “Portfolio” and “Account data”.</p>
        <GhostButton type="submit" size="sm" loading={busy} disabled={!key.trim()}>
          <KeyIcon /> Connect
        </GhostButton>
      </div>
    </form>
  )
}

const SAMPLE = 'symbol,quantity,price\nAAPL,12,228.10\nMSFT,6,432.00\nBTC,0.15,\nVWRL,40,120.00\n'

function CsvForm({ source, onDone }: { source: string; onDone: () => void }) {
  const importCsv = usePortfolio((s) => s.importCsv)
  const busy = usePortfolio((s) => !!s.busy.csv)
  const [drag, setDrag] = useState(false)
  const ref = useRef<HTMLInputElement>(null)
  const take = async (f?: File | null) => {
    if (!f) return
    if (!/\.(csv|tsv|txt)$/i.test(f.name)) return void toast.error('Please choose a .csv file.')
    const acc = await importCsv(f, source)
    if (acc) onDone()
  }
  return (
    <div className="flex flex-col gap-2.5">
      <button
        type="button"
        onClick={() => ref.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDrag(true)
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDrag(false)
          void take(e.dataTransfer.files?.[0])
        }}
        className={cn(
          'flex w-full flex-col items-center gap-1.5 rounded-lg border border-dashed px-6 py-6 text-center transition-colors',
          drag ? 'border-gold bg-[#1C1915]' : 'border-[#3A3835] hover:border-[#5A4128]',
        )}
      >
        <UploadSimpleIcon className={cn('size-5', busy ? 'animate-bounce text-gold' : 'text-gold-light')} />
        <span className="text-[13.5px] text-text-light">{busy ? 'Reading your file…' : `Drop your ${source} export here, or click to choose`}</span>
        <span className="text-[12px] text-[#6B6862]">Columns are detected automatically: symbol, quantity, optional price</span>
      </button>
      <input ref={ref} type="file" accept=".csv,.tsv,.txt,text/csv" className="hidden" onChange={(e) => void take(e.target.files?.[0])} />
      <button
        type="button"
        className="self-start text-[12px] text-gold-light hover:underline"
        onClick={() => {
          const url = URL.createObjectURL(new Blob([SAMPLE], { type: 'text/csv' }))
          const a = document.createElement('a')
          a.href = url
          a.download = 'sidereon-sample.csv'
          a.click()
          URL.revokeObjectURL(url)
        }}
      >
        Download a sample file
      </button>
    </div>
  )
}

function PolymarketForm({ onDone }: { onDone: () => void }) {
  const connect = usePortfolio((s) => s.connect)
  const busy = usePortfolio((s) => !!s.busy['connect:polymarket'])
  const [addr, setAddr] = useState('')
  const submit = async () => {
    const a = addr.trim()
    if (!EVM.test(a)) return void toast.error('A Polymarket address is 0x followed by 40 hex characters (Profile → copy address).')
    const acc = await connect({ provider: 'polymarket', address: a })
    if (acc) onDone()
  }
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex gap-2">
        <input className={cn(input, 'font-mono text-[12.5px]')} value={addr} onChange={(e) => setAddr(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && void submit()} placeholder="0x… your Polymarket profile address" spellCheck={false} autoFocus />
        <GhostButton size="sm" className="h-10" loading={busy} disabled={!addr.trim()} onClick={() => void submit()}>
          Add
        </GhostButton>
      </div>
      <p className="text-[12px] text-[#6B6862]">Open positions are read from Polymarket’s public data API. No signature, no keys.</p>
    </div>
  )
}

function ManualForm({ onDone }: { onDone: () => void }) {
  const manual = usePortfolio((s) => s.manual)
  const busy = usePortfolio((s) => !!s.busy.manual)
  const [rows, setRows] = useState([{ symbol: '', quantity: '' }])
  const set = (i: number, k: 'symbol' | 'quantity', v: string) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
  const valid = rows.filter((r) => r.symbol.trim() && Number(r.quantity) > 0)
  return (
    <div className="flex flex-col gap-2.5">
      {rows.map((r, i) => (
        <div key={i} className="flex gap-2">
          <input className={cn(input, 'uppercase')} value={r.symbol} onChange={(e) => set(i, 'symbol', e.target.value)} placeholder="Ticker (e.g. NVDA)" spellCheck={false} autoFocus={i === 0} />
          <input className={cn(input, 'w-32 shrink-0')} value={r.quantity} onChange={(e) => set(i, 'quantity', e.target.value)} placeholder="Amount" inputMode="decimal" />
          {rows.length > 1 && (
            <button onClick={() => setRows((x) => x.filter((_, j) => j !== i))} className="grid size-10 shrink-0 place-items-center rounded-lg text-text-dim hover:bg-white/5 hover:text-down" aria-label="Remove row">
              <TrashIcon className="size-4" />
            </button>
          )}
        </div>
      ))}
      <div className="flex items-center justify-between gap-3">
        <button onClick={() => setRows((r) => [...r, { symbol: '', quantity: '' }])} className="inline-flex items-center gap-1 text-[12px] text-gold-light hover:underline">
          <PlusIcon className="size-3.5" /> Another row
        </button>
        <GhostButton
          size="sm"
          loading={busy}
          disabled={!valid.length}
          onClick={async () => {
            const acc = await manual({ label: 'Manual', holdings: valid.map((r) => ({ symbol: r.symbol.trim().toUpperCase(), quantity: Number(r.quantity) })) })
            if (acc) onDone()
          }}
        >
          Add {valid.length || ''} holding{valid.length === 1 ? '' : 's'}
        </GhostButton>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------------------------------------ wallets

const WALLETS = [
  { name: 'Phantom', logo: '/assets/venues/phantom.webp' },
  { name: 'Solflare', logo: '/assets/venues/solflare.webp' },
  { name: 'Backpack', logo: '/assets/venues/backpack.webp' },
] as const

/** Connect a specific Solana wallet extension, then add it as a read-only account. */
function useWalletLink(onDone: () => void) {
  const { wallet, connect: connectAdapter, connected, connecting, publicKey } = useWallet()
  const connect = usePortfolio((s) => s.connect)
  const accounts = usePortfolio((s) => s.portfolio?.accounts) ?? NO_ACCOUNTS
  const setNoWallet = useUi((s) => s.setNoWallet)
  const [pending, setPending] = useState<string | null>(null)

  useEffect(() => {
    if (!pending || wallet?.adapter.name !== pending) return
    if (connected && publicKey) {
      const name = pending
      setPending(null)
      void connect({ provider: 'solana', address: publicKey.toBase58(), label: name }).then((a) => a && onDone())
    } else if (!connecting) {
      connectAdapter().catch(() => {
        setPending(null)
        toast.error(`${pending} did not connect. Approve the request in the extension and try again.`)
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending, wallet, connected, publicKey])

  const start = async (name: string) => {
    // The wallet runtime loads lazily; wait for it so the extension list is real.
    const { wallet: live } = await whenWalletReady()
    const w = live.wallets.find((x) => x.adapter.name === name)
    const state: string | undefined = w?.readyState
    if (state !== 'Installed' && state !== 'Loadable') return setNoWallet(true)
    if (live.connected && live.publicKey && live.wallet?.adapter.name === name) {
      void connect({ provider: 'solana', address: live.publicKey.toBase58(), label: name }).then((a) => a && onDone())
      return
    }
    setPending(name)
    live.select(name as WalletName)
  }
  const linked = (name: string) => accounts.some((a) => a.provider === 'solana' && a.label.toLowerCase().startsWith(name.toLowerCase()))
  return { start, pending, linked }
}

// ------------------------------------------------------------------------------------------------ main

/**
 * Account connection grid (Welcome-Connect + Accounts): Solana wallets, brokers & exchanges, prediction markets,
 * plus a watch-any-address field. `dense` stacks tiles for narrow columns.
 */
export function ConnectOptions({ onDone, dense }: { onDone?: () => void; dense?: boolean }) {
  const [open, setOpen] = useState<Panel | null>(null)
  const [csvSource, setCsvSource] = useState('CSV')
  const connect = usePortfolio((s) => s.connect)
  const busy = usePortfolio((s) => s.busy)
  const accounts = usePortfolio((s) => s.portfolio?.accounts) ?? NO_ACCOUNTS
  const [watch, setWatch] = useState('')
  const done = () => {
    setOpen(null)
    onDone?.()
  }
  const wallet = useWalletLink(done)
  const toggle = (p: Panel) => setOpen((o) => (o === p ? null : p))
  const has = (provider: string) => accounts.some((a) => a.provider === provider)

  const doWatch = async () => {
    const a = watch.trim()
    if (!a) return
    const acc = EVM.test(a)
      ? await connect({ provider: 'polymarket', address: a })
      : isSolanaAddress(a)
        ? await connect({ provider: 'solana', address: a, label: 'Solana wallet (watch-only)' })
        : (toast.error('That doesn’t look like a Solana address or a Polymarket (0x…) address.'), null)
    if (acc) {
      setWatch('')
      done()
    }
  }

  const three = dense ? '' : 'sm:grid-cols-3'
  const two = dense ? '' : 'sm:grid-cols-2'

  return (
    <div className="flex flex-col gap-6">
      {/* Wallet intent (hover/focus/touch) starts loading the lazy wallet runtime before the click. */}
      <div className="contents" onPointerOver={requestWalletRuntime} onFocusCapture={requestWalletRuntime}>
      <Group label="Solana wallets" className={three}>
        {WALLETS.map((w) => (
          <Tile
            key={w.name}
            logo={<Logo src={w.logo} alt="" />}
            title={w.name}
            sub="Holdings sync live"
            action="Connect"
            busy={wallet.pending === w.name}
            done={wallet.linked(w.name)}
            onClick={() => void wallet.start(w.name)}
          />
        ))}
      </Group>
      </div>

      <div className="flex flex-col gap-2.5">
        <Group label="Brokers & exchanges" className={two}>
          <Tile logo={<Logo src="/assets/venues/trading212.webp" alt="" />} title="Trading 212" sub="API key, read-only" action="Add" active={open === 'trading212'} done={has('trading212')} onClick={() => toggle('trading212')} />
          <Tile
            logo={<Logo src="/assets/venues/interactivebrokers.webp" alt="" />}
            title="Interactive Brokers"
            sub="Activity CSV"
            action="Import"
            active={open === 'csv' && csvSource === 'Interactive Brokers'}
            done={has('ibkr')}
            onClick={() => {
              setCsvSource('Interactive Brokers')
              setOpen((o) => (o === 'csv' && csvSource === 'Interactive Brokers' ? null : 'csv'))
            }}
          />
          <Tile
            logo={<Logo src="/assets/venues/coinbase.webp" alt="" />}
            title="Coinbase"
            sub="CSV export"
            action="Import"
            active={open === 'csv' && csvSource === 'Coinbase'}
            onClick={() => {
              setCsvSource('Coinbase')
              setOpen((o) => (o === 'csv' && csvSource === 'Coinbase' ? null : 'csv'))
            }}
          />
          <Tile
            logo={<Logo src="/assets/venues/coinmarketcap.webp" alt="" />}
            title="CoinMarketCap"
            sub="Portfolio CSV"
            action="Import"
            active={open === 'csv' && csvSource === 'CoinMarketCap'}
            onClick={() => {
              setCsvSource('CoinMarketCap')
              setOpen((o) => (o === 'csv' && csvSource === 'CoinMarketCap' ? null : 'csv'))
            }}
          />
        </Group>
        <Expand open={open === 'trading212'}>
          <T212Form onDone={done} />
        </Expand>
        <Expand open={open === 'csv'}>
          <CsvForm source={csvSource} onDone={done} />
        </Expand>
      </div>

      <div className="flex flex-col gap-2.5">
        <Group label="Prediction markets" className={two}>
          <Tile logo={<Logo src="/assets/venues/polymarket.webp" alt="" />} title="Polymarket" sub="Your open positions by address" action="Add" active={open === 'polymarket'} done={has('polymarket')} onClick={() => toggle('polymarket')} />
          <Tile logo={<Logo src="/assets/venues/kalshi.webp" alt="" />} title="Kalshi" sub="Coming soon" action="Soon" disabled />
        </Group>
        <Expand open={open === 'polymarket'}>
          <PolymarketForm onDone={done} />
        </Expand>
      </div>

      <div className="flex flex-col gap-2.5">
        <div className="flex gap-2">
          <label className="relative flex-1">
            <EyeIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-[#6B6862]" />
            <input
              className={cn(input, 'pl-9')}
              value={watch}
              onChange={(e) => setWatch(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && void doWatch()}
              placeholder="Or paste any Solana or Polymarket address to watch"
              spellCheck={false}
              aria-label="Address to watch"
            />
          </label>
          <GhostButton className="h-10" loading={!!watch.trim() && (busy['connect:solana'] || busy['connect:polymarket'])} disabled={!watch.trim()} onClick={() => void doWatch()}>
            Watch
          </GhostButton>
        </div>
        <button onClick={() => toggle('manual')} className="inline-flex items-center gap-1.5 self-start text-[12.5px] text-text-dim transition-colors hover:text-text-light">
          {open === 'manual' ? <XIcon className="size-3.5" /> : <PlusIcon className="size-3.5" />} Type holdings in by hand
        </button>
        <Expand open={open === 'manual'}>
          <ManualForm onDone={done} />
        </Expand>
      </div>
    </div>
  )
}

