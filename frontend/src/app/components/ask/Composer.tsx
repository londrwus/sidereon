// Ask composer (Pen "v3r / Composer" jGVhi): a wide ink panel. Left: + (new conversation, add an event), scope
// ("My portfolio" or one holding), horizon. Right: Ask | What if, how sure you are ("Auto" = read from your words),
// the round gold send button, which turns into stop while Sidereon is thinking.
import { memo, useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowUpIcon, CalendarBlankIcon, CaretDownIcon, CheckIcon, EraserIcon, FolderSimpleIcon, PlusIcon, SquareIcon } from '@phosphor-icons/react'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import type { EventRisk, Holding } from '@/lib/types'
import { cn } from '@/lib/utils'
import { MarketThumb } from '../v2/MarketThumb'
import { AssetLogo } from '../v2/AssetLogo'
import { shortQuestion } from '../../store/risk'

export type AskMode = 'ask' | 'whatif'

export const HORIZON_LABEL: Record<number, string> = { 30: 'Next 30 days', 90: 'Next 90 days', 180: 'Next 6 months', 365: 'Next year' }
export const CONVICTIONS: { v: number | null; label: string; short: string }[] = [
  { v: null, label: 'Read it from my words', short: 'Auto' },
  { v: 0.25, label: 'Unlikely · 25%', short: '25% sure' },
  { v: 0.5, label: 'Coin flip · 50%', short: '50% sure' },
  { v: 0.75, label: 'Likely · 75%', short: '75% sure' },
  { v: 0.9, label: 'Almost sure · 90%', short: '90% sure' },
]

const menu = 'min-w-56 overflow-hidden rounded-[12px] border border-[#2E2A26] bg-[#1A1917] p-1.5 shadow-[0_24px_48px_-12px_rgba(0,0,0,0.6)] ring-0'
const item = 'flex h-9 cursor-pointer gap-2.5 rounded-[8px] px-2.5 text-[13px] text-[#E8E4DD] focus:bg-[#24221F] focus:text-[#F4F2EE] [&_svg]:text-[#C9C3B9]'
const menuLabel = 'px-2.5 pt-1.5 pb-1 font-mono text-[10px] font-normal tracking-[0.08em] text-[#8C8880] uppercase'
const chip = 'm-press flex h-8 items-center gap-[7px] rounded-[8px] border border-[#2E2A26] bg-[#1E1B18] px-2.5 text-[13px] font-medium text-[#D6D1C9] outline-none transition-colors hover:border-[#3A3530] focus-visible:border-[#8A6A3F] data-[state=open]:border-[#4A3B2A]'

function Check({ on }: { on: boolean }) {
  return <CheckIcon className={cn('ml-auto size-3.5', on ? 'opacity-100' : 'opacity-0')} weight="bold" />
}

export interface ComposerProps {
  placeholder: string
  busy: boolean
  onSend: (text: string) => void
  onStop: () => void
  mode: AskMode
  setMode: (m: AskMode) => void
  scope: string | null
  setScope: (s: string | null) => void
  holdings: Holding[]
  horizon: number
  setHorizon: (h: number) => void
  conviction: number | null
  setConviction: (v: number | null) => void
  /** events for the + menu ("add an event to your question") */
  events: EventRisk[]
  canClear: boolean
  onClear: () => void
  /** text pushed in from elsewhere (event cards, follow-ups); consumed once */
  draft?: string
  onDraftTaken?: () => void
  autoFocus?: boolean
  narrow?: boolean
  /** one-line input (a conversation is on screen) */
  compact?: boolean
  className?: string
}

