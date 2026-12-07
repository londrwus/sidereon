// Ask background (Pen "App v3r / Ask" A36eq fill stack): the coast painting under a warm multiply tint, masked by an
// ink gradient (solid to 42% of the viewport, clear by 86%). Static: it never animates. It starts under the header and
// fills the viewport edge to edge; the page itself is sized to the viewport so it never scrolls (the conversation
// scrolls inside). Positions come from the shell's <main>, measured, so header / ticker changes need no edit here.
import { useLayoutEffect, type RefObject } from 'react'

/**
 * Sizes `root` (a child of the shell's <main>) to the viewport and exposes the numbers the backdrop needs as CSS vars:
 * --ask-h (root height), --ask-pt (main's top padding), --ask-top (main's top in the viewport), --ask-left (root's
 * left edge), --ask-vw (viewport width without the scrollbar).
 */
export function useViewportFit(root: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const el = root.current
    const main = el?.closest('main')
    if (!el || !main) return
    const shell = main.parentElement
    const measure = () => {
      const cs = getComputedStyle(main)
      const pt = parseFloat(cs.paddingTop) || 0
      const pb = parseFloat(cs.paddingBottom) || 0
      // the mobile bottom nav is fixed; the shell pads for it
      const inset = shell ? parseFloat(getComputedStyle(shell).paddingBottom) || 0 : 0
      const top = main.getBoundingClientRect().top + window.scrollY
      const left = main.getBoundingClientRect().left + (parseFloat(cs.paddingLeft) || 0)
      const s = el.style
      s.setProperty('--ask-pt', `${pt}px`)
      s.setProperty('--ask-top', `${top}px`)
      s.setProperty('--ask-left', `${left}px`)
      s.setProperty('--ask-vw', `${document.documentElement.clientWidth}px`)
      s.setProperty('--ask-h', `calc(100dvh - ${top + pt + inset}px)`)
      s.marginBottom = `${-pb}px`
    }
    measure()
    window.addEventListener('resize', measure)
    // header, ticker and banners above <main> can change height (fonts, live data, breakpoints)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
    if (shell) for (const c of Array.from(shell.children)) if (c !== main) ro?.observe(c)
    return () => {
      window.removeEventListener('resize', measure)
      ro?.disconnect()
    }
  }, [root])
}

/**
 * The painting. Put it first inside the fitted root (position: relative, isolate). `veiled` (a conversation is on
 * screen): the picture recedes behind a second ink layer (solid to 60%, the picture at ~55% at the very bottom) so
 * answers stay readable; the veil cross-fades in once (opacity only) and is static otherwise.
 */
export function AskBackdrop({ veiled = false }: { veiled?: boolean }) {
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute overflow-hidden"
      style={{ top: 'calc(-1 * var(--ask-pt, 0px))', left: 'calc(-1 * var(--ask-left, 0px))', width: 'var(--ask-vw, 100vw)', height: 'calc(var(--ask-h, 100dvh) + var(--ask-pt, 0px))' }}
    >
      {/* the full-viewport plane, shifted up so the crop and the fade match the design's 0..100% of the window */}
      <div className="absolute inset-x-0 bg-[#0E0D0C]" style={{ top: 'calc(-1 * var(--ask-top, 0px))', height: '100dvh' }}>
        <img
          src="/assets/coast.webp"
          alt=""
          width={1376}
          height={768}
          decoding="async"
          fetchPriority="low"
          className="absolute inset-0 size-full object-cover object-[50%_60%] max-sm:object-[18%_60%]"
        />
        <div className="absolute inset-0 bg-[#3B230F]/[0.22] mix-blend-multiply" />
        <div className="absolute inset-0 bg-[linear-gradient(180deg,#0E0D0C_0%,#0E0D0C_42%,rgba(14,13,12,0.78)_54%,rgba(14,13,12,0.3)_70%,rgba(14,13,12,0)_86%)]" />
        <div
          className="absolute inset-0 bg-[linear-gradient(180deg,#0E0D0C_0%,#0E0D0C_60%,rgba(14,13,12,0.72)_76%,rgba(14,13,12,0.45)_100%)] transition-opacity duration-[600ms] ease-[cubic-bezier(0.16,1,0.3,1)] motion-reduce:transition-none"
          style={{ opacity: veiled ? 1 : 0 }}
        />
      </div>
    </div>
  )
}
