//! Monte Carlo jump-diffusion portfolio simulation (pure Rust core, no Python types).
//!
//! Spec (shared with the NumPy twin in backend/app/simulation.py):
//! terminal-only model, horizon T = horizon_days / 365.
//!   z ~ MVN(0, cov*T) (Cholesky; multivariate Student-t scaled to the same covariance when df > 2)
//!   g_i = exp((mu_i - cov_ii/2) T + z_i)
//!   Student-t (2 < df < inf): mixing scale u = sqrt((df-2)/chi2_df) per path; asset i uses u_i = k_i min(u, c_i),
//!   c_i = clamp(T_LOG_CAP / s_i, 1, T_SCALE_MAX), s_i = sqrt(cov_ii T), k_i = E[min(u, c_i)^2]^(-1/2) (same
//!   variance), and g_i = exp(mu_i T - ln M_i + u_i z_i), M_i = E[exp(u_i^2 s_i^2 / 2)] (`t_mixing_terms`), so
//!   E[g_i] = exp(mu_i T) exactly. Uncapped, exp of a t-scaled normal has an infinite mean and `expected` rode on
//!   one path (a 1Y what-if read +48k on a 124k portfolio, above its own p95).
//!   event k resolves YES iff Phi(sqrt(rho) M + sqrt(1-rho) eps_k) < p_k
//!   (optional per-event loadings event_corr_vec: rho -> rho_k, so corr(k, l) = sqrt(rho_k rho_l); absent = scalar)
//!   J_i = sum_k (YES ? (1-p_k) : -p_k) * delta_ki, end value V_i g_i max(1 + J_i, 0.01)
//!   optional exit_ratio r_i > 0 (a position that closes at price r_i x today's, e.g. a perp's stop-loss or
//!   liquidation): end value max(end_i, V_i r_i), i.e. a long's price ratio is floored at r_i and a short's (V_i < 0)
//!   capped at r_i. Terminal-value bound only: a path that touches the exit and comes back is not closed.
//!
//! Path risk on top of the terminal model (no extra time steps):
//!   certainty equivalent (CRRA gamma, 0 = off): x = max(W, 1e-9 S) / S,
//!     gamma = 1: S exp(mean ln x), else S (mean x^(1-gamma))^(1/(1-gamma)) (log-sum-exp, no overflow)
//!   drawdown: ln(V_t / S) is treated as a Brownian bridge from 0 to c = ln x with variance
//!     s^2 = (v' Cov v / S^2) T (times the path's Student-t scale^2), so its minimum is
//!     m = (c - sqrt(c^2 - 2 s^2 ln U)) / 2, U ~ U(0,1) from a SEPARATE stream (the chunk stream after a
//!     xoshiro long_jump, so the terminal numbers do not change); drawdown = 1 - exp(min(m, c, 0)).
//!     Approximations: the portfolio's log value is a single Brownian motion (sum of GBMs is not GBM), and
//!     event jumps are folded into the bridge endpoint (as if they resolve at the horizon). S <= 0 -> NaN.

#![allow(clippy::excessive_precision, clippy::needless_range_loop, clippy::neg_cmp_op_on_partial_ord)]

use rand::SeedableRng;
use rand::distr::Open01;
use rand_distr::{ChiSquared, Distribution, StandardNormal};
use rand_xoshiro::Xoshiro256PlusPlus;
#[cfg(feature = "parallel")]
use rayon::prelude::*;

pub const CHUNK: usize = 2048;
pub const HIST_BINS: usize = 40;
pub const MIN_PATHS: usize = 100;
pub const MAX_PATHS: usize = 5_000_000;
pub const MAX_HORIZON_DAYS: i64 = 3650;
pub const JUMP_FLOOR: f64 = 0.01;
/// Cap on the Student-t mixing scale u = sqrt((df-2)/chi2): a path's diffusion is at most ~3x its usual size.
/// E[exp(t)] is infinite, so uncapped a 1-in-a-million chi2 draw near 0 grows a high-vol holding by e^15 or more and
/// the sample mean (`expected`) lands far above p95. At df 5-6 it binds on ~0.15% of paths.
pub const T_SCALE_MAX: f64 = 3.0;
/// High-vol assets get a tighter cap, c_i = T_LOG_CAP / s_i (s_i = sqrt(cov_ii T), never below 1), so a scaled shock's
/// sd stays near <= 2 log units and the sample mean of e^z stays within a few % of its true value (s_i = 0.97: seeds
/// spread +-5% instead of 10x). Binds only when s_i > 2/3 (e.g. 1Y on a 70%+ vol coin). Shared with
/// backend/app/services/simulation.py.
pub const T_LOG_CAP: f64 = 2.0;
/// Quadrature nodes for the cap moments (log-spaced over chi2's support).
const T_QUAD_NODES: usize = 2000;

/// Per-asset Student-t terms for diffusion variances s2_i = cov_ii T: (c_i, k_i, ln M_i). Asset i's shock is
/// z_i k_i min(u, c_i) with k_i = E[min(u, c_i)^2]^(-1/2) (variance kept at s2_i) and its drift carries -ln M_i,
/// M_i = E[exp(k_i^2 min(u, c_i)^2 s2_i / 2)] = E[e^(shock)], so E[g_i] = e^(mu_i T) exactly. u^2 = (df - 2) / X,
/// X ~ chi2_df: midpoint rule in y = ln X on [ln 1e-8, ln(df + 40 sqrt(2 df) + 40)], weights X^(df/2) e^(-X/2),
/// self-normalized.
pub fn t_mixing_terms(df: f64, s2: &[f64]) -> Vec<(f64, f64, f64)> {
    let (lo, hi) = (1e-8f64.ln(), (df + 40.0 * (2.0 * df).sqrt() + 40.0).ln());
    let h = (hi - lo) / T_QUAD_NODES as f64;
    let nodes: Vec<(f64, f64)> = (0..T_QUAD_NODES)
        .map(|j| {
            let x = (lo + (j as f64 + 0.5) * h).exp();
            ((df - 2.0) / x, 0.5 * df * x.ln() - 0.5 * x)
        })
        .collect();
    let peak = nodes.iter().map(|n| n.1).fold(f64::NEG_INFINITY, f64::max);
    let w: Vec<f64> = nodes.iter().map(|n| (n.1 - peak).exp()).collect();
    let total: f64 = w.iter().sum();
    let mean = |f: &dyn Fn(f64) -> f64| nodes.iter().zip(&w).map(|(&(u2, _), &wj)| wj * f(u2)).sum::<f64>() / total;
    s2.iter()
        .map(|&v| {
            let c = if v > 0.0 { (T_LOG_CAP / v.sqrt()).clamp(1.0, T_SCALE_MAX) } else { T_SCALE_MAX };
            let k2 = 1.0 / mean(&|u2| u2.min(c * c));
            let log_m = if v > 0.0 { mean(&|u2| (0.5 * v * k2 * u2.min(c * c)).exp()).ln() } else { 0.0 };
            (c, k2.sqrt(), log_m)
        })
        .collect()
}
pub const PERCENTILES: [(&str, f64); 9] = [
    ("p1", 1.0),
    ("p5", 5.0),
    ("p10", 10.0),
    ("p25", 25.0),
    ("p50", 50.0),
    ("p75", 75.0),
    ("p90", 90.0),
    ("p95", 95.0),
    ("p99", 99.0),
];

