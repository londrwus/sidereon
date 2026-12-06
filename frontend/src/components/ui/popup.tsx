import * as React from 'react'
import { cn } from 'cn'
import { Dialog as PopupPrimitive } from 'radix-ui'

function Popup(props: React.ComponentProps<typeof PopupPrimitive.Root>) {
  return <PopupPrimitive.Root data-slot="popup" {...props} />
}

/** Centered window over a dimmed app. Scrolls inside itself when taller than the screen. */
function PopupContent({ className, children, ...props }: React.ComponentProps<typeof PopupPrimitive.Content>) {
  return (
    <PopupPrimitive.Portal>
      <PopupPrimitive.Overlay className="m-scrim fixed inset-0 z-50 bg-black/65" />
      <PopupPrimitive.Content
        data-slot="popup-content"
        className={cn(
          'm-pop fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100dvh-2rem)] w-[calc(100%-1.5rem)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-y-auto overscroll-contain rounded-[18px] border border-[#2E2B27] bg-[#121110] text-sm text-popover-foreground shadow-[0_30px_80px_rgba(0,0,0,0.7),inset_0_1px_0_rgba(255,255,255,0.05)] outline-none sm:max-h-[calc(100dvh-4rem)]',
          className,
        )}
        {...props}
      >
        {children}
      </PopupPrimitive.Content>
    </PopupPrimitive.Portal>
  )
}

const PopupTitle = PopupPrimitive.Title
const PopupDescription = PopupPrimitive.Description

export { Popup, PopupContent, PopupDescription, PopupTitle }
