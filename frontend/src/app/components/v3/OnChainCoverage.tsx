// On-chain coverage (Protect, top): what the user's real Solana positions already protect. "2 of 3 top risks
// protected", one segment per top risk, the bad case before / after counting those positions, then one row per risk
// (covered dollars of the loss, or a Protect button that opens the protection ticket). Data: GET /api/coverage.
import { useEffect } from 'react'
import { ArrowClockwiseIcon, ArrowRightIcon, CheckCircleIcon } from '@phosphor-icons/react'
import { usdAmount, shortAddress } from '@/lib/format'
import type { CoverageResponse, CoveredRisk, ProtectionPosition } from '@/lib/coverage'
import { useWallet } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { GrowBar, iVar, Reveal } from '../../motion'
import { Card, Label, Skel, Spinner, Tween } from '../RiskKit'
import { useConnectWallet } from '../WalletButton'
import { venueLogo } from '../v2/AssetLogo'
import { MarketThumb } from '../v2/MarketThumb'
import { useCoverage } from '../../store/coverage'
import { useUi } from '../../store/ui'

const money = (v: number) => usdAmount(v)
const VENUE_NAME = { jupiter: 'Jupiter', phoenix: 'Phoenix' } as const

function SolanaMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 397.7 311.7" className={className} aria-hidden>
      <defs>
        <linearGradient id="oc-sol" gradientUnits="userSpaceOnUse" x1="0" y1="311.7" x2="397.7" y2="0">
          <stop offset="0" stopColor="#9945FF" />
          <stop offset="1" stopColor="#14F195" />
        </linearGradient>
      </defs>
      <g fill="url(#oc-sol)">
        <path d="M64.6 237.9c2.4-2.4 5.7-3.8 9.2-3.8h317.4c5.8 0 8.7 7 4.6 11.1l-62.7 62.7c-2.4 2.4-5.7 3.8-9.2 3.8H6.5c-5.8 0-8.7-7-4.6-11.1l62.7-62.7z" />
        <path d="M64.6 3.8C67.1 1.4 70.4 0 73.8 0h317.4c5.8 0 8.7 7 4.6 11.1l-62.7 62.7c-2.4 2.4-5.7 3.8-9.2 3.8H6.5c-5.8 0-8.7-7-4.6-11.1L64.6 3.8z" />
        <path d="M333.1 120.1c-2.4-2.4-5.7-3.8-9.2-3.8H6.5c-5.8 0-8.7 7-4.6 11.1l62.7 62.7c2.4 2.4 5.7 3.8 9.2 3.8h317.4c5.8 0 8.7-7 4.6-11.1l-62.7-62.7z" />
      </g>
    </svg>
  )
}

function Header({ data, refreshing, onRefresh }: { data: CoverageResponse | null; refreshing: boolean; onRefresh?: () => void }) {
  const wallets = data?.wallets ?? []
  return (
    <div className="flex items-center justify-between gap-3">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-black ring-1 ring-white/10">
          <SolanaMark className="h-[11px] w-auto" />
        </span>
        <Label className="truncate text-gold">Protected on Solana</Label>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {(['jupiter', 'phoenix'] as const).map((v) => (
          <img key={v} src={venueLogo(v) ?? ''} alt={VENUE_NAME[v]} title={VENUE_NAME[v]} width={18} height={18} className="size-[18px] rounded-full" />
        ))}
        {wallets[0] && <span className="ml-1 hidden font-mono text-[11px] text-[#8C8880] sm:inline">{shortAddress(wallets[0], 4)}</span>}
        {onRefresh && (
          <button onClick={onRefresh} aria-label="Read positions again" className="flex size-7 items-center justify-center rounded-full text-[#8C8880] hover:text-text-light">
            {refreshing ? <Spinner size={12} /> : <ArrowClockwiseIcon className="size-3.5" />}
          </button>
        )}
      </div>
    </div>
  )
}

function Segments({ risks }: { risks: CoveredRisk[] }) {
  return (
    <div className="flex gap-1.5" aria-hidden>
      {risks.map((r, i) => (
        <div key={r.market_id} className="relative h-2 flex-1 overflow-hidden rounded-full bg-[#24221F]">
          <GrowBar value={r.share} i={i} className={cn('absolute inset-0 rounded-full', r.status === 'protected' ? 'bg-[#E3C79A]' : 'bg-[#8A6A44]')} />
        </div>
      ))}
    </div>
  )
}

function RiskRow({ r, i }: { r: CoveredRisk; i: number }) {
  const openHedge = useUi((s) => s.openHedge)
  const done = r.status === 'protected'
  return (
    <div className="m-enter grid grid-cols-[36px_minmax(0,1fr)_auto] items-center gap-3 py-3" style={iVar(i)}>
      <MarketThumb market={{ id: r.market_id, image: r.image, category: r.category ?? 'other', question: r.question }} size={36} />
      <div className="min-w-0">
        <div className="truncate text-[13.5px] text-text-light">{r.title}</div>
        <div className="mt-1.5 flex items-center gap-2.5">
          <div className="relative h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-[#24221F] sm:w-32">
            <GrowBar value={r.share} i={i} className={cn('absolute inset-0 rounded-full', done ? 'bg-[#E3C79A]' : 'bg-[#8A6A44]')} />
          </div>
          <span className="truncate font-mono text-[11px] text-[#8C8880]">
            {r.covered_usd > 0 ? `${usdAmount(r.covered_usd)} of ${usdAmount(r.loss_usd)}` : `${usdAmount(r.loss_usd)} at risk`}
          </span>
          {r.venues.map((v) => (
            <img key={v} src={venueLogo(v) ?? ''} alt={VENUE_NAME[v]} title={`Via ${VENUE_NAME[v]}`} width={14} height={14} className="size-3.5 rounded-full" />
          ))}
        </div>
      </div>
      {done ? (
        <span className="flex items-center gap-1.5 text-[12.5px] text-gold-light">
          <CheckCircleIcon weight="fill" className="size-4" /> Protected
        </span>
      ) : (
        <button className="btn btn-sm btn-secondary-dark" onClick={() => openHedge(r.market_id)}>
          {r.status === 'partial' ? 'Top up' : 'Protect'}
        </button>
      )}
    </div>
  )
}

