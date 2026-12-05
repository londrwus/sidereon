import { memo, useEffect, useState } from 'react'
import { motion } from 'motion/react'
import { cn } from '@/lib/utils'
import { usePlaying } from '../components/inview'

type Tick = { label: string; odds: number; d: number }

const START: Tick[] = [
  { label: 'FED CUTS JAN', odds: 41, d: 12 },
  { label: 'RECESSION 2027', odds: 30, d: -2 },
  { label: 'CHIP LIMITS JUNE', odds: 31, d: 4 },
  { label: 'BTC < $45K DEC', odds: 56, d: 3 },
  { label: 'SOL ETF 2026', odds: 62, d: 1 },
  { label: 'OIL > $100 Q1', odds: 12, d: 0 },
  { label: 'NVDA > $200 MAR', odds: 44, d: -5 },
  { label: 'AI BUBBLE 2026', odds: 23, d: 2 },
  { label: 'SHUTDOWN FEB 1', odds: 27, d: -1 },
]

/** Nudges one market by ±1 pt every 3s (odds and 24h change move together). */
function useTicks(play: boolean) {
  const [ticks, setTicks] = useState(START)
  const [last, setLast] = useState(-1)
  useEffect(() => {
    if (!play) return
    const id = window.setInterval(() => {
      const i = Math.floor(Math.random() * START.length)
      const step = Math.random() < 0.5 ? -1 : 1
      setTicks((t) => t.map((x, j) => (j === i ? { ...x, odds: Math.min(97, Math.max(3, x.odds + step)), d: x.d + step } : x)))
      setLast(i)
    }, 3000)
    return () => window.clearInterval(id)
  }, [play])
  return { ticks, last }
}

const Item = memo(function Item({ t, flash }: { t: Tick; flash: boolean }) {
  const arrow = t.d > 0 ? '▲' : t.d < 0 ? '▼' : '—'
  return (
    <li className="flex shrink-0 items-center gap-2">
      <span className="text-text-dim">{t.label}</span>
      <motion.span
        key={t.odds}
        initial={flash ? { opacity: 0.3, y: -4 } : false}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
        className="inline-block text-text-light tabular-nums"
      >
        {t.odds}%
      </motion.span>
      <span className={cn('tabular-nums', t.d > 0 ? 'text-down' : t.d < 0 ? 'text-up' : 'text-text-dim')}>
        {arrow}
        {Math.abs(t.d)}
      </span>
    </li>
  )
})

/** 34px ink strip with live odds; the list is rendered twice so the -50% loop is seamless (60s). */
export function Ticker() {
  const { ref, play } = usePlaying()
  const { ticks, last } = useTicks(play)
  return (
    <div
      ref={ref}
      role="region"
      aria-label="Live prediction-market odds"
      className={cn('relative z-[51] flex h-[34px] items-center overflow-hidden bg-[#0e0d0c] font-mono text-[10.5px] tracking-[0.11em] text-text-light uppercase', !play && 'lp-paused')}
    >
      <p className="relative z-10 flex h-full shrink-0 items-center gap-2 bg-[#0e0d0c] pr-4 pl-4 text-gold-light shadow-[16px_0_16px_#0e0d0c] sm:pl-6">
        <span className="lp-ping size-1.5 rounded-full bg-up text-up" aria-hidden />
        <span>
          Live<span className="hidden sm:inline"> · 1,462 markets mapped</span>
        </span>
      </p>
      <div className="lp-ticker min-w-0 flex-1 overflow-hidden">
        <div className="lp-ticker-track flex w-max">
          {[0, 1].map((copy) => (
            <ul key={copy} aria-hidden={copy === 1 || undefined} className="flex shrink-0 items-center gap-7 pr-7">
              {ticks.map((t, i) => (
                <Item key={t.label} t={t} flash={i === last} />
              ))}
            </ul>
          ))}
        </div>
      </div>
    </div>
  )
}
