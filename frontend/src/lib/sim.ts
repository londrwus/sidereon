// In-browser Monte Carlo used when the backend is offline. Same model as the backend in spirit:
// two-factor correlated diffusion (equity, crypto) + Bernoulli event jumps priced off the market probability.
// Common random numbers (fixed seed) keep the histogram stable while a probability slider moves.
import { assetInfo } from './fixtures'
import type { EventRisk, Holding, HistogramBin, Simulation } from './types'

function rng(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = s
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

interface Cache {
  key: string
  normals: Float64Array // paths * (2 + holdings)
  uniforms: Float64Array // paths * events
}
let cache: Cache | null = null

function draws(paths: number, nh: number, ne: number): Cache {
  const key = `${paths}:${nh}:${ne}`
  if (cache?.key === key) return cache
  const r = rng(20261204)
  const nn = paths * (2 + nh)
  const normals = new Float64Array(nn)
  for (let i = 0; i < nn; i += 2) {
    const u1 = Math.max(r(), 1e-12)
    const u2 = r()
    const m = Math.sqrt(-2 * Math.log(u1))
    normals[i] = m * Math.cos(2 * Math.PI * u2)
    if (i + 1 < nn) normals[i + 1] = m * Math.sin(2 * Math.PI * u2)
  }
  const uniforms = new Float64Array(paths * ne)
  for (let i = 0; i < uniforms.length; i++) uniforms[i] = r()
  cache = { key, normals, uniforms }
  return cache
}

const RHO = { equity: 0.75, crypto: 0.8, cash: 0 }
const FACTOR_CORR = 0.45

export function simulateLocal(
  holdings: Holding[],
  events: EventRisk[],
  opts: { horizon_days?: number; paths?: number; prob_overrides?: Record<string, number> } = {},
): Simulation {
  const t0 = performance.now()
  const horizon = opts.horizon_days ?? 90
  const paths = opts.paths ?? 6000
  const T = horizon / 365
  const nh = holdings.length
  const ne = events.length
  const { normals, uniforms } = draws(paths, nh, ne)
  const start = holdings.reduce((s, h) => s + h.value_usd, 0)
  const eventScale = Math.min(1, 0.25 + horizon / 180)

  const params = holdings.map((h) => {
    const a = assetInfo(h.symbol)
    const rho = RHO[a.factor]
    return { v: h.value_usd, sig: a.vol * Math.sqrt(T), rho, factor: a.factor, mu: (a.factor === 'cash' ? 0.04 : 0.07) * T }
  })
  const idx = new Map(holdings.map((h, i) => [h.id, i]))
  const sym = new Map(holdings.map((h, i) => [h.symbol, i]))
  const evs = events.map((e) => {
    const p = e.market.prob_yes
    const q = opts.prob_overrides?.[e.market.id] ?? p
    return {
      q,
      legs: e.exposures
        .map((x) => ({ i: idx.get(x.holding_id) ?? sym.get(x.symbol) ?? -1, yes: (1 - p) * x.delta * eventScale, no: -p * x.delta * eventScale }))
        .filter((l) => l.i >= 0),
    }
  })

  const ends = new Float64Array(paths)
  const eventLoss = new Float64Array(paths * Math.max(ne, 1))
  const ret = new Float64Array(nh)
  const sq = Math.sqrt(1 - FACTOR_CORR * FACTOR_CORR)
  for (let k = 0; k < paths; k++) {
    const base = k * (2 + nh)
    const zEq = normals[base]
    const zCr = FACTOR_CORR * zEq + sq * normals[base + 1]
    for (let i = 0; i < nh; i++) {
      const p = params[i]
      const zf = p.factor === 'crypto' ? zCr : zEq
      const z = p.rho * zf + Math.sqrt(1 - p.rho * p.rho) * normals[base + 2 + i]
      ret[i] = p.mu - 0.5 * p.sig * p.sig + p.sig * z
    }
    let jumpTotal = 0
    for (let e = 0; e < ne; e++) {
      const ev = evs[e]
      const yes = uniforms[k * ne + e] < ev.q
      let pnl = 0
      for (const l of ev.legs) {
        const j = yes ? l.yes : l.no
        ret[l.i] += Math.log(Math.max(0.05, 1 + j))
        pnl += j * params[l.i].v
      }
      eventLoss[k * ne + e] = pnl
      jumpTotal += pnl
    }
    void jumpTotal
    let end = 0
    for (let i = 0; i < nh; i++) end += params[i].v * Math.exp(ret[i])
    ends[k] = end
  }

  const sorted = Float64Array.from(ends).sort()
  const q = (f: number) => sorted[Math.min(paths - 1, Math.max(0, Math.floor(f * (paths - 1))))]
  const percentiles = {
    p1: q(0.01), p5: q(0.05), p10: q(0.1), p25: q(0.25), p50: q(0.5), p75: q(0.75), p90: q(0.9), p95: q(0.95), p99: q(0.99),
  }
  const lo = q(0.005)
  const hi = q(0.995)
  const nb = 40
  const w = (hi - lo) / nb || 1
  const histogram: HistogramBin[] = Array.from({ length: nb }, (_, i) => ({ lo: lo + i * w, hi: lo + (i + 1) * w, count: 0 }))
  let sum = 0
  let gain = 0
  let loss10 = 0
  let loss20 = 0
  for (let k = 0; k < paths; k++) {
    const v = ends[k]
    sum += v
    if (v > start) gain++
    if (v < start * 0.9) loss10++
    if (v < start * 0.8) loss20++
    const b = Math.floor((v - lo) / w)
    if (b >= 0 && b < nb) histogram[b].count++
  }
  const var95 = Math.max(0, start - percentiles.p5)
  const cut = percentiles.p5
  let tailN = 0
  let tailSum = 0
  const contrib = new Float64Array(ne)
  for (let k = 0; k < paths; k++) {
    if (ends[k] > cut) continue
    tailN++
    tailSum += ends[k]
    for (let e = 0; e < ne; e++) contrib[e] += Math.min(0, eventLoss[k * ne + e])
  }
  const totalContrib = contrib.reduce((s, c) => s + c, 0) || 1
  return {
    horizon_days: horizon,
    paths,
    start_value_usd: start,
    percentiles,
    histogram,
    expected_usd: sum / paths,
    var95_usd: var95,
    cvar95_usd: tailN ? Math.max(0, start - tailSum / tailN) : var95,
    prob_loss_10pct: loss10 / paths,
    prob_gain: gain / paths,
    // only end values are simulated here: a 20% dip at any point ~ twice the chance of ending 20% down (reflection)
    prob_drawdown_20: start > 0 ? Math.min(1, (2 * loss20) / paths) : null,
    event_contributions: events
      .map((e, i) => ({ market_id: e.market.id, question: e.market.question, cvar_share: contrib[i] / totalContrib }))
      .filter((c) => c.cvar_share > 0.005)
      .sort((a, b) => b.cvar_share - a.cvar_share),
    engine: 'browser',
    elapsed_ms: Math.round((performance.now() - t0) * 10) / 10,
  }
}
