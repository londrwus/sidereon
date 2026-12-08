import type { CSSProperties, ReactNode } from 'react'
import { Connect } from './sections/Connect'
import { Future } from './sections/Future'
import { Insurance } from './sections/Insurance'
import { Model } from './sections/Model'
import { Autopilot } from './sections/Autopilot'
import { Mcp } from './sections/Mcp'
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
      {/* How it works: connect -> what could pull it down */}
      <Lazy m={1658} d={915}>
        <Connect />
      </Lazy>
      <Lazy m={1860} d={915}>
        <Model />
      </Lazy>
      <Lazy m={1550} d={1006}>
        <Future />
      </Lazy>
      <div>
        <Lazy m={2034} d={1092}>
          <Insurance />
        </Lazy>
        <Lazy m={2050} d={1005}>
          <Autopilot />
        </Lazy>
        <Lazy m={1500} d={1050}>
          <Mcp />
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
    <div>
      <Lazy m={560} d={570}>
        <Footer />
      </Lazy>
    </div>
  )
}
