import { useRef } from 'react'
import { useInView, useReducedMotion } from 'motion/react'
import { GrainGradient, MeshGradient } from '@paper-design/shaders-react'
import { cn } from '@/lib/utils'

/**
 * Animated WebGL backgrounds in the Sidereon palette (ink + bronze/gold), via Paper shaders.
 * They only animate while on screen and freeze on reduced motion, so several can live on one page.
 *
 * variant:
 *  - "card"  : grainy bronze glow rising from the top (How it works cards)
 *  - "stage" : slow molten mesh on ink (Why Solana / Ask stages)
 *  - "panel" : wide ripple glow from one corner (For teams)
 */
type Variant = 'card' | 'stage' | 'panel'

const INK = '#121110'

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
  const inView = useInView(ref, { margin: '120px 0px' })
  const reduce = useReducedMotion()
  const speedFactor = inView && !reduce ? 1 : 0
  const common = {
    className: 'absolute inset-0 size-full',
    minPixelRatio: 1,
    maxPixelCount: 1400 * 1000,
    frame: seed * 9000,
  }

  return (
    <div ref={ref} aria-hidden className={cn('pointer-events-none absolute inset-0 overflow-hidden', className)}>
      {variant === 'card' && (
        <div className="absolute inset-0 [mask-image:linear-gradient(to_bottom,black_0%,black_35%,transparent_80%)]">
          <MeshGradient
            {...common}
            colors={[INK, '#6b4626', '#0f0e0d', '#c69a5b', INK, '#3a2614']}
            distortion={0.9}
            swirl={0.45}
            grainMixer={0}
            grainOverlay={0.06}
            speed={0.35 * speedFactor}
          />
        </div>
      )}
      {variant === 'stage' && (
        <MeshGradient
          {...common}
          colors={[INK, '#0f0e0d', '#4a3018', INK, '#8a5a2e', '#0c0b0a']}
          distortion={0.8}
          swirl={0.3}
          grainMixer={0.12}
          grainOverlay={0.08}
          speed={0.22 * speedFactor}
        />
      )}
      {variant === 'panel' && (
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
      )}
      {/* legibility veil: keeps copy readable over the brightest parts of the shader */}
      <div className="absolute inset-0 bg-[radial-gradient(120%_90%_at_50%_100%,rgba(18,17,16,0.55),transparent_70%)]" />
    </div>
  )
}
