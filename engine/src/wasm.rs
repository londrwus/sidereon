//! WebAssembly bindings (feature `wasm`): the same engine single-threaded in the browser, for instant what-ifs.
//!
//! JS API (see engine/README.md, "WebAssembly"):
//!   simulate(input)              -> Simulation (the backend's /api/risk/simulate shape, engine = "wasm")
//!   simulateRaw(input)           -> raw engine output (same keys as the PyO3 `simulate` dict)
//!   simulateTyped(...)           -> raw output from Float64Arrays (cov / event_deltas flattened row-major)
//!   buildInputs(model, whatIf)   -> engine input for a horizon / probability overrides (GET /api/risk/model)
//!   simulateModel(model, whatIf) -> Simulation for a what-if on the risk model
//!   version(), benchmark(paths)

use std::collections::HashMap;

use serde::{Deserialize, Serialize, Serializer};
use serde::ser::SerializeMap;
use wasm_bindgen::prelude::*;

use crate::sim::{self, Inputs, Output, Timer};
use crate::whatif::{self, BetSpec, EventSpec, ModelSpec};

const DEFAULT_PATHS: i64 = 20_000;
const DEFAULT_SEED: u64 = 7;
const DEFAULT_DF: f64 = 5.0;
const DEFAULT_CORR: f64 = 0.25;
const DEFAULT_HORIZON: i64 = 90;

#[wasm_bindgen(typescript_custom_section)]
const TS_TYPES: &'static str = r#"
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
"#;

fn d_corr() -> f64 {
    DEFAULT_CORR
}
fn d_one() -> f64 {
    1.0
}
fn d_horizon() -> i64 {
    DEFAULT_HORIZON
}
fn d_paths() -> i64 {
    DEFAULT_PATHS
}
fn d_seed() -> u64 {
    DEFAULT_SEED
}
fn d_df() -> f64 {
    DEFAULT_DF
}

#[derive(Deserialize, Serialize)]
struct SimInput {
    values: Vec<f64>,
    mu: Vec<f64>,
    cov: Vec<Vec<f64>>,
    #[serde(default)]
    event_probs: Vec<f64>,
    #[serde(default)]
    event_deltas: Vec<Vec<f64>>,
    #[serde(default = "d_corr")]
    event_corr: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    event_corr_vec: Option<Vec<f64>>,
    #[serde(default = "d_horizon")]
    horizon_days: i64,
    #[serde(default = "d_paths")]
    paths: i64,
    #[serde(default = "d_seed")]
    seed: u64,
    #[serde(default = "d_df")]
    student_t_df: f64,
    #[serde(default)]
    gamma: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    exit_ratio: Option<Vec<f64>>,
    #[serde(default)]
    market_ids: Vec<String>,
    #[serde(default)]
    questions: Vec<String>,
}

impl SimInput {
    /// The backend's `SimulationEngine.run` clamps, then the engine's own validation.
    fn to_inputs(&self) -> Inputs {
        Inputs {
            values: self.values.clone(),
            mu: self.mu.clone(),
            cov: self.cov.clone(),
            event_probs: self.event_probs.iter().map(|p| p.clamp(0.0, 1.0)).collect(),
            event_deltas: self.event_deltas.clone(),
            event_corr: self.event_corr.clamp(0.0, 0.999),
            event_corr_vec: self.event_corr_vec.as_ref().map(|v| v.iter().map(|r| r.clamp(0.0, 0.999)).collect()),
            horizon_days: self.horizon_days.clamp(1, sim::MAX_HORIZON_DAYS),
            paths: self.paths.clamp(sim::MIN_PATHS as i64, 2_000_000),
            seed: self.seed,
            student_t_df: self.student_t_df,
            gamma: self.gamma,
            exit_ratio: self.exit_ratio.clone(),
        }
    }
}

#[derive(Deserialize)]
struct EventIn {
    #[serde(default)]
    market_id: String,
    #[serde(default)]
    question: String,
    prob_market: f64,
    prob: f64,
    years_to_resolution: f64,
    #[serde(default = "d_one")]
    info_c: f64,
    #[serde(default)]
    corr_loading: Option<f64>,
    #[serde(default)]
    flip: bool,
    deltas: Vec<f64>,
}

#[derive(Deserialize)]
struct BetIn {
    event: usize,
    value_usd: f64,
    shares: f64,
    side: String,
}

