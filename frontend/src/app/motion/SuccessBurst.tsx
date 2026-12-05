// Success moment (Pen "App motion v1", row 10): disc pops, check strokes in, one bronze ring expands and fades,
// then the text rises in. Pure CSS, plays once on mount, never loops.
import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

export function SuccessBurst({ size = 56, title, detail, className }: { size?: number; title?: ReactNode; detail?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex flex-col items-center gap-3 text-center', className)}>
      <span className="relative grid place-items-center" style={{ width: size, height: size }}>
        <span aria-hidden className="m-burst-ring absolute inset-0 rounded-full border border-gold-light" />
        <span aria-hidden className="m-burst-disc absolute inset-0 rounded-full border border-gold bg-[rgba(198,154,91,0.12)]" />
        <svg viewBox="0 0 24 24" width={size * 0.5} height={size * 0.5} className="relative" role="img" aria-label="Done">
          <path className="m-burst-check" pathLength={1} d="M5.5 12.5l4.2 4.2L18.5 7.8" fill="none" stroke="#E3C79A" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
      {title && <div className="m-burst-text font-display text-[24px] leading-tight text-text-light">{title}</div>}
      {detail && (
        <div className="m-burst-text text-[13px] text-text-dim" style={{ animationDelay: '500ms' }}>
          {detail}
        </div>
      )}
    </div>
  )
}
