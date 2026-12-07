import { memo, useCallback, useDeferredValue, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  BriefcaseIcon,
  ChartLineUpIcon,
  CodeIcon,
  CompassIcon,
  HouseIcon,
  LightningIcon,
  MagicWandIcon,
  PlusIcon,
  ShieldCheckIcon,
  ShieldIcon,
  SparkleIcon,
  StampIcon,
  UploadSimpleIcon,
  WalletIcon,
} from '@phosphor-icons/react'
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator, CommandShortcut } from '@/components/ui/command'
import { api } from '@/lib/api'
import { prob, usdAmount } from '@/lib/format'
import { SUGGESTED_QUESTIONS } from '@/lib/suggested'
import type { Holding, Market } from '@/lib/types'
import { equityOf } from '../derive'
import { explorePath, useUi } from '../store/ui'
import { useRisk } from '../store/risk'
import { useChat } from '../store/chat'
import { usePortfolio } from '../store/portfolio'
import { useConnectWallet } from './WalletButton'
import { AssetLogo } from './v2/AssetLogo'
import { MarketThumb } from './v2/MarketThumb'

function useMarketSearch(q: string, open: boolean) {
  const [res, setRes] = useState<Market[]>([])
  useEffect(() => {
    const term = q.trim()
    if (!open || term.length < 2) {
      setRes([])
      return
    }
    let alive = true
    const t = setTimeout(() => {
      api
        .searchMarkets(term, 8)
        .then((m) => alive && setRes(m))
        .catch(() => alive && setRes([]))
    }, 180)
    return () => {
      alive = false
      clearTimeout(t)
    }
  }, [q, open])
  return res
}

const NO_HOLDINGS: Holding[] = []

function focusAfterPaint(e: Event) {
  e.preventDefault()
  const root = e.target as HTMLElement | null
  requestAnimationFrame(() =>
    setTimeout(() => root?.querySelector<HTMLInputElement>('[cmdk-input]')?.focus({ preventScroll: true })),
  )
}

