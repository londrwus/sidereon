import { useRef, useState } from 'react'
import { AnimatePresence } from 'motion/react'
import { ArrowUpRightIcon, ArrowsClockwiseIcon, InfoIcon, PlusIcon, TrashIcon, WarningCircleIcon } from '@phosphor-icons/react'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog'
import { prob, relativeTime, shortAddress, usdAmount } from '@/lib/format'
import { explorerAddress } from '@/lib/solana-lite'
import type { Account } from '@/lib/types'
import { ConnectOptions } from '../components/ConnectOptions'
import { ConnectorLogo, PROVIDER_NAME, cleanError, useConnectorCatalog } from '../components/connectorMeta'
import { PhoenixPositions } from '../components/PhoenixPositions'
import { Disclaimer, EmptyState, Eyebrow, GhostButton, GoldButton, PageHeader, Panel } from '../components/kit'
import { venueLogo } from '../components/v2/AssetLogo'
import { SkeletonRows } from '../components/v2/Skeleton'
import { AccountsStack } from '../components/v3/AccountsStack'
import { usePortfolio } from '../store/portfolio'
import { EASE, Orbit, Reveal, Stagger, StaggerItem, Ticker, useFlash } from '../motion'

const fmtUsd = (v: number) => usdAmount(v)

function ProviderIcon({ a }: { a: Account }) {
  // wallet-extension accounts are labelled by their wallet (Phantom, Solflare, ...): show that logo first
  const wallet = a.label.split(' ')[0].toLowerCase()
  const id = a.provider === 'solana' && venueLogo(wallet) && wallet !== 'solana' ? wallet : a.provider
  return <ConnectorLogo id={id} label={PROVIDER_NAME[a.provider] ?? a.label} size={40} />
}

function Status({ a, syncing }: { a: Account; syncing: boolean }) {
  if (syncing || a.status === 'syncing')
    return (
      <span className="eyebrow m-fade-in inline-flex items-center gap-1.5 text-[9.5px] text-gold">
        <Orbit size={11} label="Syncing" /> Syncing
      </span>
    )
  if (a.status === 'error')
    return (
      <span className="eyebrow inline-flex items-center gap-1 text-[9.5px] text-down">
        <WarningCircleIcon weight="fill" className="size-3" /> Error
      </span>
    )
  return (
    <span className="eyebrow inline-flex items-center gap-1.5 text-[9.5px] text-up">
      <span className="size-1.5 rounded-full bg-up" /> Live
    </span>
  )
}

function AccountRow({ a, i, total, onRemove }: { a: Account; i: number; total: number; onRemove: () => void }) {
  const valueRef = useRef<HTMLDivElement>(null)
  useFlash(valueRef, a.value_usd)
  const sync = usePortfolio((s) => s.sync)
  const syncing = usePortfolio((s) => !!s.busy[`sync:${a.id}`])
  const removing = usePortfolio((s) => !!s.busy[a.id])
  const resyncable = a.provider !== 'manual' && a.provider !== 'csv'
  return (
    // staggered rise on the first visit (rows that mount later render static); removal fades + slides out (no layout
    // projection, no height animation)
    <StaggerItem i={i} exit={{ opacity: 0, x: -16, transition: { duration: 0.2, ease: EASE } }} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:gap-5">
      <div className="flex min-w-0 flex-1 items-start gap-4">
        <ProviderIcon a={a} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5">
            <span className="truncate text-[15px] text-text-light">{a.label}</span>
            <Status a={a} syncing={syncing} />
          </div>
          <div className="mt-0.5 text-[12px] leading-relaxed text-[#6B6862] sm:truncate">
            {PROVIDER_NAME[a.provider] ?? a.provider}
            {a.address && (
              <>
                {' · '}
                {a.provider === 'solana' && !a.address.includes(',') ? (
                  <a href={explorerAddress(a.address)} target="_blank" rel="noreferrer" className="font-mono hover:text-text-light">
                    {shortAddress(a.address)} <ArrowUpRightIcon className="inline size-3" />
                  </a>
                ) : (
                  <span className="font-mono">{shortAddress(a.address, 6)}</span>
                )}
              </>
            )}
            {' · '}
            {a.holdings_count} holding{a.holdings_count === 1 ? '' : 's'} · synced {relativeTime(a.last_synced)}
          </div>
          {a.status === 'error' && a.error ? (
            <div className="mt-1.5 text-[12px] leading-snug text-down">{cleanError(a.error)}</div>
          ) : (
            a.note && (
              <div className="mt-1.5 flex items-start gap-1.5 text-[11.5px] leading-snug text-[#8C8880]">
                <InfoIcon className="mt-px size-3.5 shrink-0 text-[#6B6862]" /> {a.note}
              </div>
            )
          )}
          {a.provider === 'phoenix' && a.address && <PhoenixPositions wallet={a.address} syncedAt={a.last_synced} />}
        </div>
      </div>
      <div className="flex items-center justify-between gap-4 pl-14 sm:justify-end sm:pl-0">
        <div className="text-left sm:text-right">
          <div ref={valueRef} className="w-fit font-mono text-[14px] text-text-light tabular sm:ml-auto">
            {usdAmount(a.value_usd)}
          </div>
          <div className="font-mono text-[11px] text-[#6B6862]">{total > 0 ? prob(a.value_usd / total) : '—'} of total</div>
        </div>
        <div className="flex gap-1.5">
          {resyncable && (
            <button onClick={() => void sync(a.id)} disabled={syncing} className="btn btn-sm btn-secondary m-press h-9 px-3" aria-label={`Resync ${a.label}`}>
              {syncing ? <Orbit className="text-current" label={`Syncing ${a.label}`} /> : <ArrowsClockwiseIcon />}
              <span className="hidden md:inline">Resync</span>
            </button>
          )}
          <button onClick={onRemove} disabled={removing} className="m-press grid size-9 place-items-center rounded-lg text-text-dim transition-colors hover:bg-[#2A1712] hover:text-down disabled:opacity-50" aria-label={`Remove ${a.label}`}>
            {removing ? <Orbit size={14} className="text-down" label={`Removing ${a.label}`} /> : <TrashIcon className="size-4" />}
          </button>
        </div>
      </div>
    </StaggerItem>
  )
}

