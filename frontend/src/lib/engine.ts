// In-browser what-if engine: the Rust Monte Carlo compiled to WebAssembly (src/wasm/sidereon_engine, built by
// engine/build_wasm.sh) plus the portfolio's risk model (GET /api/risk/model). Once both are here, every horizon
// switch, scenario toggle and probability slider is a synchronous ~10 ms simulateModel() call: no network, no
// spinner. Nothing here is on the critical path: the ~200 KB module and the model load when the browser is idle
// after first paint (warmEngine) or when a what-if screen asks for them.
import { create } from 'zustand'
import type { RiskModel, Simulation as WasmSimulation } from '@/wasm/sidereon_engine/sidereon_engine.js'
import { fetchRiskModel } from './api'
import type { Simulation } from './types'

type EngineModule = typeof import('@/wasm/sidereon_engine/sidereon_engine.js')
export type { RiskModel }

/** Full path count (same as the server and the overview simulation, so numbers match to the cent). */
export const FULL_PATHS = 20000
/** Never fewer than this while dragging: below ~4k paths the 5% tail is too noisy to read. */
const MIN_PREVIEW_PATHS = 4000
/** Target cost of one recompute while a slider moves (the rest of the 16 ms frame is React + paint). */
const PREVIEW_BUDGET_MS = 8
/** Models are rebuilt server-side when prices move; refetch in the background after this. */
const MODEL_TTL_MS = 5 * 60_000

type LoadStatus = 'idle' | 'loading' | 'ready' | 'failed'

interface ModelEntry {
  model: RiskModel | null
  status: LoadStatus
  at: number
  /** market ids the model was asked to include beyond its top events */
  extra: string
}

interface EngineState {
  status: LoadStatus
  /** cache key (portfolio key + extra market ids) -> model */
  models: Record<string, ModelEntry>
}

export const useEngine = create<EngineState>(() => ({ status: 'idle', models: {} }))

/** fastest full-path simulation seen on this device (ms); drives the preview path count */
let fullMs: number | null = null

let mod: EngineModule | null = null
let loading: Promise<EngineModule | null> | null = null

/** Load and instantiate the WebAssembly module once. Resolves to null when it cannot run here (old browser, CSP). */
export function loadEngine(): Promise<EngineModule | null> {
  return (loading ??= (async () => {
    useEngine.setState({ status: 'loading' })
    try {
      const m = await import('@/wasm/sidereon_engine/sidereon_engine.js')
      await m.default()
      mod = m
      useEngine.setState({ status: 'ready' })
      return m
    } catch (e) {
      console.warn('[engine] WebAssembly engine unavailable, using the server simulation', e)
      useEngine.setState({ status: 'failed' })
      return null
    }
  })())
}

export const engineModule = () => mod

const modelKey = (portfolioKey: string, extra: string) => (extra ? `${portfolioKey}#${extra}` : portfolioKey)
const inflight = new Map<string, Promise<RiskModel | null>>()

/**
 * The risk model for this portfolio (and, if given, with `marketIds` appended as extra events). Cached per
 * portfolio key; a stale entry keeps serving while a fresh one loads (stale-while-revalidate).
 */
export function ensureModel(portfolioKey: string, marketIds: string[] = []): Promise<RiskModel | null> {
  const extra = [...new Set(marketIds)].sort().join(',')
  const key = modelKey(portfolioKey, extra)
  const cur = useEngine.getState().models[key]
  if (cur?.model && Date.now() - cur.at < MODEL_TTL_MS) return Promise.resolve(cur.model)
  const pending = inflight.get(key)
  if (pending) return pending
  if (!cur?.model) setEntry(key, { model: null, status: 'loading', at: 0, extra })
  const p = fetchRiskModel<RiskModel>({ marketIds: extra ? extra.split(',') : undefined })
    .then((model) => {
      setEntry(key, { model, status: 'ready', at: Date.now(), extra })
      return model
    })
    .catch(() => {
      if (!cur?.model) setEntry(key, { model: null, status: 'failed', at: Date.now(), extra })
      return cur?.model ?? null
    })
    .finally(() => inflight.delete(key))
  inflight.set(key, p)
  return p
}

function setEntry(key: string, e: ModelEntry) {
  useEngine.setState((s) => {
    // keep the cache small: one portfolio at a time (plus its per-market extras)
    const base = key.split('#')[0]
    const models = Object.fromEntries(Object.entries(s.models).filter(([k]) => k.split('#')[0] === base))
    return { models: { ...models, [key]: e } }
  })
}

export function peekModel(portfolioKey: string, marketIds: string[] = []): ModelEntry | undefined {
  const extra = [...new Set(marketIds)].sort().join(',')
  return useEngine.getState().models[modelKey(portfolioKey, extra)]
}

/** Drop cached models (portfolio changed in a way the key does not see, e.g. a resync with the same holdings). */
export function invalidateModels() {
  useEngine.setState({ models: {} })
}

type IdleWindow = Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }

/** After first paint: fetch the module and the model when the main thread is idle. Idempotent. */
export function warmEngine(portfolioKey: string | null) {
  const w = window as IdleWindow
  const go = () => {
    void loadEngine()
    if (portfolioKey) void ensureModel(portfolioKey)
  }
  if (w.requestIdleCallback) w.requestIdleCallback(go, { timeout: 3000 })
  else setTimeout(go, 500)
}

