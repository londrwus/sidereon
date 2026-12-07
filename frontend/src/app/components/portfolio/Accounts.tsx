// Accounts card (moved from Today; shared by Today and the Portfolio tab): the biggest five accounts with their kind
// and value, "Manage" to /app/accounts.
import { Link } from 'react-router-dom'
import { PROVIDER_LABEL, usdAmount } from '@/lib/format'
import type { Account, Portfolio as P } from '@/lib/types'
import { cn } from '@/lib/utils'
import { AssetLogo, venueLogo } from '../v2/AssetLogo'
import { Card, Eyebrow, FlashNum } from './parts'

export function accountKind(a: Account): string {
  if (a.provider === 'solana') return `Solana wallet · ${a.address ? 'live' : 'synced'}`
  if (a.provider === 'polymarket' || a.provider === 'jupiter') return 'Prediction market · live'
  if (a.provider === 'phoenix') return 'Perps · live'
  if (a.provider === 'trading212') return 'Broker · API key'
  if (a.provider === 'ibkr') return 'Broker · CSV import'
  if (a.provider === 'evm') return 'EVM wallet · live'
  return PROVIDER_LABEL[a.provider] ?? a.provider
}

export function AccountLogo({ a, size = 32 }: { a: Account; size?: number }) {
  const src = venueLogo(a.label.split(' ')[0]) ?? venueLogo(a.provider)
  return <AssetLogo symbol={a.label} logoUrl={src} assetClass="other" size={size} square />
}


export function AccountsCard({ p }: { p: P }) {
  const list = [...p.accounts].sort((a, b) => b.value_usd - a.value_usd)
  return (
    <Card className="flex flex-1 flex-col p-5">
      <div className="mb-2 flex items-center justify-between">
        <Eyebrow>Accounts · {p.accounts.length}</Eyebrow>
        <Link to="/app/accounts" className="text-[12px] text-gold-light hover:underline">
          Manage
        </Link>
      </div>
      <ul className="flex flex-col">
        {list.slice(0, 5).map((a) => (
          <li key={a.id}>
            <Link to="/app/accounts" className="m-press flex items-center gap-3 py-2.5 transition-opacity hover:opacity-90">
              <AccountLogo a={a} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13px] font-medium text-text-light">{a.label}</span>
                <span className={cn('block truncate text-[11.5px]', a.status === 'error' ? 'text-down' : 'text-text-dim')}>
                  {a.status === 'error' ? 'Needs attention' : accountKind(a)}
                </span>
              </span>
              <FlashNum value={a.value_usd} className="font-mono text-[13px] text-text-light tabular">
                {usdAmount(a.value_usd)}
              </FlashNum>
            </Link>
          </li>
        ))}
      </ul>
      {list.length > 5 && (
        <Link to="/app/accounts" className="mt-1 text-[12px] text-text-dim hover:text-text-light">
          +{list.length - 5} more
        </Link>
      )}
    </Card>
  )
}

export default AccountsCard
