// Width-limited image URLs. Market art comes from external originals (often 1000-3840 px) shown at 18-120 px.
// When VITE_IMG_PROXY is set (e.g. "/api/img?u={url}&w={w}"), remote images are requested at the displayed
// size (bucketed so caches hit); without it the original URL is used unchanged.
const PROXY: string | undefined = import.meta.env.VITE_IMG_PROXY
const BUCKETS = [32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024]

export function sizedImage(url: string, cssPx: number): string {
  if (!PROXY || !/^https?:\/\//i.test(url)) return url
  const dpr = typeof window !== 'undefined' ? Math.min(2, window.devicePixelRatio || 1) : 1
  const want = Math.ceil(cssPx * dpr)
  const w = BUCKETS.find((b) => b >= want) ?? BUCKETS[BUCKETS.length - 1]
  return PROXY.replace('{url}', encodeURIComponent(url)).replace('{w}', String(w))
}
