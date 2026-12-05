import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useInView, useReducedMotion } from 'motion/react'
import { cn } from '@/lib/utils'
import { isSoftwareGl } from './gpu'

/**
 * Animated WebGL backgrounds in the Sidereon palette (ink + bronze/gold), via Paper shaders.
 * They only animate while on screen and freeze on reduced motion, so several can live on one page.
 *
 * The shader module and its WebGL context are created only when the element comes near the viewport
 * (and the browser is idle), so the shader compile stays out of the page-load path. Until then a CSS
 * gradient in the same palette stands in. Once mounted it stays mounted and just pauses offscreen.
 * On software WebGL (no GPU) each shader draws one frame and is swapped for that still image (see gpu.ts).
 *
 * variant:
 *  - "card"  : grainy bronze glow rising from the top (How it works cards)
 *  - "stage" : slow molten mesh on ink (Why Solana / Ask stages)
 *  - "panel" : wide ripple glow from one corner (For teams)
 */
type Variant = 'card' | 'stage' | 'panel'

const INK = '#121110'

const shaders = () => import('@paper-design/shaders-react')
const MeshGradient = lazy(() => shaders().then((m) => ({ default: m.MeshGradient })))
const GrainGradient = lazy(() => shaders().then((m) => ({ default: m.GrainGradient })))

// Soft gradients look the same rendered at lower resolution and upscaled by CSS (full-bleed stages included:
// ~140k pixels is a ~2x upscale of a 1400x1000 stage, invisible on these blurry meshes).
const MAX_PIXELS: Record<Variant, number> = { card: 200_000, stage: 140_000, panel: 200_000 }

/**
 * Slow ambient gradients don't need 60-120 fps: drawing at ~30 halves the GPU work (and battery) per canvas. The
 * full-bleed stages drift slowest (speed ~0.22), so 24 fps reads the same there.
 */
const MAX_FPS: Record<Variant, number> = { card: 30, stage: 24, panel: 30 }

type Mount = { render: (t: number) => void; rafId: number | null; hasBeenDisposed?: boolean; sdrnCapped?: boolean }

/** Wraps the Paper shader mount's render loop so it draws at most `fps` (animation time still follows the clock). */
function capFps(el: HTMLElement | null, fps: number) {
  if (!el) return
  let tries = 0
  const attach = () => {
    const m = (el as HTMLElement & { paperShaderMount?: Mount }).paperShaderMount
    if (!m) {
      if (tries++ < 120) requestAnimationFrame(attach)
      return
    }
    if (m.sdrnCapped || typeof m.render !== 'function') return
    m.sdrnCapped = true
    const draw = m.render
    const step = 1000 / fps - 3
    let last = -Infinity
    m.render = (t: number) => {
      if (m.hasBeenDisposed) return
      if (t - last < step) {
        m.rafId = requestAnimationFrame(m.render)
        return
      }
      last = t
      draw(t)
    }
  }
  attach()
}

/**
 * Software rendering: draw one frame, keep it as an image and let the WebGL layer go. Even a paused canvas is
 * re-composited every frame something else on screen moves, which costs a software compositor ~40% of its frame rate.
 */
function snapshotOnce(el: HTMLElement, done: (url: string) => void) {
  let tries = 0
  const grab = () => {
    const m = (el as HTMLElement & { paperShaderMount?: Mount }).paperShaderMount
    const canvas = el.querySelector('canvas')
    if (!m || !canvas || !canvas.width) {
      if (tries++ < 120) requestAnimationFrame(grab)
      return
    }
    try {
      m.render(performance.now())
      // read back in the same task as the draw: the drawing buffer is only cleared once it has been composited
      done(canvas.toDataURL('image/webp', 0.92))
    } catch {
      /* keep the paused canvas */
    }
  }
  requestAnimationFrame(grab)
}

/** Stable ref callbacks per variant (an inline arrow would re-run capFps on every render). */
const CAP_REFS: Record<Variant, (el: HTMLElement | null) => void> = {
  card: (el) => capFps(el, MAX_FPS.card),
  stage: (el) => capFps(el, MAX_FPS.stage),
  panel: (el) => capFps(el, MAX_FPS.panel),
}

