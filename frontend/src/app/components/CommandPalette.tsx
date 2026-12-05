import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  BriefcaseIcon,
  ChartBarIcon,
  CodeIcon,
  HouseIcon,
  MagicWandIcon,
  PlusIcon,
  ShieldIcon,
  SparkleIcon,
  SquaresFourIcon,
  StampIcon,
  UploadSimpleIcon,
  WalletIcon,
} from '@phosphor-icons/react'
import { Command, CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator, CommandShortcut } from '@/components/ui/command'
import { api } from '@/lib/api'
import { prob, usd } from '@/lib/format'
import { SUGGESTED_QUESTIONS } from '@/lib/fixtures'
import type { Holding, Market } from '@/lib/types'
import { useUi } from '../store/ui'
import { useRisk } from '../store/risk'
import { useChat } from '../store/chat'
import { usePortfolio } from '../store/portfolio'
import { useConnectWallet } from './WalletButton'
import { AssetLogo } from './v2/AssetLogo'
import { marketPath, MarketThumb } from './v2/MarketThumb'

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

export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen)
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
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen(!useUi.getState().paletteOpen)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setOpen])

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
  const goMarket = (id: string) => run(() => navigate(marketPath(id)))
  const eventIds = new Set(events.map((e) => e.market.id))

  return (
    <CommandDialog open={open} onOpenChange={setOpen} title="Search Sidereon" description="Search markets, tickers and events, jump to a page or ask a question" className="border-[#2A2724] bg-[#161514] sm:max-w-xl">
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
                  onSelect={() => run(() => (h.market_id ? navigate(marketPath(h.market_id)) : ask(`What could move my ${h.symbol}?`)))}
                >
                  <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={20} square={h.asset_class === 'prediction'} />
                  <span className="font-medium">{h.symbol}</span>
                  <span className="truncate text-text-dim">{h.name}</span>
                  <CommandShortcut className="font-mono tracking-normal text-[#D6D1C9]">{usd(h.value_usd)}</CommandShortcut>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {markets.length > 0 && (
            <CommandGroup heading="Markets">
              {markets
                .filter((m) => !eventIds.has(m.id))
                .map((m) => (
                  <CommandItem key={m.id} value={`market ${m.id} ${m.question}`} onSelect={() => goMarket(m.id)}>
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
          <CommandGroup heading="Go to">
            <CommandItem value="home portfolio net worth" onSelect={() => run(() => navigate('/app'))}>
              <HouseIcon /> Home
            </CommandItem>
            <CommandItem value="markets explore odds" onSelect={() => run(() => navigate('/app/markets'))}>
              <SquaresFourIcon /> Markets
            </CommandItem>
            <CommandItem value="risk simulation drawdown" onSelect={() => run(() => navigate('/app/risk'))}>
              <ChartBarIcon /> Risk
            </CommandItem>
            <CommandItem value="ask belief analyst" onSelect={() => run(() => navigate('/app/ask'))}>
              <SparkleIcon /> Ask
            </CommandItem>
            <CommandItem value="hedges protect" onSelect={() => run(() => navigate('/app/hedges'))}>
              <ShieldIcon /> Hedges
            </CommandItem>
            <CommandItem value="accounts manage" onSelect={() => run(() => navigate('/app/accounts'))}>
              <BriefcaseIcon /> Accounts
            </CommandItem>
            <CommandItem value="developers mcp api" onSelect={() => run(() => navigate('/app/developers'))}>
              <CodeIcon /> Developers & MCP
            </CommandItem>
          </CommandGroup>
          <CommandSeparator />
          <CommandGroup heading="Actions">
            {events[0] && (
              <CommandItem value="hedge top risk protect" onSelect={() => run(() => openHedge(events[0].market.id))}>
                <ShieldIcon className="text-gold" /> Hedge my biggest risk
              </CommandItem>
            )}
            <CommandItem value="connect account broker polymarket" onSelect={() => run(() => navigate('/app/connect'))}>
              <PlusIcon /> Connect an account
            </CommandItem>
            <CommandItem value="connect wallet solana" onSelect={() => run(connectWallet)}>
              <WalletIcon /> Connect a Solana wallet
            </CommandItem>
            {holdings.length > 0 && (
              <CommandItem value="stamp risk receipt attest" onSelect={() => run(() => setAttest(true))}>
                <StampIcon /> Stamp a risk receipt on Solana
              </CommandItem>
            )}
            <CommandItem value="demo maya load" onSelect={() => run(() => void loadDemo().then((ok) => ok && navigate('/app')))}>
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
        </CommandList>
      </Command>
    </CommandDialog>
  )
}
