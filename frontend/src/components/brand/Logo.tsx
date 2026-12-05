import { cn } from '@/lib/utils'

const ROWS: [number, number][] = [
  [3, 1],
  [3, 1],
  [2, 3],
  [0, 7],
  [2, 3],
  [3, 1],
  [3, 1],
]

export function LogoMark({ className, size = 22 }: { className?: string; size?: number }) {
  return (
    <svg viewBox="0 0 28 28" width={size} height={size} className={cn('shrink-0', className)} aria-hidden>
      {ROWS.map(([start, width], i) => (
        <rect key={i} x={start * 4} y={i * 4} width={width * 4} height={4} fill="currentColor" />
      ))}
    </svg>
  )
}

export function Logo({ className, markClassName, size = 22 }: { className?: string; markClassName?: string; size?: number }) {
  return (
    <span className={cn('inline-flex items-center gap-2.5', className)}>
      <LogoMark size={size} className={markClassName} />
      <span className="font-display text-[1.35em] font-semibold leading-none tracking-[-0.01em]">Sidereon</span>
    </span>
  )
}
