// Materiality tier badge (v3:intel): ACT / WATCH / QUIET, mono, palette colours. Quiet things are shown softer, never
// alarming; a watched event says where it starts to matter ("Matters above 45%").
import type { Materiality, MaterialityTier } from '@/lib/types'
import { cn } from '@/lib/utils'

const TONE: Record<MaterialityTier, string> = {
  act: 'bg-[#D9775C]/14 text-[#E58C72]',
  watch: 'bg-[#E3C79A]/12 text-[#E3C79A]',
  quiet: 'bg-[#232120] text-[#8C8880]',
}

const WORD: Record<MaterialityTier, string> = { act: 'Act', watch: 'Watch', quiet: 'Quiet' }

export function TierBadge({ tier, className }: { tier: MaterialityTier; className?: string }) {
  return (
    <span className={cn('inline-flex h-[18px] shrink-0 items-center rounded-[4px] px-1.5 font-mono text-[9px] leading-none tracking-[0.1em] uppercase', TONE[tier], className)}>
      {WORD[tier]}
    </span>
  )
}

/** "Matters above 45%" for a watched event (from watch_level and today's odds), else the backend's short note. */
export function tierNote(m: Materiality | null | undefined, probYes?: number | null): string | null {
  if (!m) return null
  if (m.tier === 'watch' && m.watch_level != null) {
    const above = probYes == null || m.watch_level >= probYes
    return `Matters ${above ? 'above' : 'below'} ${Math.round(m.watch_level * 100)}%`
  }
  return m.note || null
}

/** Softer contrast for quiet events (opacity only, back to full on hover/focus). */
export const quietClass = (m: Materiality | null | undefined) =>
  m?.tier === 'quiet' ? 'opacity-55 transition-opacity duration-[240ms] hover:opacity-100 focus-visible:opacity-100' : ''