#[derive(Deserialize)]
struct ModelIn {
    values: Vec<f64>,
    mu: Vec<f64>,
    vol: Vec<f64>,
    corr: Vec<Vec<f64>>,
    #[serde(default)]
    shrink: f64,
    #[serde(default = "d_corr")]
    event_corr: f64,
    #[serde(default)]
    events: Vec<EventIn>,
    #[serde(default)]
    exit_ratio: Option<Vec<f64>>,
    #[serde(default)]
    bets: Vec<BetIn>,
    #[serde(default = "d_horizon")]
    horizon_days: i64,
    #[serde(default = "d_paths")]
    paths: i64,
    #[serde(default = "d_seed")]
    seed: u64,
    #[serde(default = "d_df")]
    student_t_df: f64,
    #[serde(default)]
    gamma: f64,
}

#[derive(Deserialize, Default)]
struct WhatIfIn {
    horizon_days: Option<i64>,
    paths: Option<i64>,
    seed: Option<u64>,
    gamma: Option<f64>,
    #[serde(default)]
    prob_overrides: HashMap<String, f64>,
}

struct Percentiles<'a>(&'a [(&'static str, f64)], bool);

impl Serialize for Percentiles<'_> {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        let mut m = s.serialize_map(Some(self.0.len()))?;
        for (k, v) in self.0 {
            m.serialize_entry(k, &if self.1 { round(*v, 2) } else { *v })?;
        }
        m.end()
    }
}

#[derive(Serialize)]
struct Bin {
    lo: f64,
    hi: f64,
    count: u64,
}

#[derive(Serialize)]
struct Contribution {
    market_id: String,
    question: String,
    cvar_share: f64,
}

#[derive(Serialize)]
struct Simulation<'a> {
    horizon_days: i64,
    paths: i64,
    start_value_usd: f64,
    percentiles: Percentiles<'a>,
    histogram: Vec<Bin>,
    expected_usd: f64,
    var95_usd: f64,
    cvar95_usd: f64,
    prob_loss_10pct: f64,
    prob_gain: f64,
    event_contributions: Vec<Contribution>,
    certainty_equivalent: Option<f64>,
    prob_drawdown_20: Option<f64>,
    drawdown_p95: Option<f64>,
    drawdown_median: Option<f64>,
    prob_recover: f64,
    engine: &'static str,
    elapsed_ms: f64,
}

#[derive(Serialize)]
struct Raw<'a> {
    percentiles: Percentiles<'a>,
    histogram: Vec<(f64, f64, u64)>,
    expected: f64,
    var95: f64,
    cvar95: f64,
    prob_loss_10pct: f64,
    prob_gain: f64,
    event_cvar_share: &'a [f64],
    certainty_equivalent: Option<f64>,
    prob_drawdown_20: Option<f64>,
    drawdown_p95: Option<f64>,
    drawdown_median: Option<f64>,
    prob_recover: f64,
    start_value: f64,
    elapsed_ms: f64,
    engine: &'static str,
}

fn round(x: f64, digits: i32) -> f64 {
    let f = 10f64.powi(digits);
    (x * f).round() / f
}

/// NaN (metric off or undefined) -> null; otherwise rounded to `digits` (None = unrounded).
fn opt(x: f64, digits: Option<i32>) -> Option<f64> {
    if x.is_nan() { None } else { Some(digits.map_or(x, |d| round(x, d))) }
}

fn err(e: impl std::fmt::Display) -> JsError {
    JsError::new(&e.to_string())
}

fn to_js<T: Serialize>(v: &T) -> Result<JsValue, JsError> {
    v.serialize(&serde_wasm_bindgen::Serializer::json_compatible()).map_err(err)
}

/// `RiskServiceImpl._to_simulation`: rounding, var/cvar floored at 0, contributions sorted by share.
fn to_simulation(out: &Output, inp: &Inputs, ids: &[String], questions: &[String]) -> Result<JsValue, JsError> {
    let mut contrib: Vec<Contribution> = out
        .event_cvar_share
        .iter()
        .enumerate()
        .map(|(k, s)| Contribution {
            market_id: ids.get(k).cloned().unwrap_or_else(|| format!("event_{k}")),
            question: questions.get(k).cloned().unwrap_or_default(),
            cvar_share: round(*s, 4),
        })
        .collect();
    contrib.sort_by(|a, b| b.cvar_share.total_cmp(&a.cvar_share));
    let sim = Simulation {
        horizon_days: inp.horizon_days,
        paths: inp.paths,
        start_value_usd: round(out.start_value, 2),
        percentiles: Percentiles(&out.percentiles, true),
        histogram: out.histogram.iter().map(|&(lo, hi, count)| Bin { lo: round(lo, 2), hi: round(hi, 2), count }).collect(),
        expected_usd: round(out.expected, 2),
        var95_usd: round(out.var95.max(0.0), 2),
        cvar95_usd: round(out.cvar95.max(0.0), 2),
        prob_loss_10pct: round(out.prob_loss_10pct, 4),
        prob_gain: round(out.prob_gain, 4),
        event_contributions: contrib,
        certainty_equivalent: opt(out.certainty_equivalent, Some(2)),
        prob_drawdown_20: opt(out.prob_drawdown_20, Some(4)),
        drawdown_p95: opt(out.drawdown_p95, Some(4)),
        drawdown_median: opt(out.drawdown_median, Some(4)),
        prob_recover: round(out.prob_recover, 4),
        engine: "wasm",
        elapsed_ms: round(out.elapsed_ms, 2),
    };
    to_js(&sim)
}