#[derive(Clone, Debug)]
pub struct Inputs {
    pub values: Vec<f64>,
    pub mu: Vec<f64>,
    pub cov: Vec<Vec<f64>>,
    pub event_probs: Vec<f64>,
    pub event_deltas: Vec<Vec<f64>>,
    pub event_corr: f64,
    /// Optional per-event one-factor loadings rho_k in [0, 1] (len K); None = `event_corr` for every event.
    pub event_corr_vec: Option<Vec<f64>>,
    pub horizon_days: i64,
    pub paths: i64,
    pub seed: u64,
    pub student_t_df: f64,
    /// CRRA risk aversion for `certainty_equivalent` (0 = skip, output NaN).
    pub gamma: f64,
    /// Optional per-asset exit price ratios r_i (len N; 0 = no exit): end value >= V_i r_i (see the module doc).
    pub exit_ratio: Option<Vec<f64>>,
}

#[derive(Clone, Debug)]
pub struct Output {
    pub start_value: f64,
    pub percentiles: Vec<(&'static str, f64)>,
    pub histogram: Vec<(f64, f64, u64)>,
    pub expected: f64,
    pub var95: f64,
    pub cvar95: f64,
    pub prob_loss_10pct: f64,
    pub prob_gain: f64,
    pub event_cvar_share: Vec<f64>,
    /// CRRA certainty equivalent of W in dollars (NaN when gamma == 0 or S <= 0).
    pub certainty_equivalent: f64,
    /// P(max drawdown within the horizon >= 20%) under the Brownian-bridge model (NaN when S <= 0).
    pub prob_drawdown_20: f64,
    /// 95th percentile of the max drawdown (fraction of S; the 1-in-20 worst dip).
    pub drawdown_p95: f64,
    pub drawdown_median: f64,
    /// P(W >= S) (prob_gain is the strict P(W > S)).
    pub prob_recover: f64,
    pub elapsed_ms: f64,
}

pub fn validate(inp: &Inputs) -> Result<(), String> {
    let n = inp.values.len();
    if n == 0 {
        return Err("values must contain at least one asset".into());
    }
    if let Some(i) = inp.values.iter().position(|v| !v.is_finite()) {
        return Err(format!("values[{i}] is not finite"));
    }
    if inp.mu.len() != n {
        return Err(format!("mu has length {} but values has length {n}", inp.mu.len()));
    }
    if let Some(i) = inp.mu.iter().position(|v| !v.is_finite()) {
        return Err(format!("mu[{i}] is not finite"));
    }
    if inp.cov.len() != n {
        return Err(format!("cov must be {n}x{n} but has {} rows", inp.cov.len()));
    }
    for (i, row) in inp.cov.iter().enumerate() {
        if row.len() != n {
            return Err(format!("cov row {i} has length {} (expected {n})", row.len()));
        }
        if let Some(j) = row.iter().position(|v| !v.is_finite()) {
            return Err(format!("cov[{i}][{j}] is not finite"));
        }
    }
    for i in 0..n {
        if inp.cov[i][i] < 0.0 {
            return Err(format!("cov[{i}][{i}] is negative (variances must be >= 0)"));
        }
        for j in 0..i {
            let (a, b) = (inp.cov[i][j], inp.cov[j][i]);
            if (a - b).abs() > 1e-8 + 1e-6 * a.abs().max(b.abs()) {
                return Err(format!("cov is not symmetric: cov[{i}][{j}]={a} vs cov[{j}][{i}]={b}"));
            }
        }
    }
    let k = inp.event_probs.len();
    for (e, &p) in inp.event_probs.iter().enumerate() {
        if !(0.0..=1.0).contains(&p) {
            return Err(format!("event_probs[{e}]={p} must be in [0, 1]"));
        }
    }
    if inp.event_deltas.len() != k {
        return Err(format!(
            "event_deltas has {} rows but event_probs has {k} events (expected K x N)",
            inp.event_deltas.len()
        ));
    }
    for (e, row) in inp.event_deltas.iter().enumerate() {
        if row.len() != n {
            return Err(format!("event_deltas row {e} has length {} (expected N={n})", row.len()));
        }
        if let Some(j) = row.iter().position(|v| !v.is_finite()) {
            return Err(format!("event_deltas[{e}][{j}] is not finite"));
        }
    }
    if !(0.0..=1.0).contains(&inp.event_corr) {
        return Err(format!("event_corr={} must be in [0, 1]", inp.event_corr));
    }
    if let Some(v) = &inp.event_corr_vec {
        if v.len() != k {
            return Err(format!("event_corr_vec has length {} (expected K={k})", v.len()));
        }
        if let Some(e) = v.iter().position(|r| !(0.0..=1.0).contains(r)) {
            return Err(format!("event_corr_vec[{e}]={} must be in [0, 1]", v[e]));
        }
    }
    if inp.horizon_days < 1 || inp.horizon_days > MAX_HORIZON_DAYS {
        return Err(format!("horizon_days={} must be in [1, {MAX_HORIZON_DAYS}]", inp.horizon_days));
    }
    if inp.paths < MIN_PATHS as i64 || inp.paths > MAX_PATHS as i64 {
        return Err(format!("paths={} must be in [{MIN_PATHS}, {MAX_PATHS}]", inp.paths));
    }
    if inp.student_t_df.is_nan() {
        return Err("student_t_df is NaN (use <= 2 or inf for Gaussian diffusion)".into());
    }
    if !inp.gamma.is_finite() {
        return Err(format!("gamma={} must be finite (0 = no certainty equivalent)", inp.gamma));
    }
    if let Some(r) = &inp.exit_ratio {
        if r.len() != n {
            return Err(format!("exit_ratio has length {} (expected N={n})", r.len()));
        }
        if let Some(i) = r.iter().position(|x| !(x.is_finite() && *x >= 0.0)) {
            return Err(format!("exit_ratio[{i}]={} must be finite and >= 0 (0 = no exit)", r[i]));
        }
    }
    Ok(())
}

/// Lower-triangular Cholesky factor (row-major n*n) of a positive semidefinite matrix.
/// Zero pivots (degenerate directions, e.g. zero-vol assets) give exact zero columns.
fn cholesky_psd(a: &[f64], n: usize) -> Option<Vec<f64>> {
    let scale = (0..n).map(|i| a[i * n + i]).fold(0.0_f64, f64::max);
    let tol = 1e-12 * scale;
    let off_tol = 1e-6 * scale;
    let mut l = vec![0.0; n * n];
    for j in 0..n {
        let d = a[j * n + j] - (0..j).map(|k| l[j * n + k] * l[j * n + k]).sum::<f64>();
        if d < -tol {
            return None;
        }
        if d <= tol {
            for i in (j + 1)..n {
                let r = a[i * n + j] - (0..j).map(|k| l[i * n + k] * l[j * n + k]).sum::<f64>();
                if r.abs() > off_tol {
                    return None;
                }
            }
            continue;
        }
        let ljj = d.sqrt();
        l[j * n + j] = ljj;
        for i in (j + 1)..n {
            let r = a[i * n + j] - (0..j).map(|k| l[i * n + k] * l[j * n + k]).sum::<f64>();
            l[i * n + j] = r / ljj;
        }
    }
    Some(l)
}

/// Cholesky with escalating diagonal jitter (relative to the mean variance) when the matrix is
/// not numerically PSD.
pub fn cholesky_with_jitter(cov: &[Vec<f64>]) -> Result<Vec<f64>, String> {
    let n = cov.len();
    let mut a = vec![0.0; n * n];
    for i in 0..n {
        for j in 0..n {
            a[i * n + j] = 0.5 * (cov[i][j] + cov[j][i]);
        }
    }
    if let Some(l) = cholesky_psd(&a, n) {
        return Ok(l);
    }
    let mean_var = ((0..n).map(|i| a[i * n + i]).sum::<f64>() / n as f64).max(1e-12);
    let mut jitter = 1e-10 * mean_var;
    while jitter <= mean_var {
        let mut b = a.clone();
        for i in 0..n {
            b[i * n + i] += jitter;
        }
        if let Some(l) = cholesky_psd(&b, n) {
            return Ok(l);
        }
        jitter *= 10.0;
    }
    Err("cov is not positive semidefinite (Cholesky failed even with jitter up to the mean variance)".into())
}

/// Inverse standard normal CDF (Wichura 1988, AS241 PPND16; ~1e-16 relative accuracy).
pub fn norm_ppf(p: f64) -> f64 {
    if p <= 0.0 {
        return f64::NEG_INFINITY;
    }
    if p >= 1.0 {
        return f64::INFINITY;
    }
    let q = p - 0.5;
    if q.abs() <= 0.425 {
        let r = 0.180625 - q * q;
        return q
            * (((((((r * 2509.0809287301226727 + 33430.575583588128105) * r + 67265.770927008700853) * r
                + 45921.953931549871457)
                * r
                + 13731.693765509461125)
                * r
                + 1971.5909503065514427)
                * r
                + 133.14166789178437745)
                * r
                + 3.387132872796366608)
            / (((((((r * 5226.495278852545925 + 28729.085735721942674) * r + 39307.89580009271061) * r
                + 21213.794301586595867)
                * r
                + 5394.1960214247511077)
                * r
                + 687.1870074920579083)
                * r
                + 42.313330701600911252)
                * r
                + 1.0);
    }
    let mut r = if q < 0.0 { p } else { 1.0 - p };
    r = (-r.ln()).sqrt();
    let val = if r <= 5.0 {
        r -= 1.6;
        (((((((r * 7.7454501427834140764e-4 + 0.0227238449892691845833) * r + 0.24178072517745061177) * r
            + 1.27045825245236838258)
            * r
            + 3.64784832476320460504)
            * r
            + 5.7694972214606914055)
            * r
            + 4.6303378461565452959)
            * r
            + 1.42343711074968357734)
            / (((((((r * 1.05075007164441684324e-9 + 5.475938084995344946e-4) * r
                + 0.0151986665636164571966)
                * r
                + 0.14810397642748007459)
                * r
                + 0.68976733498510000455)
                * r
                + 1.6763848301838038494)
                * r
                + 2.05319162663775882187)
                * r
                + 1.0)
    } else {
        r -= 5.0;
        (((((((r * 2.01033439929228813265e-7 + 2.71155556874348757815e-5) * r + 0.0012426609473880784386) * r
            + 0.026532189526576123093)
            * r
            + 0.29656057182850489123)
            * r
            + 1.7848265399172913358)
            * r
            + 5.4637849111641143699)
            * r
            + 6.6579046435011037772)
            / (((((((r * 2.04426310338993978564e-15 + 1.4215117583164458887e-7) * r
                + 1.8463183175100546818e-5)
                * r
                + 7.868691311456132591e-4)
                * r
                + 0.0148753612908506148525)
                * r
                + 0.13692988092273580531)
                * r
                + 0.59983220655588793769)
                * r
                + 1.0)
    };
    if q < 0.0 { -val } else { val }
}

/// Linear-interpolated percentile of sorted data (NumPy's default "linear" method), q in [0, 100].
pub fn percentile_sorted(sorted: &[f64], q: f64) -> f64 {
    let n = sorted.len();
    if n == 1 {
        return sorted[0];
    }
    let h = (n - 1) as f64 * (q / 100.0);
    let lo = h.floor() as usize;
    if lo >= n - 1 {
        return sorted[n - 1];
    }
    let frac = h - lo as f64;
    sorted[lo] + frac * (sorted[lo + 1] - sorted[lo])
}

/// Per-chunk RNG seed: SplitMix64-style mix of (seed, chunk) so streams do not collide for nearby seeds.
fn chunk_seed(seed: u64, chunk: u64) -> u64 {
    let mut z = seed ^ chunk.wrapping_add(1).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ (z >> 31)
}

struct Model {
    n: usize,
    k: usize,
    values: Vec<f64>,
    drift: Vec<f64>,
    chol: Vec<f64>,
    chi2: Option<ChiSquared<f64>>,
    t_df: f64,
    /// Per-asset Student-t mixing cap c_i and variance rescale k_i (unused when Gaussian).
    t_cap: Vec<(f64, f64)>,
    thresholds: Vec<f64>,
    up: Vec<f64>,
    down: Vec<f64>,
    deltas: Vec<f64>,
    sqrt_rho: Vec<f64>,
    sqrt_1m_rho: Vec<f64>,
    start: f64,
    bridge_var: f64,
    /// Per-asset lower bound on the end value, V_i r_i (-inf = none); None = no exit ratios given.
    end_floor: Option<Vec<f64>>,
}

/// Per-event loadings: `event_corr_vec` when given, else the scalar `event_corr` for every event.
fn rho_vec(inp: &Inputs) -> Vec<f64> {
    match &inp.event_corr_vec {
        Some(v) => v.clone(),
        None => vec![inp.event_corr; inp.event_probs.len()],
    }
}

impl Model {
    fn new(inp: &Inputs) -> Result<Self, String> {
        let n = inp.values.len();
        let k = inp.event_probs.len();
        let t = inp.horizon_days as f64 / 365.0;
        let sqrt_t = t.sqrt();
        let mut chol = cholesky_with_jitter(&inp.cov)?;
        chol.iter_mut().for_each(|x| *x *= sqrt_t);
        let mut drift: Vec<f64> = (0..n).map(|i| (inp.mu[i] - 0.5 * inp.cov[i][i]) * t).collect();
        let start: f64 = inp.values.iter().sum();
        let mut port_var = 0.0;
        for i in 0..n {
            for j in 0..n {
                port_var += inp.values[i] * inp.cov[i][j] * inp.values[j];
            }
        }
        let bridge_var = if start > 0.0 { (port_var / (start * start)).max(0.0) * t } else { 0.0 };
        let df = inp.student_t_df;
        let chi2 = if df > 2.0 && df.is_finite() {
            Some(ChiSquared::new(df).map_err(|e| format!("invalid student_t_df={df}: {e}"))?)
        } else {
            None
        };
        let mut t_cap = vec![(T_SCALE_MAX, 1.0); n];
        if chi2.is_some() {
            let s2: Vec<f64> = (0..n).map(|i| inp.cov[i][i].max(0.0) * t).collect();
            for (i, (c, k, log_m)) in t_mixing_terms(df, &s2).into_iter().enumerate() {
                // the Gaussian drift's -s^2/2 is ln E[e^z]; the capped t mixture's is ln M_i
                drift[i] = inp.mu[i] * t - log_m;
                t_cap[i] = (c, k);
            }
        }
        Ok(Model {
            n,
            k,
            values: inp.values.clone(),
            drift,
            chol,
            chi2,
            t_df: df,
            t_cap,
            thresholds: inp.event_probs.iter().map(|&p| norm_ppf(p)).collect(),
            up: inp.event_probs.iter().map(|&p| 1.0 - p).collect(),
            down: inp.event_probs.iter().map(|&p| -p).collect(),
            deltas: inp.event_deltas.iter().flatten().copied().collect(),
            sqrt_rho: rho_vec(inp).iter().map(|r| r.sqrt()).collect(),
            sqrt_1m_rho: rho_vec(inp).iter().map(|r| (1.0 - r).sqrt()).collect(),
            start,
            bridge_var,
            end_floor: inp.exit_ratio.as_ref().map(|r| {
                r.iter().zip(&inp.values).map(|(&r, &v)| if r > 0.0 { v * r } else { f64::NEG_INFINITY }).collect()
            }),
        })
    }

