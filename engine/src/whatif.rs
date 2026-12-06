//! What-if input builder: the backend's `RiskServiceImpl.sim_inputs` (backend/app/services/risk.py) in Rust, so a
//! browser holding the portfolio's risk model (GET /api/risk/model) can re-run simulations for any horizon and
//! event-probability overrides without a server round trip.
//!
//! Per event k (market price p, simulated probability q = override or the model's prob, raw deltas D_k):
//!   frac = min(1, T / max(years_to_resolution, 1e-6)),  F = 1 - (1 - frac)^c_k (c_k = info_c, 1 -> F = frac),
//!   d = D_k sqrt(F)                                                           (late events: partial information)
//!   mu_i += (q - p) d_i / T                                                   (belief drift)
//!   event_var_i += q (1 - q) d_i^2
//!   flip (YES is good for the portfolio): q, d = 1 - q, -d                     (orient YES = bad state)
//! Copula: when every event carries corr_loading rho_k, event_corr_vec = [rho_k] (else the scalar event_corr).
//! Covariance: vol'_i = sqrt(max(vol_i^2 - event_var_i / T, vol_i^2 / 2)), S = corr * vol' vol'^T,
//!   cov = (1 - shrink) S + shrink diag(S).

use crate::sim::Inputs;

#[derive(Clone, Debug)]
pub struct EventSpec {
    pub prob_market: f64,
    pub prob: f64,
    pub years_to_resolution: f64,
    /// Information-arrival exponent c (1.0 = linear arrival, today's sqrt(T/tau) scaling).
    pub info_c: f64,
    /// Per-event one-factor copula loading rho_k (None = the scalar event_corr).
    pub corr_loading: Option<f64>,
    pub flip: bool,
    pub deltas: Vec<f64>,
}

#[derive(Clone, Debug)]
pub struct ModelSpec {
    pub values: Vec<f64>,
    pub mu: Vec<f64>,
    pub vol: Vec<f64>,
    pub corr: Vec<Vec<f64>>,
    pub shrink: f64,
    pub event_corr: f64,
    pub events: Vec<EventSpec>,
}

impl ModelSpec {
    pub fn validate(&self) -> Result<(), String> {
        let n = self.values.len();
        if self.mu.len() != n || self.vol.len() != n {
            return Err(format!("model: mu ({}) and vol ({}) must have one entry per value ({n})", self.mu.len(),
                               self.vol.len()));
        }
        if self.corr.len() != n || self.corr.iter().any(|r| r.len() != n) {
            return Err(format!("model: corr must be {n}x{n}"));
        }
        if let Some(k) = self.events.iter().position(|e| e.deltas.len() != n) {
            return Err(format!("model: events[{k}].deltas must have {n} entries"));
        }
        Ok(())
    }
}