fn raw(out: &Output) -> Result<JsValue, JsError> {
    to_js(&Raw {
        percentiles: Percentiles(&out.percentiles, false),
        histogram: out.histogram.clone(),
        expected: out.expected,
        var95: out.var95,
        cvar95: out.cvar95,
        prob_loss_10pct: out.prob_loss_10pct,
        prob_gain: out.prob_gain,
        event_cvar_share: &out.event_cvar_share,
        certainty_equivalent: opt(out.certainty_equivalent, None),
        prob_drawdown_20: opt(out.prob_drawdown_20, None),
        drawdown_p95: opt(out.drawdown_p95, None),
        drawdown_median: opt(out.drawdown_median, None),
        prob_recover: out.prob_recover,
        start_value: out.start_value,
        elapsed_ms: out.elapsed_ms,
        engine: "wasm",
    })
}

fn parse<T: for<'de> Deserialize<'de>>(v: JsValue, what: &str) -> Result<T, JsError> {
    serde_wasm_bindgen::from_value(v).map_err(|e| JsError::new(&format!("invalid {what}: {e}")))
}

/// Monte Carlo simulation; returns the backend's `Simulation` shape (engine = "wasm").
#[wasm_bindgen(unchecked_return_type = "Simulation")]
pub fn simulate(#[wasm_bindgen(unchecked_param_type = "SimInput")] input: JsValue) -> Result<JsValue, JsError> {
    let si: SimInput = parse(input, "simulation input")?;
    let inp = si.to_inputs();
    let out = sim::simulate(&inp).map_err(err)?;
    to_simulation(&out, &inp, &si.market_ids, &si.questions)
}

/// Monte Carlo simulation; returns the unrounded engine output (same keys as the native PyO3 dict).
#[wasm_bindgen(js_name = simulateRaw, unchecked_return_type = "RawSimulation")]
pub fn simulate_raw(#[wasm_bindgen(unchecked_param_type = "SimInput")] input: JsValue) -> Result<JsValue, JsError> {
    let si: SimInput = parse(input, "simulation input")?;
    let out = sim::simulate(&si.to_inputs()).map_err(err)?;
    raw(&out)
}

/// Typed-array entry point (no JSON conversion of the matrices): `cov` is N*N and `event_deltas` K*N, row-major.
/// Inputs are passed to the engine as given (no clamping); returns the raw output. `gamma` is optional (default 0).
#[wasm_bindgen(js_name = simulateTyped, unchecked_return_type = "RawSimulation")]
#[allow(clippy::too_many_arguments)]
pub fn simulate_typed(values: Vec<f64>, mu: Vec<f64>, cov: Vec<f64>, event_probs: Vec<f64>, event_deltas: Vec<f64>,
                      event_corr: f64, horizon_days: i32, paths: u32, seed: f64,
                      student_t_df: f64, gamma: Option<f64>) -> Result<JsValue, JsError> {
    let n = values.len();
    let k = event_probs.len();
    if cov.len() != n * n {
        return Err(JsError::new(&format!("cov must have N*N = {} entries, got {}", n * n, cov.len())));
    }
    if event_deltas.len() != k * n {
        return Err(JsError::new(&format!("event_deltas must have K*N = {} entries, got {}", k * n,
                                         event_deltas.len())));
    }
    if !(seed >= 0.0 && seed.fract() == 0.0 && seed <= 9_007_199_254_740_991.0) {
        return Err(JsError::new("seed must be a non-negative safe integer"));
    }
    let rows = |flat: &[f64]| -> Vec<Vec<f64>> { if n == 0 { vec![] } else { flat.chunks(n).map(<[f64]>::to_vec).collect() } };
    let inp = Inputs {
        values,
        mu,
        cov: rows(&cov),
        event_probs,
        event_deltas: rows(&event_deltas),
        event_corr,
        event_corr_vec: None,
        horizon_days: horizon_days as i64,
        paths: paths as i64,
        seed: seed as u64,
        student_t_df,
        gamma: gamma.unwrap_or(0.0),
        exit_ratio: None,
    };
    raw(&sim::simulate(&inp).map_err(err)?)
}

