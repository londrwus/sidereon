// Loading screen state (Pen "App v3 / Loading"). On entry to /app everything the platform needs loads while the
// loading screen is up: first data, every screen and overlay chunk, and the WebAssembly what-if engine with its
// risk model. The screen lifts when all of it is in, or after CAP_MS once the portfolio is in (the rest keeps
// loading behind the app).
import { create } from 'zustand'

export type BootStep = 'portfolio' | 'odds' | 'forecast' | 'engine'

export const BOOT_STEPS: { key: BootStep; label: string }[] = [
  { key: 'portfolio', label: 'Portfolio' },
  { key: 'odds', label: 'Odds' },
  { key: 'forecast', label: 'Forecast' },
  { key: 'engine', label: 'Engine' },
]

const CAP_MS = 3000

interface BootState {
  done: Record<BootStep, boolean>
  chunks: number
  chunkTotal: number
  open: boolean
}

export const useBoot = create<BootState>(() => ({
  done: { portfolio: false, odds: false, forecast: false, engine: false },
  chunks: 0,
  chunkTotal: 0,
  open: true,
}))

let capped = false

function maybeClose() {
  const s = useBoot.getState()
  if (!s.open) return
  const steps = Object.values(s.done)
  const all = steps.every(Boolean) && s.chunks >= s.chunkTotal
  if (all || (capped && s.done.portfolio)) useBoot.setState({ open: false })
}

/**
 * True while the loading screen is up. The app renders behind it and is remounted when it lifts, so one-shot motion
 * memory (Enter `once` keys, Ticker `memoryKey`) must not be spent on that hidden first render.
 */
export const isBooting = () => useBoot.getState().open

export function startBootClock() {
  setTimeout(() => {
    capped = true
    maybeClose()
  }, CAP_MS)
}

export function trackStep(step: BootStep, work: Promise<unknown>) {
  void work
    .catch(() => undefined)
    .then(() => {
      useBoot.setState((s) => ({ done: { ...s.done, [step]: true } }))
      maybeClose()
    })
}

export function trackChunks(loads: Array<() => Promise<unknown>>) {
  useBoot.setState((s) => ({ chunkTotal: s.chunkTotal + loads.length }))
  for (const load of loads)
    void load()
      .catch(() => undefined)
      .then(() => {
        useBoot.setState((s) => ({ chunks: s.chunks + 1 }))
        maybeClose()
      })
}

/** 0..1: the four steps and all code chunks (together one step's worth). */
export function bootFraction(s: BootState): number {
  const steps = Object.values(s.done).filter(Boolean).length
  const chunks = s.chunkTotal ? s.chunks / s.chunkTotal : 1
  return (steps + chunks) / (BOOT_STEPS.length + 1)
}
