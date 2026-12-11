// Holdings table (moved from Today; shared by Today and the Portfolio tab): tabs per asset group, price, 24h move
// with a day bar, value with P&L, weight and the event that moves each holding. Rows link to their market.
import { useId, useMemo, useState, type CSSProperties } from 'react'
import { useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import { CaretDownIcon } from '@phosphor-icons/react'
import { pct, prob, usd, usdAmount } from '@/lib/format'
import type { Holding, Portfolio as P } from '@/lib/types'
import { cn } from '@/lib/utils'
import { betLine, equityOf, holdingRisks, isPerp, perpLine, pnlShare, shortQuestion, userMove } from '../../derive'
import { EmptyState } from '../kit'
import { groupOf, type AllocKey } from '../v2/alloc'
import { AssetLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'
import { Skeleton } from '../v2/Skeleton'
import { isSolanaStock, OnSolanaChip } from '../v2/OnSolanaChip'
import { useRisk } from '../../store/risk'
import { explorePath, useUi } from '../../store/ui'
import { DUR, EASE, iVar, useFirstVisit } from '../../motion'
import { CoinGeckoCredit } from './ExitLiquidity'
import { Card, FlashNum, Signed, useMd } from './parts'

/** change_24h_pct is in percent (1.66 = +1.66%). */
const chg = (h: Holding) => (h.change_24h_pct ?? 0) / 100

/** "−$2.34 · −42%": gain or loss since the user got in (bets: vs cost; perps: vs the collateral put in). */
function pnlLabel(h: Holding): string | null {
  if (h.pnl_usd == null) return null
  const share = pnlShare(h)
  return usdAmount(h.pnl_usd, { sign: true }) + (share != null ? ` · ${pct(share, { sign: true, digits: 0 })}` : '')
}

/** The 24h cell's hover: for a short, say why a rising price shows red. */
function moveTitle(h: Holding): string | undefined {
  if (!isPerp(h) || h.quantity >= 0 || h.change_24h_pct == null) return undefined
  return `Price ${pct(chg(h), { sign: true })} in 24h. You are short, so a rise costs you and a fall pays you.`
}

// ------------------------------------------------------------------------------------------------ holdings

type Tab = 'all' | AllocKey
const TAB_LABEL: Record<Tab, string> = { all: 'All', stocks: 'Stocks', crypto: 'Crypto', cash: 'Cash', prediction: 'Predictions', other: 'Other' }

/** Day move bar: a half-track that scales out from the centre tick (transform only; grows in with its row). */
function DayBar({ v, i, anim }: { v: number; i: number; anim: boolean }) {
  const f = Math.min(1, Math.abs(v) / 0.06)
  const style = iVar(i, {
    scale: `${f} 1`,
    transformOrigin: v >= 0 ? 'left center' : 'right center',
    ['--m-delay' as string]: '180ms',
    ...(anim ? null : { animation: 'none' }),
  } as CSSProperties)
  return (
    <div className="relative h-[3px] w-16 rounded-full bg-[#24221F]" aria-hidden>
      <span className="absolute top-[-2px] left-1/2 h-[7px] w-px bg-[#3A3835]" />
      <span className={cn('m-grow-x absolute top-0 h-full w-1/2 rounded-full', v >= 0 ? 'left-1/2 bg-up' : 'right-1/2 bg-down')} style={style} />
    </div>
  )
}

function priceLabel(h: Holding) {
  if (h.asset_class === 'prediction') return `${Math.round(h.price_usd * 100)}¢`
  if (h.price_usd < 0.01) return `$${h.price_usd.toPrecision(2)}`
  return usd(h.price_usd, { cents: h.price_usd < 1000 })
}

/** `showAll`: open with every row listed (Portfolio tab); Today starts with the biggest 8 (5 on phones). */
export function Holdings({ p, showAll = false, className }: { p: P; showAll?: boolean; className?: string }) {
  const events = useRisk((s) => s.events)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const persona = useUi((s) => s.persona)
  const navigate = useNavigate()
  const md = useMd()
  const risks = useMemo(() => holdingRisks(p.holdings, events), [p.holdings, events])
  const counts = useMemo(() => {
    const c: Partial<Record<Tab, number>> = { all: p.holdings.length }
    for (const h of p.holdings) c[groupOf(h.asset_class)] = (c[groupOf(h.asset_class)] ?? 0) + 1
    return c
  }, [p.holdings])
  const tabs = (['all', 'stocks', 'crypto', 'cash', 'prediction', 'other'] as Tab[]).filter((t) => counts[t])
  const [tab, setTab] = useState<Tab>(persona === 'predictions' && counts.prediction ? 'prediction' : 'all')
  const [all, setAll] = useState(showAll)
  const pill = useId()
  // Rows stagger in on the first visit (after the card's own rise) and when the user picks a tab (the list is keyed
  // by tab, so it remounts). A background refresh keeps the same keys: nothing replays.
  const first = useFirstVisit('home-holdings')
  const [rowMode, setRowMode] = useState<'enter' | 'tab' | null>(first ? 'enter' : null)
  const pick = (t: Tab) => {
    if (t === tab) return
    setTab(t)
    setRowMode('tab')
  }
  /** First 8 rows: staggered when rowMode is set. Rows past 8 ("Show all"): staggered from 0 as they appear. */
  const rowAnim = (i: number) => {
    const extra = i >= 8
    const on = extra || rowMode !== null
    return {
      className: on ? 'm-enter' : '',
      style: iVar(extra ? i - 8 : i, rowMode === 'enter' && !extra ? ({ ['--m-delay' as string]: '160ms' } as CSSProperties) : undefined),
      bar: on,
    }
  }
  const rows = p.holdings.filter((h) => tab === 'all' || groupOf(h.asset_class) === tab).sort((a, b) => equityOf(b) - equityOf(a))
  const shown = all ? rows : rows.slice(0, 8)
  const accountName = (id: string) => p.accounts.find((a) => a.id === id)?.label ?? ''

  const open = (h: Holding) => {
    if (h.market_id) navigate(explorePath(h.market_id))
    else {
      const top = risks.get(h.id)?.top
      if (top) navigate(explorePath(top.event.market.id))
    }
  }

  if (!p.holdings.length)
    return (
      <Card className="p-6">
        <EmptyState title="No holdings yet" body="Your accounts are connected but hold nothing we can price yet. Sync them, or add another." />
      </Card>
    )

  return (
    <Card className={cn('flex flex-col px-5 pt-5 pb-2', className)}>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <h2 className="font-display text-[22px] leading-none text-text-light">Holdings</h2>
        <span className="ml-auto font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase md:hidden">{p.holdings.length} assets</span>
        <div role="tablist" className="-mx-1 hidden gap-1 overflow-x-auto md:flex">
          {tabs.map((t) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              onClick={() => pick(t)}
              className={cn('relative h-7 rounded-md px-2 text-[13px] whitespace-nowrap transition-colors', tab === t ? 'text-text-light' : 'text-text-dim hover:text-text-light')}
            >
              {tab === t && <motion.span layoutId={`hold-tab${pill}`} className="absolute inset-0 rounded-md bg-[#232120]" transition={{ duration: DUR.ui, ease: EASE }} />}
              <span className="relative">
                {TAB_LABEL[t]} <span className="text-text-dim">{counts[t]}</span>
              </span>
            </button>
          ))}
        </div>
        <span className="ml-auto hidden text-[12px] text-text-dim sm:inline">Sorted by value</span>
      </div>

      {md ? (
        <div className="mt-4">
          <table className="w-full table-fixed border-collapse text-left">
            <colgroup>
              <col className="w-[27%]" />
              <col className="w-[10%]" />
              <col className="w-[8%]" />
              <col className="w-[8%]" />
              <col className="w-[11%]" />
              <col className="w-[7%]" />
              <col />
            </colgroup>
            <thead>
              <tr className="border-b border-[#2A2724] font-mono text-[10px] tracking-[0.08em] text-text-dim uppercase">
                <th className="pb-2.5 font-normal">Asset</th>
                <th className="pb-2.5 text-right font-normal">Price</th>
                <th className="pb-2.5 text-right font-normal">24h</th>
                <th className="pb-2.5 pl-4 font-normal">Day</th>
                <th className="pb-2.5 text-right font-normal">Value</th>
                <th className="pb-2.5 text-right font-normal">Weight</th>
                <th className="pb-2.5 pl-5 font-normal">Event that moves it</th>
              </tr>
            </thead>
            <tbody key={tab}>
              {shown.map((h, i) => {
                const r = risks.get(h.id)
                const ra = rowAnim(i)
                const pred = h.asset_class === 'prediction'
                const perp = isPerp(h)
                const eq = equityOf(h)
                const pnl = pnlLabel(h)
                const top = r?.top?.event.market
                const clickable = !!(h.market_id || top)
                return (
                  <tr
                    key={h.id}
                    onClick={() => clickable && open(h)}
                    style={ra.style}
                    className={cn('group border-b border-[#211F1D] transition-colors last:border-0', ra.className, clickable && 'cursor-pointer hover:bg-white/[0.02]')}
                  >
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-3">
                        <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={32} square={pred} />
                        <div className="min-w-0">
                          <div className="truncate text-[13.5px] font-semibold text-text-light" title={pred ? h.name : undefined}>
                            {pred ? (
                              <>
                                <span className={cn('mr-1.5 font-mono text-[11px]', h.symbol === 'NO' ? 'text-down' : 'text-up')}>{h.symbol}</span>
                                <span className="font-medium">{h.name}</span>
                              </>
                            ) : (
                              <>
                                {h.symbol}
                                {isSolanaStock(h) && <OnSolanaChip />}
                              </>
                            )}
                          </div>
                          <div className="truncate text-[12px] text-text-dim" title={pred || perp ? h.name : undefined}>
                            {pred ? betLine(h) : perp ? perpLine(h) : h.name} · {accountName(h.account_id)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px] text-[#D6D1C9] tabular">
                      <FlashNum value={h.price_usd}>{priceLabel(h)}</FlashNum>
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px]" title={moveTitle(h)}>
                      {h.change_24h_pct == null ? <span className="text-text-dim">—</span> : <Signed v={Math.round(userMove(h) * 1000)}>{pct(chg(h), { sign: true })}</Signed>}
                    </td>
                    <td className="py-2.5 pl-4">
                      <DayBar v={userMove(h)} i={i >= 8 ? i - 8 : i} anim={ra.bar} />
                    </td>
                    <td className="py-2.5 text-right font-mono text-[13px] text-text-light tabular">
                      <FlashNum value={eq}>{usdAmount(eq)}</FlashNum>
                      {pnl && (
                        <Signed v={h.pnl_usd ?? 0} className="block text-[11px]">
                          <span title={pred ? 'Gain or loss vs what you paid' : 'Gain or loss since you opened it'}>{pnl}</span>
                        </Signed>
                      )}
                    </td>
                    <td className="py-2.5 text-right font-mono text-[12.5px] text-text-dim tabular">{h.weight < 0.01 ? '<1%' : `${Math.round(h.weight * 100)}%`}</td>
                    <td className="py-2.5 pl-5">
                      {pred && h.market_id ? (
                        <span className="text-[12.5px] text-[#D6D1C9]">Your bet · resolves the market</span>
                      ) : top ? (
                        <span className="flex min-w-0 items-center gap-2 text-[12.5px] text-[#D6D1C9]">
                          <MarketThumb market={top} size={20} className="rounded" />
                          <span className="truncate group-hover:text-text-light" title={top.question}>
                            {shortQuestion(top.event_title || top.question, 40)}
                          </span>
                          <span className="shrink-0 font-mono text-text-dim">{prob(top.prob_yes)}</span>
                        </span>
                      ) : eventsStatus === 'loading' && !events.length ? (
                        <Skeleton className="h-3 w-36" />
                      ) : (
                        <span className="text-[12.5px] text-[#5E5A54]">No mapped events</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <ul key={tab} className="mt-3 flex flex-col">
          {rows.slice(0, all ? rows.length : 5).map((h, i) => (
            <li
              key={h.id}
              onClick={() => open(h)}
              style={iVar(i >= 5 ? i - 5 : i, rowMode === 'enter' && i < 5 ? ({ ['--m-delay' as string]: '160ms' } as CSSProperties) : undefined)}
              className={cn('m-press flex items-center gap-3 border-b border-[#211F1D] py-3 last:border-0', (i >= 5 || rowMode !== null) && 'm-enter')}
            >
              <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={32} square={h.asset_class === 'prediction'} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13.5px] font-semibold text-text-light">
                  {h.asset_class === 'prediction' ? h.name : h.symbol}
                  {isSolanaStock(h) && <OnSolanaChip />}
                </div>
                <div className="truncate text-[12px] text-text-dim">{h.asset_class === 'prediction' ? betLine(h) : isPerp(h) ? perpLine(h) : h.name}</div>
              </div>
              <div className="text-right">
                <FlashNum value={equityOf(h)} className="block font-mono text-[13px] text-text-light tabular">
                  {usdAmount(equityOf(h))}
                </FlashNum>
                {pnlLabel(h) ? (
                  <Signed v={h.pnl_usd ?? 0} className="font-mono text-[11.5px]">
                    {pnlLabel(h)}
                  </Signed>
                ) : (
                  <Signed v={Math.round(userMove(h) * 1000)} className="font-mono text-[11.5px]">
                    {h.change_24h_pct == null ? '—' : pct(chg(h), { sign: true })}
                  </Signed>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      {p.holdings.some((h) => h.asset_class === 'crypto' || h.asset_class === 'stablecoin' || h.source === 'solana') && (
        <div className="flex justify-end border-t border-[#211F1D] pt-2.5 pb-1.5" title="Crypto and Solana token prices">
          <CoinGeckoCredit />
        </div>
      )}

      {rows.length > 5 && (
        <button
          onClick={() => setAll((v) => !v)}
          className={cn(
            'items-center justify-center gap-1.5 border-t border-[#211F1D] py-3 text-[12.5px] text-text-dim transition-colors hover:text-text-light',
            rows.length > 8 ? 'flex' : 'flex md:hidden',
          )}
        >
          {all ? 'Show fewer' : `Show all ${rows.length}`}
          <CaretDownIcon className={cn('size-3.5 transition-transform duration-[240ms] ease-[cubic-bezier(0.16,1,0.3,1)]', all && 'rotate-180')} />
        </button>
      )}
    </Card>
  )
}

export default Holdings
