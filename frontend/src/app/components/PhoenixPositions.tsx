import { useEffect, useState } from 'react'
import { ShieldCheckIcon, WarningCircleIcon } from '@phosphor-icons/react'
import { phoenixApi } from '@/lib/api'
import { num, usd } from '@/lib/format'
import type { PhoenixAccount, PhoenixPosition } from '@/lib/types'
import { cn } from '@/lib/utils'
import { AssetLogo } from './v2/AssetLogo'

const price = (v?: number | null) => (v == null ? '—' : v >= 100 ? usd(v) : usd(v, { cents: true }))

function PositionLine({ p }: { p: PhoenixPosition }) {
  const short = p.side === 'short'
  const closes = [p.take_profit_price, p.stop_price].filter((v): v is number => v != null)
  return (
    <li className="flex items-center gap-3 py-2">
      <AssetLogo symbol={p.symbol} logoUrl={p.logo ?? undefined} size={22} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2 text-[13px] text-text-light">
          <span>{p.symbol}</span>
          <span className={cn('font-mono text-[10px] tracking-[0.08em] uppercase', short ? 'text-gold' : 'text-[#8FBF8A]')}>{p.side}</span>
          <span className="tabular font-mono text-[11.5px] text-[#8C8880]">
            {num(p.size, p.size < 10 ? 3 : 0)} · {price(p.entry_price)} → {price(p.mark_price)}
          </span>
          {!p.market_open && <span className="font-mono text-[10px] text-[#8C8880] uppercase">closed</span>}
        </div>
        <div className="mt-0.5 flex flex-wrap gap-x-3 text-[11px] text-[#6B6862]">
          {closes.length > 0 && (
            <span className="inline-flex items-center gap-1">
              <ShieldCheckIcon className="size-3 text-gold" weight="fill" /> closes itself at {closes.map(price).join(' or ')}
            </span>
          )}
          {p.liquidation_price != null && <span>liquidation {price(p.liquidation_price)}</span>}
        </div>
      </div>
      <div className="text-right">
        <div className="tabular font-mono text-[12.5px] text-text-light">{usd(Math.abs(p.notional_usd))}</div>
        <div className={cn('tabular font-mono text-[11px]', p.pnl_usd >= 0 ? 'text-up' : 'text-down')}>{usd(p.pnl_usd, { sign: true, cents: Math.abs(p.pnl_usd) < 100 })}</div>
      </div>
    </li>
  )
}

/** Open Phoenix perps of a linked wallet, under its row in Accounts. */
export function PhoenixPositions({ wallet, syncedAt }: { wallet: string; syncedAt?: string | null }) {
  const [acc, setAcc] = useState<PhoenixAccount | null>(null)

  useEffect(() => {
    let live = true
    phoenixApi
      .account(wallet)
      .then((a) => live && setAcc(a))
      .catch(() => undefined)
    return () => {
      live = false
    }
  }, [wallet, syncedAt])

  if (!acc?.registered || (!acc.positions.length && acc.risk_tier === 'safe')) return null

  return (
    <div className="m-fade-in mt-3 rounded-[10px] border border-[#262626] bg-[#151515] px-3">
      {acc.risk_tier !== 'safe' && (
        <div className="flex items-center gap-1.5 border-b border-[#232323] py-2 text-[11.5px] text-down">
          <WarningCircleIcon className="size-3.5" weight="fill" />
          {acc.risk_tier === 'atRisk' ? 'Margin is getting thin: add USDC or shrink a position on Phoenix' : 'Phoenix can close these positions now: add USDC margin on Phoenix'}
        </div>
      )}
      <ul className="divide-y divide-[#232323]">
        {acc.positions.map((p) => (
          <PositionLine key={`${p.symbol}-${p.isolated ? 'i' : 'c'}-${p.entry_price}`} p={p} />
        ))}
      </ul>
    </div>
  )
}