function PositionChip({ p }: { p: ProtectionPosition }) {
  return (
    <span className={cn('flex max-w-[260px] items-center gap-2 rounded-full border border-[#2A2724] py-1 pr-3 pl-1', !p.covers.length && 'opacity-60')}>
      <img src={venueLogo(p.venue) ?? ''} alt="" width={20} height={20} className="size-5 rounded-full" />
      <span className="truncate text-[12px] text-text-light">{p.venue === 'jupiter' ? `${p.side.toUpperCase()} · ${p.label}` : p.label}</span>
      <span className="shrink-0 font-mono text-[11px] text-[#8C8880]">{usdAmount(p.value_usd)}</span>
    </span>
  )
}

function Body({ data }: { data: CoverageResponse }) {
  const top = data.risks.filter((r) => r.top)
  const extra = data.risks.filter((r) => !r.top)
  const before = data.bad_case_before_usd
  const after = data.bad_case_after_usd
  const linked = data.positions.filter((p) => p.covers.length)
  // positions can add risk too (a leveraged perp): then the bad case gets worse, and the card says so
  const worse = before != null && after != null && after < before - 0.005 * Math.abs(before)
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] sm:gap-8">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2.5 font-display leading-none text-text-light">
            <span className="text-[44px] text-gold-light">{data.protected_count}</span>
            <span className="text-[22px] text-[#8C8880]">of {data.top_count}</span>
          </div>
          <Label className="mt-2">Top risks protected</Label>
          {top.length > 0 && (
            <div className="mt-3">
              <Segments risks={top} />
            </div>
          )}
        </div>
        <div className="min-w-0">
          {before != null && after != null ? (
            <>
              <div className="flex items-baseline gap-2.5 font-display text-[30px] leading-none whitespace-nowrap">
                <Tween className="text-down" value={before} format={money} duration={0.5} memoryKey="oc-bad-before" />
                <ArrowRightIcon className="size-5 self-center text-gold-light/80" />
                <Tween className={worse ? 'text-down' : 'text-gold-light'} value={after} format={money} duration={0.5} delay={0.06} memoryKey="oc-bad-after" />
              </div>
              <Label className="mt-2">{worse ? 'Bad case · your positions add risk' : 'Bad case with your positions'}</Label>
            </>
          ) : (
            <>
              <div className="font-display text-[30px] leading-none text-text-light">{usdAmount(data.at_risk_usd)}</div>
              <Label className="mt-2">{data.positions.length ? 'Not covered by your positions' : 'Open · nothing on-chain yet'}</Label>
            </>
          )}
        </div>
      </div>

      {data.risks.length > 0 && (
        <div className="divide-y divide-[#24221F] border-t border-[#24221F]">
          {[...top, ...extra].map((r, i) => (
            <RiskRow key={r.market_id} r={r} i={i} />
          ))}
        </div>
      )}

      {data.positions.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          {linked.slice(0, 4).map((p) => (
            <PositionChip key={`${p.venue}:${p.venue_market_id}:${p.side}`} p={p} />
          ))}
          {data.other_positions > 0 && (
            <Label className="pl-1">
              +{data.other_positions} not tied to your holdings
            </Label>
          )}
        </div>
      )}
    </div>
  )
}

export function OnChainCoverage() {
  const { publicKey } = useWallet()
  const wallet = publicKey?.toBase58() ?? null
  const data = useCoverage((s) => s.data)
  const status = useCoverage((s) => s.status)
  const load = useCoverage((s) => s.load)
  const connectWallet = useConnectWallet()

  useEffect(() => {
    void load(wallet)
  }, [wallet, load])

  const noWallet = data?.state === 'no_wallet'
  const ready = !!data || status === 'error'
  return (
    <Card className="flex flex-col gap-5 px-5 py-5 sm:px-7 sm:py-6">
      <Header data={data} refreshing={status === 'loading' && !!data} onRefresh={data && !noWallet ? () => void load(wallet, true) : undefined} />
      <Reveal ready={ready} skeleton={<Skel className="h-[120px]" />}>
        {status === 'error' && !data ? (
          <p className="text-[13px] text-[#8C8880]">Could not read your Solana positions right now.</p>
        ) : noWallet || !data ? (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="font-display text-[22px] leading-tight text-text-light">See what’s already protected</div>
              <Label className="mt-1.5">Reads your Jupiter and Phoenix positions</Label>
            </div>
            <button className="btn btn-md btn-secondary-dark" onClick={connectWallet}>
              Connect wallet
            </button>
          </div>
        ) : data.state === 'no_portfolio' ? (
          <p className="text-[13px] text-[#8C8880]">{data.headline}</p>
        ) : (
          <Body data={data} />
        )}
      </Reveal>
    </Card>
  )
}
