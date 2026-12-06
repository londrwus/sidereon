/* tslint:disable */
/* eslint-disable */

/** Engine input: the `inputs` block of GET /api/risk/model, or any portfolio. */
export interface SimInput {
    values: number[];               // N start values in USD (negative = short)
    mu: number[];                   // N annual drifts
    cov: number[][];                // N x N annual covariance of log returns
    event_probs?: number[];         // K probabilities of the (oriented) bad outcome
    event_deltas?: number[][];      // K x N relative moves YES vs NO
    event_corr?: number;            // copula correlation, default 0.25
    event_corr_vec?: number[];      // optional K per-event loadings rho_k (corr(k, l) = sqrt(rho_k rho_l))
    horizon_days?: number;          // default 90
    paths?: number;                 // default 20000
    seed?: number;                  // default 7
    student_t_df?: number;          // default 5 (<= 2 = Gaussian)
    gamma?: number;                 // CRRA risk aversion for certainty_equivalent, default 0 (= null output)
    exit_ratio?: number[];          // optional N exit price ratios (0 = none): end value >= value x ratio (stop-loss)
    market_ids?: string[];          // K, for event_contributions
    questions?: string[];           // K
}

export interface HistogramBin { lo: number; hi: number; count: number }
export interface EventContribution { market_id: string; question: string; cvar_share: number }

/** Same shape as the backend's `Simulation` model (POST /api/risk/simulate). */
export interface Simulation {
    horizon_days: number;
    paths: number;
    start_value_usd: number;
    percentiles: { p1: number; p5: number; p10: number; p25: number; p50: number; p75: number; p90: number; p95: number; p99: number };
    histogram: HistogramBin[];
    expected_usd: number;
    var95_usd: number;
    cvar95_usd: number;
    prob_loss_10pct: number;
    prob_gain: number;
    event_contributions: EventContribution[];
    /** CRRA certainty equivalent of the end value in USD (null when gamma = 0 or start <= 0). */
    certainty_equivalent: number | null;
    /** P(drawdown >= 20% at any point within the horizon), Brownian-bridge model (null when start <= 0). */
    prob_drawdown_20: number | null;
    /** 95th percentile of the max drawdown within the horizon, fraction of start (1-in-20 worst dip). */
    drawdown_p95: number | null;
    drawdown_median: number | null;
    /** P(end value >= start); prob_gain is the strict P(end > start). */
    prob_recover: number;
    engine: "wasm";
    elapsed_ms: number;
}

/** Unrounded engine output (keys of the native PyO3 `simulate` dict). */
export interface RawSimulation {
    percentiles: Record<string, number>;
    histogram: [number, number, number][];
    expected: number;
    var95: number;
    cvar95: number;
    prob_loss_10pct: number;
    prob_gain: number;
    event_cvar_share: number[];
    /** CRRA certainty equivalent of the end value in USD (null when gamma = 0 or start <= 0). */
    certainty_equivalent: number | null;
    /** P(drawdown >= 20% at any point within the horizon), Brownian-bridge model (null when start <= 0). */
    prob_drawdown_20: number | null;
    /** 95th percentile of the max drawdown within the horizon, fraction of start (1-in-20 worst dip). */
    drawdown_p95: number | null;
    drawdown_median: number | null;
    /** P(end value >= start); prob_gain is the strict P(end > start). */
    prob_recover: number;
    start_value: number;
    elapsed_ms: number;
    engine: "wasm";
}

export interface ModelEvent {
    market_id: string;
    question: string;
    prob_market: number;            // market price of YES
    prob: number;                   // model probability (de-biased), before orientation
    years_to_resolution: number;
    info_c?: number;                // information-arrival exponent c, F = 1 - (1 - T/tau)^c (default 1 = T/tau)
    corr_loading?: number;          // per-event copula loading rho_k (all events need one, else event_corr)
    flip: boolean;                  // YES is good for the portfolio: simulated as the NO side
    deltas: number[];               // N raw relative moves YES vs NO (before horizon scaling)
}

