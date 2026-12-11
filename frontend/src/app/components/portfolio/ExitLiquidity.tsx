// Exit liquidity card (Portfolio tab): for each position held in a Solana wallet, what selling all of it costs now,
// how much pool liquidity and volume it trades against, how long an orderly exit takes, and each xStock's gap to its
// share. Pools and volume: CoinGecko on-chain API; cost: a live Jupiter quote (else a CoinGecko pool estimate).
import { useEffect, useState, type ReactNode } from 'react'
import { ArrowSquareOutIcon } from '@phosphor-icons/react'
import { liquidityApi } from '@/lib/api'
import { compactUsd, pct, usdAmount } from '@/lib/format'
import type { LiquidityLevel, LiquidityResponse, LiquidityRow } from '@/lib/liquidity'
import type { Portfolio as P } from '@/lib/types'
import { cn } from '@/lib/utils'
import { AssetLogo } from '../v2/AssetLogo'
import { Skeleton, SkeletonText } from '../v2/Skeleton'
import { Card, Eyebrow, useMd } from './parts'

const LEVEL: Record<LiquidityLevel, { label: string; cls: string }> = {
  deep: { label: 'Deep', cls: 'bg-up/12 text-up' },
  ok: { label: 'OK', cls: 'bg-white/[0.06] text-[#D6D1C9]' },
  thin: { label: 'Thin', cls: 'bg-gold/15 text-gold-light' },
  illiquid: { label: 'Illiquid', cls: 'bg-down/12 text-down' },
  unknown: { label: 'No data', cls: 'bg-white/[0.04] text-text-dim' },
}

/** "under 0.1%" below a tenth of a percent, else one decimal. */
function costLabel(r: LiquidityRow): string {
  if (r.exit_cost_pct == null) return '—'
  return r.exit_cost_pct < 0.001 ? '<0.1%' : pct(r.exit_cost_pct, { digits: r.exit_cost_pct < 0.1 ? 1 : 0 })
}

function daysLabel(d: number | null | undefined): string {
  if (d == null) return '—'
  if (d < 1 / 24) return '<1 hour'
  if (d < 1) return `${Math.max(1, Math.round(d * 24))} hours`
  return `${d.toFixed(d < 10 ? 1 : 0)} days`
}

export function CoinGeckoCredit({ className }: { className?: string }) {
  return (
    <a
      href="https://www.coingecko.com/en/api"
      target="_blank"
      rel="noreferrer"
      className={cn('inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.06em] text-text-dim uppercase transition-colors hover:text-text-light', className)}
    >
      Data by CoinGecko API
      <ArrowSquareOutIcon className="size-3" />
    </a>
  )
}

function LevelChip({ level }: { level: LiquidityLevel }) {
  const l = LEVEL[level]
  return <span className={cn('rounded px-1.5 py-0.5 font-mono text-[10.5px] tracking-[0.04em] uppercase', l.cls)}>{l.label}</span>
}

function Premium({ r }: { r: LiquidityRow }) {
  if (r.premium_pct == null || !r.reference_symbol) return null
  const off = Math.abs(r.premium_pct) >= 0.02
  return (
    <span className={cn('font-mono text-[11px]', off ? 'text-gold-light' : 'text-text-dim')} title={`On-chain price vs ${r.reference_symbol}'s last price`}>
      {pct(r.premium_pct, { sign: true, digits: 1 })} vs {r.reference_symbol}
    </span>
  )
}

function Pools({ r }: { r: LiquidityRow }) {
  if (!r.pools.length) return null
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11.5px] text-text-dim">
      {r.pools.map((p) => (
        <a key={p.url} href={p.url} target="_blank" rel="noreferrer" className="transition-colors hover:text-text-light">
          {p.name} · {p.dex.replace(/-/g, ' ')} · {compactUsd(p.liquidity_usd)}
        </a>
      ))}
    </div>
  )
}

