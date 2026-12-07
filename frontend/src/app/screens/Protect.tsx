// Protect (/app/protect, Pen App v3 / Protect hMuMX): "Pay a little now. Get paid if it happens." Overview (coverage
// gauge, bad case unprotected vs protected, pay / pays back / upside kept), protection options (v2 rows), the selected
// option's bars + one accent CTA, the 3-tile "how it works" strip; right column Autopilot, notifications, receipts.
// /app/protect/autopilot opens the Autopilot sheet over it.
import { memo, startTransition, useEffect, useMemo, useRef, useState } from 'react'
import { useMatch, useNavigate, useSearchParams } from 'react-router-dom'
import { AnimatePresence, motion, MotionConfig, useReducedMotion } from 'motion/react'
import { ArrowRightIcon, ArrowUpRightIcon, CheckCircleIcon, InfoIcon, MagnifyingGlassIcon, SlidersHorizontalIcon, StampIcon } from '@phosphor-icons/react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { num, pct, prob, shortAddress, usd, VENUE_LABEL } from '@/lib/format'
import { explorerTx } from '@/lib/solana-lite'
import type { EventRisk, HedgeQuote, Market } from '@/lib/types'
import { cn } from '@/lib/utils'
import { useExecuteHedge, type HedgeExecution } from '../components/HedgeTicket'
import { useNarrow } from '../components/kit'
import { Card, CardTitle, Label, NoPortfolio, Segmented, Skel, Spinner, stagger, Tween, usePortfolioGate } from '../components/RiskKit'
import { venueLogo } from '../components/v2/AssetLogo'
import { MarketThumb } from '../components/v2/MarketThumb'
import { AutopilotSheet } from '../components/v3/AutopilotSheet'
import { OnChainCoverage } from '../components/v3/OnChainCoverage'
import { CoverageGauge } from '../components/v3/CoverageGauge'
import { HowItWorks } from '../components/v3/HowItWorks'
import { NotificationList, useNotificationAction } from '../components/v3/Notifications'
import { SolflareAlertsRow } from '../components/SolflareAlerts'
import { ChatAlertsRow } from '../components/ChatAlerts'
import { outcomesFromQuote, ProtectionBars } from '../components/v3/ProtectionBars'
import { RuleRow } from '../components/v3/RuleRow'
import { quietClass, TierBadge, tierNote } from '../components/v3/Tier'
import { DUR, EASE, enterCls, GrowBar, iVar, Reveal, riseIn, SuccessBurst, useFirstVisit } from '../motion'
import { unreadCount, useAutopilot, usePlan } from '../store/plan'
import { coveredNow, downside, shortQuestion, useRisk } from '../store/risk'
import { useUi } from '../store/ui'
import { bestQuote, peekBestQuote } from './quotes'

type Coverage = 'auto' | 0.25 | 0.5 | 1
/** 'auto' = cost-aware size from the backend (no coverage sent) */
const cover = (c: Coverage) => (c === 'auto' ? null : c)

const perpName = (q: HedgeQuote) => `${(q.perp_symbol ?? '').replace(/-PERP$/i, '')}-PERP`
const money = (v: number) => usd(v)
const pct0 = (v: number) => `${Math.round(v * 100)}%`
/** what the protection pays back in the bad outcome (outcome tokens: the payout; perps and trims: the loss they take
 *  off on the side the cover is for, after fees, not the full YES-vs-NO swing) */
const paysBack = (q: HedgeQuote) => {
  if (q.instrument === 'outcome') return q.payout_usd > 0 ? q.payout_usd : q.protected_loss_usd
  const k = q.side === 'no' ? 'no_usd' : 'yes_usd'
  return Math.max(0, q.hedged[k] - q.unhedged[k])
}
/** chance the protection pays: the event's odds on the side it is bought on */
const payProb = (e: EventRisk, q?: HedgeQuote | null) => (q?.side === 'no' ? 1 - e.market.prob_yes : e.market.prob_yes)

