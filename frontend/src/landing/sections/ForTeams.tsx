import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { BracketsCurlyIcon, ChartBarIcon, PlugsIcon, StampIcon, type Icon } from '@phosphor-icons/react'
import { PillLink, Reveal, TextReveal } from '../components/primitives'
import { EASE } from '../components/utils'

/* Endpoints that exist in backend/app (main.py mounts /mcp; api/risk.py, api/attest.py under /api). */
const COLS: { icon: Icon; t: string; d: string; ep: string }[] = [
  { icon: PlugsIcon, t: 'MCP server', d: 'Your risk inside Claude or Cursor.', ep: 'POST /mcp' },
  { icon: BracketsCurlyIcon, t: 'REST API', d: 'Event exposure per ticker, JSON.', ep: 'GET /api/risk/events' },
  { icon: ChartBarIcon, t: 'What-if stress tests', d: 'Re-price the book on any odds.', ep: 'POST /api/risk/simulate' },
  { icon: StampIcon, t: 'Risk receipts', d: 'SHA-256 snapshot, memo on Solana.', ep: 'POST /api/attest' },
]

function Endpoint({ ep }: { ep: string }) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const id = window.setTimeout(() => setCopied(false), 1200)
    return () => window.clearTimeout(id)
  }, [copied])
  const path = ep.split(' ')[1]
  return (
    <button
      type="button"
      title={`Copy ${path}`}
      onClick={() => {
        navigator.clipboard?.writeText(`${window.location.origin}${path}`).then(
          () => setCopied(true),
          () => setCopied(false),
        )
      }}
      className="lp-focus relative inline-flex h-[23px] items-center self-start overflow-hidden rounded-[5px] bg-paper-2 px-2 font-mono text-[10px] tracking-[0.04em] text-[#57534e] transition-colors hover:bg-[#e0ddd6]"
    >
      <span className={copied ? 'opacity-0' : 'transition-opacity duration-150'}>{ep}</span>
      <AnimatePresence>
        {copied && (
          <motion.span
            initial={{ y: 8, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            exit={{ y: -8, opacity: 0 }}
            transition={{ duration: 0.18 }}
            className="absolute inset-0 flex items-center justify-center text-bronze"
          >
            copied
          </motion.span>
        )}
      </AnimatePresence>
    </button>
  )
}

export function ForTeams() {
  return (
    <section
      id="teams"
      aria-label="Sidereon for teams"
      className="scroll-mt-24 border-y border-line-light px-4 py-12 sm:px-10 lg:px-[max(64px,calc((100%-1312px)/2))] lg:py-16"
    >
      <div className="flex flex-col gap-10 lg:flex-row lg:gap-12">
        <div className="flex shrink-0 flex-col gap-3.5 lg:w-[340px]">
          <Reveal y={10}>
            <p className="font-mono text-[11px] tracking-[0.18em] text-bronze uppercase">06 · For teams</p>
          </Reveal>
          <TextReveal
            text={'Same engine,\nfor your desk.'}
            as="h2"
            className="lp-serif text-[clamp(36px,3.1vw,44px)] leading-none tracking-[-0.018em] text-text-dark"
          />
          <Reveal y={12} delay={0.2} className="flex flex-wrap gap-2.5 pt-1.5">
            <PillLink to="mailto:teams@sidereon.app" variant="primary" size="md">
              Talk to us
            </PillLink>
            <PillLink to="/app/developers" variant="secondary" size="md">
              Read the docs
            </PillLink>
          </Reveal>
        </div>

        <motion.ul
          className="grid flex-1 grid-cols-1 gap-y-8 sm:grid-cols-2 lg:grid-cols-4 lg:pt-4"
          initial="hidden"
          whileInView="show"
          viewport={{ once: true, margin: '0px 0px -10% 0px' }}
          variants={{ hidden: {}, show: { transition: { staggerChildren: 0.08 } } }}
        >
          {COLS.map(({ icon: I, t, d, ep }) => (
            <motion.li
              key={t}
              variants={{
                hidden: { opacity: 0, y: 18 },
                show: { opacity: 1, y: 0, transition: { duration: 0.6, ease: EASE } },
              }}
              className="flex flex-col gap-2.5 border-l border-line-light px-[22px] py-1"
            >
              <I aria-hidden className="size-[22px] text-bronze" />
              <h3 className="lp-serif pt-1 text-[19px] leading-[1.5] text-text-dark">{t}</h3>
              <p className="max-w-[190px] text-[13px] leading-[1.25] text-text-muted">{d}</p>
              <Endpoint ep={ep} />
            </motion.li>
          ))}
        </motion.ul>
      </div>
    </section>
  )
}