/** A held prediction-market position, simulated as a column after `values`: pays `shares` if its side wins. */
export interface ModelBet {
    event: number;                  // index into `events`
    value_usd: number;              // worth today (part of the start value)
    shares: number;
    side: "yes" | "no";
    holding_id?: string;
    symbol?: string;
    market_id?: string;
}

/** GET /api/risk/model */
export interface RiskModel {
    values: number[];
    mu: number[];
    vol: number[];
    corr: number[][];
    shrink: number;
    event_corr: number;
    events: ModelEvent[];
    exit_ratio?: number[];          // N exit price ratios (0 = none), e.g. a perp's stop-loss / liquidation
    bets?: ModelBet[];              // held prediction-market shares
    horizon_days?: number;
    paths?: number;
    seed?: number;
    student_t_df?: number;
    gamma?: number;
    inputs?: SimInput;
    [key: string]: unknown;
}

export interface WhatIf {
    horizon_days?: number;
    paths?: number;
    seed?: number;
    gamma?: number;                           // CRRA risk aversion (overrides the model's)
    prob_overrides?: Record<string, number>;  // market_id -> probability of YES
}



/**
 * Milliseconds for one simulate() on the synthetic 10-asset, 8-event portfolio (after one warm-up run).
 */
export function benchmark(paths: number): number;

/**
 * Engine input for a what-if (horizon, probability overrides by market id) on a GET /api/risk/model payload.
 */
export function buildInputs(model: RiskModel, what_if: WhatIf | null): SimInput;

/**
 * Monte Carlo simulation; returns the backend's `Simulation` shape (engine = "wasm").
 */
export function simulate(input: SimInput): Simulation;

/**
 * What-if simulation on a GET /api/risk/model payload; returns the `Simulation` shape.
 */
export function simulateModel(model: RiskModel, what_if: WhatIf | null): Simulation;

/**
 * Monte Carlo simulation; returns the unrounded engine output (same keys as the native PyO3 dict).
 */
export function simulateRaw(input: SimInput): RawSimulation;

/**
 * Typed-array entry point (no JSON conversion of the matrices): `cov` is N*N and `event_deltas` K*N, row-major.
 * Inputs are passed to the engine as given (no clamping); returns the raw output. `gamma` is optional (default 0).
 */
export function simulateTyped(values: Float64Array | number[], mu: Float64Array | number[], cov: Float64Array | number[], event_probs: Float64Array | number[], event_deltas: Float64Array | number[], event_corr: number, horizon_days: number, paths: number, seed: number, student_t_df: number, gamma?: number | null): RawSimulation;

/**
 * Engine version string.
 */
export function version(): string;

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
    readonly memory: WebAssembly.Memory;
    readonly benchmark: (a: number) => [number, number, number];
    readonly buildInputs: (a: any, b: number) => [number, number, number];
    readonly simulate: (a: any) => [number, number, number];
    readonly simulateModel: (a: any, b: number) => [number, number, number];
    readonly simulateRaw: (a: any) => [number, number, number];
    readonly simulateTyped: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number, i: number, j: number, k: number, l: number, m: number, n: number, o: number, p: number, q: number) => [number, number, number];
    readonly version: () => [number, number];
    readonly __wbindgen_malloc: (a: number, b: number) => number;
    readonly __wbindgen_realloc: (a: number, b: number, c: number, d: number) => number;
    readonly __wbindgen_free: (a: number, b: number, c: number) => void;
    readonly __wbindgen_exn_store: (a: number) => void;
    readonly __externref_table_alloc: () => number;
    readonly __wbindgen_externrefs: WebAssembly.Table;
    readonly __externref_table_dealloc: (a: number) => void;
    readonly __wbindgen_start: () => void;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;

/**
 * Instantiates the given `module`, which can either be bytes or
 * a precompiled `WebAssembly.Module`.
 *
 * @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
 *
 * @returns {InitOutput}
 */
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
 * If `module_or_path` is {RequestInfo} or {URL}, makes a request and
 * for everything else, calls `WebAssembly.instantiate` directly.
 *
 * @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
 *
 * @returns {Promise<InitOutput>}
 */
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
