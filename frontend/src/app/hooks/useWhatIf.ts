// What-if simulations for the screens: synchronous WebAssembly runs on the cached risk model when they are
// available (live backend), the demo's own Monte Carlo offline, and POST /api/risk/simulate as the fallback when
// the module or the model cannot load. Screens never care which one answered.
import { useEffect, useMemo, useState } from 'react'
import { api, loadMock, useBackend } from '@/lib/api'
import { ensureModel, FULL_PATHS, loadEngine, modelHasMarket, previewPaths, simulateWhatIf, useEngine, type RiskModel } from '@/lib/engine'
import type { Simulation } from '@/lib/types'
import { usePortfolio } from '../store/portfolio'

type Mock = Awaited<ReturnType<typeof loadMock>>

/** What a cached risk model was built for: the backend mode and the holdings. */
export function usePortfolioKey(): string | null {
  const mode = useBackend((s) => s.mode)
  const holdings = usePortfolio((s) =>
    s.portfolio?.holdings.length
      ? s.portfolio.holdings
          .map((h) => `${h.id}:${h.quantity}`)
          .sort()
          .join('|')
      : null,
  )
  return holdings && mode !== 'checking' ? `${mode}|${holdings}` : null
}

export function portfolioKeyNow(): string | null {
  const mode = useBackend.getState().mode
  const p = usePortfolio.getState().portfolio
  if (!p?.holdings.length || mode === 'checking') return null
  return `${mode}|${p.holdings.map((h) => `${h.id}:${h.quantity}`).sort().join('|')}`
}

export type WhatIfSource = 'wasm' | 'browser' | 'server'

export interface WhatIfResult {
  /** the what-if (null until the first answer) */
  sim: Simulation | null
  /** same horizon, no overrides: the reference the what-if is compared with */
  base: Simulation | null
  source: WhatIfSource | null
  /** an answer for the current inputs is still on its way (server fallback, or the engine still loading) */
  pending: boolean
  /** false when the market is not part of the simulated events (a what-if on it cannot move anything) */
  covered: boolean
}

interface Opts {
  horizon: number
  /** market id -> probability of YES */
  overrides?: Record<string, number>
  /** a market whose what-if must move the distribution: modelled as an extra event when not a top event (every
   *  overridden market is too, so two beliefs off the top events both count) */
  marketId?: string
  /** a slider is being dragged: fewer paths on slow devices, full paths again on release */
  preview?: boolean
  /** fixed path count for base and what-if (e.g. a cone's intermediate horizons); default: full */
  paths?: number
  enabled?: boolean
}

let mockMod: Mock | null = null
/** GET /api/risk/model takes at most this many extra market ids */
const MAX_EXTRA_MARKETS = 6

const overridesKey = (o: Record<string, number> | undefined) =>
  Object.entries(o ?? {})
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([k, v]) => `${k}=${v.toFixed(4)}`)
    .join(',')

const parseOverrides = (k: string): Record<string, number> =>
  Object.fromEntries(
    k
      ? k.split(',').map((kv) => {
          const i = kv.lastIndexOf('=')
          return [kv.slice(0, i), Number(kv.slice(i + 1))]
        })
      : [],
  )

