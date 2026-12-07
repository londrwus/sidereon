// "Best mix for gain" (Future, under the year's futures): the weights of the ordinary holdings with the most expected
// gain over a year at a bad case no worse than today's, as now -> after bars, a short ranked list of trades and the
// year before/after.
// GET /api/risk/best-mix (backend/app/services/best_mix.py). Informational: Sidereon never trades.
import { useEffect, useState } from 'react'
import { InfoIcon } from '@phosphor-icons/react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { getBestMix } from '@/lib/api'
import { compactUsd } from '@/lib/format'
import type { BestMix, BestMixHolding, BestMixMetrics } from '@/lib/types'
import { cn } from '@/lib/utils'
import { GrowBar, iVar } from '../../motion'
import { Card, CardTitle, Label, Skel } from '../RiskKit'
import { AssetLogo } from '../v2/AssetLogo'

const pct0 = (v: number) => (Math.abs(v) < 0.095 && v !== 0 ? `${(v * 100).toFixed(1)}%` : `${Math.round(v * 100)}%`)
const signed = (v: number) => (v > 0 ? '+' : '') + compactUsd(v)

function MixRow({ h, scale, i }: { h: BestMixHolding; scale: number; i: number }) {
  const moved = Math.abs(h.target_weight - h.current_weight) >= 0.0005
  const up = h.target_weight > h.current_weight
  return (
    <div className={cn('m-enter grid grid-cols-[22px_minmax(0,64px)_minmax(0,1fr)_92px] items-center gap-3', h.fixed && 'opacity-55')} style={iVar(i)}>
      <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={22} />
      <span className="truncate font-mono text-[12px] text-[#D8D4CC]" title={h.name}>
        {h.symbol}
      </span>
      <div className="space-y-[3px]">
        <div className="h-[3px] overflow-hidden rounded-full bg-[#24221F]">
          <GrowBar i={i} value={h.current_weight / scale} className="h-full w-full rounded-full bg-[#6B6862]" />
        </div>
        <div className="h-[3px] overflow-hidden rounded-full bg-[#24221F]">
          <GrowBar i={i} delay={160} value={h.target_weight / scale} className={cn('h-full w-full rounded-full', moved ? (up ? 'bg-[#E3C79A]' : 'bg-[#D9775C]') : 'bg-[#8C8880]')} />
        </div>
      </div>
      <span className="tabular text-right font-mono text-[11.5px]">
        {h.fixed ? (
          <span className="text-[#6B6862]" title={h.fixed_reason ?? undefined}>
            {pct0(h.current_weight)} · KEPT
          </span>
        ) : moved ? (
          <>
            <span className="text-[#8C8880]">{pct0(h.current_weight)}</span>
            <span className="text-[#6B6862]"> → </span>
            <span className={up ? 'text-gold-light' : 'text-[#E59A80]'}>{pct0(h.target_weight)}</span>
          </>
        ) : (
          <span className="text-[#8C8880]">{pct0(h.current_weight)}</span>
        )}
      </span>
    </div>
  )
}

function Delta({ label, a, b, fmt, goodWhenUp }: { label: string; a: number; b: number; fmt: (v: number) => string; goodWhenUp: boolean }) {
  const moved = fmt(a) !== fmt(b)
  const better = goodWhenUp ? b > a : b < a
  return (
    <div className="min-w-0 space-y-1.5">
      <Label className="truncate">{label}</Label>
      <div className="flex flex-wrap items-baseline gap-x-2 font-mono text-[13.5px] tabular">
        <span className={moved ? 'text-[#8C8880]' : 'text-text-light'}>{fmt(a)}</span>
        {moved && (
          <>
            <span className="text-[#6B6862]">→</span>
            <span className={better ? 'text-up' : 'text-down'}>{fmt(b)}</span>
          </>
        )}
      </div>
    </div>
  )
}

function Year({ before, after }: { before: BestMixMetrics; after: BestMixMetrics }) {
  return (
    <div className="grid grid-cols-2 gap-x-4 gap-y-4 border-t border-[#24221F] pt-4 sm:grid-cols-3">
      <Delta label="Expected" a={before.expected_usd} b={after.expected_usd} fmt={signed} goodWhenUp />
      <Delta label="Good case · 1 in 20" a={before.good_case_usd} b={after.good_case_usd} fmt={signed} goodWhenUp />
      <Delta label="Bad case · 1 in 20" a={before.bad_case_usd} b={after.bad_case_usd} fmt={signed} goodWhenUp />
      {before.worst_avg_usd != null && after.worst_avg_usd != null && (
        <Delta label="Worst 5% · average" a={before.worst_avg_usd} b={after.worst_avg_usd} fmt={signed} goodWhenUp />
      )}
      <Delta label="Chance of a losing year" a={before.prob_loss} b={after.prob_loss} fmt={(v) => `${Math.round(v * 100)}%`} goodWhenUp={false} />
    </div>
  )
}

function Loading() {
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="space-y-3">
        {[0, 1, 2, 3, 4].map((i) => (
          <Skel key={i} className="h-6" />
        ))}
      </div>
      <div className="space-y-3">
        {[0, 1, 2].map((i) => (
          <Skel key={i} className="h-12" />
        ))}
      </div>
    </div>
  )
}

type MixState = { key: string; mix: BestMix | null; failed: boolean }
// Last answer per portfolio, so revisiting Future or Portfolio shows it at once without a new request.
let lastMix: MixState | null = null
let inFlight: { key: string; promise: Promise<BestMix> } | null = null

