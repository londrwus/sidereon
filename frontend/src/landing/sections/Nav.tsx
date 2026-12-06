import { useEffect, useRef, useState } from 'react'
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

const LAST = LINKS[LINKS.length - 1].label

/**
 * Label of the last section (in page order) whose top has passed 45% of the viewport.
 * One IntersectionObserver on a 0-height line at 45%: it fires only when a section edge crosses the line, so nothing
 * is measured per scroll frame. Below-the-fold sections mount after first paint, so a MutationObserver re-collects
 * the targets until all of them exist.
 * Sections inside a content-visibility wrapper (.lp-cv) are measured by the wrapper: while offscreen their own boxes
 * are skipped and report a top of 0, which would read as "passed".
 * A nav click selects its link at once and holds it while the smooth scroll passes the sections in between.
 */
function useActive() {
  const [active, setActive] = useState<string | null>(null)
  const lockRef = useRef<{ label: string; until: number } | null>(null)
  const atBottomRef = useRef(false)
  const computeRef = useRef<() => void>(() => {})

  const set = (label: string | null) => {
    const lock = lockRef.current
    if (lock) {
      if (performance.now() < lock.until && label !== lock.label) return
      lockRef.current = null
    }
    setActive(label)
  }

  useEffect(() => {
    let els: { label: string; box: HTMLElement }[] = []
    let io: IntersectionObserver | null = null

    const compute = () => {
      if (atBottomRef.current) return set(LAST)
      const line = window.innerHeight * 0.45
      let best: { label: string; top: number } | null = null
      for (const { label, box } of els) {
        const top = box.getBoundingClientRect().top
        if (top > line) continue
        if (!best || top > best.top) best = { label, top }
      }
      set(best?.label ?? null)
    }
    computeRef.current = compute

    const collect = () => {
      const next = LINKS.flatMap((l) => {
        const el = document.getElementById(target(l.ids))
        return el ? [{ label: l.label, box: el.closest<HTMLElement>('.lp-cv') ?? el }] : []
      })
      if (next.length === els.length && next.every((x, i) => x.box === els[i].box)) return next.length === LINKS.length
      els = next
      io?.disconnect()
      io = new IntersectionObserver(compute, { rootMargin: '-45% 0px -55% 0px', threshold: 0 })
      els.forEach(({ box }) => io!.observe(box))
      return els.length === LINKS.length
    }

    let mo: MutationObserver | null = null
    if (!collect()) {
      mo = new MutationObserver(() => {
        if (collect()) {
          mo?.disconnect()
          mo = null
        }
      })
      mo.observe(document.body, { childList: true, subtree: true })
    }
    return () => {
      mo?.disconnect()
      io?.disconnect()
    }
  }, [])

  /** Called per scroll frame: the last section may never reach the 45% line, so the page bottom selects it. */
  const onScroll = (y: number) => {
    const bottom = y + window.innerHeight >= document.documentElement.scrollHeight - 4
    if (bottom === atBottomRef.current) return
    atBottomRef.current = bottom
    computeRef.current()
  }

  const select = (label: string) => {
    lockRef.current = { label, until: performance.now() + 1600 }
    setActive(label)
  }

  return { active, onScroll, select }
}

export function Nav() {
  const { active, onScroll, select } = useActive()
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const { scrollY } = useScroll()
  /* React bails out unless the boolean flips, so this is one compare per scroll frame */
  useMotionValueEvent(scrollY, 'change', (y) => {
    setScrolled(y > 40)
    onScroll(y)
  })

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const go = (l: (typeof LINKS)[number]) => {
    setOpen(false)
    select(l.label)
    scrollToId(target(l.ids))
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
                    go(l)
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
                      go(l)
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
