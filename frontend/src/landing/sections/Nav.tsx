import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AnimatePresence, motion, useMotionValueEvent, useScroll } from 'motion/react'
import { ListIcon, XIcon } from '@phosphor-icons/react'
import { LogoMark } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { PillLink } from '../components/primitives'
import { EASE, scrollToId } from '../components/utils'

/** Each link scrolls to the first of its candidate section ids that exists on the page. */
const LINKS = [
  { label: 'Scanner', ids: ['scanner'] },
  { label: 'Portfolio', ids: ['portfolio'] },
  { label: 'Hedge', ids: ['hedge', 'solana'] },
  { label: 'AI & MCP', ids: ['ai', 'ai-mcp', 'mcp', 'developers'] },
  { label: 'Developers', ids: ['api', 'teams', 'developers'] },
]

const target = (ids: string[]) => ids.find((id) => document.getElementById(id)) ?? ids[0]

/** Label of the last section (in page order) whose top has passed 45% of the viewport. */
function useActive() {
  const [active, setActive] = useState<string | null>(null)
  const { scrollY } = useScroll()
  const update = () => {
    const line = window.innerHeight * 0.45
    let best: { label: string; top: number } | null = null
    for (const l of LINKS) {
      const el = document.getElementById(target(l.ids))
      const top = el?.getBoundingClientRect().top ?? Infinity
      if (top <= line && (!best || top > best.top)) best = { label: l.label, top }
    }
    setActive(best?.label ?? null)
  }
  useMotionValueEvent(scrollY, 'change', update)
  useEffect(update, [])
  return active
}

export function Nav() {
  const active = useActive()
  const [open, setOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const { scrollY } = useScroll()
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
      className="sticky top-0 z-50"
    >
      <div
        aria-hidden
        className={cn(
          'absolute inset-0 border-b transition-[background-color,border-color,backdrop-filter] duration-500',
          scrolled || open ? 'border-white/8 bg-[#0e0d0c]/92 backdrop-blur-xl' : 'border-transparent bg-transparent',
        )}
      />
      <nav aria-label="Main" className="relative mx-auto flex h-16 max-w-[1440px] items-center gap-4 px-5 sm:h-[76px] sm:px-8 lg:px-12">
        <Link
          to="/"
          aria-label="Sidereon home"
          className="lp-focus group flex shrink-0 items-center gap-2.5 rounded-md text-gold-light"
          onClick={() => window.scrollTo({ top: 0 })}
        >
          <LogoMark size={26} className="transition-transform duration-500 ease-out group-hover:rotate-90" />
          <span className="lp-serif text-[24px] leading-none font-semibold tracking-[-0.3px] text-text-light">Sidereon</span>
        </Link>

        <ul className="mx-auto hidden items-center gap-9 lg:flex">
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
                  'lp-focus relative block rounded-sm py-1 text-[14px] leading-4 font-medium transition-colors duration-200 hover:text-text-light',
                  active === l.label ? 'text-text-light' : 'text-[#d6d1c9]',
                )}
              >
                {l.label}
                {active === l.label && (
                  <motion.span layoutId="lp-nav-line" aria-hidden className="absolute inset-x-0 -bottom-1.5 h-px bg-gold-light/70" />
                )}
              </a>
            </li>
          ))}
        </ul>

        <div className="ml-auto flex items-center gap-3 lg:ml-0">
          <Link to="/app" className="lp-focus hidden rounded-sm px-1 text-[14px] font-medium text-[#d6d1c9] transition-colors hover:text-text-light sm:block">
            Log in
          </Link>
          <PillLink to="/app" variant="accent" size="md">
            Open app
          </PillLink>
          <button
            type="button"
            aria-label={open ? 'Close menu' : 'Open menu'}
            aria-expanded={open}
            aria-controls="lp-mobile-menu"
            onClick={() => setOpen((o) => !o)}
            className="lp-focus grid size-10 shrink-0 place-items-center rounded-lg border border-white/12 bg-white/6 text-text-light transition-colors hover:bg-white/12 lg:hidden"
          >
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={open ? 'x' : 'list'}
                initial={{ rotate: -90, opacity: 0 }}
                animate={{ rotate: 0, opacity: 1 }}
                exit={{ rotate: 90, opacity: 0 }}
                transition={{ duration: 0.18 }}
                className="flex"
              >
                {open ? <XIcon className="size-5" /> : <ListIcon className="size-5" />}
              </motion.span>
            </AnimatePresence>
          </button>
        </div>
      </nav>

      <AnimatePresence>
        {open && (
          <motion.div
            id="lp-mobile-menu"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.3, ease: EASE }}
            className="absolute inset-x-0 top-full border-b border-white/8 bg-[#0e0d0c]/95 px-3 pb-3 backdrop-blur-xl lg:hidden"
          >
            <ul className="flex flex-col">
              {LINKS.map((l, i) => (
                <motion.li
                  key={l.label}
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ duration: 0.35, ease: EASE, delay: 0.04 + i * 0.05 }}
                >
                  <a
                    href={`#${l.ids[0]}`}
                    onClick={(e) => {
                      e.preventDefault()
                      go(l.ids)
                    }}
                    className={cn(
                      'lp-focus block rounded-lg px-4 py-3 text-[15px] font-medium transition-colors',
                      active === l.label ? 'bg-white/8 text-text-light' : 'text-[#d6d1c9] hover:text-text-light',
                    )}
                  >
                    {l.label}
                  </a>
                </motion.li>
              ))}
              <li className="px-4 pt-2 pb-1 sm:hidden">
                <Link to="/app" className="text-[15px] font-medium text-[#d6d1c9]">
                  Log in
                </Link>
              </li>
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.header>
  )
}
