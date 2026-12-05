import { smoothScrollTo } from '../useSmoothScroll'

export const EASE = [0.22, 1, 0.36, 1] as const

export function scrollToId(id: string) {
  const el = document.getElementById(id)
  if (!el) return
  smoothScrollTo(el)
  history.replaceState(null, '', `#${id}`)
}
