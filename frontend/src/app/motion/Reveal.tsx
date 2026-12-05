// Skeleton -> content crossfade (Pen "App motion v1", row 06). Both share one grid cell, so nothing jumps.
// When the data is already there at mount (cached revisit), content renders directly with no animation.
import { useEffect, useState, type ReactNode } from 'react'
import { cn } from '@/lib/utils'

type Phase = 'skeleton' | 'fading' | 'done'

export function Reveal({ ready, skeleton, children, className }: { ready: boolean; skeleton: ReactNode; children: ReactNode; className?: string }) {
  const [phase, setPhase] = useState<Phase>(ready ? 'done' : 'skeleton')
  if (ready && phase === 'skeleton') setPhase('fading')
  if (!ready && phase !== 'skeleton') setPhase('skeleton')
  useEffect(() => {
    if (phase !== 'fading') return
    const t = setTimeout(() => setPhase('done'), 260)
    return () => clearTimeout(t)
  }, [phase])
  return (
    <div className={cn('grid grid-cols-[minmax(0,1fr)]', className)}>
      <div className={cn('col-start-1 row-start-1 min-w-0', phase === 'fading' && 'm-fade-in')}>{ready ? children : null}</div>
      {phase !== 'done' && (
        <div aria-hidden className={cn('col-start-1 row-start-1 min-w-0', phase === 'fading' && 'm-fade-out')}>
          {skeleton}
        </div>
      )}
    </div>
  )
}