/** Sidereon's call on one event, from the same materiality tiers as the rest of the app: cover it, watch it or skip it. */
function advice(e: EventRisk, q?: HedgeQuote | null): { tier: 'act' | 'watch' | 'quiet'; title: string; text: string } {
  const m = e.materiality
  const bad = m?.bad_side ?? (e.portfolio_impact_yes_usd <= e.portfolio_impact_no_usd ? 'yes' : 'no')
  const p = bad === 'yes' ? e.market.prob_yes : 1 - e.market.prob_yes
  const loss = downside(e)
  const share = m?.worst_share ? ` (${pct(m.worst_share, { digits: 1 })} of your portfolio)` : ''
  const hit = `If it resolves ${bad.toUpperCase()} you would lose about ${usd(loss)}${share}`
  const offer = q ? ` This cover costs ${usd(q.cost_usd)} and ${q.instrument === 'perp' ? 'offsets' : 'pays back'} ${usd(paysBack(q))} if it happens.` : ''
  const tier = m?.tier ?? (loss > 0 ? 'watch' : 'quiet')
  if (tier === 'act') return { tier, title: 'Worth covering', text: `${hit}, and markets give it ${prob(p)}.${offer}` }
  if (tier === 'watch') {
    const when = tierNote(m, e.market.prob_yes)
    return {
      tier,
      title: 'Not urgent: watch it',
      text: `${hit}, but markets give it only ${prob(p)}.${when ? ` ${when}.` : ''} Let Autopilot watch it and get the cover ready if the odds move; buy now only for peace of mind.`,
    }
  }
  return { tier, title: 'No cover needed', text: `${hit}: small for your portfolio. Covering it would cost more than it is worth to you.` }
}

// ---------------------------------------------------------------------------------------------------- overview

function Overview({ coverage }: { coverage: Coverage }) {
  const plan = usePlan((s) => s.plan)
  const status = usePlan((s) => s.status)
  const events = useRisk((s) => s.events)
  const hedges = useRisk((s) => s.hedges)
  const now = coveredNow(plan?.coverage_now, events, hedges)
  const withPlan = Math.max(now, plan?.coverage_with_plan ?? 0)
  const protections = plan?.steps.filter((s) => s.kind === 'protect').length ?? 0
  const base = plan?.baseline.bad_case_usd ?? 0
  const after = plan?.with_plan.bad_case_usd ?? 0
  const scale = Math.max(1, Math.abs(base), Math.abs(after))
  const ready = !!plan
  const narrow = useNarrow(640)
  return (
    <Card
      className="relative overflow-hidden px-5 py-6 sm:px-7"
      style={{ background: 'radial-gradient(55% 140% at 82% 50%, rgba(122,82,48,0.22), rgba(122,82,48,0) 100%), #161514' }}
    >
      <Reveal ready={ready || status === 'error'} skeleton={<Skel className="h-[140px]" />}>
        <div className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-6 gap-y-6 lg:grid-cols-[auto_auto_minmax(0,1fr)_auto] lg:gap-x-9">
          <CoverageGauge value={withPlan} caption="With plan" size={narrow ? 112 : 140} />
          <div className="min-w-0">
            <Label>Covered</Label>
            <div className="mt-2 flex items-baseline gap-2.5 font-display text-[34px] leading-none whitespace-nowrap text-gold-light sm:text-[36px]">
              <Tween value={now} format={pct0} duration={0.5} memoryKey="protect-cov-now" />
              <ArrowRightIcon className="size-6 self-center text-gold-light/80" />
              <Tween value={withPlan} format={pct0} duration={0.5} delay={0.06} memoryKey="protect-cov-plan" />
            </div>
            <Label className="mt-3">
              With {protections} protection{protections === 1 ? '' : 's'}
            </Label>
          </div>
          <div className="col-span-2 min-w-0 space-y-4 lg:col-span-1">
            <div className="space-y-2">
              <div className="flex items-baseline justify-between gap-3">
                <Label>Bad case unprotected</Label>
                <Tween className="font-mono text-[12.5px] text-down" value={base} format={money} duration={0.5} memoryKey="protect-bad-base" />
              </div>
              <div className="relative h-2 overflow-hidden rounded-full bg-[#24221F]">
                <GrowBar value={Math.abs(base) / scale} className="absolute inset-0 rounded-full bg-[#D9775C]" />
              </div>
            </div>
            <div className="space-y-2">
              <div className="flex items-baseline justify-between gap-3">
                <Label>Bad case protected</Label>
                <Tween className="font-mono text-[12.5px] text-gold-light" value={after} format={money} duration={0.5} delay={0.06} memoryKey="protect-bad-after" />
              </div>
              <div className="relative h-2 overflow-hidden rounded-full bg-[#24221F]">
                <GrowBar value={Math.abs(after) / scale} delay={120} className="absolute inset-0 rounded-full bg-[#E3C79A]" />
              </div>
            </div>
          </div>
          <div className="col-span-2 grid grid-cols-3 gap-4 lg:col-span-1 lg:gap-8">
            {[
              { k: 'You pay', v: plan?.cost_usd ?? 0, f: money, c: 'text-text-light' },
              { k: 'Pays back up to', v: plan?.payout_usd ?? 0, f: money, c: 'text-gold-light' },
              { k: 'Upside kept', v: plan?.upside_kept ?? 1, f: pct0, c: 'text-up' },
            ].map((s, i) => (
              <div key={s.k} className="min-w-0">
                <Label className="sm:truncate">{s.k}</Label>
                <div className={cn('mt-2 truncate font-display text-[26px] leading-none sm:text-[32px]', s.c)}>
                  <Tween value={s.v} format={s.f} duration={0.5} delay={i * 0.05} memoryKey={`protect-${s.k}-${coverage}`} />
                </div>
              </div>
            ))}
          </div>
        </div>
      </Reveal>
    </Card>
  )
}

