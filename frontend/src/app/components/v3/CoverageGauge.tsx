// Coverage gauge (Pen v3 / Coverage Gauge Ej757): a ring filled to the covered share, big serif % in the middle.
// The arc draws in on mount and eases between values (motion pathLength = stroke-dashoffset, no React per frame).
import { useId } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { DUR, EASE } from '../../motion'
import { Tween } from '../RiskKit'

export interface CoverageGaugeProps {
  /** 0..1 */
  value: number
  /** mono caption under the number (default COVERED) */
  caption?: string
  size?: number
  className?: string
}

const pctFmt = (v: number) => `${Math.round(v * 100)}%`

export function CoverageGauge({ value, caption = 'Covered', size = 140, className }: CoverageGaugeProps) {
  const reduce = useReducedMotion()
  const grad = `cov-${useId().replace(/:/g, '')}`
  const v = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0))
  const stroke = Math.max(10, size * 0.09)
  const r = (size - stroke) / 2
  return (
    <div className={cn('relative shrink-0', className)} style={{ width: size, height: size }} role="img" aria-label={`${pctFmt(v)} ${caption}`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
        <defs>
          <linearGradient id={grad} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#E3C79A" />
            <stop offset="100%" stopColor="#C69A5B" />
          </linearGradient>
        </defs>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#2A2724" strokeWidth={stroke} />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={`url(#${grad})`}
          strokeWidth={stroke}
          strokeLinecap="butt"
          initial={reduce ? false : { pathLength: 0 }}
          animate={{ pathLength: v, opacity: v > 0.002 ? 1 : 0 }}
          transition={{ duration: DUR.data, ease: EASE }}
        />
      </svg>
      <div className="absolute inset-0 grid place-content-center text-center">
        <div className="font-display leading-none text-text-light" style={{ fontSize: Math.round(size * 0.23) }}>
          <Tween value={v} format={pctFmt} duration={0.6} memoryKey={`cov-gauge-${caption}`} />
        </div>
        <div className="mt-1.5 font-mono text-[9px] tracking-[0.12em] text-[#8C8880] uppercase">{caption}</div>
      </div>
    </div>
  )
}

export default CoverageGauge