    /// Simulates one chunk of paths: writes terminal W per path and the K per-event jump P&L
    /// contributions (sum_i V_i g_i f_k delta_ki, before the jump floor and exit bounds) per path, and the bridge max drawdown
    /// (uniforms from `bridge_rng` only, so `rng`'s stream and W are unchanged by the drawdown model).
    fn run_chunk(&self, rng: &mut Xoshiro256PlusPlus, bridge_rng: &mut Xoshiro256PlusPlus, w_out: &mut [f64],
                 contrib_out: &mut [f64], dd_out: &mut [f64], stride: usize) {
        let (n, k) = (self.n, self.k);
        let mut normals = vec![0.0; n];
        let mut vg = vec![0.0; n];
        let mut jump = vec![0.0; n];
        for (p, w_slot) in w_out.iter_mut().enumerate() {
            for x in normals.iter_mut() {
                *x = StandardNormal.sample(rng);
            }
            let t_scale = match &self.chi2 {
                Some(chi2) => ((self.t_df - 2.0) / chi2.sample(rng)).sqrt().min(T_SCALE_MAX),
                None => 1.0,
            };
            for i in 0..n {
                let row = &self.chol[i * n..i * n + i + 1];
                let z: f64 = row.iter().zip(&normals[..=i]).map(|(a, b)| a * b).sum();
                let (c, k) = self.t_cap[i];
                vg[i] = self.values[i] * (self.drift[i] + z * k * t_scale.min(c)).exp();
            }
            jump.iter_mut().for_each(|j| *j = 0.0);
            if k > 0 {
                let m: f64 = StandardNormal.sample(rng);
                let contrib = &mut contrib_out[p * stride..p * stride + k];
                for e in 0..k {
                    let eps: f64 = StandardNormal.sample(rng);
                    let latent = self.sqrt_rho[e] * m + self.sqrt_1m_rho[e] * eps;
                    let f = if latent < self.thresholds[e] { self.up[e] } else { self.down[e] };
                    let d = &self.deltas[e * n..(e + 1) * n];
                    let mut pnl = 0.0;
                    for i in 0..n {
                        jump[i] += f * d[i];
                        pnl += vg[i] * d[i];
                    }
                    contrib[e] = f * pnl;
                }
            }
            let mut w = 0.0;
            match &self.end_floor {
                None => {
                    for i in 0..n {
                        w += vg[i] * (1.0 + jump[i]).max(JUMP_FLOOR);
                    }
                }
                Some(floor) => {
                    for i in 0..n {
                        w += (vg[i] * (1.0 + jump[i]).max(JUMP_FLOOR)).max(floor[i]);
                    }
                }
            }
            *w_slot = w;
            let u: f64 = Open01.sample(bridge_rng);
            dd_out[p] = if self.start > 0.0 {
                bridge_drawdown((w / self.start).max(W_FLOOR), self.bridge_var * t_scale * t_scale, u)
            } else {
                f64::NAN
            };
        }
    }
}

/// Floor on W / S for logs and powers (wipe-outs and net-short negatives).
pub const W_FLOOR: f64 = 1e-9;
pub const DRAWDOWN_LINE: f64 = 0.20;

/// Max drawdown of a Brownian bridge in log value from 0 to c = ln x with total variance `var`, U = `u` in (0, 1].
/// When the minimum is the start or the end point it is exact: max(0, 1 - x).
pub fn bridge_drawdown(x: f64, var: f64, u: f64) -> f64 {
    let c = x.ln();
    let m = 0.5 * (c - (c * c - 2.0 * var * u.ln()).sqrt());
    if !(m < c.min(0.0)) {
        (1.0 - x).max(0.0)
    } else {
        -m.exp_m1()
    }
}

/// CRRA certainty equivalent of the terminal values (see the module doc); NaN when gamma == 0 or start <= 0.
pub fn certainty_equivalent(w: &[f64], start: f64, gamma: f64) -> f64 {
    if gamma == 0.0 || !(start > 0.0) || w.is_empty() {
        return f64::NAN;
    }
    let n = w.len() as f64;
    let logs = || w.iter().map(|&x| (x / start).max(W_FLOOR).ln());
    if gamma == 1.0 {
        return start * (logs().sum::<f64>() / n).exp();
    }
    let a = 1.0 - gamma;
    let hi = logs().map(|l| a * l).fold(f64::NEG_INFINITY, f64::max);
    let s: f64 = logs().map(|l| (a * l - hi).exp()).sum();
    start * ((hi + (s / n).ln()) / a).exp()
}

/// Linear percentile (as `percentile_sorted`) by selection, reordering `v`; no NaNs expected.
fn percentile_select(v: &mut [f64], q: f64) -> f64 {
    let n = v.len();
    if n == 1 {
        return v[0];
    }
    let h = (n - 1) as f64 * (q / 100.0);
    let lo = (h.floor() as usize).min(n - 1);
    let (_, a, right) = v.select_nth_unstable_by(lo, f64::total_cmp);
    let a = *a;
    let frac = h - lo as f64;
    if lo >= n - 1 || frac == 0.0 {
        return a;
    }
    let b = right.iter().copied().fold(f64::INFINITY, f64::min);
    a + frac * (b - a)
}

/// Wall clock for `elapsed_ms`: `Instant` natively; `Date.now()` on wasm32-unknown-unknown, where `Instant` panics.
pub(crate) struct Timer {
    #[cfg(not(target_arch = "wasm32"))]
    start: std::time::Instant,
    #[cfg(target_arch = "wasm32")]
    start: f64,
}

impl Timer {
    pub(crate) fn start() -> Self {
        #[cfg(not(target_arch = "wasm32"))]
        return Timer { start: std::time::Instant::now() };
        #[cfg(target_arch = "wasm32")]
        return Timer { start: wasm_now_ms() };
    }

