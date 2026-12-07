// Defines one word on hover / focus (Pen Platform v4 / Glossary Tooltip CwdDc): a light card with a mono coral eyebrow
// (the word) and one plain sentence. The trigger is the word itself with a small info mark.
import type { ReactNode } from 'react'
import { InfoIcon } from '@phosphor-icons/react'
import { Tooltip as TooltipPrimitive } from 'radix-ui'
import { cn } from '@/lib/utils'

/** Plain definitions used across the platform (simulations, never "futures"). */
export const GLOSSARY = {
  bad90: { word: 'Bad 90 days', body: 'In 1 of 20 of our 20,000 simulations you lose this much or more over the next 90 days.' },
  badCase: { word: 'Bad case', body: 'In 1 of 20 simulations you lose this much or more by the end of the period.' },
  covered: { word: 'Covered', body: 'The share of your biggest event losses that protection you hold would pay back.' },
  simulations: { word: 'Simulations', body: '20,000 possible next 90 days, drawn from live market odds and your holdings, run in your browser.' },
} as const

export interface GlossaryProps {
  /** the defined word, shown as the card's eyebrow */
  word: string
  /** one sentence */
  children: ReactNode
  /** the trigger text (defaults to `word`) */
  label?: ReactNode
  className?: string
  /** hide the small info mark */
  bare?: boolean
}

export function Glossary({ word, children, label, className, bare }: GlossaryProps) {
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>
        <span tabIndex={0} className={cn('inline-flex cursor-help items-center gap-1 outline-none focus-visible:underline', className)}>
          {label ?? word}
          {!bare && <InfoIcon className="size-3.5 shrink-0 opacity-70" aria-hidden />}
        </span>
      </TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          side="top"
          sideOffset={8}
          collisionPadding={12}
          className="m-fade-in m-pop z-[60] w-[260px] rounded-[10px] bg-[#F2EEE6] px-3.5 py-3 text-[#1A1816] shadow-[0_16px_40px_rgba(0,0,0,0.45)]"
        >
          <div className="font-mono text-[9.5px] tracking-[0.12em] text-[#C0573A] uppercase">{word}</div>
          <p className="mt-1.5 text-[13px] leading-[1.4] normal-case tracking-normal">{children}</p>
          <TooltipPrimitive.Arrow className="fill-[#F2EEE6]" width={10} height={5} />
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  )
}

export default Glossary