// Static stand-ins in the shader palette, shown until (and while) the WebGL layer loads.
const FALLBACK: Record<Variant, string> = {
  card: 'radial-gradient(90% 70% at 50% 0%, rgba(198,154,91,0.28), rgba(107,70,38,0.18) 40%, transparent 75%)',
  stage: 'radial-gradient(70% 60% at 70% 30%, rgba(138,90,46,0.32), transparent 70%), radial-gradient(60% 50% at 20% 80%, rgba(74,48,24,0.35), transparent 70%)',
  panel: 'radial-gradient(80% 90% at 20% 70%, rgba(168,118,63,0.22), rgba(42,28,16,0.2) 45%, transparent 75%)',
}

const idle = (cb: () => void) => {
  const w = window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number; cancelIdleCallback?: (id: number) => void }
  if (w.requestIdleCallback) {
    const id = w.requestIdleCallback(cb, { timeout: 800 })
    return () => w.cancelIdleCallback?.(id)
  }
  const id = window.setTimeout(cb, 120)
  return () => window.clearTimeout(id)
}

export function ShaderBg({
  variant = 'card',
  className,
  seed = 0,
}: {
  variant?: Variant
  className?: string
  /** offsets the animation so sibling cards don't move in sync */
  seed?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  const near = useInView(ref, { once: true, margin: '500px 0px' })
  const inView = useInView(ref, { margin: '120px 0px' })
  const reduce = useReducedMotion()
  const [mounted, setMounted] = useState(false)
  useEffect(() => {
    if (!near || mounted) return
    return idle(() => setMounted(true))
  }, [near, mounted])

  const still = mounted && isSoftwareGl()
  const speedFactor = inView && !reduce && !still ? 1 : 0
  const [snapshot, setSnapshot] = useState<string | null>(null)
  const snapRef = useCallback((el: HTMLElement | null) => {
    if (el) snapshotOnce(el, setSnapshot)
  }, [])
  const frozen = snapshot ? <img src={snapshot} alt="" className="absolute inset-0 size-full" /> : null
  const common = {
    className: 'absolute inset-0 size-full',
    minPixelRatio: 1,
    maxPixelCount: MAX_PIXELS[variant],
    frame: seed * 9000,
    ref: still ? snapRef : CAP_REFS[variant],
  }

  return (
    <div ref={ref} aria-hidden className={cn('pointer-events-none absolute inset-0 overflow-hidden', className)}>
      {/* the card shader is masked (ink card shows through), the others are opaque and simply cover this */}
      {(variant !== 'card' || !mounted) && (
        <div
          className="absolute inset-0"
          style={{ backgroundColor: variant === 'card' ? undefined : INK, backgroundImage: FALLBACK[variant] }}
        />
      )}
      {mounted && (
        <Suspense fallback={null}>
          {variant === 'card' && (
            <div className="absolute inset-0 [mask-image:linear-gradient(to_bottom,black_0%,black_35%,transparent_80%)]">
              {frozen ?? (
                <MeshGradient
                  {...common}
                  colors={[INK, '#6b4626', '#0f0e0d', '#c69a5b', INK, '#3a2614']}
                  distortion={0.9}
                  swirl={0.45}
                  grainMixer={0}
                  grainOverlay={0.06}
                  speed={0.35 * speedFactor}
                />
              )}
            </div>
          )}
          {variant === 'stage' &&
            (frozen ?? (
              <MeshGradient
                {...common}
                colors={[INK, '#0f0e0d', '#4a3018', INK, '#8a5a2e', '#0c0b0a']}
                distortion={0.8}
                swirl={0.3}
                grainMixer={0.12}
                grainOverlay={0.08}
                speed={0.22 * speedFactor}
              />
            ))}
          {variant === 'panel' &&
            (frozen ?? (
              <GrainGradient
                {...common}
                colorBack={INK}
                colors={['#6b4626', '#2a1c10', '#a8763f']}
                softness={1}
                intensity={0.12}
                noise={0.04}
                shape="ripple"
                scale={1.4}
                offsetX={-0.6}
                offsetY={0.45}
                speed={0.3 * speedFactor}
              />
            ))}
        </Suspense>
      )}
      {/* legibility veil: keeps copy readable over the brightest parts of the shader */}
      <div className="absolute inset-0 bg-[radial-gradient(120%_90%_at_50%_100%,rgba(18,17,16,0.55),transparent_70%)]" />
    </div>
  )
}
