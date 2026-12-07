// A status chip in Today's hero (Pen Platform v4 / Status Chip LkhbH): a small icon or gauge, the text, an optional
// mono tag ("1 IN 20") and a caret. Each chip opens one place: a route (`to`) or a modal (`onClick`).
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { CaretRightIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'

export interface StatusChipProps {
  icon?: ReactNode
  children: ReactNode
  /** mono tag after the text: "1 in 20" */
  tag?: ReactNode
  tagTone?: 'down' | 'gold' | 'dim'
  to?: string
  onClick?: () => void
  title?: string
  className?: string
}

const TAG: Record<NonNullable<StatusChipProps['tagTone']>, string> = {
  down: 'bg-[#D9775C]/14 text-[#E58C72]',
  gold: 'bg-[#E3C79A]/12 text-gold-light',
  dim: 'bg-[#232120] text-text-dim',
}

export function StatusChip({ icon, children, tag, tagTone = 'down', to, onClick, title, className }: StatusChipProps) {
  const cls = cn(
    'group m-press inline-flex h-8 min-w-0 shrink-0 items-center gap-1.5 rounded-full border border-[#2A2724] bg-[#1A1917] pr-2 pl-1 text-[12.5px] whitespace-nowrap text-text-light transition-colors hover:border-[#3A3632]',
    !icon && 'pl-3',
    className,
  )
  const body = (
    <>
      {icon && <span className="grid size-6 shrink-0 place-items-center">{icon}</span>}
      <span className="min-w-0 truncate">{children}</span>
      {tag != null && <span className={cn('shrink-0 rounded-[4px] px-1.5 py-[3px] font-mono text-[9.5px] leading-none tracking-[0.1em] uppercase', TAG[tagTone])}>{tag}</span>}
      <CaretRightIcon className="size-3 shrink-0 text-[#6B6862] transition-colors group-hover:text-text-dim" />
    </>
  )
  return to ? (
    <Link to={to} className={cls} title={title}>
      {body}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={cls} title={title}>
      {body}
    </button>
  )
}

/** A tiny static ring filled to `value` (0..1): the coverage chip's gauge. No animation. */
export function MiniGauge({ value, size = 18 }: { value: number; size?: number }) {
  const v = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0))
  const stroke = 2.5
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90" aria-hidden>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#2F2C29" strokeWidth={stroke} />
      {v > 0 && <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#E3C79A" strokeWidth={stroke} strokeLinecap="round" strokeDasharray={`${c * v} ${c}`} />}
    </svg>
  )
}

/** Round tinted icon well for a chip: coral (risk), green (autopilot), neutral (simulations). */
export function ChipIcon({ children, tone = 'dim' }: { children: ReactNode; tone?: 'down' | 'up' | 'dim' }) {
  return (
    <span
      className={cn(
        'grid size-6 place-items-center rounded-full [&>svg]:size-3.5',
        tone === 'down' ? 'bg-[#D9775C]/14 text-[#E58C72]' : tone === 'up' ? 'bg-[#8FBF8A]/12 text-[#8FBF8A]' : 'bg-[#232120] text-[#A9A49B]',
      )}
    >
      {children}
    </span>
  )
}

export default StatusChip
