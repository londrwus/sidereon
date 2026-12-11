// Platform v4 Avatar Menu (Pen Nrxlj): everything that is not a tab. Who (name + "N accounts · $net worth"),
// Accounts, Proof of risk, Developers & MCP, Alerts to chat, then the demo / own-portfolio switches and Sign out.
import { useNavigate } from 'react-router-dom'
import { ArrowCounterClockwiseIcon, ArrowsLeftRightIcon, BankIcon, ChatCircleDotsIcon, CodeIcon, CompassIcon, PlusCircleIcon, SignOutIcon, SparkleIcon, StampIcon, UserCircleIcon } from '@phosphor-icons/react'
import { usd } from '@/lib/format'
import { useWallet } from '@/lib/wallet'
import { cn } from '@/lib/utils'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { personaName, usePortfolio } from '../../store/portfolio'
import { useChatAlerts } from '../ChatAlerts'

const item =
  'flex h-[42px] cursor-pointer gap-3 rounded-none px-4 text-[14px] text-[#E8E4DD] focus:bg-[#24221F] focus:text-[#F4F2EE] [&_svg:not([class*=size-])]:size-[17px] [&_svg]:text-[#C9C3B9]'

function Meta({ children }: { children: string }) {
  return <span className="ml-auto font-mono text-[11px] text-[#6B6862] uppercase">{children}</span>
}

export function AvatarMenu() {
  const navigate = useNavigate()
  const isDemo = usePortfolio((s) => s.isDemo)
  const demoPersona = usePortfolio((s) => s.demoPersona)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const exitDemo = usePortfolio((s) => s.exitDemo)
  const accounts = usePortfolio((s) => s.portfolio?.accounts.length ?? 0)
  const worth = usePortfolio((s) => s.portfolio?.total_value_usd ?? 0)
  const chat = useChatAlerts((s) => s.status)
  const openChat = useChatAlerts((s) => s.setOpen)
  const { connected, disconnect } = useWallet()
  const linked = chat ? (['telegram', 'whatsapp'] as const).filter((c) => chat[c].linked) : []
  const name = isDemo ? personaName(demoPersona) : 'You'
  const meta = `${accounts} account${accounts === 1 ? '' : 's'}${worth > 0 ? ` · ${usd(worth)}` : ''}`

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button aria-label="Account menu" className="m-press size-8 shrink-0 overflow-hidden rounded-full ring-1 ring-[#E3C79A]/35 transition-[box-shadow] hover:ring-[#E3C79A]/70">
          <img src="/assets/app/avatar.webp" alt="" className="size-full object-cover" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        sideOffset={14}
        collisionPadding={8}
        className="w-72 overflow-hidden rounded-[14px] border border-[#2E2B27] bg-[#1A1917] p-0 pb-2 shadow-[0_24px_48px_-12px_rgba(0,0,0,0.6)] ring-0"
      >
        <div className="flex items-center gap-3 border-b border-[#2A2724] p-4">
          <img src="/assets/app/avatar.webp" alt="" className="size-10 shrink-0 rounded-full object-cover" />
          <div className="min-w-0">
            <div className="truncate text-[15px] font-semibold text-[#F4F2EE]">{name}</div>
            <div className="mt-[3px] truncate font-mono text-[10px] tracking-[0.06em] text-[#8C8880] uppercase">{meta}</div>
          </div>
        </div>
        <div className="py-2">
          <DropdownMenuItem className={item} onSelect={() => navigate('/app/accounts')}>
            <BankIcon /> Accounts
            {accounts > 0 && <Meta>{String(accounts)}</Meta>}
          </DropdownMenuItem>
          <DropdownMenuItem className={item} onSelect={() => navigate('/app/verify')}>
            <StampIcon /> Proof of risk
          </DropdownMenuItem>
          <DropdownMenuItem className={item} onSelect={() => navigate('/app/developers')}>
            <CodeIcon /> Developers &amp; MCP
          </DropdownMenuItem>
          <DropdownMenuItem className={item} onSelect={() => openChat(true)}>
            <ChatCircleDotsIcon /> Alerts to chat
            {chat !== undefined && <Meta>{linked.length ? linked.join(' + ') : 'off'}</Meta>}
          </DropdownMenuItem>
          <DropdownMenuItem className={cn(item, 'md:hidden')} onSelect={() => navigate('/app/explore')}>
            <CompassIcon /> Explore markets
          </DropdownMenuItem>
        </div>
        <div className="h-px bg-[#2A2724]" />
        <div className="pt-2">
          {isDemo ? (
            <>
              <DropdownMenuItem className={item} onSelect={() => void exitDemo().then((p) => navigate(p?.accounts.length ? '/app' : '/app/connect'))}>
                <UserCircleIcon /> Use my own portfolio
              </DropdownMenuItem>
              <DropdownMenuItem className={item} onSelect={() => navigate('/app/connect')}>
                <ArrowsLeftRightIcon /> Switch demo
              </DropdownMenuItem>
              <DropdownMenuItem className={item} onSelect={() => void loadDemo(demoPersona ?? 'maya').then((ok) => ok && navigate('/app'))}>
                <ArrowCounterClockwiseIcon /> Reset {name}’s demo
              </DropdownMenuItem>
            </>
          ) : (
            <>
              <DropdownMenuItem className={item} onSelect={() => navigate('/app/connect')}>
                <PlusCircleIcon /> Add an account
              </DropdownMenuItem>
              <DropdownMenuItem className={item} onSelect={() => navigate('/app/connect')}>
                <SparkleIcon /> Try a demo portfolio
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuItem
            className={item}
            onSelect={() => {
              if (connected) void disconnect().catch(() => undefined)
              if (isDemo) void exitDemo()
              navigate('/')
            }}
          >
            <SignOutIcon /> Sign out
          </DropdownMenuItem>
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