    pub(crate) fn ms(&self) -> f64 {
        #[cfg(not(target_arch = "wasm32"))]
        return self.start.elapsed().as_secs_f64() * 1e3;
        #[cfg(target_arch = "wasm32")]
        return wasm_now_ms() - self.start;
    }
}

#[cfg(all(target_arch = "wasm32", feature = "wasm"))]
fn wasm_now_ms() -> f64 {
    js_sys::Date::now()
}

#[cfg(all(target_arch = "wasm32", not(feature = "wasm")))]
fn wasm_now_ms() -> f64 {
    0.0
}

/// Runs every chunk of 2048 paths. Chunk c always uses the RNG stream `chunk_seed(seed, c)`, so the parallel
/// (rayon) and sequential (wasm) paths produce identical numbers.
/// The drawdown uniforms come from the same seed after a xoshiro `long_jump` (2^192 steps ahead): a disjoint stream.
fn run_chunks(model: &Model, seed: u64, w: &mut [f64], contrib: &mut [f64], dd: &mut [f64], stride: usize) {
    type Slices<'a> = ((&'a mut [f64], &'a mut [f64]), &'a mut [f64]);
    let job = |(c, ((w_chunk, contrib_chunk), dd_chunk)): (usize, Slices<'_>)| {
        let mut rng = Xoshiro256PlusPlus::seed_from_u64(chunk_seed(seed, c as u64));
        let mut bridge_rng = rng.clone();
        bridge_rng.long_jump();
        model.run_chunk(&mut rng, &mut bridge_rng, w_chunk, contrib_chunk, dd_chunk, stride);
    };
    #[cfg(feature = "parallel")]
    w.par_chunks_mut(CHUNK)
        .zip(contrib.par_chunks_mut(CHUNK * stride))
        .zip(dd.par_chunks_mut(CHUNK))
        .enumerate()
        .for_each(job);
    #[cfg(not(feature = "parallel"))]
    w.chunks_mut(CHUNK).zip(contrib.chunks_mut(CHUNK * stride)).zip(dd.chunks_mut(CHUNK)).enumerate().for_each(job);
}

