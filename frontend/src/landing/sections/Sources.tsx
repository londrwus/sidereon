import type { CSSProperties } from 'react'
import { motion } from 'motion/react'
import { cn } from '@/lib/utils'
import { EASE } from '../components/utils'
import { usePlaying } from '../components/inview'

/**
 * file: a wordmark SVG in public/assets/logos, w/h = its viewBox aspect (cropped tight to the artwork).
 * otherwise: the name set in type (MarkWord), after its square icon (mark) when there is one; invert flips
 * light-background icons so the screen blend drops their tile on the dark band.
 */
type Logo = { name: string; file?: string; ratio?: number; k?: number; mark?: string; invert?: boolean }

const LOGOS: Logo[] = [
  // prediction venues and perps
  { name: 'Polymarket', file: 'polymarket', ratio: 911.11 / 164.28 },
  { name: 'Kalshi', file: 'kalshi', ratio: 772 / 226, k: 0.8 },
  { name: 'Jupiter', file: 'jupiter', ratio: 102.74 / 32 },
  { name: 'Phoenix', mark: '/assets/marks/phoenix.webp' },
  { name: 'World', mark: '/assets/venues/world.webp' },
  // chains and wallets
  { name: 'Solana', file: 'solana', ratio: 644.25 / 96.01 },
  { name: 'Ethereum', mark: '/assets/tokens/eth.webp' },
  { name: 'Bitcoin', mark: '/assets/tokens/btc.webp' },
  { name: 'Phantom', file: 'phantom', ratio: 151.16 / 30 },
  { name: 'Solflare', file: 'solflare', ratio: 890 / 213.01, k: 0.85 },
  { name: 'Backpack', mark: '/assets/venues/backpack.webp' },
  // brokers
  { name: 'Trading 212', file: 'trading212', ratio: 531.34 / 67.86, k: 0.9 },
  { name: 'Interactive Brokers', file: 'interactive-brokers', ratio: 118.91 / 17.23, k: 1.3 },
  { name: 'Alpaca', mark: '/assets/venues/alpaca.webp', invert: true },
  { name: 'Tradier', mark: '/assets/venues/tradier.webp', invert: true },
  { name: 'eToro', mark: '/assets/venues/etoro.webp' },
  // exchanges
  { name: 'Coinbase', file: 'coinbase', ratio: 1101.65 / 196.79, k: 0.85 },
  { name: 'Binance', mark: '/assets/venues/binance.webp' },
  { name: 'Kraken', mark: '/assets/venues/kraken.webp' },
  { name: 'OKX', mark: '/assets/venues/okx.webp' },
  { name: 'Bybit' }, // its icon is the wordmark itself: the name alone
]

/**
 * Uniform optical size: every logo gets roughly the same ink area, so wide wordmarks get shorter and compact marks
 * taller; k corrects marks whose letterforms are unusually heavy or light. --lp-logo-s scales the row per breakpoint.
 */
const height = (ratio: number, k = 1) => Math.min(30, Math.max(17, Math.sqrt(2500 / ratio))) * k

function logoStyle(file: string, ratio: number, k = 1): CSSProperties {
  const h = height(ratio, k)
  return {
    '--lp-logo': `url(/assets/logos/${file}.svg)`,
    height: `calc(${h.toFixed(1)}px * var(--lp-logo-s))`,
    width: `calc(${(h * ratio).toFixed(1)}px * var(--lp-logo-s))`,
  } as CSSProperties
}

function MarkWord({ name, mark, invert }: { name: string; mark?: string; invert?: boolean }) {
  return (
    <span className="flex items-center gap-[calc(8px*var(--lp-logo-s))] whitespace-nowrap">
      {mark && (
        <img
          src={mark}
          alt=""
          aria-hidden
          width={64}
          height={64}
          loading="lazy"
          decoding="async"
          className={cn('rounded-[4px] mix-blend-screen grayscale brightness-125', invert && 'invert')}
          style={{ width: 'calc(24px * var(--lp-logo-s))', height: 'calc(24px * var(--lp-logo-s))' }}
        />
      )}
      <span className="text-[calc(21px*var(--lp-logo-s))] leading-none font-semibold tracking-[-0.02em]">{name}</span>
    </span>
  )
}

function Row({ hidden = false }: { hidden?: boolean }) {
  return (
    <ul className="flex shrink-0 items-center gap-[var(--lp-gap)] pr-[var(--lp-gap)]" aria-hidden={hidden || undefined}>
      {LOGOS.map((l) => (
        <li
          key={l.name}
          role={hidden ? undefined : 'img'}
          aria-label={hidden ? undefined : l.name}
          title={hidden ? undefined : l.name}
          className="flex h-14 items-center text-[#d6d1c9] opacity-55 transition-[opacity,color] duration-300 hover:text-text-light hover:opacity-100"
        >
          {l.file && l.ratio ? (
            <span className="lp-logo" style={logoStyle(l.file, l.ratio, l.k)} />
          ) : (
            <MarkWord name={l.name} mark={l.mark} invert={l.invert} />
          )}
        </li>
      ))}
    </ul>
  )
}

/** Dark "Works with" band (Pen mdRWF): monochrome partner wordmarks on a slow marquee that pauses on hover. */
export function Sources() {
  const { ref, play } = usePlaying<HTMLElement>()
  return (
    <section ref={ref} aria-label="Works with" className={cn('flex flex-col items-center gap-6 bg-[#121110] pt-11 pb-[52px]', !play && 'lp-paused')}>
      <motion.p
        initial={{ opacity: 0, letterSpacing: '0.4em' }}
        whileInView={{ opacity: 1, letterSpacing: '0.19em' }}
        viewport={{ once: true }}
        transition={{ duration: 0.9, ease: EASE }}
        className="px-6 text-center font-mono text-[10.5px] leading-[14px] text-text-dim uppercase"
      >
        Works with the places you already trade
      </motion.p>
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true }}
        transition={{ duration: 0.9, ease: EASE, delay: 0.1 }}
        className="lp-marquee w-full overflow-hidden [--lp-fade:56px] [--lp-gap:44px] [--lp-logo-s:0.8] sm:[--lp-fade:160px] sm:[--lp-gap:64px] sm:[--lp-logo-s:0.95]"
      >
        <div className="lp-marquee-track flex w-max">
          <Row />
          <Row hidden />
        </div>
      </motion.div>
    </section>
  )
}
