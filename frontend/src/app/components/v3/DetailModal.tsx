// Every detail view (Pen App v3r / Detail Modal TlF0y): a centred ~760 window in the HedgeTicket look. Header = thumb,
// mono eyebrow, serif title, mono meta, close X; body = one or two columns; footer = quiet actions left, "Not now" and
// one accent CTA right, a tiny mono disclaimer. Under 640 px it is a bottom sheet (drag handle, same content). Radix
// Dialog underneath (Popup): Esc / scrim close, focus trap, scroll lock. Never a side drawer.
import type { ReactNode } from 'react'
import { XIcon } from '@phosphor-icons/react'
import { Popup, PopupContent, PopupDescription, PopupTitle } from '@/components/ui/popup'
import { cn } from '@/lib/utils'
import { useNarrow } from '../kit'

export interface DetailModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 52 px painting / logo / object on the header's left */
  thumb?: ReactNode
  /** mono eyebrow: "Protection · Solana · Jupiter" (the part after the first dot is gold) */
  eyebrow?: ReactNode
  eyebrowGold?: ReactNode
  title: ReactNode
  titleClassName?: string
  /** mono caption under the title */
  meta?: ReactNode
  /** two-column body (stacked on narrow screens); `children` renders full width below them */
  left?: ReactNode
  right?: ReactNode
  children?: ReactNode
  /** quiet actions on the footer's left (Share link, Open market) */
  actions?: ReactNode
  /** the one accent CTA (a <button className="btn btn-lg btn-accent"> or link) */
  cta?: ReactNode
  /** "Not now" label; false hides it */
  dismissLabel?: string | false
  /** tiny mono line under the footer */
  fine?: ReactNode
  /** desktop width in px (default 760) */
  width?: number
  className?: string
}

const shell = 'border-[#2E2B27] bg-[#121110]'

export function DetailModal({
  open,
  onOpenChange,
  thumb,
  eyebrow,
  eyebrowGold,
  title,
  titleClassName,
  meta,
  left,
  right,
  children,
  actions,
  cta,
  dismissLabel = 'Not now',
  fine,
  width = 760,
  className,
}: DetailModalProps) {
  const sheet = useNarrow(639)
  const close = () => onOpenChange(false)
  const twoCol = left != null || right != null
  return (
    <Popup open={open} onOpenChange={onOpenChange}>
      <PopupContent
        // bottom sheet on phones: same Radix dialog, slides up from the edge (transform only)
        data-side={sheet ? 'bottom' : undefined}
        className={cn(
          shell,
          sheet && 'm-sheet top-auto bottom-0 left-0 max-h-[92dvh] w-full translate-x-0 translate-y-0 rounded-b-none border-x-0 border-b-0',
          className,
        )}
        style={sheet ? undefined : { maxWidth: `min(${width}px, calc(100vw - 2rem))` }}
      >
        {sheet && <span aria-hidden className="mx-auto mt-2.5 h-1 w-10 shrink-0 rounded-full bg-[#3A3734]" />}
        <div className={cn('relative shrink-0 border-b border-[#221F1C] px-5 pb-5 sm:px-7 sm:pt-6', sheet ? 'pt-3' : 'pt-6')}>
          <button
            onClick={close}
            className="absolute top-4 right-4 grid size-9 place-items-center rounded-[10px] border border-[#2A2724] bg-[#1C1B19] text-text-dim transition-colors hover:bg-white/5 hover:text-text-light sm:top-5 sm:right-5"
            aria-label="Close"
          >
            <XIcon className="size-4" />
          </button>
          <div className="flex items-center gap-3.5 pr-11">
            {thumb && <div className="hidden shrink-0 sm:block">{thumb}</div>}
            <div className="min-w-0">
              {(eyebrow || eyebrowGold) && (
                <div className="flex flex-wrap items-center gap-x-2 font-mono text-[10px] tracking-[0.1em] uppercase">
                  {eyebrow && <span className="text-[#A9A49B]">{eyebrow}</span>}
                  {eyebrow && eyebrowGold && <span className="text-[#5E5A54]">·</span>}
                  {eyebrowGold && <span className="text-gold">{eyebrowGold}</span>}
                </div>
              )}
              <PopupTitle className={cn('mt-1 line-clamp-2 font-display text-[22px] leading-[1.15] font-normal text-text-light sm:text-[26px]', titleClassName)}>{title}</PopupTitle>
              {meta ? (
                <PopupDescription className="mt-1.5 truncate font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase">{meta}</PopupDescription>
              ) : (
                <PopupDescription className="sr-only">Details</PopupDescription>
              )}
            </div>
          </div>
        </div>

        {twoCol && (
          <div className="grid shrink-0 gap-6 px-5 py-6 sm:px-7 md:grid-cols-2 md:gap-7">
            <div className="min-w-0 space-y-5">{left}</div>
            <div className="min-w-0 space-y-4">{right}</div>
          </div>
        )}
        {children != null && <div className={cn('shrink-0 px-5 sm:px-7', twoCol ? 'pb-6' : 'py-6')}>{children}</div>}

        {(cta || actions || dismissLabel !== false || fine) && (
          <div className="sticky bottom-0 z-10 mt-auto shrink-0 space-y-3 border-t border-[#221F1C] bg-[#121110] px-5 py-5 sm:px-7">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
              {actions && <div className="flex min-w-0 flex-wrap items-center gap-x-5 gap-y-2 text-[13px] text-text-dim">{actions}</div>}
              <div className={cn('flex gap-2', sheet ? 'w-full' : 'ml-auto')}>
                {dismissLabel !== false && (
                  <button className={cn('btn btn-lg btn-secondary-dark', sheet && 'flex-1')} onClick={close}>
                    {dismissLabel}
                  </button>
                )}
                {cta && <div className={cn('flex', sheet ? 'flex-1 [&>*]:flex-1' : '[&>*]:min-w-[200px]')}>{cta}</div>}
              </div>
            </div>
            {fine && <p className="font-mono text-[9.5px] leading-relaxed tracking-[0.06em] text-[#5E5B56] uppercase sm:text-center">{fine}</p>}
          </div>
        )}
      </PopupContent>
    </Popup>
  )
}

/** A quiet footer action: icon + label, no border. */
export function QuietAction({ icon, children, onClick, href }: { icon?: ReactNode; children: ReactNode; onClick?: () => void; href?: string }) {
  const cls = 'inline-flex items-center gap-1.5 text-[13px] text-text-dim transition-colors hover:text-text-light [&>svg]:size-4'
  return href ? (
    <a href={href} target="_blank" rel="noreferrer" className={cls}>
      {icon}
      {children}
    </a>
  ) : (
    <button type="button" onClick={onClick} className={cls}>
      {icon}
      {children}
    </button>
  )
}

/** "BAD CASE NOW" over a big serif number: the key-number box in a modal's left column. */
export function KeyNumber({ label, children, className }: { label: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <span className="truncate font-mono text-[9.5px] tracking-[0.1em] text-[#A9A49B] uppercase">{label}</span>
      <span className="tabular truncate font-display text-[26px] leading-none text-text-light">{children}</span>
    </div>
  )
}

export default DetailModal
