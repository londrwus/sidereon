import type { CSSProperties, ReactNode } from 'react'
import { Scanner } from './sections/Scanner'
import { BookHeatmap } from './sections/BookHeatmap'
import { Belief } from './sections/Belief'
import { SolanaBento } from './sections/SolanaBento'
import { AiNative } from './sections/AiNative'
import { ForTeams } from './sections/ForTeams'
import { FinalCta } from './sections/FinalCta'
import { Footer } from './sections/Footer'

/**
 * Skips style, layout and paint for a section while it is far offscreen (content-visibility:auto).
 * m / d = placeholder heights (px) below / from the lg breakpoint, measured from the real sections;
 * once a section has rendered the browser remembers its real height.
 */
function Lazy({ m, d, children }: { m: number; d: number; children: ReactNode }) {
  return (
    <div className="lp-cv" style={{ '--lp-cv-m': `${m}px`, '--lp-cv-d': `${d}px` } as CSSProperties}>
      {children}
    </div>
  )
}

/** Everything under the first screen. Loaded as its own chunk and mounted after the hero has painted. */
export function BelowFoldMain() {
  return (
    <>
      {/* full-bleed bands */}
      <Lazy m={1480} d={1200}>
        <Scanner />
      </Lazy>
      <Lazy m={1260} d={1140}>
        <BookHeatmap />
      </Lazy>
      {/* framed sections */}
      <div className="mx-auto max-w-[1440px] px-3 pt-4 sm:px-6 sm:pt-6">
        <Lazy m={1200} d={870}>
          <Belief />
        </Lazy>
        <Lazy m={1550} d={990}>
          <SolanaBento />
        </Lazy>
        <Lazy m={1410} d={1080}>
          <AiNative />
        </Lazy>
        <Lazy m={820} d={320}>
          <ForTeams />
        </Lazy>
        <Lazy m={600} d={760}>
          <FinalCta />
        </Lazy>
      </div>
    </>
  )
}

export function BelowFoldFooter() {
  return (
    <div className="mx-auto max-w-[1440px] px-3 sm:px-6">
      <Lazy m={560} d={570}>
        <Footer />
      </Lazy>
    </div>
  )
}
