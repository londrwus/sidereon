// Portfolio (/app/portfolio): everything the user holds in one place, built from Today's own blocks
// (components/portfolio, shared with Today, nothing duplicated). Title + total; holdings (wide) | allocation and
// accounts; your bets + idle money; best mix for gain. All reads are the cached stores: a revisit makes no request.
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { pct, relativeTime, usd } from '@/lib/format'
import { cn } from '@/lib/utils'
import { BigMoney, EmptyState, GhostButton } from '../components/kit'
import { Skeleton } from '../components/v2/Skeleton'
import { AccountsStack } from '../components/v3/AccountsStack'
import { BestMixCard } from '../components/v3/BestMix'
import { AccountsCard } from '../components/portfolio/Accounts'
import { Allocation } from '../components/portfolio/Allocation'
import { BetsAndIdle } from '../components/portfolio/BetsAndIdle'
import { Holdings } from '../components/portfolio/Holdings'
import { Eyebrow, Signed, useMd } from '../components/portfolio/parts'
import { usePortfolioKey } from '../hooks/useWhatIf'
import { usePortfolio } from '../store/portfolio'
import { useRisk } from '../store/risk'
import { Stagger, StaggerItem, useFirstVisit } from '../motion'

export default function Portfolio() {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const eventsStatus = useRisk((s) => s.eventsStatus)
  const loadEvents = useRisk((s) => s.loadEvents)
  const key = usePortfolioKey()
  const navigate = useNavigate()
  const md = useMd()
  const firstVisit = useFirstVisit('portfolio-total')

  // the "event that moves it" column: the same cached events Today uses (loaded once per portfolio)
  useEffect(() => {
    if (p?.holdings.length && eventsStatus === 'idle') void loadEvents()
  }, [p?.holdings.length, eventsStatus, loadEvents])

  if (!p)
    return status === 'error' ? (
      <EmptyState title="We couldn’t read your portfolio" body="The connection dropped. Your data is safe; try again in a moment." action={<GhostButton onClick={() => void usePortfolio.getState().load()}>Try again</GhostButton>} />
    ) : (
      <div className="flex flex-col gap-6">
        <Skeleton className="h-10 w-72" />
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
          <Skeleton className="h-[520px] rounded-xl" />
          <Skeleton className="h-[520px] rounded-xl" />
        </div>
      </div>
    )

  const last = p.accounts.reduce((m, a) => (a.last_synced > m ? a.last_synced : m), '')
  const n = p.accounts.length

  return (
    <Stagger once="portfolio" className="flex flex-col gap-6">
      <StaggerItem i={0} className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="flex min-w-0 flex-col gap-2">
          <Eyebrow>
            {p.holdings.length} holding{p.holdings.length === 1 ? '' : 's'} · {n} account{n === 1 ? '' : 's'} · synced {relativeTime(last)}
          </Eyebrow>
          <h1 className="font-display text-[30px] leading-[1.05] text-text-light md:text-[36px]">Your portfolio</h1>
        </div>
        <div className={cn('flex items-end gap-6', !md && 'w-full justify-between')}>
          <div className={cn('flex flex-col gap-1', md ? 'items-end' : 'items-start')}>
            <BigMoney value={p.total_value_usd} animateIn={firstVisit} className="text-[38px] md:text-[44px]" decimalsClassName="text-[#5E5A54]" />
            <Signed v={p.change_24h_usd} className="font-mono text-[12.5px]">
              {usd(p.change_24h_usd, { sign: true, cents: true })} ({pct(p.change_24h_pct / 100, { sign: true, digits: 2 })}) today
            </Signed>
          </div>
          {md && (
            <div className="mb-1 flex items-center gap-4 border-l border-[#2A2724] pl-6">
              <AccountsStack accounts={p.accounts} />
              <button onClick={() => navigate('/app/connect')} className="btn btn-md btn-secondary m-press">
                + Add account
              </button>
            </div>
          )}
        </div>
      </StaggerItem>

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
        <StaggerItem i={1}>
          <Holdings p={p} showAll />
        </StaggerItem>
        <div className="flex flex-col gap-6">
          <StaggerItem i={2}>
            <Allocation p={p} />
          </StaggerItem>
          <StaggerItem i={3} className="flex flex-col">
            <AccountsCard p={p} />
          </StaggerItem>
        </div>
      </div>

      <StaggerItem i={4}>
        <BetsAndIdle />
      </StaggerItem>

      <StaggerItem i={5}>
        <BestMixCard portfolioKey={key} />
      </StaggerItem>
    </Stagger>
  )
}