// ---------------------------------------------------------------------------------------------------- options

function OptionCell({ q }: { q?: HedgeQuote | null }) {
  return <Reveal ready={!!q} skeleton={<Skel className="h-8 w-36" />}>{q && <OptionCellBody q={q} />}</Reveal>
}

function OptionCellBody({ q }: { q: HedgeQuote }) {
  const perp = q.instrument === 'perp'
  const logo = venueLogo(perp ? 'phoenix' : q.executable_on_solana && q.venue !== 'world' ? 'jupiter' : q.venue)
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      {logo ? <img src={logo} alt="" width={24} height={24} loading="lazy" decoding="async" className="size-6 shrink-0 rounded-full" /> : <span className="size-6 shrink-0 rounded-full bg-[#2A2724]" />}
      <div className="min-w-0">
        <div className="truncate font-mono text-[12.5px] text-text-light">{perp ? `Short ${perpName(q)}` : `${num(q.shares)} ${q.side.toUpperCase()}`}</div>
        <div className="truncate text-[11px] text-[#8C8880]">
          {perp ? `Phoenix · ${usd(q.perp_notional_usd ?? 0)} notional` : q.executable_on_solana ? `${q.venue === 'world' ? 'World' : 'Jupiter'} · Solana` : `${VENUE_LABEL[q.venue] ?? q.venue} · off Solana`}
        </div>
      </div>
    </div>
  )
}

const OptionRow = memo(function OptionRow({ e, q, selected, onSelect, i, mine }: { e: EventRisk; q?: HedgeQuote | null; selected: boolean; onSelect: (id: string) => void; i: number; mine?: boolean }) {
  const placed = useRisk((s) => s.hedges.find((h) => h.market_id === e.market.id))
  return (
    <div
      onClick={() => onSelect(e.market.id)}
      style={iVar(i, { ['--m-delay' as string]: '80ms' })}
      className={cn(
        'm-press grid cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-3 rounded-[10px] border px-3 py-3 transition-colors duration-[240ms] sm:grid-cols-[minmax(0,1fr)_96px_170px_64px_92px]',
        enterCls(i),
        selected ? 'border-[#5A4128] bg-[#1C1813]' : cn('border-transparent hover:border-[#2E2B27] hover:bg-[#1A1918]', quietClass(e.materiality)),
      )}
    >
      <div className="flex min-w-0 items-center gap-3">
        <MarketThumb market={e.market} size={40} rounded />
        <div className="min-w-0">
          <div className="truncate text-[14px] text-text-light">{shortQuestion(e.market.question, 48)}</div>
          <div className="mt-0.5 flex min-w-0 items-center gap-1.5 truncate font-mono text-[10px] tracking-[0.06em] text-[#8C8880] uppercase">
            {e.materiality && <TierBadge tier={e.materiality.tier} />}
            {VENUE_LABEL[e.market.venue] ?? e.market.venue} · {prob(e.market.prob_yes)}
            {e.materiality?.tier === 'watch' && <span className="hidden text-[#C9AE84] lg:inline">· {tierNote(e.materiality, e.market.prob_yes)}</span>}
            {placed && <span className="m-fade-in ml-2 text-up">· {placed.signature ? 'protected' : 'planned'}</span>}
            {mine && !placed && <span className="ml-1 text-gold-light">· your pick</span>}
          </div>
        </div>
      </div>
      <div className="text-right font-mono text-[13px] text-down">{usd(-downside(e))}</div>
      <div className="col-span-2 sm:col-span-1">
        <OptionCell q={q} />
      </div>
      <div className="hidden text-right font-mono text-[13px] text-text-light sm:block">{q ? usd(q.cost_usd) : '—'}</div>
      <div className="col-span-2 flex items-center justify-between gap-3 sm:col-span-1 sm:justify-end">
        <span className="font-mono text-[12px] text-text-light sm:hidden">{q ? `You pay ${usd(q.cost_usd)}` : ''}</span>
        <button
          className={cn('btn btn-sm w-[86px]', selected ? 'btn-primary' : 'btn-secondary-dark')}
          onClick={(ev) => {
            ev.stopPropagation()
            onSelect(e.market.id)
          }}
        >
          {selected ? 'Selected' : 'Review'}
        </button>
      </div>
    </div>
  )
})