export default function Accounts() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const remove = usePortfolio((s) => s.remove)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const [confirm, setConfirm] = useState<Account | null>(null)
  const gallery = useRef<HTMLElement>(null)
  const catalog = useConnectorCatalog().list
  const accounts = p?.accounts ?? []

  const toGallery = () => {
    gallery.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    gallery.current?.querySelector<HTMLElement>('[role=tab][aria-selected=true]')?.focus({ preventScroll: true })
  }

  return (
    // header -> accounts panel (+ its rows) -> connector gallery -> disclaimer; first visit of the session only
    <Stagger once="accounts" className="flex flex-col gap-8">
      <StaggerItem i={0}>
        <PageHeader
          animate={false}
          eyebrow="Accounts · read-only"
          title="Your accounts"
          sub="Read-only. Sidereon never moves your money."
          right={
            accounts.length > 0 && (
              <div className="flex items-center gap-4 self-start sm:self-auto">
                <AccountsStack accounts={accounts} />
                <GhostButton size="sm" onClick={toGallery} className="xl:hidden">
                  <PlusIcon /> Add connection
                </GhostButton>
              </div>
            )
          }
        />
      </StaggerItem>
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-[minmax(0,1fr)_560px]">
        <StaggerItem i={1}>
          <Panel className="px-5 py-2 sm:px-6">
            <div className="flex items-center justify-between border-b border-[#2A2724] py-3">
              <Eyebrow>
                {accounts.length} connected · <Ticker value={p?.total_value_usd ?? 0} format={fmtUsd} from={false} flash />
              </Eyebrow>
            </div>
            <Reveal ready={!(status === 'loading' && !p)} skeleton={<SkeletonRows rows={3} logo={40} />}>
              {accounts.length ? (
                <Stagger delay={0.14} className="divide-y divide-[#211F1D]">
                  <AnimatePresence>
                    {accounts.map((a, i) => (
                      <AccountRow key={a.id} a={a} i={i} total={p?.total_value_usd ?? 0} onRemove={() => setConfirm(a)} />
                    ))}
                  </AnimatePresence>
                  <button onClick={toGallery} className="group m-press flex w-full items-center gap-4 py-4 text-left text-[13.5px] text-text-dim transition-colors hover:text-text-light">
                    <span className="grid size-10 place-items-center rounded-[10px] border border-dashed border-[#3A3835] text-gold-light transition-colors group-hover:border-[rgba(198,154,91,0.4)]">
                      <PlusIcon className="size-4" />
                    </span>
                    Add connection
                  </button>
                </Stagger>
              ) : (
                <EmptyState title="No accounts yet" body="Connect a broker, wallet or exchange, or explore with Maya’s demo portfolio." action={<GoldButton loading={demoLoading} onClick={() => void loadDemo()}>Load the demo</GoldButton>} />
              )}
            </Reveal>
          </Panel>
        </StaggerItem>
        <StaggerItem i={2}>
          <Panel ref={gallery} className="flex scroll-mt-6 flex-col gap-4 p-5 sm:p-6">
            <div className="flex items-end justify-between gap-3">
              <h2 className="font-display text-[22px] leading-none text-text-light">Add a connection</h2>
              {catalog && <span className="eyebrow text-[9.5px] text-text-dim">{catalog.length} free connectors</span>}
            </div>
            <ConnectOptions dense />
          </Panel>
        </StaggerItem>
      </div>
      <StaggerItem i={3}>
        <Disclaimer />
      </StaggerItem>

      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent className="m-pop border-[#2A2724] bg-[#161514] sm:max-w-md">
          <DialogTitle className="font-display text-2xl font-normal text-text-light">Remove {confirm?.label}?</DialogTitle>
          <DialogDescription className="text-text-dim">
            Its {confirm?.holdings_count} holdings leave your portfolio, forecast and plan. Stored keys are deleted. Nothing changes in the account itself.
          </DialogDescription>
          <DialogFooter className="gap-2">
            <GhostButton size="sm" onClick={() => setConfirm(null)}>
              Keep it
            </GhostButton>
            <button
              onClick={() => {
                if (confirm) void remove(confirm.id)
                setConfirm(null)
              }}
              className="btn btn-sm m-press border-[#4A2418] bg-[#2A1712] text-down hover:bg-[#3A1E16]"
            >
              Remove account
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Stagger>
  )
}
