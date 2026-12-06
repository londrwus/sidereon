//! `sidereon_engine`: Rust Monte Carlo engine for Sidereon, exposed to Python via PyO3 (feature `python`) and to
//! JavaScript via wasm-bindgen (feature `wasm`).

pub mod sim;
pub mod whatif;

#[cfg(feature = "wasm")]
mod wasm;

#[cfg(feature = "python")]
mod python {
    use std::time::Instant;

    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;
    use pyo3::types::{PyDict, PyList};

    use crate::sim::{self, Inputs, Output};

    fn output_to_dict<'py>(py: Python<'py>, out: &Output) -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        let pct = PyDict::new(py);
        for (name, v) in &out.percentiles {
            pct.set_item(*name, *v)?;
        }
        d.set_item("percentiles", pct)?;
        let hist = PyList::empty(py);
        for &(lo, hi, count) in &out.histogram {
            let row = PyList::empty(py);
            row.append(lo)?;
            row.append(hi)?;
            row.append(count)?;
            hist.append(row)?;
        }
        d.set_item("histogram", hist)?;
        d.set_item("expected", out.expected)?;
        d.set_item("var95", out.var95)?;
        d.set_item("cvar95", out.cvar95)?;
        d.set_item("prob_loss_10pct", out.prob_loss_10pct)?;
        d.set_item("prob_gain", out.prob_gain)?;
        d.set_item("event_cvar_share", out.event_cvar_share.clone())?;
        let opt = |x: f64| if x.is_nan() { None } else { Some(x) };
        d.set_item("certainty_equivalent", opt(out.certainty_equivalent))?;
        d.set_item("prob_drawdown_20", opt(out.prob_drawdown_20))?;
        d.set_item("drawdown_p95", opt(out.drawdown_p95))?;
        d.set_item("drawdown_median", opt(out.drawdown_median))?;
        d.set_item("prob_recover", out.prob_recover)?;
        d.set_item("elapsed_ms", out.elapsed_ms)?;
        Ok(d)
    }

    /// Monte Carlo jump-diffusion simulation of a portfolio's terminal value, plus the CRRA certainty equivalent
    /// (`gamma` > 0; 0 = None) and Brownian-bridge drawdown metrics. `exit_ratio`: optional per-asset exit price
    /// ratios (0 = none), end value >= value x ratio (a perp's stop-loss / liquidation).
    #[pyfunction]
    #[pyo3(signature = (values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed, student_t_df,
                        gamma=0.0, event_corr_vec=None, exit_ratio=None))]
    #[allow(clippy::too_many_arguments)]
    fn simulate<'py>(
        py: Python<'py>,
        values: Vec<f64>,
        mu: Vec<f64>,
        cov: Vec<Vec<f64>>,
        event_probs: Vec<f64>,
        event_deltas: Vec<Vec<f64>>,
        event_corr: f64,
        horizon_days: i64,
        paths: i64,
        seed: &Bound<'py, PyAny>,
        student_t_df: f64,
        gamma: f64,
        event_corr_vec: Option<Vec<f64>>,
        exit_ratio: Option<Vec<f64>>,
    ) -> PyResult<Bound<'py, PyDict>> {
        let seed: u64 = seed
            .extract()
            .map_err(|_| PyValueError::new_err("seed must be an integer in [0, 2**64)"))?;
        let inputs = Inputs {
            values,
            mu,
            cov,
            event_probs,
            event_deltas,
            event_corr,
            event_corr_vec,
            horizon_days,
            paths,
            seed,
            student_t_df,
            gamma,
            exit_ratio,
        };
        let out = py.detach(|| sim::simulate(&inputs)).map_err(PyValueError::new_err)?;
        output_to_dict(py, &out)
    }

    /// Engine version string.
    #[pyfunction]
    fn version() -> &'static str {
        env!("CARGO_PKG_VERSION")
    }

    /// Wall-clock milliseconds for one simulate() on a synthetic 10-asset, 8-event portfolio
    /// (after one warm-up run).
    #[pyfunction]
    fn benchmark(py: Python<'_>, paths: i64) -> PyResult<f64> {
        py.detach(|| {
            sim::simulate(&sim::synthetic_inputs(paths.min(20_000), 1))?;
            let t0 = Instant::now();
            sim::simulate(&sim::synthetic_inputs(paths, 1))?;
            Ok::<f64, String>(t0.elapsed().as_secs_f64() * 1e3)
        })
        .map_err(PyValueError::new_err)
    }

    #[pymodule]
    fn sidereon_engine(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(simulate, m)?)?;
        m.add_function(wrap_pyfunction!(version, m)?)?;
        m.add_function(wrap_pyfunction!(benchmark, m)?)?;
        m.add("__version__", env!("CARGO_PKG_VERSION"))?;
        Ok(())
    }
}
