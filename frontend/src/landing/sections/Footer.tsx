import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { LogoMark } from '@/components/brand/Logo'
import { Reveal, Stagger, StaggerItem } from '../components/primitives'
import { EASE, scrollToId } from '../components/utils'

type L = { label: string; to?: string; anchor?: string; href?: string }

const COLS: { h: string; links: L[] }[] = [
  {
    h: 'Product',
    links: [
      { label: 'Scanner', to: '/app/signals' },
      { label: 'Portfolio', to: '/app' },
      { label: 'Hedges', to: '/app/hedges' },
      { label: 'Ask', to: '/app/ask' },
    ],
  },
  {
    h: 'Developers',
    links: [
      { label: 'MCP server', anchor: 'developers' },
      { label: 'REST API', to: '/app/developers' },
      { label: 'Status', href: '/api/health' },
    ],
  },
  {
    h: 'Company',
    links: [
      { label: 'About', anchor: 'product' },
      { label: 'Security', anchor: 'solana' },
      { label: 'Contact', href: 'mailto:hello@sidereon.app' },
    ],
  },
]

const linkCls =
  'lp-focus relative rounded-sm text-[14px] text-[#bdb7ae] transition-colors duration-200 hover:text-text-light after:absolute after:-bottom-0.5 after:left-0 after:h-px after:w-full after:origin-left after:scale-x-0 after:bg-gold-light/60 after:transition-transform after:duration-300 hover:after:scale-x-100'

function FooterLink({ l }: { l: L }) {
  if (l.to)
    return (
      <Link to={l.to} className={linkCls}>
        {l.label}
      </Link>
    )
  if (l.anchor)
    return (
      <a
        href={`#${l.anchor}`}
        className={linkCls}
        onClick={(e) => {
          if (!document.getElementById(l.anchor!)) return
          e.preventDefault()
          scrollToId(l.anchor!)
        }}
      >
        {l.label}
      </a>
    )
  return (
    <a href={l.href} className={linkCls}>
      {l.label}
    </a>
  )
}

export function Footer() {
  return (
    <footer className="relative isolate flex flex-col gap-10 overflow-hidden bg-[#0e0d0c] px-4 pt-16 pb-10 sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))]">
      <div className="flex flex-col gap-12 md:flex-row md:justify-between">
        <Reveal y={14} className="flex flex-col gap-3">
          <span className="inline-flex items-center gap-2.5">
            <LogoMark size={26} className="text-gold-light" />
            <span className="lp-serif text-[26px] leading-none font-semibold tracking-[-0.01em] text-text-light">Sidereon</span>
          </span>
          <p className="text-[14px] text-text-dim">Your book, priced by the crowd.</p>
        </Reveal>
        <nav aria-label="Footer">
          <Stagger className="grid grid-cols-3 gap-6 sm:flex sm:gap-[72px]" gap={0.08}>
            {COLS.map((c) => (
              <StaggerItem key={c.h} y={16} className="flex flex-col gap-3">
                <p className="font-mono text-[10px] tracking-[0.16em] text-gold-light uppercase">{c.h}</p>
                <ul className="flex flex-col gap-3">
                  {c.links.map((l) => (
                    <li key={l.label}>
                      <FooterLink l={l} />
                    </li>
                  ))}
                </ul>
              </StaggerItem>
            ))}
          </Stagger>
        </nav>
      </div>

      <div aria-hidden className="overflow-hidden">
        <motion.p
          initial={{ y: '45%', opacity: 0 }}
          whileInView={{ y: '0%', opacity: 1 }}
          viewport={{ once: true, margin: '0px 0px -5% 0px' }}
          transition={{ duration: 1.2, ease: EASE }}
          className="lp-serif pt-[0.06em] text-[clamp(96px,15.3vw,220px)] leading-[0.8] tracking-[-0.027em] text-[#1c1a17] select-none"
        >
          Sidereon
        </motion.p>
      </div>

      <Reveal
        y={10}
        delay={0.15}
        viewport={{ once: true }}
        className="flex flex-col gap-2 border-t border-white/8 pt-[18px] sm:flex-row sm:items-center sm:justify-between"
      >
        <p className="text-[12.5px] text-text-muted">Not investment advice. Odds come from third-party markets and can be wrong.</p>
        <p className="font-mono text-[10px] tracking-[0.1em] text-text-muted uppercase">© 2026 Sidereon · Built on Solana</p>
      </Reveal>
    </footer>
  )
}
