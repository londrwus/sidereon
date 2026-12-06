// Platform v3 (shell+today): the connected accounts as an overlapping logo stack + "4 accounts / ALL SYNCED".
// Today's header (Pen XuXcl) and the Accounts page. Links to /app/accounts.
import { Link } from 'react-router-dom'
import type { Account } from '@/lib/types'
import { cn } from '@/lib/utils'
import { ConnectorLogo, PROVIDER_NAME } from '../connectorMeta'
import { venueLogo } from '../v2/AssetLogo'

/** Wallet-extension accounts are labelled by their wallet (Phantom, Solflare, ...): that logo first. */
export function accountLogoId(a: Account): string {
  const wallet = a.label.split(' ')[0].toLowerCase()
  return a.provider === 'solana' && venueLogo(wallet) && wallet !== 'solana' ? wallet : a.provider
}

export interface AccountsStackProps {
  accounts: Account[]
  /** logos shown before "+N" */
  max?: number
  size?: number
  /** hide the "4 accounts / ALL SYNCED" caption */
  bare?: boolean
  className?: string
}

export function AccountsStack({ accounts, max = 5, size = 30, bare, className }: AccountsStackProps) {
  const list = [...accounts].sort((a, b) => b.value_usd - a.value_usd)
  const shown = list.slice(0, max)
  const more = list.length - shown.length
  const errors = list.filter((a) => a.status === 'error').length
  const syncing = list.some((a) => a.status === 'syncing')
  const state = errors ? `${errors} need${errors === 1 ? 's' : ''} a fix` : syncing ? 'Syncing' : 'All synced'
  return (
    <Link to="/app/accounts" aria-label={`${list.length} accounts, ${state}`} className={cn('m-press group flex items-center gap-3', className)}>
      <span className="flex items-center">
        {shown.map((a, i) => (
          <span key={a.id} className="relative rounded-full ring-2 ring-[#0E0D0C]" style={{ marginLeft: i ? -size * 0.3 : 0, zIndex: shown.length - i }}>
            <ConnectorLogo id={accountLogoId(a)} label={PROVIDER_NAME[a.provider] ?? a.label} size={size} className="rounded-full" />
          </span>
        ))}
        {more > 0 && (
          <span
            className="grid place-items-center rounded-full bg-[#232120] font-mono text-[10.5px] text-[#BDB8AF] ring-2 ring-[#0E0D0C]"
            style={{ width: size, height: size, marginLeft: -size * 0.3 }}
          >
            +{more}
          </span>
        )}
      </span>
      {!bare && (
        <span className="flex flex-col leading-tight">
          <span className="text-[13px] font-medium text-text-light group-hover:text-white">
            {list.length} account{list.length === 1 ? '' : 's'}
          </span>
          <span className={cn('font-mono text-[9.5px] tracking-[0.08em] uppercase', errors ? 'text-down' : 'text-up')}>{state}</span>
        </span>
      )}
    </Link>
  )
}

export default AccountsStack