export function BestMixCard({ portfolioKey }: { portfolioKey: string | null }) {
  const [state, setState] = useState<MixState | null>(() => (lastMix && lastMix.key === portfolioKey ? lastMix : null))
  useEffect(() => {
    if (!portfolioKey) return
    if (lastMix && lastMix.key === portfolioKey) return
    let alive = true
    const keep = (s: MixState) => {
      if (!s.failed) lastMix = s
      if (alive) setState(s)
    }
    if (inFlight?.key !== portfolioKey) inFlight = { key: portfolioKey, promise: getBestMix() }
    const req = inFlight
    req.promise
      .finally(() => {
        if (inFlight === req) inFlight = null
      })
      .then((mix) => keep({ key: portfolioKey, mix, failed: false }))
      .catch(() => keep({ key: portfolioKey, mix: null, failed: true }))
    return () => {
      alive = false
    }
  }, [portfolioKey])
  const current = state && state.key === portfolioKey ? state : lastMix && lastMix.key === portfolioKey ? lastMix : null
  const mix = current?.mix ?? null
  if (current?.failed || mix?.status === 'none') return null

  const rows = mix?.holdings ?? []
  const scale = Math.max(0.01, ...rows.flatMap((h) => [h.current_weight, h.target_weight]))
  const ok = mix?.status === 'ok'
  return (
    <Card className="flex flex-col gap-5 p-5 sm:p-6" data-testid="best-mix">
      <CardTitle
        title="Best mix for gain"
        sub={mix ? mix.headline : 'Looking for more expected gain at the same bad case…'}
        right={
          mix && (
            <Tooltip>
              <TooltipTrigger asChild>
                <button className="hidden shrink-0 items-center gap-1.5 pt-2 font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase transition-colors hover:text-text-light sm:inline-flex">
                  1 year · same bad case <InfoIcon className="size-3.5" />
                </button>
              </TooltipTrigger>
              <TooltipContent className="max-w-[320px] text-[12px] leading-snug">{mix.method}</TooltipContent>
            </Tooltip>
          )
        }
      />

      {!mix ? (
        <Loading />
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-8">
          <div className="flex flex-col gap-3">
            <div className="flex items-center justify-between gap-3">
              <Label>Share of your money</Label>
              <span className="flex items-center gap-3 font-mono text-[9.5px] tracking-[0.08em] text-[#6B6862]">
                <span className="flex items-center gap-1.5">
                  <span className="h-[3px] w-3 rounded-full bg-[#6B6862]" /> NOW
                </span>
                {ok && (
                  <span className="flex items-center gap-1.5">
                    <span className="h-[3px] w-3 rounded-full bg-[#E3C79A]" /> AFTER
                  </span>
                )}
              </span>
            </div>
            <div className="flex flex-col gap-2.5">
              {rows.map((h, i) => (
                <MixRow key={`${h.symbol}-${i}`} h={ok ? h : { ...h, target_weight: h.current_weight }} scale={scale} i={i} />
              ))}
            </div>
          </div>

          <div className="flex min-w-0 flex-col gap-4">
            {ok ? (
              <>
                <Label>The trades · in order</Label>
                <ol className="flex flex-col gap-3">
                  {mix.steps.map((s, i) => (
                    <li key={`${s.sell}-${s.buy}`} className="m-enter grid grid-cols-[22px_minmax(0,1fr)_auto] gap-3" style={iVar(i, { ['--m-delay' as string]: '120ms' })}>
                      <span className="grid size-[22px] place-items-center rounded-full border border-[#3A3632] font-mono text-[10.5px] text-[#A9A49B]">{s.rank}</span>
                      <div className="min-w-0 space-y-1">
                        <div className="text-[14px] text-text-light">
                          Sell <span className="font-mono tabular">{compactUsd(s.usd)}</span> {s.sell} <span className="text-[#6B6862]">→</span> buy {s.buy}
                        </div>
                        <p className="text-[12.5px] leading-snug text-[#8C8880]">{s.why}</p>
                      </div>
                      <div className="text-right">
                        <div className={cn('tabular font-mono text-[13px]', s.gain_usd >= 0 ? 'text-up' : 'text-[#8C8880]')}>{signed(s.gain_usd)}</div>
                        <div className="font-mono text-[9px] tracking-[0.08em] text-[#6B6862]">{s.gain_usd >= 0 ? 'A YEAR' : 'FREES ROOM'}</div>
                      </div>
                    </li>
                  ))}
                </ol>
                {mix.before && mix.after && <Year before={mix.before} after={mix.after} />}
              </>
            ) : (
              <div className="flex flex-col gap-3 rounded-[12px] border border-[#24221F] bg-[#141312] p-4">
                <p className="text-[14px] leading-snug text-[#D8D4CC]">{mix.explanation}</p>
                {mix.before && (
                  <p className="font-mono text-[11.5px] text-[#8C8880]">
                    Your year as it is: expected {signed(mix.before.expected_usd)} · bad case {signed(mix.before.bad_case_usd)} · {Math.round(mix.before.prob_loss * 100)}% chance of a losing year
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {mix && ok && (
        <div className="space-y-1.5 border-t border-[#24221F] pt-4 text-[12.5px] leading-snug text-[#8C8880]">
          <p>{mix.explanation}</p>
          {mix.turnover_note && <p>{mix.turnover_note}</p>}
          {mix.notes.map((n) => (
            <p key={n}>{n}</p>
          ))}
        </div>
      )}
      {mix && (
        <div className="font-mono text-[10px] tracking-[0.08em] text-[#5E5B56]">ONE OPTION · ESTIMATES, NOT ADVICE · SIDEREON NEVER TRADES</div>
      )}
    </Card>
  )
}

export default BestMixCard
