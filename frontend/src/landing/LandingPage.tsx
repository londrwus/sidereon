import { useEffect } from 'react'
import { MotionConfig } from 'motion/react'
import './landing.css'
import { useSmoothScroll } from './useSmoothScroll'
import { Ticker } from './sections/Ticker'
import { Nav } from './sections/Nav'
import { Hero } from './sections/Hero'
import { Sources } from './sections/Sources'
import { Scanner } from './sections/Scanner'
import { BookHeatmap } from './sections/BookHeatmap'
import { Belief } from './sections/Belief'
import { SolanaBento } from './sections/SolanaBento'
import { AiNative } from './sections/AiNative'
import { ForTeams } from './sections/ForTeams'
import { FinalCta } from './sections/FinalCta'
import { Footer } from './sections/Footer'

export default function LandingPage() {
  useSmoothScroll()

  useEffect(() => {
    document.title = 'Sidereon — Know what’s coming for your book'
  }, [])

  return (
    <MotionConfig reducedMotion="user">
      <div className="landing min-h-screen overflow-x-clip bg-paper text-text-dark">
        <a
          href="#main"
          className="sr-only z-[60] rounded-lg bg-ink px-4 py-2 text-sm text-text-light focus:not-sr-only focus:fixed focus:top-4 focus:left-4"
        >
          Skip to content
        </a>
        <Ticker />
        <Nav />
        <main id="main">
          {/* full-bleed bands */}
          <Hero />
          <Sources />
          <Scanner />
          <BookHeatmap />
          {/* framed sections */}
          <div className="mx-auto max-w-[1440px] px-3 pt-4 sm:px-6 sm:pt-6">
            <Belief />
            <SolanaBento />
            <AiNative />
            <ForTeams />
            <FinalCta />
          </div>
        </main>
        <div className="mx-auto max-w-[1440px] px-3 sm:px-6">
          <Footer />
        </div>
      </div>
    </MotionConfig>
  )
}
