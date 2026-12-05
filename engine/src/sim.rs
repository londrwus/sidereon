//! Monte Carlo jump-diffusion portfolio simulation (pure Rust core, no Python types).
//!
//! Spec (shared with the NumPy twin in backend/app/simulation.py):
//! terminal-only model, horizon T = horizon_days / 365.
//!   z ~ MVN(0, cov*T) (Cholesky; multivariate Student-t scaled to the same covariance when df > 2)
//!   g_i = exp((mu_i - cov_ii/2) T + z_i)
//!   event k resolves YES iff Phi(sqrt(rho) M + sqrt(1-rho) eps_k) < p_k
//!   J_i = sum_k (YES ? (1-p_k) : -p_k) * delta_ki, end value V_i g_i max(1 + J_i, 0.01)

#![allow(clippy::excessive_precision, clippy::needless_range_loop, clippy::neg_cmp_op_on_partial_ord)]

use rand::SeedableRng;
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
    pub horizon_days: i64,
    pub paths: i64,
    pub seed: u64,
    pub student_t_df: f64,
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
    if inp.horizon_days < 1 || inp.horizon_days > MAX_HORIZON_DAYS {
        return Err(format!("horizon_days={} must be in [1, {MAX_HORIZON_DAYS}]", inp.horizon_days));
    }
    if inp.paths < MIN_PATHS as i64 || inp.paths > MAX_PATHS as i64 {
        return Err(format!("paths={} must be in [{MIN_PATHS}, {MAX_PATHS}]", inp.paths));
    }
    if inp.student_t_df.is_nan() {
        return Err("student_t_df is NaN (use <= 2 or inf for Gaussian diffusion)".into());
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
    thresholds: Vec<f64>,
    up: Vec<f64>,
    down: Vec<f64>,
    deltas: Vec<f64>,
    sqrt_rho: f64,
    sqrt_1m_rho: f64,
}

impl Model {
    fn new(inp: &Inputs) -> Result<Self, String> {
        let n = inp.values.len();
        let k = inp.event_probs.len();
        let t = inp.horizon_days as f64 / 365.0;
        let sqrt_t = t.sqrt();
        let mut chol = cholesky_with_jitter(&inp.cov)?;
        chol.iter_mut().for_each(|x| *x *= sqrt_t);
        let drift = (0..n).map(|i| (inp.mu[i] - 0.5 * inp.cov[i][i]) * t).collect();
        let df = inp.student_t_df;
        let chi2 = if df > 2.0 && df.is_finite() {
            Some(ChiSquared::new(df).map_err(|e| format!("invalid student_t_df={df}: {e}"))?)
        } else {
            None
        };
        Ok(Model {
            n,
            k,
            values: inp.values.clone(),
            drift,
            chol,
            chi2,
            t_df: df,
            thresholds: inp.event_probs.iter().map(|&p| norm_ppf(p)).collect(),
            up: inp.event_probs.iter().map(|&p| 1.0 - p).collect(),
            down: inp.event_probs.iter().map(|&p| -p).collect(),
            deltas: inp.event_deltas.iter().flatten().copied().collect(),
            sqrt_rho: inp.event_corr.sqrt(),
            sqrt_1m_rho: (1.0 - inp.event_corr).sqrt(),
        })
    }

    /// Simulates one chunk of paths: writes terminal W per path and the K per-event jump P&L
    /// contributions (sum_i V_i g_i f_k delta_ki, before the jump floor) per path.
    fn run_chunk(&self, rng: &mut Xoshiro256PlusPlus, w_out: &mut [f64], contrib_out: &mut [f64], stride: usize) {
        let (n, k) = (self.n, self.k);
        let mut normals = vec![0.0; n];
        let mut vg = vec![0.0; n];
        let mut jump = vec![0.0; n];
        for (p, w_slot) in w_out.iter_mut().enumerate() {
            for x in normals.iter_mut() {
                *x = StandardNormal.sample(rng);
            }
            let t_scale = match &self.chi2 {
                Some(chi2) => ((self.t_df - 2.0) / chi2.sample(rng)).sqrt(),
                None => 1.0,
            };
            for i in 0..n {
                let row = &self.chol[i * n..i * n + i + 1];
                let z: f64 = row.iter().zip(&normals[..=i]).map(|(a, b)| a * b).sum();
                vg[i] = self.values[i] * (self.drift[i] + z * t_scale).exp();
            }
            jump.iter_mut().for_each(|j| *j = 0.0);
            if k > 0 {
                let m: f64 = StandardNormal.sample(rng);
                let common = self.sqrt_rho * m;
                let contrib = &mut contrib_out[p * stride..p * stride + k];
                for e in 0..k {
                    let eps: f64 = StandardNormal.sample(rng);
                    let latent = common + self.sqrt_1m_rho * eps;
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
            for i in 0..n {
                w += vg[i] * (1.0 + jump[i]).max(JUMP_FLOOR);
            }
            *w_slot = w;
        }
    }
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
fn run_chunks(model: &Model, seed: u64, w: &mut [f64], contrib: &mut [f64], stride: usize) {
    let job = |(c, (w_chunk, contrib_chunk)): (usize, (&mut [f64], &mut [f64]))| {
        let mut rng = Xoshiro256PlusPlus::seed_from_u64(chunk_seed(seed, c as u64));
        model.run_chunk(&mut rng, w_chunk, contrib_chunk, stride);
    };
    #[cfg(feature = "parallel")]
    w.par_chunks_mut(CHUNK).zip(contrib.par_chunks_mut(CHUNK * stride)).enumerate().for_each(job);
    #[cfg(not(feature = "parallel"))]
    w.chunks_mut(CHUNK).zip(contrib.chunks_mut(CHUNK * stride)).enumerate().for_each(job);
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
    run_chunks(&model, inp.seed, &mut w, &mut contrib, stride);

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
        horizon_days: 90,
        paths,
        seed,
        student_t_df: 5.0,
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
            horizon_days: 90,
            paths: 10_000,
            seed: 7,
            student_t_df: 0.0,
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
        let c = simulate(&synthetic_inputs(20_000, 43)).unwrap();
        assert_ne!(a.expected, c.expected);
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
    }
}