fn sort_values(v: &mut [f64]) {
    #[cfg(feature = "parallel")]
    v.par_sort_unstable_by(f64::total_cmp);
    #[cfg(not(feature = "parallel"))]
    v.sort_unstable_by(f64::total_cmp);
}

pub fn simulate(inp: &Inputs) -> Result<Output, String> {
    let started = Timer::start();
    validate(inp)?;
    let model = Model::new(inp)?;
    let paths = inp.paths as usize;
    let k = model.k;
    let stride = k.max(1);

    let mut w = vec![0.0_f64; paths];
    let mut contrib = vec![0.0_f64; paths * stride];
    let mut dd = vec![0.0_f64; paths];
    run_chunks(&model, inp.seed, &mut w, &mut contrib, &mut dd, stride);

    let start: f64 = inp.values.iter().sum();
    let expected = w.iter().sum::<f64>() / paths as f64;

    let mut sorted = w.clone();
    sort_values(&mut sorted);
    let percentiles: Vec<(&'static str, f64)> =
        PERCENTILES.iter().map(|&(name, q)| (name, percentile_sorted(&sorted, q))).collect();
    let p5 = percentile_sorted(&sorted, 5.0);

    let mut tail_n = 0usize;
    let mut tail_sum = 0.0;
    let mut tail_contrib = vec![0.0; k];
    let mut n_loss10 = 0usize;
    let mut n_gain = 0usize;
    let mut n_recover = 0usize;
    let loss_line = 0.9 * start;
    for (p, &wp) in w.iter().enumerate() {
        if wp <= p5 {
            tail_n += 1;
            tail_sum += wp;
            for e in 0..k {
                tail_contrib[e] += contrib[p * stride + e];
            }
        }
        if wp < loss_line {
            n_loss10 += 1;
        }
        if wp > start {
            n_gain += 1;
        }
        if wp >= start {
            n_recover += 1;
        }
    }
    let tail_n_f = tail_n.max(1) as f64;
    let cvar95 = start - tail_sum / tail_n_f;
    let tail_loss: Vec<f64> = tail_contrib.iter().map(|c| -c / tail_n_f).collect();
    let positive: f64 = tail_loss.iter().filter(|&&x| x > 0.0).sum();
    let event_cvar_share = if positive > 1e-12 * start.abs().max(1.0) {
        tail_loss.iter().map(|x| x / positive).collect()
    } else {
        vec![0.0; k]
    };

    let histogram = histogram(&w, &sorted);

    let (prob_drawdown_20, drawdown_p95, drawdown_median) = if start > 0.0 {
        let n_dd = dd.iter().filter(|&&d| d >= DRAWDOWN_LINE - 1e-12).count();
        let p95 = percentile_select(&mut dd, 95.0);
        let p50 = percentile_select(&mut dd, 50.0);
        (n_dd as f64 / paths as f64, p95, p50)
    } else {
        (f64::NAN, f64::NAN, f64::NAN)
    };

    Ok(Output {
        start_value: start,
        percentiles,
        histogram,
        expected,
        var95: start - p5,
        cvar95,
        prob_loss_10pct: n_loss10 as f64 / paths as f64,
        prob_gain: n_gain as f64 / paths as f64,
        event_cvar_share,
        certainty_equivalent: certainty_equivalent(&w, start, inp.gamma),
        prob_drawdown_20,
        drawdown_p95,
        drawdown_median,
        prob_recover: n_recover as f64 / paths as f64,
        elapsed_ms: started.ms(),
    })
}

/// 40 equal bins between p0.5 and p99.5, outliers clipped into the edge bins.
/// Degenerate range (hi <= lo, e.g. zero volatility) widens to [lo - 0.5, lo + 0.5].
fn histogram(w: &[f64], sorted: &[f64]) -> Vec<(f64, f64, u64)> {
    let mut lo = percentile_sorted(sorted, 0.5);
    let mut hi = percentile_sorted(sorted, 99.5);
    if !(hi > lo) {
        lo -= 0.5;
        hi = lo + 1.0;
    }
    let width = (hi - lo) / HIST_BINS as f64;
    let mut counts = [0u64; HIST_BINS];
    for &x in w {
        let b = ((x - lo) / width).floor();
        let idx = if b.is_nan() || b < 0.0 { 0 } else { (b as usize).min(HIST_BINS - 1) };
        counts[idx] += 1;
    }
    (0..HIST_BINS)
        .map(|b| {
            let a = lo + width * b as f64;
            let z = if b == HIST_BINS - 1 { hi } else { lo + width * (b + 1) as f64 };
            (a, z, counts[b])
        })
        .collect()
}

/// Synthetic 10-asset, 8-event portfolio used by `benchmark`.
pub fn synthetic_inputs(paths: i64, seed: u64) -> Inputs {
    let n = 10;
    let k = 8;
    let vols: Vec<f64> = (0..n).map(|i| 0.15 + 0.05 * i as f64).collect();
    let cov = (0..n)
        .map(|i| (0..n).map(|j| if i == j { vols[i] * vols[i] } else { 0.3 * vols[i] * vols[j] }).collect())
        .collect();
    let event_probs = (0..k).map(|e| 0.15 + 0.1 * e as f64).collect();
    let event_deltas = (0..k)
        .map(|e| {
            (0..n)
                .map(|i| {
                    let sign = if (i + e) % 3 == 0 { -1.0 } else { 1.0 };
                    sign * 0.02 * (1 + (i * 7 + e * 3) % 5) as f64
                })
                .collect()
        })
        .collect();
    Inputs {
        values: (0..n).map(|i| 5_000.0 + 1_000.0 * i as f64).collect(),
        mu: vec![0.05; n],
        cov,
        event_probs,
        event_deltas,
        event_corr: 0.3,
        event_corr_vec: None,
        horizon_days: 90,
        paths,
        seed,
        student_t_df: 5.0,
        gamma: 0.0,
        exit_ratio: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn base(n: usize) -> Inputs {
        Inputs {
            values: vec![1000.0; n],
            mu: vec![0.0; n],
            cov: vec![vec![0.0; n]; n],
            event_probs: vec![],
            event_deltas: vec![],
            event_corr: 0.0,
            event_corr_vec: None,
            horizon_days: 90,
            paths: 10_000,
            seed: 7,
            student_t_df: 0.0,
            gamma: 0.0,
            exit_ratio: None,
        }
    }

    #[test]
    fn ppf_known_values() {
        assert!((norm_ppf(0.5)).abs() < 1e-15);
        assert!((norm_ppf(0.975) - 1.959963984540054).abs() < 1e-12);
        assert!((norm_ppf(0.1) + 1.2815515655446004).abs() < 1e-12);
        assert!((norm_ppf(1e-10) + 6.361340902404056).abs() < 1e-9);
        assert_eq!(norm_ppf(0.0), f64::NEG_INFINITY);
        assert_eq!(norm_ppf(1.0), f64::INFINITY);
    }

    #[test]
    fn cholesky_recovers_matrix_and_handles_zero_vol() {
        let cov = vec![vec![0.04, 0.012, 0.0], vec![0.012, 0.09, 0.0], vec![0.0, 0.0, 0.0]];
        let l = cholesky_with_jitter(&cov).unwrap();
        for i in 0..3 {
            for j in 0..3 {
                let v: f64 = (0..3).map(|k| l[i * 3 + k] * l[j * 3 + k]).sum();
                assert!((v - cov[i][j]).abs() < 1e-14, "{i}{j}");
            }
        }
        assert_eq!(l[8], 0.0);
    }

    #[test]
    fn cholesky_jitters_indefinite() {
        let cov = vec![vec![1.0, 1.0000001], vec![1.0000001, 1.0]];
        assert!(cholesky_with_jitter(&cov).is_ok());
        let bad = vec![vec![1.0, 3.0], vec![3.0, 1.0]];
        assert!(cholesky_with_jitter(&bad).is_err());
    }

    #[test]
    fn percentile_matches_numpy_linear() {
        let s = [1.0, 2.0, 3.0, 4.0];
        assert_eq!(percentile_sorted(&s, 50.0), 2.5);
        assert!((percentile_sorted(&s, 5.0) - 1.15).abs() < 1e-12);
        assert_eq!(percentile_sorted(&s, 100.0), 4.0);
    }

    #[test]
    fn zero_vol_no_events_is_constant() {
        let out = simulate(&base(4)).unwrap();
        for (_, v) in &out.percentiles {
            assert_eq!(*v, 4000.0);
        }
        assert_eq!(out.expected, 4000.0);
        assert_eq!(out.var95, 0.0);
        assert_eq!(out.cvar95, 0.0);
        assert_eq!(out.prob_gain, 0.0);
        assert_eq!(out.prob_loss_10pct, 0.0);
        assert_eq!(out.histogram.iter().map(|h| h.2).sum::<u64>(), 10_000);
    }

    #[test]
    fn zero_vol_events_have_mean_zero_jumps() {
        let mut inp = base(2);
        inp.event_probs = vec![0.3];
        inp.event_deltas = vec![vec![-0.2, 0.1]];
        inp.paths = 200_000;
        let out = simulate(&inp).unwrap();
        // YES: 1000*(1-0.14) + 1000*(1+0.07) = 1930; NO: 1000*1.06 + 1000*0.97 = 2030
        let p_yes = 0.3;
        assert!((out.expected - 2000.0).abs() < 3.0 * (100.0 * (p_yes * (1.0 - p_yes) / 2e5f64).sqrt()) + 1e-9);
        assert!((out.percentiles[0].1 - 1930.0).abs() < 1e-9);
        assert!((out.percentiles[8].1 - 2030.0).abs() < 1e-9);
        assert!((out.var95 - 70.0).abs() < 1e-9);
        assert!((out.event_cvar_share[0] - 1.0).abs() < 1e-12);
    }

    #[cfg(feature = "parallel")]
    #[test]
    fn deterministic_for_seed_and_threads() {
        let inp = synthetic_inputs(20_000, 42);
        let a = simulate(&inp).unwrap();
        let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build().unwrap();
        let b = pool.install(|| simulate(&inp).unwrap());
        assert_eq!(a.percentiles, b.percentiles);
        assert_eq!(a.expected, b.expected);
        assert_eq!(a.event_cvar_share, b.event_cvar_share);
        assert_eq!(a.prob_drawdown_20, b.prob_drawdown_20);
        assert_eq!(a.drawdown_p95.to_bits(), b.drawdown_p95.to_bits());
        assert_eq!(a.drawdown_median.to_bits(), b.drawdown_median.to_bits());
        let mut g = inp.clone();
        g.gamma = 3.0;
        let ga = simulate(&g).unwrap();
        let gb = pool.install(|| simulate(&g).unwrap());
        assert_eq!(ga.certainty_equivalent.to_bits(), gb.certainty_equivalent.to_bits());
        // gamma and the drawdown stream leave every terminal output untouched
        assert_eq!(ga.percentiles, a.percentiles);
        assert_eq!(ga.expected, a.expected);
        assert_eq!(ga.drawdown_p95.to_bits(), a.drawdown_p95.to_bits());
        let c = simulate(&synthetic_inputs(20_000, 43)).unwrap();
        assert_ne!(a.expected, c.expected);
    }

    #[test]
    fn event_corr_vec_matches_scalar_and_changes_dependence() {
        let inp = synthetic_inputs(20_000, 11);
        let a = simulate(&inp).unwrap();
        let mut v = inp.clone();
        v.event_corr_vec = Some(vec![inp.event_corr; inp.event_probs.len()]);
        let b = simulate(&v).unwrap();
        assert_eq!(a.percentiles, b.percentiles);
        assert_eq!(a.expected.to_bits(), b.expected.to_bits());
        assert_eq!(a.event_cvar_share, b.event_cvar_share);
        // lower loadings on half the events -> a different (less clustered) tail
        let mut lo = inp.clone();
        lo.event_corr_vec = Some((0..inp.event_probs.len()).map(|e| if e % 2 == 0 { 0.0 } else { 0.3 }).collect());
        assert_ne!(simulate(&lo).unwrap().percentiles, a.percentiles);
        let mut bad = inp.clone();
        bad.event_corr_vec = Some(vec![0.2; 3]);
        assert!(validate(&bad).is_err());
        bad.event_corr_vec = Some(vec![1.5; inp.event_probs.len()]);
        assert!(validate(&bad).is_err());
    }

    fn norm_cdf(x: f64) -> f64 {
        // erfc (Numerical Recipes erfcc, |rel err| < 1.2e-7)
        let z = x.abs() / std::f64::consts::SQRT_2;
        let t = 1.0 / (1.0 + 0.5 * z);
        let r = t * (-z * z - 1.26551223
            + t * (1.00002368
                + t * (0.37409196
                    + t * (0.09678418
                        + t * (-0.18628806
                            + t * (0.27886807
                                + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))))
            .exp();
        if x >= 0.0 { 1.0 - 0.5 * r } else { 0.5 * r }
    }

    #[test]
    fn certainty_equivalent_orders_and_limits() {
        let mut inp = base(1);
        inp.cov = vec![vec![0.16]];
        inp.mu = vec![0.08];
        inp.horizon_days = 365;
        inp.paths = 100_000;
        let mut prev = f64::INFINITY;
        let mut mean = 0.0;
        for g in [1e-7, 0.5, 1.0, 2.0, 5.0, 20.0] {
            inp.gamma = g;
            let out = simulate(&inp).unwrap();
            assert!(out.certainty_equivalent < prev, "gamma {g}: {} >= {prev}", out.certainty_equivalent);
            prev = out.certainty_equivalent;
            if g == 1e-7 {
                mean = out.expected;
                assert!((out.certainty_equivalent - mean).abs() < 1e-3 * mean);
            }
        }
        // lognormal: CE(gamma) = S exp((mu - gamma s^2 / 2) T); gamma = 2 -> 1000 exp(0.08 - 0.16) = 923.1
        inp.gamma = 2.0;
        let ce2 = simulate(&inp).unwrap().certainty_equivalent;
        assert!((ce2 - 1000.0 * (-0.08f64).exp()).abs() < 3.0, "{ce2}");
        assert!(mean > ce2);
        inp.gamma = 0.0;
        assert!(simulate(&inp).unwrap().certainty_equivalent.is_nan());
        assert!(certainty_equivalent(&[0.0, 2.0], 1.0, 60.0).is_finite());
        inp.gamma = f64::NAN;
        assert!(simulate(&inp).unwrap_err().contains("gamma"));
    }

    #[test]
    fn zero_vol_drawdown_is_terminal_loss() {
        let mut inp = base(2);
        inp.event_probs = vec![0.3];
        inp.event_deltas = vec![vec![-0.5, 0.1]];
        let out = simulate(&inp).unwrap();
        // YES: 1000*(1-0.35) + 1000*1.07 = 1720 (dd 0.14); NO: 1000*1.15 + 1000*0.97 = 2120 (dd 0)
        assert_eq!(out.prob_drawdown_20, 0.0);
        assert!((out.drawdown_p95 - 0.14).abs() < 1e-12, "{}", out.drawdown_p95);
        assert_eq!(out.drawdown_median, 0.0);
        assert!((out.prob_recover - out.prob_gain).abs() < 1e-12 && (out.prob_recover - 0.7).abs() < 0.02);
        inp.event_deltas = vec![vec![-0.9, 0.0]];
        let out = simulate(&inp).unwrap();
        // YES: 1000*(1-0.63) + 1000 = 1370 (dd 0.315)
        assert!((out.prob_drawdown_20 - 0.3).abs() < 0.02);
        assert!((out.drawdown_p95 - 0.315).abs() < 1e-12);
        let flat = simulate(&base(3)).unwrap();
        assert_eq!((flat.prob_drawdown_20, flat.drawdown_p95, flat.drawdown_median), (0.0, 0.0, 0.0));
        assert_eq!(flat.prob_recover, 1.0);
        assert_eq!(bridge_drawdown(0.8, 0.0, 0.3), 1.0 - 0.8);
        assert_eq!(bridge_drawdown(1.2, 0.0, 1e-9), 0.0);
    }

    #[test]
    fn bridge_drawdown_matches_gbm_running_minimum() {
        // log X_t = nu t + s W_t; P(min_t<=T <= b) = Phi((b - nu T)/(s sqrt T)) + exp(2 nu b / s^2) Phi((b + nu T)/(s sqrt T))
        let (s, t) = (0.5f64, 1.0f64);
        let nu = -0.5 * s * s;
        let mut inp = base(1);
        inp.cov = vec![vec![s * s]];
        inp.horizon_days = 365;
        inp.paths = 400_000;
        let out = simulate(&inp).unwrap();
        let b = 0.8f64.ln();
        let st = s * t.sqrt();
        let p = norm_cdf((b - nu * t) / st) + (2.0 * nu * b / (s * s)).exp() * norm_cdf((b + nu * t) / st);
        let se = (p * (1.0 - p) / inp.paths as f64).sqrt();
        assert!((out.prob_drawdown_20 - p).abs() < 4.0 * se, "{} vs {p}", out.prob_drawdown_20);
        // p95 drawdown d solves P(min <= ln(1 - d)) = 0.05
        let tail = |d: f64| {
            let b = (1.0 - d).ln();
            norm_cdf((b - nu * t) / st) + (2.0 * nu * b / (s * s)).exp() * norm_cdf((b + nu * t) / st)
        };
        let (mut lo, mut hi) = (0.0, 0.999);
        for _ in 0..60 {
            let mid = 0.5 * (lo + hi);
            if tail(mid) > 0.05 { lo = mid } else { hi = mid }
        }
        assert!((out.drawdown_p95 - lo).abs() < 0.005, "{} vs {lo}", out.drawdown_p95);
    }

    #[test]
    fn negative_start_has_no_drawdown() {
        let mut inp = base(2);
        inp.values = vec![1000.0, -1500.0];
        inp.cov = vec![vec![0.04, 0.0], vec![0.0, 0.04]];
        inp.gamma = 2.0;
        let out = simulate(&inp).unwrap();
        assert!(out.prob_drawdown_20.is_nan() && out.drawdown_p95.is_nan() && out.certainty_equivalent.is_nan());
        assert!((0.0..=1.0).contains(&out.prob_recover));
    }

    #[test]
    fn percentile_select_matches_sorted() {
        let v: Vec<f64> = (0..1001).map(|i| ((i * 7919) % 1001) as f64 * 0.37).collect();
        let mut s = v.clone();
        s.sort_by(f64::total_cmp);
        for q in [0.0, 5.0, 50.0, 95.0, 99.9, 100.0] {
            let mut w = v.clone();
            assert_eq!(percentile_select(&mut w, q), percentile_sorted(&s, q));
        }
    }

    #[test]
    fn student_t_preserves_variance() {
        let mut inp = base(1);
        inp.cov = vec![vec![0.04]];
        inp.horizon_days = 365;
        inp.paths = 400_000;
        inp.values = vec![1.0];
        let gauss = simulate(&inp).unwrap();
        inp.student_t_df = 5.0;
        let t = simulate(&inp).unwrap();
        // E[g] = 1 under both (drift correction), and the t tails are wider at p1.
        assert!((gauss.expected - 1.0).abs() < 0.002);
        assert!((t.expected - 1.0).abs() < 0.004);
        assert!(t.percentiles[0].1 < gauss.percentiles[0].1);
    }

    /// A JUP-like holding (vol 0.97) over 1Y with t df 5.92: uncapped, the sample mean of exp(t) rode on single paths
    /// (seed 17 read 1.96 with a flat 3x cap, others 10x+ uncapped). With the per-asset cap and the exact mean
    /// correction every seed reads E[g] = e^(mu T) = 1 within Monte Carlo error.
    #[test]
    fn student_t_mean_is_stable_for_high_vol() {
        let mut inp = base(1);
        inp.values = vec![1.0];
        inp.cov = vec![vec![0.97 * 0.97]];
        inp.horizon_days = 365;
        inp.paths = 20_000;
        inp.student_t_df = 5.92;
        let mut sum = 0.0;
        for seed in 1..=40 {
            inp.seed = seed;
            let out = simulate(&inp).unwrap();
            assert!(out.expected > 0.85 && out.expected < 1.3, "seed {seed}: mean {}", out.expected);
            assert!(out.expected < out.percentiles[7].1, "seed {seed}: mean above p95");
            sum += out.expected;
        }
        assert!((sum / 40.0 - 1.0).abs() < 0.04, "average mean {}", sum / 40.0);
    }

    #[test]
    fn t_mixing_terms_match_quadrature() {
        // tiny variance: ln M -> s^2/2 (the variance is kept), zero variance: no correction
        let r = t_mixing_terms(5.0, &[1e-6, 0.0]);
        assert_eq!((r[0].0, r[1].0, r[1].2), (T_SCALE_MAX, T_SCALE_MAX, 0.0));
        assert!((r[0].1 - 0.980_923_30f64.powf(-0.5)).abs() < 1e-6, "{}", r[0].1); // scipy: E[min(u^2, 9)] at df 5
        assert!((r[0].2 - 0.5e-6).abs() < 1e-12, "{}", r[0].2);
        // vol 0.97 over 1Y at df 5.92: cap 2/0.97; E[min(u^2, c^2)] = 0.96925879, ln M = 0.55513653 (scipy)
        let r = t_mixing_terms(5.92, &[0.97 * 0.97]);
        assert!((r[0].0 - 2.0 / 0.97).abs() < 1e-15);
        assert!((r[0].1 - 0.969_258_79f64.powf(-0.5)).abs() < 1e-6, "{}", r[0].1);
        assert!((r[0].2 - 0.555_136_53).abs() < 1e-5, "{}", r[0].2);
    }

    #[test]
    fn validation_messages() {
        let mut inp = base(2);
        inp.mu = vec![0.0];
        assert!(simulate(&inp).unwrap_err().contains("mu has length 1"));
        let mut inp = base(2);
        inp.event_probs = vec![1.5];
        inp.event_deltas = vec![vec![0.0, 0.0]];
        assert!(simulate(&inp).unwrap_err().contains("event_probs[0]"));
        let mut inp = base(2);
        inp.paths = 5;
        assert!(simulate(&inp).unwrap_err().contains("paths"));
        let mut inp = base(2);
        inp.exit_ratio = Some(vec![1.0]);
        assert!(simulate(&inp).unwrap_err().contains("exit_ratio has length 1"));
        inp.exit_ratio = Some(vec![1.0, -0.5]);
        assert!(simulate(&inp).unwrap_err().contains("exit_ratio[1]"));
    }

    /// A short perp (value -3.51 at 140.31) with a stop at 189.10 plus 5.25 of cash: the worst end value is the
    /// stop's loss, whatever the diffusion and the events do. A long with a stop is floored the same way.
    #[test]
    fn exit_ratio_bounds_the_worst_end_value() {
        let mut inp = base(2);
        let (v, r) = (-0.025 * 140.31, 189.10 / 140.31);
        inp.values = vec![v, 5.25];
        inp.cov = vec![vec![0.36, 0.0], vec![0.0, 0.0]];
        inp.event_probs = vec![0.3];
        inp.event_deltas = vec![vec![0.4, 0.0]];
        inp.horizon_days = 365;
        inp.student_t_df = 4.0;
        let open = simulate(&inp).unwrap();
        inp.exit_ratio = Some(vec![r, 0.0]);
        let capped = simulate(&inp).unwrap();
        let worst = 5.25 + v * r;
        assert!(open.percentiles[0].1 < worst - 0.5, "the open short can lose more than the stop");
        assert!(capped.percentiles[0].1 >= worst - 1e-12);
        assert!(capped.histogram[0].0 >= worst - 1e-9);
        assert!(capped.expected > open.expected);
        // the upside (price falls) is untouched
        assert_eq!(capped.percentiles[8].1, open.percentiles[8].1);
        // a long with a stop 20% below: floored at 0.8 x value
        let mut inp = base(1);
        inp.cov = vec![vec![0.5]];
        inp.horizon_days = 365;
        inp.exit_ratio = Some(vec![0.8]);
        let long = simulate(&inp).unwrap();
        assert!(long.percentiles[0].1 >= 800.0 - 1e-9 && long.percentiles[1].1 == 800.0);
        // 0 = no exit: bit-identical to no exit_ratio at all
        inp.exit_ratio = Some(vec![0.0]);
        let zero = simulate(&inp).unwrap();
        inp.exit_ratio = None;
        let none = simulate(&inp).unwrap();
        assert_eq!(zero.percentiles, none.percentiles);
        assert_eq!(zero.expected, none.expected);
    }
}
