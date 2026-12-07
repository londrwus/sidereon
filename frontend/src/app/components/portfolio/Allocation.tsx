// Allocation donut card (moved from Today; shared by Today and the Portfolio tab). The donut (recharts) loads off the
// critical path: the hero value, cone and plan paint first.
import { lazy, Suspense } from 'react'
import type { Portfolio as P } from '@/lib/types'
import { Skeleton, SkeletonText } from '../v2/Skeleton'
import { usePortfolio } from '../../store/portfolio'
import { Card, Eyebrow } from './parts'

const loadDonut = () => import('../v2/AllocationDonut')
const AllocationDonut = lazy(loadDonut)
// Fetch the chart chunks as soon as there is a portfolio with holdings to chart (in parallel with the screen's first
// render), but never for an empty portfolio (onboarding) or while /portfolio is still loading on a slow link.
if (typeof window !== 'undefined') {
  const warm = () => void loadDonut()
  if (usePortfolio.getState().portfolio?.holdings.length) warm()
  else {
    const off = usePortfolio.subscribe((st) => {
      if (st.portfolio?.holdings.length) {
        off()
        warm()
      }
    })
  }
}

export function Allocation({ p }: { p: P }) {
  return (
    <Card className="flex flex-col gap-4 p-5">
      <Eyebrow>Allocation</Eyebrow>
      <Suspense
        fallback={
          <div className="flex items-center gap-6">
            <Skeleton className="shrink-0 rounded-full" style={{ width: 124, height: 124 }} />
            <SkeletonText lines={4} className="flex-1" />
          </div>
        }
      >
        <AllocationDonut holdings={p.holdings} size={124} />
      </Suspense>
    </Card>
  )
}

export default Allocation
