import { useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowUpRightIcon, ArrowsClockwiseIcon, TrashIcon, WarningCircleIcon } from '@phosphor-icons/react'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog'
import { PROVIDER_LABEL, prob, relativeTime, shortAddress, usd } from '@/lib/format'
import { explorerAddress } from '@/lib/solana-lite'
import type { Account } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ConnectOptions } from '../components/ConnectOptions'
import { Disclaimer, EmptyState, Eyebrow, GhostButton, GoldButton, PageHeader, Panel } from '../components/kit'
import { AssetLogo, venueLogo } from '../components/v2/AssetLogo'
import { SkeletonRows } from '../components/v2/Skeleton'
import { usePortfolio } from '../store/portfolio'

function ProviderIcon({ a }: { a: Account }) {
  const src = venueLogo(a.label.split(' ')[0]) ?? venueLogo(a.provider)
  return <AssetLogo symbol={a.label} logoUrl={src} assetClass="other" size={40} square />
}

function AccountRow({ a, total, onRemove }: { a: Account; total: number; onRemove: () => void }) {
  const sync = usePortfolio((s) => s.sync)
  const syncing = usePortfolio((s) => !!s.busy[`sync:${a.id}`])
  const removing = usePortfolio((s) => !!s.busy[a.id])
  return (
    <motion.div layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, height: 0 }} className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:gap-5">
      <div className="flex min-w-0 flex-1 items-center gap-4">
        <ProviderIcon a={a} />
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="truncate text-[15px] text-text-light">{a.label}</span>
            {a.status === 'error' ? (
              <span className="inline-flex items-center gap-1 text-[11px] text-down">
                <WarningCircleIcon weight="fill" className="size-3" /> Error
              </span>
            ) : a.status === 'syncing' || syncing ? (
              <span className="text-[11px] text-gold">Syncing…</span>
            ) : (
              <span className="size-1.5 rounded-full bg-up" title="Connected" />
            )}
          </div>
          <div className="truncate text-[12px] text-[#6B6862]">
            {PROVIDER_LABEL[a.provider] ?? (a.provider === 'polymarket' ? 'Polymarket' : a.provider)}
            {a.address && (
              <>
                {' · '}
                {a.provider === 'solana' ? (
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
          {a.error && <div className="mt-1 text-[12px] text-down">{a.error}</div>}
        </div>
      </div>
      <div className="flex items-center justify-between gap-5 sm:justify-end">
        <div className="text-right">
          <div className="font-mono text-[14px] text-text-light tabular">{usd(a.value_usd)}</div>
          <div className="font-mono text-[11px] text-[#6B6862]">{total > 0 ? prob(a.value_usd / total) : '—'} of total</div>
        </div>
        <div className="flex gap-1">
          <button onClick={() => void sync(a.id)} disabled={syncing} className="grid size-9 place-items-center rounded-lg text-text-dim hover:bg-white/5 hover:text-text-light disabled:opacity-50" aria-label="Sync">
            <ArrowsClockwiseIcon className={cn('size-4', syncing && 'animate-spin')} />
          </button>
          <button onClick={onRemove} disabled={removing} className="grid size-9 place-items-center rounded-lg text-text-dim hover:bg-[#2A1712] hover:text-down disabled:opacity-50" aria-label="Remove">
            <TrashIcon className="size-4" />
          </button>
        </div>
      </div>
    </motion.div>
  )
}

export default function Accounts() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const remove = usePortfolio((s) => s.remove)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const [confirm, setConfirm] = useState<Account | null>(null)
  const accounts = p?.accounts ?? []

  return (
    <div className="flex flex-col gap-8">
      <PageHeader eyebrow="Accounts · read-only" title="Your accounts" sub="Sidereon only reads balances. It can never move your money — every trade is something you sign yourself." />
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 xl:grid-cols-[minmax(0,1fr)_560px]">
        <Panel className="px-5 py-2 sm:px-6">
          <div className="flex items-center justify-between border-b border-[#2A2724] py-3">
            <Eyebrow>
              {accounts.length} connected · {usd(p?.total_value_usd ?? 0)}
            </Eyebrow>
          </div>
          {status === 'loading' && !p ? (
            <SkeletonRows rows={3} logo={40} />
          ) : accounts.length ? (
            <div className="divide-y divide-[#211F1D]">
              <AnimatePresence initial={false}>
                {accounts.map((a) => (
                  <AccountRow key={a.id} a={a} total={p?.total_value_usd ?? 0} onRemove={() => setConfirm(a)} />
                ))}
              </AnimatePresence>
            </div>
          ) : (
            <EmptyState title="No accounts yet" body="Connect one on the right, or explore with Maya’s demo portfolio." action={<GoldButton loading={demoLoading} onClick={() => void loadDemo()}>Load the demo</GoldButton>} />
          )}
        </Panel>
        <Panel className="flex flex-col gap-4 p-5 sm:p-6">
          <div className="flex flex-col gap-1">
            <h2 className="font-display text-[22px] leading-none text-text-light">Add an account</h2>
            <p className="text-[12.5px] text-text-dim">Wallets, brokers and prediction markets. Read-only, always.</p>
          </div>
          <ConnectOptions />
        </Panel>
      </div>
      <Disclaimer />

      <Dialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent className="border-[#2A2724] bg-[#161514] sm:max-w-md">
          <DialogTitle className="font-display text-2xl font-normal text-text-light">Remove {confirm?.label}?</DialogTitle>
          <DialogDescription className="text-text-dim">
            Its {confirm?.holdings_count} holdings disappear from your portfolio and risk numbers. Nothing changes in the account itself.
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
              className="btn btn-sm border-[#4A2418] bg-[#2A1712] text-down hover:bg-[#3A1E16]"
            >
              Remove account
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
