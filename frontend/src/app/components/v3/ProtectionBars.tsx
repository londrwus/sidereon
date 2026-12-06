// Protection bars (Pen v3 / Protection Bars sFYXX): IF IT HAPPENS / IF IT DOESN'T, each a "without" and a "protected"
// bar with its dollar figure. Bars grow with GrowBar (scale only); figures tween with Tween (no per-frame renders).
import type { HedgeQuote } from '@/lib/types'
import { usd } from '@/lib/format'
import { cn } from '@/lib/utils'
import { GrowBar } from '../../motion'
import { Tween } from '../RiskKit'

export interface ProtectionOutcome {
  /** portfolio P&L in that outcome without protection */
  without: number
  /** ... and with it */
  with: number
}

export interface ProtectionBarsProps {
  happens: ProtectionOutcome
  not: ProtectionOutcome
  /** row labels (default IF IT HAPPENS / IF IT DOESN'T) */
  labels?: [string, string]
  /** narrow layout: label above the bars */
  compact?: boolean
  className?: string
}

/** "If it happens" = the outcome the protection pays in (quote.side); "if it doesn't" = the other one. */
export function outcomesFromQuote(q: HedgeQuote): { happens: ProtectionOutcome; not: ProtectionOutcome } {
  const bad = q.side === 'yes' ? 'yes_usd' : 'no_usd'
  const good = q.side === 'yes' ? 'no_usd' : 'yes_usd'
  return {
    happens: { without: q.unhedged[bad], with: q.hedged[bad] },
    not: { without: q.unhedged[good], with: q.hedged[good] },
  }
}

const signed = (v: number) => usd(v, { sign: true })

function Bar({ v, max, dim, i }: { v: number; max: number; dim: boolean; i: number }) {
  const loss = v < 0
  return (
    <div className="relative h-2.5 overflow-hidden rounded-[3px] bg-[#1F1D1B]">
      <GrowBar
        value={Math.max(0.015, Math.abs(v) / max)}
        i={i}
        delay={dim ? 120 : 0}
        className="absolute inset-0 rounded-[3px]"
        style={{ background: loss ? (dim ? '#9A5341' : '#D9775C') : dim ? '#5F8A5B' : '#8FBF8A' }}
      />
    </div>
  )
}

export function ProtectionBars({ happens, not, labels = ['If it happens', 'If it doesn’t'], compact, className }: ProtectionBarsProps) {
  const groups = [
    { k: labels[0], o: happens },
    { k: labels[1], o: not },
  ]
  const max = Math.max(1, ...groups.flatMap((g) => [Math.abs(g.o.without), Math.abs(g.o.with)]))
  return (
    <div className={cn('flex flex-col gap-4', className)}>
      {groups.map((g, gi) => (
        <div
          key={g.k}
          className={cn('grid items-center gap-x-4 gap-y-1.5', compact ? 'grid-cols-[minmax(0,1fr)_128px]' : 'grid-cols-[minmax(0,1fr)_128px] sm:grid-cols-[112px_minmax(0,1fr)_150px]')}
        >
          <div className={cn('col-span-2 font-mono text-[10px] tracking-[0.08em] text-[#8C8880] uppercase', !compact && 'sm:col-span-1 sm:row-span-2')}>{g.k}</div>
          <Bar v={g.o.without} max={max} dim={false} i={gi * 2} />
          <div className="text-right font-mono text-[11.5px] whitespace-nowrap">
            <span className={g.o.without < 0 ? 'text-down' : 'text-up'}>Without</span>{' '}
            <Tween className={g.o.without < 0 ? 'text-down' : 'text-up'} value={g.o.without} format={signed} duration={0.5} delay={gi * 0.08} />
          </div>
          <Bar v={g.o.with} max={max} dim i={gi * 2 + 1} />
          <div className="text-right font-mono text-[11.5px] whitespace-nowrap">
            <span className={g.o.with < 0 ? 'text-[#C98A72]' : 'text-[#A9C9A5]'}>Protected</span>{' '}
            <Tween className={g.o.with < 0 ? 'text-[#C98A72]' : 'text-[#A9C9A5]'} value={g.o.with} format={signed} duration={0.5} delay={gi * 0.08 + 0.04} />
          </div>
        </div>
      ))}
    </div>
  )
}

export default ProtectionBars
