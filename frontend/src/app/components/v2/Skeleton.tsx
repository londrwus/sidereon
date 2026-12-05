import type { CSSProperties } from 'react'
import { cn } from '@/lib/utils'

/** Static loading block (no pulse loop: an idle skeleton costs no frames). Pair with <Reveal> from ../../motion. */
export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return <div aria-hidden className={cn('rounded-md bg-[#201E1C]', className)} style={style} />
}

/** A few lines of text-shaped skeleton. */
export function SkeletonText({ lines = 2, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn('flex flex-col gap-2', className)} aria-hidden>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className="h-3" style={{ width: `${i === lines - 1 ? 55 : 90 - i * 8}%` }} />
      ))}
    </div>
  )
}

/** Row list skeleton: logo + two lines + right value, as in holdings / accounts / events lists. */
export function SkeletonRows({ rows = 4, logo = 32, className }: { rows?: number; logo?: number; className?: string }) {
  return (
    <div className={cn('flex flex-col', className)} aria-busy aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3 border-b border-[#211F1D] py-3 last:border-0">
          <Skeleton className="shrink-0 rounded-full" style={{ width: logo, height: logo }} />
          <div className="flex flex-1 flex-col gap-1.5">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-2.5 w-36" />
          </div>
          <Skeleton className="h-3 w-16" />
        </div>
      ))}
    </div>
  )
}

/** Market card shaped skeleton. */
export function SkeletonCard({ className }: { className?: string }) {
  return (
    <div className={cn('overflow-hidden rounded-xl border border-[#2A2724] bg-[#161514]', className)} aria-hidden>
      <Skeleton className="h-[118px] rounded-none" />
      <div className="flex flex-col gap-3 p-4">
        <Skeleton className="h-3.5 w-4/5" />
        <Skeleton className="h-7 w-20" />
        <Skeleton className="h-1 w-full" />
        <div className="grid grid-cols-2 gap-2">
          <Skeleton className="h-9" />
          <Skeleton className="h-9" />
        </div>
      </div>
    </div>
  )
}

export default Skeleton
