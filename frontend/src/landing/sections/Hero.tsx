import { motion, useScroll, useTransform } from 'motion/react'
import { PillLink, TextReveal } from '../components/primitives'
import { EASE } from '../components/utils'
import { HeroVisual } from './HeroVisual'

const POP = { duration: 0.7, ease: EASE } as const

/** Dark hero over a coast painting (Pen do0Pp). Pulled up under the sticky nav so the painting runs behind it. */
export function Hero() {
  const { scrollY } = useScroll()
  const paintY = useTransform(scrollY, [0, 1200], [0, 180])

  return (
    <section aria-label="Introduction" className="relative -mt-16 overflow-hidden bg-[#121110] pt-16 sm:-mt-[76px] sm:pt-[76px]">
      <div aria-hidden className="pointer-events-none absolute inset-0">
        <motion.img
          src="/assets/coast.webp"
          alt=""
          style={{ y: paintY }}
          initial={{ scale: 1.08, opacity: 0 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={{ duration: 1.8, ease: EASE }}
          className="absolute inset-x-0 top-0 h-[min(115%,1100px)] w-full object-cover object-[50%_35%] [mask-image:linear-gradient(to_bottom,#000_70%,transparent)]"
        />
        <div className="absolute inset-0 bg-[linear-gradient(180deg,rgba(14,13,12,0.8)_0%,rgba(14,13,12,0.4)_28%,rgba(14,13,12,0.35)_50%,rgba(14,13,12,0.95)_82%,#121110_100%)]" />
      </div>

      <div className="relative flex flex-col items-center px-5 pt-[clamp(56px,6.7vw,96px)] pb-[clamp(40px,3.9vw,56px)] text-center">
        <motion.p
          initial={{ opacity: 0, letterSpacing: '0.36em' }}
          animate={{ opacity: 1, letterSpacing: '0.18em' }}
          transition={{ duration: 1, ease: EASE }}
          className="font-mono text-[11px] leading-[1.3] text-gold-light uppercase sm:text-[11.5px]"
        >
          Prediction-market terminal<span className="mx-2.5 hidden sm:inline">·</span>
          <br className="sm:hidden" />
          Built on Solana
        </motion.p>

        <TextReveal
          as="h1"
          text={'Know what’s coming\nfor your book.'}
          delay={0.15}
          stagger={0.055}
          className="lp-serif mt-[22px] text-[clamp(34px,10vw,44px)] leading-[0.98] tracking-[-0.02em] text-[#f7f3ec] sm:text-[clamp(56px,6.67vw,96px)]"
        />

        <motion.p
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.8, ease: EASE, delay: 0.7 }}
          className="mt-[22px] max-w-[30ch] text-[17px] leading-[1.45] text-[#d6d1c9] sm:max-w-none sm:text-[19px]"
        >
          Live event odds on every position you hold.
        </motion.p>

        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ ...POP, delay: 0.85 }}>
            <PillLink to="/app" variant="accent">
              Open the terminal
            </PillLink>
          </motion.div>
          <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ ...POP, delay: 0.93 }}>
            <PillLink to="/app" variant="secondary-dark">
              Try the demo
            </PillLink>
          </motion.div>
        </div>

        <motion.p
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.9, delay: 1.05 }}
          className="mt-[22px] font-mono text-[10px] tracking-[0.2em] text-[#bdb7ae] sm:text-[10.5px]"
        >
          POLYMARKET<span className="mx-2.5 text-[#6b6862]">·</span>KALSHI<span className="mx-2.5 text-[#6b6862]">·</span>JUPITER
          <span className="mx-2.5 text-[#6b6862]">·</span>PHOENIX
        </motion.p>
      </div>

      <HeroVisual />
    </section>
  )
}