export function CommandPalette() {
  // Deferred: the key/click that opens the palette paints first; the dialog renders in an interruptible pass.
  const open = useDeferredValue(useUi((s) => s.paletteOpen))
  const setOpen = useUi((s) => s.setPalette)
  const setChat = useUi((s) => s.setChat)
  const openHedge = useUi((s) => s.openHedge)
  const setAttest = useUi((s) => s.setAttest)
  const events = useRisk((s) => s.events)
  const send = useChat((s) => s.send)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const holdings = usePortfolio((s) => s.portfolio?.holdings) ?? NO_HOLDINGS
  const connectWallet = useConnectWallet()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const markets = useMarketSearch(q, open)

  useEffect(() => {
    if (!open) setQ('')
  }, [open])

  const run = (fn: () => void) => {
    setOpen(false)
    fn()
  }
  const ask = (text: string) =>
    run(() => {
      setChat(true)
      void send(text)
    })
  const goMarket = (id: string) => run(() => navigate(explorePath(id)))
  // Stable callbacks for the memoised static groups, so typing a query doesn't re-render them.
  const latest = useRef({ run, ask, navigate, openHedge, setAttest, connectWallet, loadDemo })
  latest.current = { run, ask, navigate, openHedge, setAttest, connectWallet, loadDemo }
  const go = useCallback((path: string) => latest.current.run(() => latest.current.navigate(path)), [])
  const askStable = useCallback((text: string) => latest.current.ask(text), [])
  const action = useCallback((key: StaticAction) => {
    const l = latest.current
    l.run(() => {
      if (key === 'hedge') {
        const top = useRisk.getState().events[0]
        if (top) l.openHedge(top.market.id)
      } else if (key === 'connect') l.navigate('/app/connect')
      else if (key === 'wallet') l.connectWallet()
      else if (key === 'attest') l.setAttest(true)
      else void l.loadDemo().then((ok) => ok && l.navigate('/app'))
    })
  }, [])
  const eventIds = new Set(events.map((e) => e.market.id))

  return (
    <CommandDialog
      open={open}
      onOpenChange={setOpen}
      // Non-modal + its own overlay: no page-wide scroll lock / aria-hidden restyle on open. Focus moves to the input
      // after the dialog's first paint instead of forcing style and layout inside the opening frame.
      modal={false}
      onOpenAutoFocus={focusAfterPaint}
      title="Search Sidereon" description="Search markets, tickers and events, jump to a page or ask a question" className="m-pop top-[12vh] origin-top border-[#2A2724] bg-[#161514] sm:max-w-xl"
      overlayClassName="bg-black/60 backdrop-blur-md">
      <Command className="bg-[#161514]">
        <CommandInput placeholder="Search markets, tickers, events…" value={q} onValueChange={setQ} />
        <CommandList className="max-h-[460px]">
          <CommandEmpty>
            <button className="text-sm text-gold-light hover:underline" onClick={() => ask(q)}>
              Ask Sidereon: “{q}”
            </button>
          </CommandEmpty>
          {holdings.length > 0 && (
            <CommandGroup heading="Your holdings">
              {holdings.slice(0, q ? 12 : 4).map((h) => (
                <CommandItem
                  key={h.id}
                  value={`holding ${h.symbol} ${h.name}`}
                  onSelect={() => run(() => (h.market_id ? navigate(explorePath(h.market_id)) : ask(`What could move my ${h.symbol}?`)))}
                >
                  <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={20} square={h.asset_class === 'prediction'} />
                  <span className="font-medium">{h.symbol}</span>
                  <span className="truncate text-text-dim">{h.name}</span>
                  <CommandShortcut className="font-mono tracking-normal text-[#D6D1C9]">{usdAmount(equityOf(h))}</CommandShortcut>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {markets.length > 0 && (
            <CommandGroup heading="Markets">
              {markets
                .filter((m) => !eventIds.has(m.id))
                .map((m) => (
                  <CommandItem key={m.id} value={`market ${m.id} ${m.question}`} onSelect={() => goMarket(m.id)} className="m-fade-in">
                    <MarketThumb market={m} size={22} />
                    <span className="truncate">{m.question}</span>
                    <CommandShortcut className="font-mono text-[12px] tracking-normal text-gold-light">{prob(m.prob_yes)}</CommandShortcut>
                  </CommandItem>
                ))}
            </CommandGroup>
          )}
          {events.length > 0 && (
            <CommandGroup heading="Events that move you">
              {events.slice(0, q ? 12 : 5).map((e) => (
                <CommandItem key={e.market.id} value={`event ${e.market.question}`} onSelect={() => goMarket(e.market.id)}>
                  <MarketThumb market={e.market} size={22} />
                  <span className="truncate">{e.market.question}</span>
                  <CommandShortcut className="font-mono text-[12px] tracking-normal text-gold-light">{prob(e.market.prob_yes)}</CommandShortcut>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {q.trim().length > 2 && (
            <CommandGroup heading="Ask">
              <CommandItem value={`ask ${q}`} onSelect={() => ask(q)}>
                <SparkleIcon className="text-gold" />
                <span className="truncate">Ask Sidereon: “{q}”</span>
                <CommandShortcut>↵</CommandShortcut>
              </CommandItem>
              <CommandItem value={`belief ${q}`} onSelect={() => run(() => navigate(`/app/ask?belief=${encodeURIComponent(q)}`))}>
                <MagicWandIcon className="text-gold" />
                <span className="truncate">Price this hunch against the market</span>
              </CommandItem>
            </CommandGroup>
          )}
          <StaticGroups go={go} ask={askStable} action={action} hasTopEvent={!!events[0]} hasHoldings={holdings.length > 0} />
        </CommandList>
      </Command>
    </CommandDialog>
  )
}

type StaticAction = 'hedge' | 'connect' | 'wallet' | 'attest' | 'demo'

/** Navigation, actions and suggested questions: identical for every query, so rendered once and memoised. */
const StaticGroups = memo(function StaticGroups({
  go,
  ask,
  action,
  hasTopEvent,
  hasHoldings,
}: {
  go: (path: string) => void
  ask: (text: string) => void
  action: (key: StaticAction) => void
  hasTopEvent: boolean
  hasHoldings: boolean
}) {
  return (
    <>
      <CommandGroup heading="Go to">
        <CommandItem value="today home portfolio net worth plan" onSelect={() => go('/app')}>
          <HouseIcon /> Today
        </CommandItem>
        <CommandItem value="future forecast what if risk bad case" onSelect={() => go('/app/future')}>
          <ChartLineUpIcon /> Future
        </CommandItem>
        <CommandItem value="protect protection hedges cover" onSelect={() => go('/app/protect')}>
          <ShieldCheckIcon /> Protect
        </CommandItem>
        <CommandItem value="autopilot rules alerts notifications" onSelect={() => go('/app/protect/autopilot')}>
          <LightningIcon /> Autopilot
        </CommandItem>
        <CommandItem value="ask belief analyst" onSelect={() => go('/app/ask')}>
          <SparkleIcon /> Ask
        </CommandItem>
        <CommandItem value="explore markets odds polymarket kalshi" onSelect={() => go('/app/explore')}>
          <CompassIcon /> Explore markets
        </CommandItem>
        <CommandItem value="accounts manage" onSelect={() => go('/app/accounts')}>
          <BriefcaseIcon /> Accounts
        </CommandItem>
        <CommandItem value="developers mcp api" onSelect={() => go('/app/developers')}>
          <CodeIcon /> Developers & MCP
        </CommandItem>
      </CommandGroup>
      <CommandSeparator />
      <CommandGroup heading="Actions">
        {hasTopEvent && (
          <CommandItem value="hedge top risk protect" onSelect={() => action('hedge')}>
            <ShieldIcon className="text-gold" /> Protect my biggest risk
          </CommandItem>
        )}
        <CommandItem value="connect account broker polymarket" onSelect={() => action('connect')}>
          <PlusIcon /> Connect an account
        </CommandItem>
        <CommandItem value="connect wallet solana" onSelect={() => action('wallet')}>
          <WalletIcon /> Connect a Solana wallet
        </CommandItem>
        {hasHoldings && (
          <CommandItem value="stamp risk receipt attest" onSelect={() => action('attest')}>
            <StampIcon /> Stamp a risk receipt on Solana
          </CommandItem>
        )}
        <CommandItem value="demo maya load" onSelect={() => action('demo')}>
          <UploadSimpleIcon /> Load Maya’s demo portfolio
        </CommandItem>
      </CommandGroup>
      <CommandGroup heading="Try asking">
        {SUGGESTED_QUESTIONS.map((s) => (
          <CommandItem key={s} value={`q ${s}`} onSelect={() => ask(s)}>
            <SparkleIcon className="text-text-dim" /> {s}
          </CommandItem>
        ))}
      </CommandGroup>
    </>
  )
})