// ---------------------------------------------------------------------------------------------------- selected

const Selected = memo(function Selected({ e, q }: { e: EventRisk; q?: HedgeQuote | null }) {
  const openHedge = useUi((s) => s.openHedge)
  const navigate = useNavigate()
  const rules = useAutopilot((s) => s.rules)
  const createRule = useAutopilot((s) => s.create)
  const { execute, signing, connected, walletName } = useExecuteHedge()
  const [result, setResult] = useState<HedgeExecution | null>(null)
  const [watching, setWatching] = useState(false)
  const perp = q?.instrument === 'perp'
  const offSolana = !!q && !perp && !q.executable_on_solana
  const watched = rules.some((r) => 'market_id' in r.trigger && r.trigger.market_id === e.market.id)

  const buy = async () => {
    if (!q) return
    if (offSolana) {
      window.open(e.market.url, '_blank', 'noopener')
      return
    }
    const r = await execute(q)
    if (r) setResult(r)
  }

  const watch = async () => {
    if (watched) return navigate('/app/protect/autopilot')
    const p = e.market.prob_yes
    const side = q?.side ?? 'yes'
    const threshold = Math.min(0.95, Math.max(0.05, Math.round((side === 'yes' ? Math.max(p + 0.1, 0.4) : Math.min(p - 0.1, 0.6)) * 20) / 20))
    setWatching(true)
    try {
      const rule = await createRule({
        trigger: { type: side === 'yes' ? 'odds_above' : 'odds_below', market_id: e.market.id, threshold, market_title: shortQuestion(e.market.question, 32) },
        actions: ['prepare_protection', 'notify'],
        enabled: true,
      })
      toast.success('Autopilot is watching', { description: rule.label, action: { label: 'Rules', onClick: () => navigate('/app/protect/autopilot') } })
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Could not create the rule.')
    } finally {
      setWatching(false)
    }
  }

  return (
    <Card className="flex flex-col gap-6 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 space-y-2">
          <Label className="truncate text-gold">Selected · {shortQuestion(e.market.question, 44)}</Label>
          <Reveal ready={!!q} skeleton={<Skel className="h-8 w-80 max-w-full" />}>
            {q && (
              <h3 className="font-display text-[24px] leading-snug text-text-light sm:text-[26px]">
                Pay {usd(q.cost_usd)} <ArrowRightIcon className="inline size-5 align-[-2px] text-[#A9A49B]" /> {perp ? 'offsets' : 'get'} {usd(paysBack(q))} if it happens
              </h3>
            )}
          </Reveal>
        </div>
        <button className="btn btn-sm btn-ghost shrink-0 text-[#A9A49B]" onClick={() => openHedge(e.market.id, q?.instrument)} aria-label="Fine-tune">
          <SlidersHorizontalIcon /> <span className="hidden sm:inline">Fine-tune</span>
        </button>
      </div>
      <Advice e={e} q={q} />
      <Reveal ready={!!q} skeleton={<Skel className="h-28" />}>
        {q && <ProtectionBars {...outcomesFromQuote(q)} />}
      </Reveal>
      <AnimatePresence>
        {result && (
          <motion.div
            {...riseIn}
            exit={{ opacity: 0, transition: { duration: DUR.fast } }}
            className={cn('rounded-[10px] border p-3.5 text-[13px]', result.signature ? 'border-[#3E5A3B] bg-[#141A14] py-5' : 'border-[#2A2724] bg-[#121110]')}
          >
            {result.signature ? (
              <SuccessBurst
                size={48}
                title="You’re protected"
                detail={
                  <a href={explorerTx(result.signature, 'mainnet-beta')} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-mono text-[11.5px] text-gold-light hover:underline">
                    {shortAddress(result.signature, 8)} <ArrowUpRightIcon className="size-3" />
                  </a>
                }
              />
            ) : (
              <div className="flex gap-2.5 text-[#D8D4CC]">
                <InfoIcon className="mt-0.5 size-4 shrink-0 text-gold" />
                <span>{result.note}</span>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
      <div className="flex flex-wrap items-center gap-2.5">
        <button className="btn btn-lg btn-accent" disabled={!q || signing} onClick={() => void buy()}>
          {signing && <Spinner label="Signing" className="text-current" />}
          {!q ? 'Pricing…' : offSolana ? `Open on ${VENUE_LABEL[q.venue] ?? q.venue}` : `Protect for ${usd(q.cost_usd)}`}
          {offSolana && <ArrowUpRightIcon />}
        </button>
        <button className="btn btn-lg btn-secondary-dark" disabled={watching} onClick={() => void watch()}>
          {watching && <Spinner className="text-current" label="Saving" />}
          {watched ? (
            <>
              <CheckCircleIcon className="text-up" /> Autopilot watches it
            </>
          ) : (
            'Let Autopilot watch it'
          )}
        </button>
        <span className="text-[12px] text-[#6B6862]">
          {offSolana ? 'Not on Solana yet' : connected ? `You sign in ${walletName ?? 'your wallet'} · fee ≈ $0.0004` : 'Connect a wallet · you sign every trade'}
        </span>
      </div>
    </Card>
  )
})

function Advice({ e, q }: { e: EventRisk; q?: HedgeQuote | null }) {
  const a = advice(e, q)
  return (
    <div className={cn('flex gap-3 rounded-[10px] border p-3.5', a.tier === 'act' ? 'border-[#5A4128] bg-[#1C1813]' : 'border-[#2A2724] bg-[#121110]')}>
      <TierBadge tier={a.tier} />
      <div className="min-w-0 space-y-1">
        <div className="text-[14px] font-medium text-text-light">Sidereon’s advice · {a.title}</div>
        <p className="text-[13px] leading-relaxed text-[#C9C3B8]">{a.text}</p>
      </div>
    </div>
  )
}

/** Protect against any market: venue search as you type, the smarter reader (Future's what-if) on Enter. */
function FindMarket({ onPick, checking, note }: { onPick: (m: Market) => void; checking: string | null; note: string | null }) {
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<Market[] | null>(null)
  const [deep, setDeep] = useState(false)
  useEffect(() => {
    const t = q.trim()
    if (t.length < 2) return
    let alive = true
    const id = setTimeout(() => {
      api
        .searchMarkets(t, 6)
        .then((r) => alive && setHits(r))
        .catch(() => alive && setHits([]))
    }, 220)
    return () => {
      alive = false
      clearTimeout(id)
    }
  }, [q])
  const smart = async () => {
    const t = q.trim()
    if (!t || deep) return
    setDeep(true)
    try {
      const r = await api.whatif(t)
      setHits(r.markets.map((x) => x.market))
    } catch {
      /* keep the plain search results */
    } finally {
      setDeep(false)
    }
  }
  return (
    <div className="mt-2 flex flex-col gap-2 border-t border-[#24221F] pt-4">
      <Label>Protect against any market</Label>
      <form
        className="flex h-11 items-center gap-2.5 rounded-[10px] border border-[#2A2724] bg-[#121110] pr-1.5 pl-3 transition-colors focus-within:border-[#4A3B2A]"
        onSubmit={(ev) => {
          ev.preventDefault()
          void smart()
        }}
      >
        <MagnifyingGlassIcon className="size-4 shrink-0 text-[#8C8880]" />
        <input
          value={q}
          onChange={(ev) => setQ(ev.target.value)}
          placeholder="Search a market or describe a risk · e.g. war in Europe, Fed cut, oil"
          aria-label="Find a market to protect against"
          maxLength={200}
          className="h-full min-w-0 flex-1 bg-transparent text-[13.5px] text-text-light outline-none placeholder:text-[#6B6862]"
        />
        <button type="submit" className="btn btn-sm btn-secondary-dark shrink-0" disabled={!q.trim() || deep}>
          {deep && <Spinner size={12} label="Finding" className="text-current" />} Find
        </button>
      </form>
      {hits && q.trim().length >= 2 && (
        <div className="m-fade-in flex flex-col gap-1">
          {hits.length === 0 && !deep && <p className="px-1 py-2 text-[12.5px] text-[#8C8880]">No market by that name · press Enter to describe the risk instead</p>}
          {hits.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => onPick(m)}
              disabled={checking != null}
              className="m-press flex items-center gap-3 rounded-[10px] border border-transparent px-2.5 py-2 text-left transition-colors hover:border-[#2E2B27] hover:bg-[#1A1918] disabled:opacity-60"
            >
              <MarketThumb market={m} size={32} rounded />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13.5px] text-text-light">{m.question}</div>
                <div className="font-mono text-[10px] tracking-[0.06em] text-[#8C8880] uppercase">
                  {VENUE_LABEL[m.venue] ?? m.venue} · {prob(m.prob_yes)}
                </div>
              </div>
              {checking === m.id ? <Spinner size={14} label="Checking your exposure" /> : <span className="shrink-0 font-mono text-[10.5px] text-gold-light">CHECK</span>}
            </button>
          ))}
        </div>
      )}
      {note && <p className="m-fade-in px-1 text-[12.5px] text-[#C9C3B8]">{note}</p>}
    </div>
  )
}

