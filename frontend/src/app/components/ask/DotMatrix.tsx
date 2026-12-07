// Ask thinking grid (Pen "v3r / Dot Matrix" TDto1, keyframes in "Ask · Components" edOAP): 5x5 dots, 4 px with a 2 px
// gap (the Sidereon mark's 28 px box). Four stepped keyframes spark -> cross -> star -> drift, 180 ms each. Every dot is
// a dim base plus a bronze/gold overlay and a light-gold "head" overlay; only the overlays' opacity animates
// (steps(1), no tweening). The glow is one blurred copy of the head layer whose opacity is keyed too. Mounted only
// while thinking, so nothing runs idle; reduced motion = the static star frame.
import { memo } from 'react'
import { cn } from '@/lib/utils'

// '.' off · 'b' bronze (gold layer at .6) · 'G' gold · 'H' head (light gold)
const FRAMES = [
  ['.....', '..b..', '.bHb.', '..b..', '.....'],
  ['..b..', '..H..', 'bHHHb', '..H..', '..b..'],
  ['..H..', '.bGb.', 'HGHGH', '.bGb.', '..H..'],
  ['..GH.', '.....', 'G.b.G', '.....', '.HG..'],
].map((rows) => rows.join(''))

/** frame index shown when the loop is off (reduced motion): the star */
const STILL = 2
const goldOf = (c: string) => (c === 'G' ? 1 : c === 'b' ? 0.6 : 0)
const headOf = (c: string) => (c === 'H' ? 1 : 0)

type Layer = { key: string; still: number } | null

const keyframes = new Map<string, number[]>()
function layer(values: number[]): Layer {
  if (values.every((v) => v === 0)) return null
  const key = `sdm-${values.map((v) => String(v).replace('.', '')).join('-')}`
  keyframes.set(key, values)
  return { key, still: values[STILL] }
}

const DOTS = Array.from({ length: 25 }, (_, i) => ({
  gold: layer(FRAMES.map((f) => goldOf(f[i]))),
  head: layer(FRAMES.map((f) => headOf(f[i]))),
}))
const GLOW = [0.45, 0.7, 1, 0.6]
const glow = layer(GLOW)!

const pct = ['0%', '25%', '50%', '75%']
const CSS =
  [...keyframes]
    .map(([k, v]) => `@keyframes ${k}{${v.map((o, i) => `${pct[i]}{opacity:${o}}`).join('')}100%{opacity:${v[0]}}}.${k}{animation:${k} 720ms steps(1,end) infinite}`)
    .join('') + '@media (prefers-reduced-motion:reduce){.sdm-grid [class*="sdm-"]{animation:none}}'

function Dots({ part, className }: { part: 'all' | 'head'; className?: string }) {
  return (
    <div className={cn('grid grid-cols-5 gap-[2px]', className)}>
      {DOTS.map((d, i) => (
        <span key={i} className="relative size-[4px] rounded-[1px]" style={part === 'all' ? { background: 'rgba(107,70,38,0.3)' } : undefined}>
          {part === 'all' && d.gold && <span className={cn('absolute inset-0 rounded-[1px] bg-[#C69A5B]', d.gold.key)} style={{ opacity: d.gold.still }} />}
          {d.head && <span className={cn('absolute inset-0 rounded-[1px] bg-[#EBD3A8]', d.head.key)} style={{ opacity: d.head.still }} />}
        </span>
      ))}
    </div>
  )
}

/** The 28 px thinking grid. Mount it only while work is running. */
export const DotMatrix = memo(function DotMatrix({ className }: { className?: string }) {
  return (
    <span className={cn('sdm-grid relative inline-block size-[28px] shrink-0', className)} aria-hidden>
      <style href="sd-ask-dotmatrix" precedence="default">
        {CSS}
      </style>
      <span className={cn('absolute inset-0 blur-[3px]', glow.key)} style={{ opacity: glow.still }}>
        <Dots part="head" />
      </span>
      <Dots part="all" className="relative" />
    </span>
  )
})
