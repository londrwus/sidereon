// "Ran just now in 7.9 ms" (Pen Platform v4 / Live ms hOzi5): where a simulation result is shown, how fresh and how
// fast it was. A static green dot (no looping animation), mono text in a pill.
import { cn } from '@/lib/utils'

export interface LiveMsProps {
  /** engine time of the run, ms; 0 / null hides the "in X ms" part */
  ms?: number | null
  /** number of simulations, shown as "20,000 simulations" when given */
  paths?: number | null
  className?: string
}

const fmtMs = (ms: number) => (ms >= 100 ? `${Math.round(ms)} ms` : `${ms.toFixed(1)} ms`)

export function LiveMs({ ms, paths, className }: LiveMsProps) {
  const timed = ms != null && Number.isFinite(ms) && ms > 0
  return (
    <span
      className={cn(
        'inline-flex h-7 shrink-0 items-center gap-2 rounded-full border border-[#24311F] bg-[#141A12] px-3 font-mono text-[10.5px] tracking-[0.04em] whitespace-nowrap text-[#A9C9A4]',
        className,
      )}
      title={paths ? `${paths.toLocaleString('en-US')} simulations of the next 90 days, run in your browser` : undefined}
    >
      <span className="size-1.5 shrink-0 rounded-full bg-[#8FBF8A]" aria-hidden />
      Ran just now{timed ? ` in ${fmtMs(ms!)}` : ''}
    </span>
  )
}

export default LiveMs