// ---------------------------------------------------------------------------------------------------- right column

function AutopilotCard() {
  const rules = useAutopilot((s) => s.rules)
  const status = useAutopilot((s) => s.status)
  const update = useAutopilot((s) => s.update)
  const navigate = useNavigate()
  const on = rules.some((r) => r.enabled)
  const open = () => navigate('/app/protect/autopilot')
  return (
    <Card className="flex flex-col gap-1 p-5 sm:p-6">
      <CardTitle
        title={
          <span className="flex items-center gap-2.5">
            Autopilot
            <span className={cn('rounded-[5px] px-1.5 py-0.5 font-mono text-[9.5px] tracking-[0.1em]', on ? 'bg-[#1A2219] text-up' : 'bg-[#232120] text-[#8C8880]')}>{on ? 'WATCHING' : 'PAUSED'}</span>
          </span>
        }
        right={
          <button onClick={open} className="pt-1 text-[13px] text-gold-light hover:underline">
            + New rule
          </button>
        }
      />
      <Reveal ready={status === 'ready' || status === 'error' || rules.length > 0} skeleton={<Skel className="mt-2 h-[150px]" />}>
        <div className="mt-1 divide-y divide-[#24221F]">
          {rules.slice(0, 4).map((r) => (
            <RuleRow key={r.id} rule={r} onOpen={open} onToggle={(id, enabled) => void update(id, { enabled }).catch(() => toast.error('Could not update the rule.'))} />
          ))}
          {!rules.length && (
            <button onClick={open} className="flex w-full items-center gap-3 py-3 text-left">
              <img src="/assets/objects/telescope.webp" alt="" width={40} height={40} className="size-10 object-contain" />
              <span className="text-[13.5px] text-text-light">Add your first rule</span>
            </button>
          )}
        </div>
      </Reveal>
    </Card>
  )
}

