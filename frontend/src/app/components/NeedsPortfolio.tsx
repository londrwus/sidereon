import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { SquaresFourIcon } from '@phosphor-icons/react'
import { usePortfolio } from '../store/portfolio'
import { EmptyState, GhostButton, GoldButton, Panel } from './kit'
import { Skeleton } from './v2/Skeleton'

/** Renders children only once there are holdings; otherwise a friendly connect / demo prompt. */
export function NeedsPortfolio({ children, what }: { children: ReactNode; what: string }) {
  const p = usePortfolio((s) => s.portfolio)
  const status = usePortfolio((s) => s.status)
  const loadDemo = usePortfolio((s) => s.loadDemo)
  const demoLoading = usePortfolio((s) => s.demoLoading)
  const navigate = useNavigate()
  if (!p && (status === 'loading' || status === 'idle')) return <Skeleton className="h-96 rounded-xl" />
  if (p?.holdings.length) return <>{children}</>
  return (
    <Panel>
      <EmptyState
        icon={<SquaresFourIcon className="size-5" />}
        title="Connect a portfolio first"
        body={`Sidereon needs to know what you hold to show ${what}. It takes a minute — or explore with Maya's demo portfolio.`}
        action={
          <div className="mt-2 flex flex-wrap justify-center gap-2">
            <GoldButton loading={demoLoading} onClick={() => void loadDemo()}>
              Try Maya’s demo portfolio
            </GoldButton>
            <GhostButton onClick={() => navigate('/app/connect')}>Connect an account</GhostButton>
          </div>
        }
      />
    </Panel>
  )
}
