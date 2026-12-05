import { useRef } from 'react'
import { motion, useInView, useReducedMotion, useScroll, useTransform } from 'motion/react'
import { LogoMark } from '@/components/brand/Logo'
import { cn } from '@/lib/utils'
import { PillLink, TextReveal } from '../components/primitives'
import { EASE } from '../components/utils'
import './sections.css'

const VIEW = { once: true, margin: '0px 0px -15% 0px' } as const

/**
 * Gold object that floats ±10px and rocks ±4° around its resting angle (8s loop).
 * motion only runs the one-shot entrance on the outer box; the loop is a CSS animation on a promoted wrapper (compositor,
 * paused offscreen by the section's .lp-paused), and the drop shadow sits on the static img inside it so it is
 * rasterized once instead of being re-blurred every frame. The resting angle is a static rotate on the img, so the
 * composed transform is translate(y) rotate(rest + rock), as before.
 */
function FloatingObject({ src, w, h, rotate, delay, className }: { src: string; w: number; h: number; rotate: number; delay: number; className: string }) {
  return (
    <motion.div
      aria-hidden
      initial={{ opacity: 0, scale: 0.9 }}
      whileInView={{ opacity: 1, scale: 1 }}
      viewport={VIEW}
      transition={{ duration: 0.9, ease: EASE, delay }}
      className={cn('pointer-events-none absolute', className)}
    >
      <div className="lp-sx-loop lp-sx-float" style={{ animationDelay: `${delay}s` }}>
        <img
          src={src}
          alt=""
          width={w}
          height={h}
          loading="lazy"
          decoding="async"
          style={{ transform: `rotate(${rotate}deg)` }}
          className="block h-auto w-full object-contain drop-shadow-[0_24px_40px_rgba(0,0,0,0.55)]"
        />
      </div>
    </motion.div>
  )
}

export function FinalCta() {
  const ref = useRef<HTMLElement>(null)
  const reduce = useReducedMotion()
  const { scrollYProgress } = useScroll({ target: ref, offset: ['start end', 'end start'] })
  /* 0.85x parallax: the painting lags the scroll by 15% of the section's travel. */
  const y = useTransform(scrollYProgress, [0, 1], reduce ? ['0%', '0%'] : ['-7.5%', '7.5%'])
  const near = useInView(ref, { margin: '80px 0px 80px 0px' })

  return (
    <section
      ref={ref}
      aria-label="Get started"
      className={cn(
        'relative isolate flex min-h-[600px] flex-col items-center justify-center gap-6 overflow-hidden rounded-t-[20px] bg-[#1a140e] px-5 py-28 text-center lg:min-h-[760px]',
        !near && 'lp-paused',
      )}
    >
      <motion.img
        src="/assets/paintings/foresight.webp"
        srcSet="/assets/paintings/foresight-800.webp 800w, /assets/paintings/foresight-1280.webp 1280w, /assets/paintings/foresight.webp 1920w"
        // drawn at scale 1.18 for the parallax
        sizes="118vw"
        alt=""
        aria-hidden
        width={1920}
        height={1080}
        loading="lazy"
        decoding="async"
        style={{ y, scale: 1.18 }}
        className="absolute inset-0 -z-20 size-full object-cover will-change-transform"
      />
      <div
        aria-hidden
        className="absolute inset-0 -z-10 bg-[linear-gradient(180deg,rgba(14,13,12,0.7)_0%,rgba(14,13,12,0.4)_50%,rgba(14,13,12,0.9)_100%)]"
      />

      <FloatingObject
        src="/assets/objects/astrolabe.webp"
        w={569}
        h={587}
        rotate={-10}
        delay={0.2}
        className="top-[4%] left-[-6%] w-[120px] opacity-90 sm:top-[9%] sm:left-[2.4%] sm:w-[180px] lg:w-[232px]"
      />
      <FloatingObject
        src="/assets/objects/compass.webp"
        w={533}
        h={698}
        rotate={12}
        delay={0.35}
        className="right-[-8%] bottom-[2%] w-[130px] sm:right-[-0.5%] sm:bottom-[5%] sm:w-[220px] lg:w-[308px]"
      />

      <motion.span
        initial={{ opacity: 0, scale: 0.4, rotate: -45 }}
        whileInView={{ opacity: 1, scale: 1, rotate: 0 }}
        viewport={VIEW}
        transition={{ type: 'spring', stiffness: 260, damping: 22 }}
        className="text-gold-light"
      >
        <LogoMark size={34} className="lp-twinkle" />
      </motion.span>

      <TextReveal
        text={'Stay ready for\nwhat comes next.'}
        delay={0.1}
        stagger={0.07}
        className="lp-serif text-[clamp(46px,6.1vw,88px)] leading-[0.98] tracking-[-0.02em] text-[#f7f3ec] [text-shadow:0_2px_24px_rgba(0,0,0,0.3)]"
      />

      <motion.p
        initial={{ opacity: 0, y: 10 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={VIEW}
        transition={{ duration: 0.8, ease: EASE, delay: 0.5 }}
        className="text-[17px] text-[#d6d1c9] sm:text-[18px]"
      >
        Free in beta. Connected in a minute.
      </motion.p>

      <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
        {[
          <PillLink key="open" to="/app" variant="accent" size="lg">
            Open Sidereon
          </PillLink>,
          <PillLink key="demo" to="/app" variant="secondary-dark" size="lg">
            Try the demo
          </PillLink>,
        ].map((btn, i) => (
          <motion.div
            key={i}
            initial={{ opacity: 0, y: 12 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={VIEW}
            transition={{ duration: 0.6, ease: EASE, delay: 0.65 + i * 0.08 }}
          >
            {btn}
          </motion.div>
        ))}
      </div>
    </section>
  )
}