/// Engine inputs for `horizon_days` with per-event probability overrides (`overrides[k]`, None = model prob).
pub fn build_inputs(m: &ModelSpec, horizon_days: i64, overrides: &[Option<f64>], paths: i64, seed: u64,
                    student_t_df: f64) -> Result<Inputs, String> {
    m.validate()?;
    let n = m.values.len();
    let t = horizon_days.max(1) as f64 / 365.0;
    let mut mu = m.mu.clone();
    let mut event_var = vec![0.0; n];
    let mut probs = Vec::with_capacity(m.events.len());
    let mut rows = Vec::with_capacity(m.events.len());
    for (k, ev) in m.events.iter().enumerate() {
        let p_mkt = ev.prob_market;
        let mut q = overrides.get(k).copied().flatten().unwrap_or(ev.prob).clamp(0.0, 1.0);
        let frac = (t / ev.years_to_resolution.max(1e-6)).min(1.0);
        let c = if ev.info_c.is_finite() && ev.info_c > 0.0 { ev.info_c } else { 1.0 };
        let f = if c == 1.0 { frac } else { 1.0 - (1.0 - frac).powf(c) };
        let scale = f.sqrt();
        let mut d: Vec<f64> = ev.deltas.iter().map(|x| x * scale).collect();
        for i in 0..n {
            mu[i] += (q - p_mkt) * d[i] / t;
        }
        for i in 0..n {
            event_var[i] += q * (1.0 - q) * d[i] * d[i];
        }
        if ev.flip {
            q = 1.0 - q;
            d.iter_mut().for_each(|x| *x = -*x);
        }
        probs.push(q);
        rows.push(d);
    }
    let years = t.max(1e-6);
    let vol: Vec<f64> = (0..n)
        .map(|i| {
            let v = m.vol[i].max(0.0);
            let var = (v * v - event_var[i] / years).max(0.5 * v * v);
            var.sqrt()
        })
        .collect();
    let s = m.shrink;
    let cov = (0..n)
        .map(|i| {
            (0..n)
                .map(|j| {
                    let c = m.corr[i][j] * vol[i] * vol[j];
                    (1.0 - s) * c + if i == j { s * c } else { 0.0 }
                })
                .collect()
        })
        .collect();
    Ok(Inputs {
        values: m.values.clone(),
        mu,
        cov,
        event_probs: probs,
        event_deltas: rows,
        event_corr: m.event_corr,
        event_corr_vec: if !m.events.is_empty() && m.events.iter().all(|e| e.corr_loading.is_some()) {
            Some(m.events.iter().map(|e| e.corr_loading.unwrap_or(m.event_corr).clamp(0.0, 0.999)).collect())
        } else {
            None
        },
        horizon_days,
        paths,
        seed,
        student_t_df,
        gamma: 0.0,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn model() -> ModelSpec {
        ModelSpec {
            values: vec![1000.0, 500.0],
            mu: vec![0.05, 0.08],
            vol: vec![0.2, 0.6],
            corr: vec![vec![1.0, 0.3], vec![0.3, 1.0]],
            shrink: 0.1,
            event_corr: 0.25,
            events: vec![
                EventSpec { prob_market: 0.4, prob: 0.4, years_to_resolution: 0.1, info_c: 1.0, corr_loading: None, flip: false,
                            deltas: vec![-0.05, -0.1] },
                EventSpec { prob_market: 0.7, prob: 0.65, years_to_resolution: 1.0, info_c: 1.0, corr_loading: None, flip: true,
                            deltas: vec![0.02, 0.0] },
            ],
        }
    }

    #[test]
    fn builds_like_the_backend() {
        let m = model();
        let inp = build_inputs(&m, 73, &[None, Some(0.9)], 1000, 7, 5.0).unwrap();
        let t = 0.2;
        // event 0 resolves inside the horizon: full jump, no drift (q = p)
        assert_eq!(inp.event_probs[0], 0.4);
        assert_eq!(inp.event_deltas[0], vec![-0.05, -0.1]);
        // event 1: frac = 0.2, override 0.9 vs market 0.7, flipped
        let sc = 0.2f64.sqrt();
        assert!((inp.event_probs[1] - 0.1).abs() < 1e-15);
        assert!((inp.event_deltas[1][0] + 0.02 * sc).abs() < 1e-15);
        assert!((inp.mu[0] - (0.05 + 0.2 * 0.02 * sc / t)).abs() < 1e-15);
        assert_eq!(inp.mu[1], 0.08);
        // covariance: event variance taken out of the diffusion, floored at half; off-diagonals shrunk
        let ev0 = 0.4 * 0.6 * 0.05f64.powi(2) + 0.9 * 0.1 * (0.02 * sc).powi(2);
        let v0 = (0.04 - ev0 / t).max(0.02);
        assert!((inp.cov[0][0] - v0).abs() < 1e-15);
        let ev1 = 0.4 * 0.6 * 0.01;
        let v1 = (0.36 - ev1 / t).max(0.18);
        assert!((inp.cov[0][1] - 0.9 * 0.3 * (v0 * v1).sqrt()).abs() < 1e-15);
        assert!(crate::sim::simulate(&inp).is_ok());
    }

    #[test]
    fn info_c_and_loadings() {
        let mut m = model();
        let base = build_inputs(&m, 73, &[], 1000, 7, 5.0).unwrap();
        assert!(base.event_corr_vec.is_none());
        m.events[1].info_c = 0.5;
        let inp = build_inputs(&m, 73, &[], 1000, 7, 5.0).unwrap();
        let f = 1.0 - (1.0 - 0.2f64).powf(0.5);
        assert!((inp.event_deltas[1][0] + 0.02 * f.sqrt()).abs() < 1e-15);
        assert_eq!(inp.event_deltas[0], base.event_deltas[0]);
        m.events[0].corr_loading = Some(0.1);
        assert!(build_inputs(&m, 73, &[], 1000, 7, 5.0).unwrap().event_corr_vec.is_none());
        m.events[1].corr_loading = Some(0.3);
        let inp = build_inputs(&m, 73, &[], 1000, 7, 5.0).unwrap();
        assert_eq!(inp.event_corr_vec, Some(vec![0.1, 0.3]));
        assert!(crate::sim::simulate(&inp).is_ok());
    }

    #[test]
    fn rejects_ragged_model() {
        let mut m = model();
        m.events[0].deltas.pop();
        assert!(build_inputs(&m, 90, &[], 1000, 7, 5.0).unwrap_err().contains("events[0]"));
    }
}
