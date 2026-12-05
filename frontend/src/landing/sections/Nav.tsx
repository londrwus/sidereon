import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useMotionValueEvent, useScroll } from 'motion/react'
import { ListIcon, XIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { EASE, scrollToId } from '../components/utils'

/** Each link scrolls to the first of its candidate section ids that exists on the page. */
const LINKS = [
  { label: 'Product', ids: ['product', 'scanner'] },
  { label: 'How it works', ids: ['scanner', 'portfolio'] },
  { label: 'Hedge', ids: ['solana', 'hedge'] },
  { label: 'For teams', ids: ['teams'] },
  { label: 'Docs', ids: ['developers', 'ai'] },
]

const target = (ids: string[]) => ids.find((id) => document.getElementById(id)) ?? ids[0]

/**
 * Label of the last section (in page order) whose top has passed 45% of the viewport.
 * One IntersectionObserver on a 0-height line at 45%: it reports only when a section edge crosses the line, so nothing
 * is measured per scroll frame.
 */
function useActive() {
  const [active, setActive] = useState<string | null>(null)
  useEffect(() => {
    const els = LINKS.map((l) => ({ label: l.label, el: document.getElementById(target(l.ids)) })).filter(
      (x): x is { label: string; el: HTMLElement } => x.el != null,
    )
    if (els.length === 0) return
    const passed = new Map<Element, boolean>()
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const line = e.rootBounds ? e.rootBounds.top : window.innerHeight * 0.45
          passed.set(e.target, e.isIntersecting || e.boundingClientRect.top <= line)
        }
        let best: { label: string; top: number } | null = null
        for (const { label, el } of els) {
          if (!passed.get(el)) continue
          const top = el.getBoundingClientRect().top
          if (!best || top > best.top) best = { label, top }
        }
        setActive(best?.label ?? null)
      },
      { rootMargin: '-45% 0px -55% 0px', threshold: 0 },
    )
    els.forEach(({ el }) => io.observe(el))
    return () => io.disconnect()
  }, [])
  return active
}

export function Nav() {
  const active = useActive()
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const { scrollY } = useScroll()
  /* React bails out unless the boolean flips, so this is one compare per scroll frame */
  useMotionValueEvent(scrollY, 'change', (y) => setScrolled(y > 40))

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const go = (ids: string[]) => {
    setOpen(false)
    scrollToId(target(ids))
  }

  return (
    <motion.header
      initial={{ opacity: 0, y: -12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.7, ease: EASE }}
      className="pointer-events-none sticky top-0 z-50 h-0"
    >
      <nav aria-label="Main" className="relative mx-auto flex max-w-[1440px] justify-center px-3 pt-3 sm:pt-4">
        <motion.div
          animate={{ scale: scrolled ? 0.97 : 1 }}
          transition={{ type: 'spring', stiffness: 260, damping: 26 }}
          className="lp-nav-pill pointer-events-auto flex h-14 w-full max-w-[680px] items-center gap-2 rounded-full pr-1.5 pl-5"
        >
          <Link
            to="/"
            aria-label="Sidereon home"
            className="lp-focus group flex shrink-0 items-center gap-2.5 rounded-full text-text-light"
            onClick={() => window.scrollTo({ top: 0 })}
          >
            <LogoMark size={26} className="transition-transform duration-500 ease-out group-hover:rotate-90" />
            <span className="lp-serif text-[20px] leading-none font-semibold tracking-[-0.3px]">Sidereon</span>
          </Link>

          <ul className="mx-auto hidden items-center gap-1 md:flex">
            {LINKS.map((l) => (
              <li key={l.label}>
                <a
                  href={`#${l.ids[0]}`}
                  aria-current={active === l.label ? 'true' : undefined}
                  onClick={(e) => {
                    e.preventDefault()
                    go(l.ids)
                  }}
                  className={cn(
                    'lp-focus relative block rounded-full px-3 py-2 text-[13.5px] leading-4 transition-colors duration-200 hover:text-text-light',
                    active === l.label ? 'text-text-light' : 'text-[#a9a49b]',
                  )}
                >
                  {active === l.label && (
                    <motion.span
                      layoutId="lp-nav-pill"
                      aria-hidden
                      className="absolute inset-0 -z-0 rounded-full bg-white/8"
                      transition={{ type: 'spring', stiffness: 380, damping: 32 }}
                    />
                  )}
                  <span className="relative">{l.label}</span>
                </a>
              </li>
            ))}
          </ul>

          <div className="ml-auto flex items-center gap-1.5 md:ml-0">
            <Link
              to="/app"
              className="lp-focus lp-gold-btn inline-flex h-11 items-center rounded-full px-5 text-[14px] font-semibold text-[#1a1208]"
            >
              Open app
            </Link>
            <button
              type="button"
              aria-label={open ? 'Close menu' : 'Open menu'}
              aria-expanded={open}
              aria-controls="lp-mobile-menu"
              onClick={() => setOpen((o) => !o)}
              className="lp-focus grid size-11 shrink-0 place-items-center rounded-full text-text-light transition-colors hover:bg-white/10 md:hidden"
            >
              {open ? <XIcon className="size-5" /> : <ListIcon className="size-5" />}
            </button>
          </div>
        </motion.div>
      </nav>

      <AnimatePresence>
        {open && (
          <motion.div
            id="lp-mobile-menu"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.25, ease: EASE }}
            className="lp-nav-pill pointer-events-auto mx-3 mt-2 rounded-[24px] p-2 md:hidden"
          >
            <ul className="flex flex-col">
              {LINKS.map((l) => (
                <li key={l.label}>
                  <a
                    href={`#${l.ids[0]}`}
                    onClick={(e) => {
                      e.preventDefault()
                      go(l.ids)
                    }}
                    className={cn(
                      'lp-focus block rounded-2xl px-4 py-3 text-[15px] transition-colors',
                      active === l.label ? 'bg-white/8 text-text-light' : 'text-[#d6d1c9] hover:text-text-light',
                    )}
                  >
                    {l.label}
                  </a>
                </li>
              ))}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.header>
  )
}