/** True when a what-if on this portfolio can be computed synchronously right now. */
export function engineReadyFor(portfolioKey: string | null, marketIds: string[] = []): boolean {
  return !!(mod && portfolioKey && peekModel(portfolioKey, marketIds)?.model)
}

// ------------------------------------------------------------------------------------------------- compute

export interface WhatIfRequest {
  horizon_days: number
  prob_overrides?: Record<string, number>
  paths?: number
}

const memo = new WeakMap<RiskModel, Map<string, Simulation>>()
const MEMO_MAX = 96

const reqKey = (r: WhatIfRequest) =>
  `${r.horizon_days}|${r.paths ?? FULL_PATHS}|${Object.entries(r.prob_overrides ?? {})
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([k, v]) => `${k}=${v.toFixed(4)}`)
    .join(',')}`

/**
 * One what-if on the model, synchronously (memoized per model: toggling back to a scenario is free). Returns null
 * when the module is not loaded yet.
 */
interface QuantHorizons {
  vol_by_horizon?: Record<string, number[]>
  t_df_by_horizon?: Record<string, number>
}

const horizonModels = new WeakMap<RiskModel, Map<number, RiskModel>>()

/** Value at `days` from points keyed by horizon in days, linear in log-days, flat outside the known range. */
function interpLogDays<T>(points: [number, T][], days: number, mix: (a: T, b: T, w: number) => T): T {
  const pts = [...points].sort((a, b) => a[0] - b[0])
  if (days <= pts[0][0]) return pts[0][1]
  const last = pts[pts.length - 1]
  if (days >= last[0]) return last[1]
  const i = pts.findIndex(([d]) => d >= days)
  const [d0, v0] = pts[i - 1]
  const [d1, v1] = pts[i]
  return mix(v0, v1, (Math.log(days) - Math.log(d0)) / (Math.log(d1) - Math.log(d0)))
}

/** The model with the vols and Student-t df of `days` (backend `quant.vol_by_horizon`: today's vol fades toward the
 *  long run as the horizon grows). Vols interpolate in variance. Models without quant data come back unchanged. */
function modelForHorizon(model: RiskModel, days: number): RiskModel {
  const q = model.quant as QuantHorizons | undefined
  const vols = q?.vol_by_horizon ? Object.entries(q.vol_by_horizon).map(([d, v]) => [Number(d), v] as [number, number[]]) : []
  if (!vols.length || vols.some(([, v]) => v.length !== model.vol.length)) return model
  let byH = horizonModels.get(model)
  if (!byH) horizonModels.set(model, (byH = new Map()))
  const hit = byH.get(days)
  if (hit) return hit
  const vol = interpLogDays(vols, days, (a, b, w) => a.map((x, i) => Math.sqrt((1 - w) * x * x + w * b[i] * b[i])))
  const dfs = Object.entries(q?.t_df_by_horizon ?? {}).map(([d, v]) => [Number(d), v] as [number, number])
  const student_t_df = dfs.length ? interpLogDays(dfs, days, (a, b, w) => (1 - w) * a + w * b) : model.student_t_df
  const out = { ...model, vol, student_t_df } as RiskModel
  byH.set(days, out)
  return out
}

export function simulateWhatIf(baseModel: RiskModel, req: WhatIfRequest): Simulation | null {
  if (!mod) return null
  const model = modelForHorizon(baseModel, req.horizon_days)
  let cache = memo.get(model)
  if (!cache) memo.set(model, (cache = new Map()))
  const key = reqKey(req)
  const hit = cache.get(key)
  if (hit) return hit
  const paths = req.paths ?? FULL_PATHS
  const t0 = performance.now()
  let out: WasmSimulation
  try {
    out = mod.simulateModel(model, { horizon_days: req.horizon_days, paths, prob_overrides: req.prob_overrides ?? {} })
  } catch (e) {
    console.warn('[engine] simulateModel failed', e)
    return null
  }
  const ms = performance.now() - t0
  if (paths >= FULL_PATHS) fullMs = fullMs == null ? ms : Math.min(fullMs, ms)
  const sim = { ...out, engine: 'wasm', elapsed_ms: Math.round(ms * 10) / 10 } as Simulation
  if (cache.size >= MEMO_MAX) cache.delete(cache.keys().next().value as string)
  cache.set(key, sim)
  return sim
}

/** Path count for a live preview (slider being dragged): full when the device is fast enough, fewer otherwise. */
export function previewPaths(): number {
  if (fullMs == null || fullMs <= PREVIEW_BUDGET_MS) return FULL_PATHS
  return Math.max(MIN_PREVIEW_PATHS, Math.round((FULL_PATHS * PREVIEW_BUDGET_MS) / fullMs / 1000) * 1000)
}

/** Whether the model simulates this market as an event (a what-if on it moves the distribution). */
export function modelHasMarket(model: RiskModel | null | undefined, marketId: string): boolean {
  return !!model?.events.some((e) => e.market_id === marketId)
}
