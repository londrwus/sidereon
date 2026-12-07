// Belief composer (platform v3, Pen "v3 / Belief Composer" GCV4o): "I think..." input + painting chips. A chip cycles
// through its outcome that hurts you -> the other outcome -> off; free text is answered by the caller (Ask's belief
// call) and lands as a chip. Labels only: the cone above / beside it shows the effect.
import { memo, useState, type ReactNode } from 'react'
import { SparkleIcon } from '@phosphor-icons/react'
import { cn } from '@/lib/utils'
import { Orbit } from '../../motion'
import { useNarrow } from '../kit'
import { MarketThumb } from '../v2/MarketThumb'

export interface BeliefChip {
  market_id: string
  /** short plain title: "Recession", "BTC < $45k" */
  title: string
  image: string
  category?: string | null
  /** the outcome that hurts the portfolio: the first tap picks it */
  bad: 'yes' | 'no'
  /** the full market question (hover) */
  full?: string
}

export interface BeliefComposerProps {
  chips: BeliefChip[]
  /** market id -> forced probability (1 = YES, 0 = NO) */
  value: Record<string, number>
  onToggle: (marketId: string, next: 'yes' | 'no' | null) => void
  /** free text: map it to a market (the caller's LLM call) */
  onAsk?: (text: string) => void
  busy?: boolean
  /** one mono line under the chips (what the text was read as, or an error) */
  note?: ReactNode
  placeholder?: string
  className?: string
}

const sideOf = (p: number | undefined): 'yes' | 'no' | null => (p == null ? null : p >= 0.5 ? 'yes' : 'no')

function BeliefComposerImpl({ chips, value, onToggle, onAsk, busy, note, placeholder, className }: BeliefComposerProps) {
  const narrow = useNarrow(480)
  const hint = placeholder ?? (narrow ? 'I think… a recession hits' : 'I think… a recession hits next year')
  const [text, setText] = useState('')
  const submit = () => {
    const t = text.trim()
    if (t && onAsk && !busy) onAsk(t)
  }
  return (
    <div className={cn('flex flex-col gap-3', className)}>
      <form
        className="flex h-14 items-center gap-3 rounded-[12px] border border-[#2A2724] bg-[#121110] pr-2 pl-4 transition-colors focus-within:border-[#4A3B2A]"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <SparkleIcon className="size-[18px] shrink-0 text-gold-light" weight="duotone" />
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={hint}
          aria-label="Your belief"
          maxLength={200}
          className="h-full min-w-0 flex-1 bg-transparent text-[14.5px] text-text-light outline-none placeholder:text-[#8C8880]"
        />
        <button type="submit" className="btn btn-md btn-secondary-dark shrink-0" disabled={!text.trim() || busy}>
          {busy && <Orbit size={14} label="Reading your belief" />}
          <span className="hidden sm:inline">See my future</span>
          <span className="sm:hidden">See</span>
        </button>
      </form>
      <div className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1 [scrollbar-width:none] sm:flex-wrap sm:overflow-visible">
        {chips.map((c, i) => {
          const side = sideOf(value[c.market_id])
          const shown = side ?? c.bad
          const next = side == null ? c.bad : side === c.bad ? (c.bad === 'yes' ? 'no' : 'yes') : null
          return (
            <button
              key={c.market_id}
              type="button"
              aria-pressed={side != null}
              onClick={() => onToggle(c.market_id, next)}
              title={`${c.full ? `${c.full}\n` : ''}${side ? `Tap: ${next ? `switch to ${next.toUpperCase()}` : 'clear'}` : `Tap: what if ${c.bad.toUpperCase()}`}`}
              className={cn(
                'm-enter m-press flex h-9 shrink-0 items-center gap-2 rounded-full border py-1 pr-3 pl-1 transition-colors duration-[240ms]',
                side ? 'border-[#8A6A3F] bg-[#241D16]' : 'border-[#2A2724] bg-[#141312] hover:border-[#3A3229]',
              )}
              style={{ ['--i' as string]: i, ['--m-delay' as string]: '80ms' }}
            >
              <MarketThumb market={{ image: c.image, category: c.category ?? 'other', question: c.title }} size={26} rounded className="rounded-full!" />
              <span className={cn('text-[13px] whitespace-nowrap', side ? 'text-text-light' : 'text-[#D8D4CC]')}>{c.title}</span>
              <span
                className={cn(
                  'font-mono text-[9.5px] tracking-[0.08em] transition-opacity duration-[240ms]',
                  shown === 'yes' ? 'text-[#A9BF8A]' : 'text-[#D9775C]',
                  side ? 'opacity-100' : 'opacity-60',
                )}
              >
                {shown.toUpperCase()}
              </span>
            </button>
          )
        })}
      </div>
      {note && <div className="m-fade-in font-mono text-[10.5px] tracking-[0.06em] text-[#8C8880] uppercase">{note}</div>}
    </div>
  )
}

export const BeliefComposer = memo(BeliefComposerImpl)
export default BeliefComposer