function NotificationsCard() {
  const items = useAutopilot((s) => s.notifications)
  const status = useAutopilot((s) => s.status)
  const onAction = useNotificationAction()
  const unread = unreadCount(items)
  return (
    <Card className="flex flex-col gap-1 p-5 sm:p-6">
      <CardTitle
        title="Notifications"
        right={unread > 0 ? <span className="mt-1 rounded-[5px] bg-[#2A2219] px-1.5 py-1 font-mono text-[9.5px] tracking-[0.1em] text-gold-light">{unread} NEW</span> : undefined}
      />
      <Reveal ready={status === 'ready' || status === 'error' || items.length > 0} skeleton={<Skel className="mt-2 h-[150px]" />}>
        <NotificationList items={items} onAction={onAction} limit={4} className="mt-1" />
      </Reveal>
      <ChatAlertsRow className="mt-1 border-t border-[#24221F] pt-3" />
      <SolflareAlertsRow className="border-t border-[#24221F] pt-3" />
    </Card>
  )
}

function Receipts() {
  const receipts = useRisk((s) => s.receipts)
  const setAttest = useUi((s) => s.setAttest)
  return (
    <Card className="flex flex-col overflow-hidden">
      <div className="relative min-h-[150px] p-5 pr-36 sm:p-6 sm:pr-40" style={{ background: 'radial-gradient(60% 120% at 85% 40%, rgba(122,82,48,0.32), rgba(122,82,48,0) 100%)' }}>
        <img src="/assets/objects/compass.webp" alt="" aria-hidden width={130} height={130} loading="lazy" decoding="async" className="pointer-events-none absolute top-3 right-3 h-[130px] w-auto object-contain drop-shadow-[0_16px_28px_rgba(0,0,0,0.6)]" />
        <Label className="text-gold">Risk receipts</Label>
        <h3 className="mt-2 font-display text-[22px] leading-tight text-text-light">Stamp today’s risk on Solana</h3>
        <p className="mt-1.5 text-[12.5px] text-[#8C8880]">Public proof of what you knew</p>
      </div>
      <div className="flex flex-col gap-1 px-5 pb-5 sm:px-6 sm:pb-6">
        {receipts.length > 0 && (
          <div className="divide-y divide-[#24221F]">
            {receipts.slice(0, 3).map((r, i) => (
              <div key={r.signature} className="m-enter flex items-center gap-3 py-3" style={iVar(i, { ['--m-delay' as string]: '160ms' })}>
                <CheckCircleIcon className="size-4 shrink-0 text-gold" />
                <div className="min-w-0 flex-1">
                  <div className="font-mono text-[12px] text-text-light">{shortAddress(r.hash, 4)}</div>
                  <div className="mt-0.5 truncate text-[11px] text-[#8C8880]">
                    {new Date(r.at).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })}
                    {r.var95_usd != null && ` · Bad case ${usd(-r.var95_usd)}`}
                  </div>
                </div>
                <a href={explorerTx(r.signature, r.cluster)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] text-gold-light hover:underline">
                  Solscan <ArrowUpRightIcon className="size-3" />
                </a>
              </div>
            ))}
          </div>
        )}
        <button className="btn btn-md btn-secondary-dark mt-2 w-full" onClick={() => setAttest(true)}>
          <StampIcon /> Stamp today’s receipt · devnet
        </button>
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------------------------------------------- screen

