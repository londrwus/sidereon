import { ChartLineUpIcon, ChartPieSliceIcon, CompassIcon, HouseIcon, ShieldCheckIcon, SparkleIcon } from '@phosphor-icons/react'

/** Platform v4 tabs (Pen lxcHa): the portfolio and its future first, markets last under Explore. */
export const NAV = [
  { to: '/app', label: 'Today', icon: HouseIcon, end: true },
  { to: '/app/portfolio', label: 'Portfolio', icon: ChartPieSliceIcon },
  { to: '/app/future', label: 'Future', icon: ChartLineUpIcon },
  { to: '/app/protect', label: 'Protect', icon: ShieldCheckIcon },
  { to: '/app/ask', label: 'Ask', icon: SparkleIcon },
  { to: '/app/explore', label: 'Explore', icon: CompassIcon },
] as const

export type NavItem = (typeof NAV)[number]

/** Phone bottom bar: five thumbs' worth. Explore stays one tap away in search and the avatar menu. */
export const MOBILE_NAV = NAV.filter((n) => n.to !== '/app/explore')

export const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

/** "NOW" · "12M" · "5H" · "3D" (mono time column in the bell). */
export function agoShort(iso?: string | null): string {
  if (!iso) return ''
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return ''
  const m = Math.max(0, Math.round((Date.now() - t) / 60_000))
  if (m < 1) return 'NOW'
  if (m < 60) return `${m}M`
  const h = Math.round(m / 60)
  if (h < 24) return `${h}H`
  return `${Math.round(h / 24)}D`
}