export function useWhatIf({ horizon, overrides, marketId, preview = false, paths: fixedPaths, enabled = true }: Opts): WhatIfResult {
  const mode = useBackend((s) => s.mode)
  const key = usePortfolioKey()
  const engineStatus = useEngine((s) => s.status)
  const baseEntry = useEngine((s) => (key ? s.models[key] : undefined))
  const ovKey = overridesKey(overrides)
  const live = mode === 'live'
  const offline = mode === 'offline'
  const baseModel = baseEntry?.model ?? null

  // Every market the what-if moves must be an event of the model it runs on: the portfolio's own when it has them
  // all, else one model extended with the missing ones (an override on a market outside the model is a no-op, so a
  // second belief off the top events used to be dropped silently). Before the portfolio's model is here, only
  // `marketId` is asked for ahead (a direct visit to a market page).
  const extras = useMemo(() => {
    const ids = [...new Set([marketId, ...Object.keys(parseOverrides(ovKey))].filter((x): x is string => !!x))]
    const missing = baseModel ? ids.filter((id) => !modelHasMarket(baseModel, id)) : marketId ? [marketId] : []
    return missing.sort().slice(0, MAX_EXTRA_MARKETS)
  }, [baseModel, marketId, ovKey])
  const extraKey = extras.join(',')
  const extraEntry = useEngine((s) => (key && extraKey ? s.models[`${key}#${extraKey}`] : undefined))

  // the model that covers the markets (the portfolio's own when they are all among its events)
  const baseCovers = !extraKey
  const model: RiskModel | null = baseCovers ? (baseEntry?.model ?? null) : (extraEntry?.model ?? null)
  // nothing to compute on: the portfolio's model failed and no market model is (still) coming
  const modelFailed = !model && !baseEntry?.model && baseEntry?.status === 'failed' && (!extraKey || extraEntry?.status !== 'loading')
  const useServer = live && (engineStatus === 'failed' || modelFailed)

  useEffect(() => {
    if (!enabled || !live || !key) return
    void loadEngine()
    void ensureModel(key)
  }, [enabled, live, key])

  // A market outside the cached model's events: its own model (the portfolio's events + this market). Asked for in
  // parallel with the portfolio's model when that one is not here yet (a direct visit to a market page).
  useEffect(() => {
    if (!enabled || !live || !key || !extraKey) return
    void ensureModel(key, extraKey.split(','))
  }, [enabled, live, key, extraKey])

  const [mock, setMock] = useState<Mock | null>(mockMod)
  useEffect(() => {
    if (!enabled || !offline || mock) return
    let alive = true
    void loadMock().then((m) => {
      mockMod = m
      if (alive) setMock(m)
    })
    return () => {
      alive = false
    }
  }, [enabled, offline, mock])

  // Synchronous paths: WebAssembly on the model, or the offline demo engine.
  const local = useMemo(() => {
    if (!enabled) return null
    const prob_overrides = parseOverrides(ovKey)
    // While a market's extra model loads, the portfolio's own model already answers the base case.
    const m = model ?? baseEntry?.model
    if (live && m && engineStatus === 'ready') {
      const paths = fixedPaths ?? (preview ? previewPaths() : FULL_PATHS)
      const base = simulateWhatIf(m, { horizon_days: horizon, paths: fixedPaths })
      const sim = ovKey && model ? simulateWhatIf(m, { horizon_days: horizon, prob_overrides, paths }) : base
      const covered = !marketId || modelHasMarket(m, marketId)
      const waiting = !model && extraEntry?.status !== 'failed'
      if (sim && base) return { sim, base, source: 'wasm' as const, covered: covered || waiting, pending: waiting }
    }
    if (offline && mock) {
      const base = mock.simulateSync({ horizon_days: horizon, paths: 6000 })
      const sim = ovKey ? mock.simulateSync({ horizon_days: horizon, paths: 6000, prob_overrides }) : base
      return { sim, base, source: 'browser' as const, covered: true, pending: false }
    }
    return null
  }, [enabled, live, offline, model, baseEntry?.model, extraEntry?.status, engineStatus, mock, horizon, ovKey, preview, fixedPaths, marketId])

  // Server fallback (module or model unavailable): debounced POST /risk/simulate, base and what-if.
  const [remote, setRemote] = useState<{ k: string; sim: Simulation | null; base: Simulation | null }>({ k: '', sim: null, base: null })
  const remoteKey = `${horizon}|${ovKey}`
  useEffect(() => {
    if (!enabled || !useServer) return
    const ctrl = new AbortController()
    const t = setTimeout(async () => {
      try {
        const prob_overrides = parseOverrides(ovKey)
        const base = await api.simulate({ horizon_days: horizon, paths: FULL_PATHS }, ctrl.signal)
        const sim = ovKey ? await api.simulate({ horizon_days: horizon, paths: FULL_PATHS, prob_overrides }, ctrl.signal) : base
        if (!ctrl.signal.aborted) setRemote({ k: remoteKey, sim, base })
      } catch {
        /* keep the last answer */
      }
    }, 160)
    return () => {
      clearTimeout(t)
      ctrl.abort()
    }
  }, [enabled, useServer, horizon, ovKey, remoteKey])

  if (local) return local
  if (useServer)
    return { sim: remote.sim, base: remote.base, source: remote.sim ? 'server' : null, pending: remote.k !== remoteKey, covered: true }
  return { sim: null, base: null, source: null, pending: enabled, covered: true }
}

/**
 * Pointer drag state for a what-if slider: true from pointer down until it is released anywhere, so previews use
 * fewer paths on slow devices only while a finger or mouse is actually dragging (keyboard steps run full paths).
 */
export function useDragFlag(): [boolean, () => void] {
  const [dragging, setDragging] = useState(false)
  useEffect(() => {
    if (!dragging) return
    const up = () => setDragging(false)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
    return () => {
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
    }
  }, [dragging])
  return [dragging, () => setDragging(true)]
}