/** `holdingsKey` changes when the portfolio does (refetch); the backend caches pools 5 min and quotes 20 s. */
export function ExitLiquidity({ p, holdingsKey }: { p: P; holdingsKey: string | null }) {
  const [data, setData] = useState<LiquidityResponse | null>(null)
  const [failed, setFailed] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const md = useMd()

  useEffect(() => {
    let live = true
    liquidityApi
      .get()
      .then((d) => {
        if (!live) return
        setData(d)
        setFailed(false)
      })
      .catch(() => live && setFailed(true))
    return () => {
      live = false
    }
  }, [holdingsKey])

  const logo = (id: string) => p.holdings.find((h) => h.id === id)
  // nothing held in a Solana wallet (or the read failed with nothing to show): no card
  if ((failed && !data) || (data && data.available && !data.rows.length)) return null

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex flex-col gap-1.5">
          <Eyebrow>Exit liquidity · on Solana</Eyebrow>
          <h2 className="font-display text-[22px] leading-none text-text-light">Can you get out?</h2>
        </div>
        <CoinGeckoCredit className="ml-auto" />
      </div>

      {!data ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-4 w-2/3" />
          <SkeletonText lines={3} />
        </div>
      ) : (
        <>
          <p className="text-[14px] text-[#D6D1C9]">{data.headline}</p>
          {data.rows.length > 0 &&
            (md ? (
              <table className="w-full table-fixed border-collapse text-left">
                <colgroup>
                  <col className="w-[24%]" />
                  <col className="w-[12%]" />
                  <col className="w-[15%]" />
                  <col className="w-[14%]" />
                  <col className="w-[13%]" />
                  <col className="w-[11%]" />
                  <col />
                </colgroup>
                <thead>
                  <tr className="border-b border-[#2A2724] font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
                    <th className="pb-2.5 font-normal">Asset</th>
                    <th className="pb-2.5 text-right font-normal">Value</th>
                    <th className="pb-2.5 text-right font-normal" title="Price impact of selling the whole position now">
                      Cost to sell all
                    </th>
                    <th className="pb-2.5 text-right font-normal" title="Reserves of the pools pairing it with USDC, USDT or SOL">
                      Pool liquidity
                    </th>
                    <th className="pb-2.5 text-right font-normal">24h volume</th>
                    <th className="pb-2.5 text-right font-normal" title="Selling at 10% of a day's volume">
                      Orderly exit
                    </th>
                    <th className="pb-2.5 pl-4 font-normal">Depth</th>
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((r) => {
                    const h = logo(r.holding_id)
                    const expanded = open === r.holding_id
                    return (
                      <FragmentRow key={r.holding_id} expanded={expanded} onToggle={() => setOpen(expanded ? null : r.holding_id)} r={r}>
                        <td className="py-2.5 pr-3">
                          <div className="flex items-center gap-3">
                            <AssetLogo symbol={r.symbol} logoUrl={h?.logo_url} assetClass={h?.asset_class} size={28} />
                            <div className="min-w-0">
                              <div className="truncate text-[13.5px] font-semibold text-text-light">{r.symbol}</div>
                              <div className="truncate text-[12px] text-text-dim">
                                <Premium r={r} />
                                {r.premium_pct == null && r.name}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td className="py-2.5 text-right font-mono text-[12.5px] text-text-light tabular">{usdAmount(r.value_usd)}</td>
                        <td className="py-2.5 text-right font-mono text-[12.5px] tabular">
                          <span className={cn(r.level === 'thin' ? 'text-gold-light' : r.level === 'illiquid' ? 'text-down' : 'text-[#D6D1C9]')}>{costLabel(r)}</span>
                          <span className="block text-[10.5px] text-text-dim" title={r.exit_cost_source === 'jupiter' ? 'Live Jupiter quote' : 'Estimated from CoinGecko pool reserves'}>
                            {r.exit_cost_source === 'jupiter' ? 'Jupiter quote' : r.exit_cost_source === 'coingecko' ? 'pool estimate' : ''}
                          </span>
                        </td>
                        <td className="py-2.5 text-right font-mono text-[12.5px] text-[#D6D1C9] tabular">{r.liquidity_usd != null ? compactUsd(r.liquidity_usd) : '—'}</td>
                        <td className="py-2.5 text-right font-mono text-[12.5px] text-[#D6D1C9] tabular">{r.volume_24h_usd != null ? compactUsd(r.volume_24h_usd) : '—'}</td>
                        <td className="py-2.5 text-right font-mono text-[12.5px] text-text-dim tabular">{daysLabel(r.days_to_exit)}</td>
                        <td className="py-2.5 pl-4">
                          <LevelChip level={r.level} />
                        </td>
                      </FragmentRow>
                    )
                  })}
                </tbody>
              </table>
            ) : (
              <ul className="flex flex-col">
                {data.rows.map((r) => {
                  const h = logo(r.holding_id)
                  return (
                    <li key={r.holding_id} className="flex flex-col gap-1.5 border-b border-[#211F1D] py-3 last:border-0">
                      <div className="flex items-center gap-3">
                        <AssetLogo symbol={r.symbol} logoUrl={h?.logo_url} assetClass={h?.asset_class} size={28} />
                        <div className="min-w-0 flex-1">
                          <div className="text-[13.5px] font-semibold text-text-light">{r.symbol}</div>
                          <div className="font-mono text-[11.5px] text-text-dim">
                            {usdAmount(r.value_usd)} · sell all {costLabel(r)}
                          </div>
                        </div>
                        <LevelChip level={r.level} />
                      </div>
                      <p className="text-[12px] text-text-dim">{r.note}</p>
                    </li>
                  )
                })}
              </ul>
            ))}
          <p className="text-[11.5px] leading-relaxed text-[#5E5A54]">{data.method}</p>
        </>
      )}
    </Card>
  )
}

/** A table row that opens a detail row underneath (the plain-English note and the pools, linked to GeckoTerminal). */
function FragmentRow({ r, expanded, onToggle, children }: { r: LiquidityRow; expanded: boolean; onToggle: () => void; children: ReactNode }) {
  return (
    <>
      <tr onClick={onToggle} className={cn('cursor-pointer border-b border-[#211F1D] transition-colors hover:bg-white/[0.02]', expanded && 'border-transparent')} aria-expanded={expanded}>
        {children}
      </tr>
      {expanded && (
        <tr className="border-b border-[#211F1D]">
          <td colSpan={7} className="pt-0 pb-3 pl-[40px]">
            <div className="flex flex-col gap-1.5">
              <p className="text-[12.5px] text-[#D6D1C9]">{r.note}</p>
              {r.max_clean_sale_usd != null && (
                <p className="text-[12px] text-text-dim">
                  Largest sale under 1% impact: <span className="font-mono text-[#D6D1C9]">{compactUsd(r.max_clean_sale_usd)}</span>
                  {r.coingecko_url && (
                    <>
                      {' · '}
                      <a href={r.coingecko_url} target="_blank" rel="noreferrer" className="hover:text-text-light">
                        {r.symbol} on CoinGecko
                      </a>
                    </>
                  )}
                </p>
              )}
              <Pools r={r} />
            </div>
          </td>
        </tr>
      )}
    </>
  )
}

export default ExitLiquidity