function ComposerImpl(p: ComposerProps) {
  const [text, setText] = useState('')
  const ta = useRef<HTMLTextAreaElement>(null)
  const fit = () => {
    const el = ta.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(160, el.scrollHeight)}px`
  }
  useEffect(() => {
    const el = ta.current
    if (el && !el.value) el.style.height = ''
  }, [p.compact])
  const { draft, onDraftTaken } = p
  useEffect(() => {
    if (!draft) return
    setText(draft)
    onDraftTaken?.()
    requestAnimationFrame(() => {
      fit()
      ta.current?.focus()
    })
  }, [draft, onDraftTaken])
  useEffect(() => {
    if (p.autoFocus && window.matchMedia('(hover: hover)').matches) ta.current?.focus({ preventScroll: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const submit = () => {
    const t = text.trim()
    if (!t || p.busy) return
    p.onSend(t)
    setText('')
    requestAnimationFrame(fit)
  }
  const scopeHolding = p.holdings.find((h) => h.symbol === p.scope)
  const scopeLabel = scopeHolding ? (p.narrow ? scopeHolding.symbol : `My ${scopeHolding.symbol}`) : p.narrow ? 'Portfolio' : 'My portfolio'
  const conv = CONVICTIONS.find((c) => c.v === p.conviction) ?? CONVICTIONS[0]

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
      className={cn(
        'flex flex-col rounded-[14px] border border-[#2E2A26] bg-[#161412]/[0.92] shadow-[0_18px_48px_rgba(0,0,0,0.6)] backdrop-blur-[24px] transition-colors duration-[240ms] focus-within:border-[#3F362C]',
        p.className,
      )}
    >
      <div className="px-4 pt-4 pb-1 sm:px-5 sm:pt-5">
        <textarea
          ref={ta}
          value={text}
          rows={p.narrow && !p.compact ? 2 : 1}
          aria-label="Ask Sidereon"
          maxLength={1000}
          onChange={(e) => {
            setText(e.target.value)
            fit()
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              submit()
            }
          }}
          placeholder={p.placeholder}
          className="block max-h-40 min-h-6 w-full resize-none bg-transparent text-[15px] leading-6 text-text-light outline-none placeholder:text-[#7A756D]"
        />
      </div>
      <div className="flex items-center gap-2 px-3 pt-2.5 pb-3">
        <div className="flex min-w-0 items-center gap-2">
          <DropdownMenu modal={false}>
            <DropdownMenuTrigger
              aria-label="More"
              className="m-press grid size-8 shrink-0 place-items-center rounded-full border border-[#34302B] text-[#B5AFA6] outline-none transition-colors hover:border-[#4A443D] hover:text-text-light focus-visible:border-[#8A6A3F]"
            >
              <PlusIcon className="size-[15px]" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" side="top" sideOffset={10} className={cn(menu, 'w-80')}>
              {p.canClear && (
                <>
                  <DropdownMenuItem className={item} onSelect={p.onClear}>
                    <EraserIcon /> New conversation
                  </DropdownMenuItem>
                  <DropdownMenuSeparator className="my-1 bg-[#2A2724]" />
                </>
              )}
              <DropdownMenuLabel className={menuLabel}>Ask about an event that moves your money</DropdownMenuLabel>
              {p.events.slice(0, 5).map((e) => (
                <DropdownMenuItem
                  key={e.market.id}
                  className={cn(item, 'h-11')}
                  onSelect={() => {
                    setText(`What if “${shortQuestion(e.market.question, 80)}” happens?`)
                    requestAnimationFrame(() => {
                      fit()
                      ta.current?.focus()
                    })
                  }}
                >
                  <MarketThumb market={e.market} size={24} rounded className="rounded-full!" />
                  <span className="truncate">{shortQuestion(e.market.question, 44)}</span>
                </DropdownMenuItem>
              ))}
              {!p.events.length && <div className="px-2.5 py-2 text-[12.5px] text-[#8C8880]">Events show up once your portfolio is read.</div>}
            </DropdownMenuContent>
          </DropdownMenu>

          <DropdownMenu modal={false}>
            <DropdownMenuTrigger className={cn(chip, 'min-w-0')}>
              <FolderSimpleIcon className="size-3.5 shrink-0 text-gold" />
              <span className="truncate">{scopeLabel}</span>
              <CaretDownIcon className="size-[11px] shrink-0 text-[#8C8880]" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" side="top" sideOffset={10} className={cn(menu, 'max-h-80')}>
              <DropdownMenuLabel className={menuLabel}>What to look at</DropdownMenuLabel>
              <DropdownMenuItem className={item} onSelect={() => p.setScope(null)}>
                <FolderSimpleIcon /> My whole portfolio <Check on={!p.scope} />
              </DropdownMenuItem>
              {p.holdings.slice(0, 8).map((h) => (
                <DropdownMenuItem key={h.id} className={item} onSelect={() => p.setScope(h.symbol)}>
                  <AssetLogo symbol={h.symbol} logoUrl={h.logo_url} assetClass={h.asset_class} size={18} />
                  <span className="truncate">{h.name}</span>
                  <Check on={p.scope === h.symbol} />
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>

          {!p.narrow && (
            <DropdownMenu modal={false}>
              <DropdownMenuTrigger className={chip}>
                <CalendarBlankIcon className="size-3.5 shrink-0 text-gold" />
                <span className="whitespace-nowrap">{HORIZON_LABEL[p.horizon] ?? `Next ${p.horizon} days`}</span>
                <CaretDownIcon className="size-[11px] shrink-0 text-[#8C8880]" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" side="top" sideOffset={10} className={menu}>
                <DropdownMenuLabel className={menuLabel}>How far ahead</DropdownMenuLabel>
                {Object.entries(HORIZON_LABEL).map(([h, label]) => (
                  <DropdownMenuItem key={h} className={item} onSelect={() => p.setHorizon(Number(h))}>
                    {label} <Check on={p.horizon === Number(h)} />
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>

        <div className="ml-auto flex shrink-0 items-center gap-2 sm:gap-2.5">
          <div role="radiogroup" aria-label="Answer type" className="flex h-8 items-center gap-0.5 rounded-[8px] border border-[#2A2724] bg-[#0F0E0D] p-[3px]">
            {(
              [
                ['ask', 'Ask', 'Ask anything. A scenario gets odds and your holdings.'],
                ['whatif', 'What if', 'Say what you think will happen: odds and what it does to your money.'],
              ] as const
            ).map(([m, label, title]) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={p.mode === m}
                title={title}
                onClick={() => p.setMode(m)}
                className={cn(
                  'h-full rounded-[6px] px-2.5 text-[13px] font-medium whitespace-nowrap transition-colors duration-[160ms] sm:px-3',
                  p.mode === m ? 'bg-[#2A2622] text-text-light' : 'text-[#8C8880] hover:text-[#D6D1C9]',
                )}
              >
                {label}
              </button>
            ))}
          </div>

          {!p.narrow && (
            <DropdownMenu modal={false}>
              <DropdownMenuTrigger
                title="How sure are you? Used for What if answers."
                className="m-press flex h-8 items-center gap-1.5 rounded-[8px] px-1.5 text-[13px] font-medium whitespace-nowrap text-[#8C8880] outline-none transition-colors hover:text-[#D6D1C9] focus-visible:text-[#D6D1C9] data-[state=open]:text-[#D6D1C9]"
              >
                {conv.short}
                <CaretDownIcon className="size-[11px]" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" side="top" sideOffset={10} className={menu}>
                <DropdownMenuLabel className={menuLabel}>How sure are you?</DropdownMenuLabel>
                {CONVICTIONS.map((c) => (
                  <DropdownMenuItem key={String(c.v)} className={item} onSelect={() => p.setConviction(c.v)}>
                    {c.label} <Check on={c.v === p.conviction} />
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}

          <SendButton busy={p.busy} disabled={!text.trim()} onStop={p.onStop} />
        </div>
      </div>
    </form>
  )
}

function SendButton({ busy, disabled, onStop }: { busy: boolean; disabled: boolean; onStop: () => void }): ReactNode {
  const base =
    'm-press grid size-[34px] shrink-0 place-items-center rounded-full bg-[linear-gradient(180deg,#EBD3A8,#C69A5B)] text-[#121110] shadow-[0_0_14px_rgba(227,199,154,0.25)] transition-opacity duration-[160ms]'
  return busy ? (
    <button type="button" onClick={onStop} aria-label="Stop" className={base}>
      <SquareIcon weight="bold" className="size-3" />
    </button>
  ) : (
    <button type="submit" disabled={disabled} aria-label="Send" className={cn(base, 'disabled:opacity-60')}>
      <ArrowUpIcon weight="bold" className="size-4" />
    </button>
  )
}

export const Composer = memo(ComposerImpl)
