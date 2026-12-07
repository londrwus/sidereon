// Thinking pill (Pen "v3r / Thinking Pill" FwIYT): dot matrix + "Thinking" + the current step, which crossfades when
// the work moves on (real progress: tool calls for the analyst, the belief pipeline's stages on a timer). Below it, the
// steps done so far as a short checklist.
import { memo } from 'react'
import { CheckIcon, CircleIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { DotMatrix } from './DotMatrix'

const PILL_CSS = `@keyframes sd-step{from{opacity:0;transform:translate3d(0,4px,0)}}
.sd-step{animation:sd-step 200ms var(--m-ease) backwards}
@media (prefers-reduced-motion:reduce){.sd-step{animation:none}}`

export interface Step {
  label: string
  /** mono detail after the label: "8 holdings · $124,977" */
  detail?: string
  done: boolean
}

export const ThinkingPill = memo(function ThinkingPill({ step, className }: { step: string; className?: string }) {
  return (
    <div
      role="status"
      aria-label={`Thinking: ${step}`}
      className={cn('m-fade-in inline-flex h-10 max-w-full items-center gap-3 rounded-full border border-[#2E2A26] bg-[#171513]/[0.92] pr-4 pl-3 backdrop-blur-[16px]', className)}
    >
      <style href="sd-ask-pill" precedence="default">
        {PILL_CSS}
      </style>
      <DotMatrix />
      <span className="text-[13px] font-medium text-[#A39E95]">Thinking</span>
      <span className="h-3.5 w-px shrink-0 bg-[#34302B]" />
      <span key={step} className="sd-step truncate font-mono text-[12px] text-[#7A756D]">
        {step}
      </span>
    </div>
  )
})

export function StepList({ steps, className }: { steps: Step[]; className?: string }) {
  if (!steps.length) return null
  return (
    <ul className={cn('flex flex-col gap-2.5 font-mono text-[11.5px] leading-none', className)}>
      {steps.map((s, i) => (
        <li key={`${i}-${s.label}`} className="m-fade-in flex min-w-0 items-center gap-2.5">
          {s.done ? <CheckIcon className="size-3 shrink-0 text-[#8C8880]" weight="bold" /> : <CircleIcon className="size-3 shrink-0 text-[#B5AFA6]" weight="bold" />}
          <span className={cn('truncate', s.done ? 'text-[#8C8880]' : 'text-[#D6D1C9]')}>
            {s.label}
            {s.detail && <span className="text-[#6E6A63]"> · {s.detail}</span>}
          </span>
        </li>
      ))}
    </ul>
  )
}