export default function Protect() {
  const gate = usePortfolioGate()
  const navigate = useNavigate()
  const sheetOpen = !!useMatch('/app/protect/autopilot')
  const [params] = useSearchParams()
  const symbol = params.get('symbol')?.toUpperCase() ?? null
  const preset = useMemo(() => (params.get('markets') ?? params.get('market') ?? '').split(',').filter(Boolean), [params])
  const events = useRisk((s) => s.events)
  const status = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const loadPlan = usePlan((s) => s.load)
  const loadAutopilot = useAutopilot((s) => s.load)
  const [coverage, setCoverage] = useState<Coverage>('auto')
  const [quotes, setQuotes] = useState<Record<string, Record<string, HedgeQuote | null>>>({})
  const [selected, setSelected] = useState<string | null>(preset[0] ?? null)
  /** markets the user found and checked (newest first): shown above the ranked risks */
  const [custom, setCustom] = useState<EventRisk[]>([])
  const [checking, setChecking] = useState<string | null>(null)
  const [findNote, setFindNote] = useState<string | null>(null)
  const [pricing, setPricing] = useState(false)
  const seq = useRef(0)

  useEffect(() => {
    if (gate.ready && status === 'idle') void loadEvents()
  }, [gate.ready, status, loadEvents])

  // cached in the stores: a revisit within their TTLs makes no request
  useEffect(() => {
    if (gate.ready) void loadPlan({ horizon_days: 90, coverage: cover(coverage) ?? undefined })
  }, [gate.ready, coverage, loadPlan])
  useEffect(() => {
    if (gate.ready) void loadAutopilot()
  }, [gate.ready, loadAutopilot])

  const ranked = useMemo(() => {
    const touches = (e: EventRisk) => (symbol ? e.exposures.some((x) => x.symbol === symbol && Math.min(x.impact_yes_usd, x.impact_no_usd) < 0) : false)
    const score = (e: EventRisk) => (preset.includes(e.market.id) ? 2 : 0) + (touches(e) ? 1 : 0)
    return [...events]
      .filter((e) => downside(e) > 1)
      .sort((a, b) => score(b) - score(a) || downside(b) - downside(a))
      .slice(0, 4)
  }, [events, symbol, preset])

  const rows = useMemo(() => [...custom, ...ranked.filter((e) => !custom.some((c) => c.market.id === e.market.id))], [custom, ranked])
  const pick = async (m: Market) => {
    setChecking(m.id)
    setFindNote(null)
    try {
      const r = await api.riskEvent(m.id)
      if (!r || downside(r) <= 1) {
        setFindNote(`“${shortQuestion(m.question, 60)}” barely moves your holdings either way · no cover needed`)
        return
      }
      setCustom((c) => [r, ...c.filter((x) => x.market.id !== r.market.id)].slice(0, 4))
      setSelected(r.market.id)
    } catch {
      setFindNote('Could not check that market right now · try again')
    } finally {
      setChecking(null)
    }
  }

  const ids = rows.map((e) => e.market.id).join('|')
  useEffect(() => {
    if (!rows.length) return
    const key = String(coverage)
    const my = ++seq.current
    // one state write per batch, and only when something actually changed
    const apply = (m: Record<string, HedgeQuote | null>) =>
      setQuotes((s) => {
        const prev = s[key] ?? {}
        return Object.entries(m).every(([id, q]) => id in prev && prev[id] === q) ? s : { ...s, [key]: { ...prev, ...m } }
      })
    const hits: Record<string, HedgeQuote> = {}
    const missing: string[] = []
    for (const e of rows) {
      const q = peekBestQuote(e.market.id, cover(coverage))
      if (q) hits[e.market.id] = q
      else missing.push(e.market.id)
    }
    if (Object.keys(hits).length) apply(hits)
    if (!missing.length) {
      setPricing(false)
      return
    }
    setPricing(true)
    void Promise.all(missing.map((id) => bestQuote(id, cover(coverage)).then((q) => [id, q] as const, () => [id, null] as const)))
      .then((res) => startTransition(() => apply(Object.fromEntries(res))))
      .finally(() => my === seq.current && setPricing(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids, coverage])

  // Show the previous coverage's quotes until the new ones land; cached quotes paint on the first frame.
  const cur = quotes[String(coverage)] ?? {}
  const shown = (id: string) => (id in cur ? cur[id] : (peekBestQuote(id, cover(coverage)) ?? Object.values(quotes).find((m) => m[id])?.[id]))
  const sel = rows.find((e) => e.market.id === selected) ?? rows[0]
  const selQ = sel ? shown(sel.market.id) : null
  const loadingEvents = (status === 'loading' || status === 'idle') && !events.length
  const reduceMotion = useReducedMotion()
  // first visit only (revisits get the route rise); reduced motion: everything is simply there
  const firstVisit = useFirstVisit('protect') && !reduceMotion

  return (
    <MotionConfig reducedMotion="user">
      <motion.div className="flex flex-col gap-5" variants={stagger} initial={firstVisit ? 'hidden' : false} animate="show">
        <motion.div
          variants={{ hidden: { opacity: 0, y: 12 }, show: { opacity: 1, y: 0, transition: { duration: DUR.enter, ease: EASE } } }}
          className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between"
        >
          <div className="space-y-2">
            <h1 className="font-display text-[40px] leading-none text-text-light">Protection</h1>
            <p className="text-[14px] text-[#A9A49B]">Pay a little now. Get paid if it happens.</p>
          </div>
          {gate.ready && (
            <Segmented<Coverage>
              label="Cover"
              value={coverage}
              onChange={setCoverage}
              options={[
                { value: 'auto', label: 'Auto' },
                { value: 0.25, label: '25%' },
                { value: 0.5, label: '50%' },
                { value: 1, label: '100%' },
              ]}
            />
          )}
        </motion.div>

        {gate.loading ? (
          <Skel className="h-[420px] rounded-[14px]" />
        ) : !gate.ready ? (
          <NoPortfolio what="your cover" image="/assets/objects/telescope.webp" />
        ) : (
          <>
            <Overview coverage={coverage} />
            <OnChainCoverage />

            <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
              <div className="flex min-w-0 flex-col gap-5">
                <Card className="flex flex-col gap-3 p-5 sm:p-6">
                  <CardTitle
                    title="Protection options"
                    sub={symbol ? `What hits your ${symbol} first` : undefined}
                    right={
                      <Label className="flex items-center gap-2 pt-2">
                        {pricing && <Spinner size={12} label="Pricing" className="m-fade-in" />} Biggest risk first
                      </Label>
                    }
                  />
                  <div className="hidden grid-cols-[minmax(0,1fr)_96px_170px_64px_92px] gap-x-4 px-3 pt-2 whitespace-nowrap sm:grid">
                    <Label>Event</Label>
                    <Label className="text-right">If it happens</Label>
                    <Label>You get</Label>
                    <Label className="text-right">You pay</Label>
                    <span />
                  </div>
                  {loadingEvents ? (
                    <div className="space-y-2">
                      {[0, 1, 2, 3].map((i) => (
                        <Skel key={i} className="h-16" />
                      ))}
                    </div>
                  ) : rows.length ? (
                    <div className={cn('flex flex-col gap-1 transition-opacity duration-[240ms]', pricing && 'opacity-90')}>
                      {rows.map((e, i) => (
                        <OptionRow key={e.market.id} e={e} q={shown(e.market.id)} selected={sel?.market.id === e.market.id} onSelect={setSelected} i={i} mine={custom.some((c) => c.market.id === e.market.id)} />
                      ))}
                    </div>
                  ) : (
                    <div className="flex items-center gap-4 py-6">
                      <img src="/assets/objects/compass.webp" alt="" width={56} height={56} className="size-14 object-contain" />
                      <div>
                        <div className="font-display text-[20px] text-text-light">Nothing big to cover</div>
                        <Label className="mt-1">Autopilot tells you when that changes</Label>
                      </div>
                    </div>
                  )}
                  {!loadingEvents && <FindMarket onPick={(m) => void pick(m)} checking={checking} note={findNote} />}
                </Card>
                {sel && <Selected key={sel.market.id} e={sel} q={selQ} />}
                {sel && selQ && (
                  <HowItWorks cost={selQ.cost_usd} payout={paysBack(selQ)} market={sel.market} date={sel.market.end_date} prob={payProb(sel, selQ)} />
                )}
              </div>
              <div className="flex flex-col gap-5">
                <AutopilotCard />
                <NotificationsCard />
                <Receipts />
              </div>
            </div>
            <p className="font-mono text-[10px] tracking-[0.06em] text-[#5E5B56]">EVENT TOKENS CAN GO TO $0 · PERPS CAN BE LIQUIDATED · NOT INVESTMENT ADVICE</p>
          </>
        )}
      </motion.div>
      <AutopilotSheet open={sheetOpen} onOpenChange={(o) => !o && navigate('/app/protect')} marketId={params.get('watch')} />
    </MotionConfig>
  )
}
