import type { CSSProperties } from 'react'
import { motion, useScroll, useTransform } from 'motion/react'
import { PillLink } from '../components/primitives'
import { HeroVisual } from './HeroVisual'
import './sections.css'

const HEADLINE = 'Know what’s coming\nfor your book.'

/**
 * Headline that rises word by word (0.6em, 55ms stagger). Runs as a CSS animation from the first paint, so it does not
 * wait for the JS frameloop; the word index drives the delay through --i.
 */
function HeroHeadline({ text, className }: { text: string; className?: string }) {
  let i = 0
  return (
    <h1 className={className} aria-label={text.replace(/\n/g, ' ')}>
      {text.split('\n').map((line, li) => {
        const words = line.split(' ')
        return (
          <span key={li} className="block" aria-hidden>
            {words.map((word, wi) => (
              <span key={wi} className="inline-block overflow-hidden pb-[0.12em] align-bottom">
                <span className="lp-sx-word inline-block" style={{ '--i': i++ } as CSSProperties}>
                  {word}
                  {wi < words.length - 1 ? ' ' : ''}
                </span>
              </span>
            ))}
          </span>
        )
      })}
    </h1>
  )
}

/** Dark hero over a coast painting (Pen do0Pp). Pulled up under the sticky nav so the painting runs behind it. */
export function Hero() {
  const { scrollY } = useScroll()
  const paintY = useTransform(scrollY, [0, 1200], [0, 180])

  return (
    <section aria-label="Introduction" className="relative overflow-hidden bg-[#121110] pt-[60px] sm:pt-[64px]">
      <div aria-hidden className="pointer-events-none absolute inset-0">
        <motion.div style={{ y: paintY }} className="absolute inset-x-0 top-0 h-[min(115%,1100px)] will-change-transform">
          <img
            src="/assets/coast.webp"
            alt=""
            width={1376}
            height={768}
            fetchPriority="high"
            decoding="async"
            className="lp-sx-hero-img size-full object-cover object-[50%_35%]"
          />
          <div className="absolute inset-x-0 bottom-0 h-[30%] bg-gradient-to-b from-transparent to-[#121110]" />
        </motion.div>
        <div className="absolute inset-0 bg-[linear-gradient(180deg,rgba(14,13,12,0.8)_0%,rgba(14,13,12,0.4)_28%,rgba(14,13,12,0.35)_50%,rgba(14,13,12,0.95)_82%,#121110_100%)]" />
      </div>

      <div className="relative flex flex-col items-center px-5 pt-[clamp(56px,6.7vw,96px)] pb-[clamp(40px,3.9vw,56px)] text-center">
        <p className="lp-sx-track font-mono text-[11px] leading-[1.3] tracking-[0.18em] text-gold-light uppercase sm:text-[11.5px]">
          Prediction-market terminal<span className="mx-2.5 hidden sm:inline">·</span>
          <br className="sm:hidden" />
          Built on Solana
        </p>

        <HeroHeadline
          text={HEADLINE}
          className="lp-serif mt-[22px] text-[clamp(34px,10vw,44px)] leading-[0.98] tracking-[-0.02em] text-[#f7f3ec] sm:text-[clamp(56px,6.67vw,96px)]"
        />

        <p
          className="lp-sx-rise mt-[22px] max-w-[30ch] text-[17px] leading-[1.45] text-[#d6d1c9] [animation-delay:0.7s] [animation-duration:0.8s] sm:max-w-none sm:text-[19px]"
        >
          Live event odds on every position you hold.
        </p>

        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <div className="lp-sx-rise [animation-delay:0.85s]">
            <PillLink to="/app" variant="accent">
              Open the terminal
            </PillLink>
          </div>
          <div className="lp-sx-rise [animation-delay:0.93s]">
            <PillLink to="/app" variant="secondary-dark">
              Try the demo
            </PillLink>
          </div>
        </div>

        <p className="lp-sx-fade mt-[22px] font-mono text-[10px] tracking-[0.2em] text-[#bdb7ae] [animation-delay:1.05s] sm:text-[10.5px]">
          POLYMARKET<span className="mx-2.5 text-[#6b6862]">·</span>KALSHI<span className="mx-2.5 text-[#6b6862]">·</span>JUPITER
          <span className="mx-2.5 text-[#6b6862]">·</span>PHOENIX
        </p>
      </div>

      <HeroVisual />
    </section>
  )
}