fn model_inputs(model: JsValue, what_if: Option<JsValue>) -> Result<(SimInput, Inputs), JsError> {
    let m: ModelIn = parse(model, "risk model")?;
    let w: WhatIfIn = match what_if {
        Some(v) if !v.is_undefined() && !v.is_null() => parse(v, "what-if")?,
        _ => WhatIfIn::default(),
    };
    let spec = ModelSpec {
        values: m.values.clone(),
        mu: m.mu,
        vol: m.vol,
        corr: m.corr,
        shrink: m.shrink,
        event_corr: m.event_corr,
        events: m
            .events
            .iter()
            .map(|e| EventSpec {
                prob_market: e.prob_market,
                prob: e.prob,
                years_to_resolution: e.years_to_resolution,
                info_c: e.info_c,
                corr_loading: e.corr_loading,
                flip: e.flip,
                deltas: e.deltas.clone(),
            })
            .collect(),
        exit_ratio: m.exit_ratio,
        bets: m
            .bets
            .iter()
            .map(|b| BetSpec { event: b.event, value: b.value_usd, shares: b.shares, yes: !b.side.eq_ignore_ascii_case("no") })
            .collect(),
    };
    let overrides: Vec<Option<f64>> = m.events.iter().map(|e| w.prob_overrides.get(&e.market_id).copied()).collect();
    let horizon = w.horizon_days.unwrap_or(m.horizon_days);
    let mut inp = whatif::build_inputs(&spec, horizon, &overrides, w.paths.unwrap_or(m.paths),
                                       w.seed.unwrap_or(m.seed), m.student_t_df)
        .map_err(err)?;
    inp.gamma = w.gamma.unwrap_or(m.gamma);
    let si = SimInput {
        values: inp.values.clone(),
        mu: inp.mu.clone(),
        cov: inp.cov.clone(),
        event_probs: inp.event_probs.clone(),
        event_deltas: inp.event_deltas.clone(),
        event_corr: inp.event_corr,
        event_corr_vec: inp.event_corr_vec.clone(),
        horizon_days: inp.horizon_days,
        paths: inp.paths,
        seed: inp.seed,
        student_t_df: inp.student_t_df,
        gamma: inp.gamma,
        exit_ratio: inp.exit_ratio.clone(),
        market_ids: m.events.iter().map(|e| e.market_id.clone()).collect(),
        questions: m.events.iter().map(|e| e.question.clone()).collect(),
    };
    Ok((si, inp))
}

/// Engine input for a what-if (horizon, probability overrides by market id) on a GET /api/risk/model payload.
#[wasm_bindgen(js_name = buildInputs, unchecked_return_type = "SimInput")]
pub fn build_inputs(#[wasm_bindgen(unchecked_param_type = "RiskModel")] model: JsValue,
                    #[wasm_bindgen(unchecked_param_type = "WhatIf | null")] what_if: Option<JsValue>)
                    -> Result<JsValue, JsError> {
    to_js(&model_inputs(model, what_if)?.0)
}

/// What-if simulation on a GET /api/risk/model payload; returns the `Simulation` shape.
#[wasm_bindgen(js_name = simulateModel, unchecked_return_type = "Simulation")]
pub fn simulate_model(#[wasm_bindgen(unchecked_param_type = "RiskModel")] model: JsValue,
                      #[wasm_bindgen(unchecked_param_type = "WhatIf | null")] what_if: Option<JsValue>)
                      -> Result<JsValue, JsError> {
    let (si, _) = model_inputs(model, what_if)?;
    let inp = si.to_inputs();
    let out = sim::simulate(&inp).map_err(err)?;
    to_simulation(&out, &inp, &si.market_ids, &si.questions)
}

/// Engine version string.
#[wasm_bindgen]
pub fn version() -> String {
    env!("CARGO_PKG_VERSION").to_string()
}

/// Milliseconds for one simulate() on the synthetic 10-asset, 8-event portfolio (after one warm-up run).
#[wasm_bindgen]
pub fn benchmark(paths: u32) -> Result<f64, JsError> {
    sim::simulate(&sim::synthetic_inputs((paths as i64).min(20_000), 1)).map_err(err)?;
    let t = Timer::start();
    sim::simulate(&sim::synthetic_inputs(paths as i64, 1)).map_err(err)?;
    Ok(t.ms())
}
