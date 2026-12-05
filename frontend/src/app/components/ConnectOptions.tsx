import { useRef, useState, type ReactNode } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { CheckIcon, EyeIcon, FileCsvIcon, PencilSimpleLineIcon, PlusIcon, TrashIcon, UploadSimpleIcon, WarningCircleIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import type { Account, ConnectorKind, ConnectorSpec } from '@/lib/types'
import { requestWalletRuntime } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { usePortfolio } from '../store/portfolio'
import { useUi } from '../store/ui'
import { ConnectDialog } from './ConnectDialog'
import { ConnectorLogo, FreeBadge, KINDS, addressKind, blurb, connectAccount, splitAddresses, useConnectorCatalog } from './connectorMeta'
import { DUR, EASE, enterCls, iVar, Orbit } from '../motion'
import { GhostButton } from './kit'
import { SegIndicator, useSegGroup } from './RiskKit'

const input =
  'h-10 w-full rounded-lg border border-[#2A2724] bg-[#121110] px-3 text-[13.5px] text-text-light outline-none transition-colors placeholder:text-[#5E5B56] focus:border-[#5A4128]'

const NO_ACCOUNTS: Account[] = []

function Expand({ open, children }: { open: boolean; children: ReactNode }) {
  return (
    <AnimatePresence initial={false}>
      {open && (
        <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0, transition: { duration: DUR.ui, ease: EASE } }} exit={{ opacity: 0, transition: { duration: DUR.fast } }}>
          <div className="rounded-[10px] border border-[#2A2724] bg-[#121110] p-4">{children}</div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

// ------------------------------------------------------------------------------------------------ csv / manual

const SAMPLE = 'symbol,quantity,price\nAAPL,12,228.10\nMSFT,6,432.00\nBTC,0.15,\nVWRL,40,120.00\n'

function CsvForm({ onDone }: { onDone: () => void }) {
  const importCsv = usePortfolio((s) => s.importCsv)
  const busy = usePortfolio((s) => !!s.busy.csv)
  const [drag, setDrag] = useState(false)
  const ref = useRef<HTMLInputElement>(null)
  const take = async (f?: File | null) => {
    if (!f) return
    if (!/\.(csv|tsv|txt)$/i.test(f.name)) return void toast.error('Please choose a .csv file.')
    const acc = await importCsv(f)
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
          'm-press flex w-full flex-col items-center gap-1.5 rounded-lg border border-dashed px-6 py-5 text-center transition-colors',
          drag ? 'border-gold bg-[#1C1915]' : 'border-[#3A3835] hover:border-[#5A4128]',
        )}
      >
        {busy ? <Orbit size={20} label="Reading your file" /> : <UploadSimpleIcon className="size-5 text-gold-light" />}
        <span className="text-[13.5px] text-text-light">{busy ? 'Reading your file…' : 'Drop a CSV export, or click to choose'}</span>
        <span className="text-[12px] text-[#6B6862]">symbol, quantity, optional price</span>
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

function ManualForm({ onDone }: { onDone: () => void }) {
  const manual = usePortfolio((s) => s.manual)
  const busy = usePortfolio((s) => !!s.busy.manual)
  const [rows, setRows] = useState([{ symbol: '', quantity: '' }])
  const set = (i: number, k: 'symbol' | 'quantity', v: string) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
  const valid = rows.filter((r) => r.symbol.trim() && Number(r.quantity) > 0)
  return (
    <div className="flex flex-col gap-2.5">
      {rows.map((r, i) => (
        <div key={i} className={cn('flex gap-2', i > 0 && 'm-enter')}>
          <input className={cn(input, 'uppercase')} value={r.symbol} onChange={(e) => set(i, 'symbol', e.target.value)} placeholder="Ticker (e.g. NVDA)" spellCheck={false} autoFocus={i === 0} />
          <input className={cn(input, 'w-32 shrink-0')} value={r.quantity} onChange={(e) => set(i, 'quantity', e.target.value)} placeholder="Amount" inputMode="decimal" />
          {rows.length > 1 && (
            <button onClick={() => setRows((x) => x.filter((_, j) => j !== i))} className="grid size-10 shrink-0 place-items-center rounded-lg text-text-dim transition-colors hover:bg-white/5 hover:text-down" aria-label="Remove row">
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

// ------------------------------------------------------------------------------------------------ gallery

function KindTabs({ value, onChange, counts }: { value: ConnectorKind; onChange: (k: ConnectorKind) => void; counts: Record<ConnectorKind, number> }) {
  const seg = useSegGroup()
  return (
    <div role="tablist" aria-label="Connector type" className="isolate grid grid-cols-3 gap-1 rounded-[10px] border border-[#2A2724] bg-[#121110] p-1">
      {KINDS.map((k) => (
        <button
          key={k.key}
          role="tab"
          aria-selected={value === k.key}
          onClick={() => onChange(k.key)}
          className={cn(
            'relative flex h-8 items-center justify-center gap-1.5 rounded-[7px] text-[13px] transition-colors',
            value === k.key ? 'text-text-light' : 'text-text-dim hover:text-text-light',
          )}
        >
          {value === k.key && <SegIndicator group={seg} />}
          {k.label}
          <span className={cn('font-mono text-[10.5px] transition-colors', value === k.key ? 'text-gold-light' : 'text-[#5E5B56]')}>{counts[k.key] || ''}</span>
        </button>
      ))}
    </div>
  )
}

function ConnectorCard({ spec, linked, onOpen, i }: { spec: ConnectorSpec; linked: number; onOpen: () => void; i: number }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      onPointerEnter={spec.key === 'solana' ? requestWalletRuntime : undefined}
      style={iVar(i)}
      className={cn(
        'group m-lift m-tint m-press flex min-w-0 flex-col gap-3 rounded-[10px] border border-[#2A2724] bg-[#161514] p-3.5 text-left hover:bg-[#1A1917] focus-visible:border-[#5A4128] focus-visible:outline-none',
        enterCls(i),
      )}
    >
      <span className="flex items-start justify-between gap-2">
        <ConnectorLogo id={spec.key} label={spec.label} size={36} />
        {linked > 0 && (
          <span className="m-fade-in inline-flex items-center gap-1 rounded-full bg-up/12 px-1.5 py-0.5 text-[10.5px] text-up" title={`${linked} connected`}>
            <CheckIcon className="size-3" weight="bold" />
            {linked > 1 ? linked : ''}
          </span>
        )}
      </span>
      <span className="flex min-w-0 flex-col gap-1">
        <span className="truncate text-[14px] leading-tight font-medium text-text-light">{spec.label}</span>
        <span className="line-clamp-2 text-[11.5px] leading-snug text-text-dim sm:line-clamp-1">{blurb(spec)}</span>
      </span>
      <FreeBadge />
    </button>
  )
}

function CardSkeleton() {
  return (
    <div className="flex flex-col gap-3 rounded-[10px] border border-[#2A2724] bg-[#161514] p-3.5">
      <div className="size-9 rounded-[10px] bg-[#1F1D1B]" />
      <div className="h-3.5 w-20 rounded bg-[#1F1D1B]" />
      <div className="h-2.5 w-28 rounded bg-[#1C1B19]" />
    </div>
  )
}

/** Paste any public address (Solana, EVM, Bitcoin; several at once) and watch it read-only. */
function WatchField({ onDone }: { onDone: () => void }) {
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const submit = async () => {
    const list = splitAddresses(value)
    if (!list.length || busy) return
    const kinds = new Set(list.map(addressKind))
    if (kinds.has(null)) return setError('That doesn’t look like a Solana, EVM (0x…) or Bitcoin address.')
    if (kinds.size > 1) return setError('Paste addresses of one chain at a time.')
    const kind = [...kinds][0]!
    setBusy(true)
    setError(null)
    const res = await connectAccount(kind, { addresses: list.join('\n') })
    setBusy(false)
    if (res.account) {
      setValue('')
      onDone()
    } else setError(res.error ?? 'Something went wrong.')
  }
  return (
    <div className="flex flex-col gap-1.5">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <label className="relative min-w-0 flex-1">
          <EyeIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-[#6B6862]" />
          <input
            className={cn(input, 'pl-9 font-mono text-[12.5px] placeholder:font-sans placeholder:text-[13px]')}
            value={value}
            onChange={(e) => {
              setValue(e.target.value)
              if (error) setError(null)
            }}
            placeholder="Paste any Solana, EVM or Bitcoin address"
            spellCheck={false}
            autoComplete="off"
            aria-label="Address to watch"
          />
        </label>
        <button type="submit" className="btn btn-md btn-secondary" disabled={!value.trim() || busy}>
          {busy && <Orbit label="Reading the address" className="text-current" />}
          Watch
        </button>
      </form>
      {error && (
        <p role="alert" className="m-fade-in flex items-center gap-1.5 text-[12px] text-[#E9A58F]">
          <WarningCircleIcon weight="fill" className="size-3.5 shrink-0 text-down" />
          {error}
        </p>
      )}
    </div>
  )
}

/**
 * Connectors gallery (Welcome-Connect + Accounts): Brokers / Wallets / Exchanges from GET /accounts/providers, each a
 * card that opens a generated connect dialog; plus watch-any-address, CSV import and manual holdings.
 * `dense` = narrow column (2 cards per row).
 */
export function ConnectOptions({ onDone, dense }: { onDone?: () => void; dense?: boolean }) {
  const { list, error, retry } = useConnectorCatalog()
  const accounts = usePortfolio((s) => s.portfolio?.accounts) ?? NO_ACCOUNTS
  const persona = useUi((s) => s.persona)
  const [kind, setKind] = useState<ConnectorKind>(persona === 'investor' ? 'broker' : 'wallet')
  const [openSpec, setOpenSpec] = useState<ConnectorSpec | null>(null)
  const [extra, setExtra] = useState<'csv' | 'manual' | null>(null)

  const counts = { broker: 0, wallet: 0, exchange: 0 } as Record<ConnectorKind, number>
  for (const c of list ?? []) counts[c.kind] = (counts[c.kind] ?? 0) + 1
  const shown = (list ?? []).filter((c) => c.kind === kind)
  const linked = (key: string) => accounts.filter((a) => a.provider === key).length
  const done = () => {
    setExtra(null)
    onDone?.()
  }

  return (
    <div className="flex flex-col gap-4">
      <KindTabs value={kind} onChange={setKind} counts={counts} />

      {error && !list ? (
        <div className="flex items-center justify-between gap-3 rounded-[10px] border border-[#2A2724] bg-[#161514] px-4 py-3 text-[12.5px] text-text-dim">
          <span>Couldn’t load the connectors. {error}</span>
          <button onClick={retry} className="btn btn-sm btn-secondary">
            Retry
          </button>
        </div>
      ) : (
        <div key={kind} className={cn('grid grid-cols-2 gap-2.5', !dense && 'sm:grid-cols-3')}>
          {list ? shown.map((c, i) => <ConnectorCard key={c.key} i={i} spec={c} linked={linked(c.key)} onOpen={() => setOpenSpec(c)} />) : Array.from({ length: dense ? 4 : 6 }, (_, i) => <CardSkeleton key={i} />)}
        </div>
      )}

      <WatchField onDone={done} />

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[12.5px]">
        <button onClick={() => setExtra((e) => (e === 'csv' ? null : 'csv'))} aria-expanded={extra === 'csv'} className={cn('inline-flex items-center gap-1.5 transition-colors', extra === 'csv' ? 'text-text-light' : 'text-text-dim hover:text-text-light')}>
          <FileCsvIcon className="size-4" /> Import a CSV
        </button>
        <button onClick={() => setExtra((e) => (e === 'manual' ? null : 'manual'))} aria-expanded={extra === 'manual'} className={cn('inline-flex items-center gap-1.5 transition-colors', extra === 'manual' ? 'text-text-light' : 'text-text-dim hover:text-text-light')}>
          <PencilSimpleLineIcon className="size-4" /> Type holdings in
        </button>
      </div>
      <Expand open={extra === 'csv'}>
        <CsvForm onDone={done} />
      </Expand>
      <Expand open={extra === 'manual'}>
        <ManualForm onDone={done} />
      </Expand>

      <ConnectDialog spec={openSpec} onClose={() => setOpenSpec(null)} onConnected={() => onDone?.()} />
    </div>
  )
}
