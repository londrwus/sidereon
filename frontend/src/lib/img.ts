import { useBackend } from './api'

// Width-limited image URLs. Market art comes from external originals (often 1000-3840 px) shown at 18-480 px.
// Remote images go through the backend's resizer (GET /api/img, backend/app/api/img.py) at the displayed size,
// bucketed to the widths it serves so caches hit. VITE_IMG_PROXY overrides the template ("{url}", "{w}"; an empty
// string turns resizing off). Without a backend (offline/mock mode) the original URL is used; components fall back
// to it when a resized copy fails to load.
const PROXY: string = import.meta.env.VITE_IMG_PROXY ?? '/api/img?u={url}&w={w}'
const BUCKETS = [64, 128, 256, 480, 800]

export function sizedImage(url: string, cssPx: number): string {
  if (!PROXY || !/^https:\/\//i.test(url) || useBackend.getState().mode === 'offline') return url
  const dpr = typeof window !== 'undefined' ? Math.min(2, window.devicePixelRatio || 1) : 1
  const want = Math.ceil(cssPx * dpr)
  const w = BUCKETS.find((b) => b >= want) ?? BUCKETS[BUCKETS.length - 1]
  return PROXY.replace('{url}', encodeURIComponent(url)).replace('{w}', String(w))
}
