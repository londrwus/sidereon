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
//! Exits: `exit_ratio` (one per value, 0 = none) passes through, zero for the bet columns.
//! Held bets (prediction-market shares, appended after the values as zero-vol columns): `shares` of one side of event
//!   k, worth `value` today. On the oriented event (probability q_o clamped to [1e-3, 1 - 1e-3], scale s = sqrt(F)):
//!   pays on the oriented YES: m = q_o, Delta = s / q_o; else m = 1 - q_o, Delta = -s / (1 - q_o);
//!   e = p0 + (m - p0) s with p0 = value / shares, mu = ln(e / p0) / T, so the column ends at `shares` or 0 when the
//!   event resolves inside the horizon (the 1% jump floor keeps 1% of shares x m on a loss).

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

/// A held prediction-market position: `shares` paying 1 each if `yes` (the event's YES) wins, else if NO wins.
#[derive(Clone, Debug)]
pub struct BetSpec {
    pub event: usize,
    pub value: f64,
    pub shares: f64,
    pub yes: bool,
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
    /// Per-value exit price ratios (len N, 0 = none); None = no exits.
    pub exit_ratio: Option<Vec<f64>>,
    pub bets: Vec<BetSpec>,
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
        if let Some(r) = &self.exit_ratio {
            if r.len() != n {
                return Err(format!("model: exit_ratio must have {n} entries"));
            }
        }
        if let Some(j) = self.bets.iter().position(|b| b.event >= self.events.len()) {
            return Err(format!("model: bets[{j}].event must index one of the {} events", self.events.len()));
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
    let mut scales = Vec::with_capacity(m.events.len());
    for (k, ev) in m.events.iter().enumerate() {
        let p_mkt = ev.prob_market;
        let mut q = overrides.get(k).copied().flatten().unwrap_or(ev.prob).clamp(0.0, 1.0);
        let frac = (t / ev.years_to_resolution.max(1e-6)).min(1.0);
        let c = if ev.info_c.is_finite() && ev.info_c > 0.0 { ev.info_c } else { 1.0 };
        let f = if c == 1.0 { frac } else { 1.0 - (1.0 - frac).powf(c) };
        let scale = f.sqrt();
        scales.push(scale);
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
    let n_all = n + m.bets.len();
    let cov = (0..n_all)
        .map(|i| {
            (0..n_all)
                .map(|j| {
                    if i >= n || j >= n {
                        return 0.0;
                    }
                    let c = m.corr[i][j] * vol[i] * vol[j];
                    (1.0 - s) * c + if i == j { s * c } else { 0.0 }
                })
                .collect()
        })
        .collect();
    let mut values = m.values.clone();
    for b in &m.bets {
        let k = b.event;
        let q = probs[k].clamp(1e-3, 1.0 - 1e-3);
        let (m_side, dk) = if b.yes != m.events[k].flip { (q, scales[k] / q) } else { (1.0 - q, -scales[k] / (1.0 - q)) };
        let p0 = if b.shares > 0.0 { (b.value / b.shares).clamp(1e-6, 1.0) } else { 1.0 };
        let e = p0 + (m_side - p0) * scales[k];
        values.push(b.value);
        mu.push((e / p0).ln() / t);
        for (j, row) in rows.iter_mut().enumerate() {
            row.push(if j == k { dk } else { 0.0 });
        }
    }
    let exit_ratio = m.exit_ratio.as_ref().map(|r| {
        let mut r = r.clone();
        r.resize(n_all, 0.0);
        r
    });
    Ok(Inputs {
        values,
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
        exit_ratio,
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
            exit_ratio: None,
            bets: vec![],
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
    fn held_bets_pay_shares_or_nothing_and_exits_pad() {
        let mut m = model();
        m.exit_ratio = Some(vec![0.0, 1.3]);
        // 100 YES shares of event 0 bought at 0.35 (now worth 35), 50 NO shares of event 1 (flipped) worth 15
        m.bets = vec![BetSpec { event: 0, value: 35.0, shares: 100.0, yes: true },
                      BetSpec { event: 1, value: 15.0, shares: 50.0, yes: false }];
        let inp = build_inputs(&m, 73, &[], 1000, 7, 5.0).unwrap();
        let plain = build_inputs(&model(), 73, &[], 1000, 7, 5.0).unwrap();
        assert_eq!(inp.values, vec![1000.0, 500.0, 35.0, 15.0]);
        assert_eq!(inp.exit_ratio, Some(vec![0.0, 1.3, 0.0, 0.0]));
        assert_eq!(inp.mu[..2], plain.mu[..]);
        assert_eq!(inp.cov[0][..2], plain.cov[0][..]);
        assert!(inp.cov[2].iter().chain(&inp.cov[3]).all(|&c| c == 0.0));
        // event 0 resolves inside the horizon (scale 1): YES pays 100, NO pays 0 (before the 1% floor)
        let (q, t) = (0.4, 0.2);
        let g = (inp.mu[2] * t).exp();
        assert!((35.0 * g * (1.0 + (1.0 - q) * inp.event_deltas[0][2]) - 100.0).abs() < 1e-9);
        assert!((1.0 - q * inp.event_deltas[0][2]).abs() < 1e-12);
        assert_eq!((inp.event_deltas[1][2], inp.event_deltas[0][3]), (0.0, 0.0));
        // event 1 is flipped (oriented YES = raw NO), so NO shares pay on the oriented YES, partly (scale sqrt(0.2))
        let (qo, sc) = (0.35, 0.2f64.sqrt());
        assert!((inp.event_probs[1] - qo).abs() < 1e-12);
        assert!((inp.event_deltas[1][3] - sc / qo).abs() < 1e-12);
        let e = 0.3 + (qo - 0.3) * sc;
        assert!((inp.mu[3] - (e / 0.3f64).ln() / t).abs() < 1e-12);
        assert!(crate::sim::simulate(&inp).is_ok());
        m.bets[0].event = 2;
        assert!(build_inputs(&m, 73, &[], 1000, 7, 5.0).unwrap_err().contains("bets[0]"));
    }

    #[test]
    fn rejects_ragged_model() {
        let mut m = model();
        m.events[0].deltas.pop();
        assert!(build_inputs(&m, 90, &[], 1000, 7, 5.0).unwrap_err().contains("events[0]"));
    }
}
