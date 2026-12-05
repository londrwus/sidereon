"""Monte Carlo jump-diffusion over a portfolio's terminal value (methodology section 4).

Spec (shared with the Rust crate `sidereon_engine`, engine/README.md):

    run(values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed, student_t_df) -> dict

    values        N start values in USD (negative = short exposure)
    mu            N annual drifts
    cov           N x N annual covariance of log returns
    event_probs   K market probabilities of YES
    event_deltas  K x N, Delta_ki = return of asset i if event k resolves YES minus if NO
    event_corr    Gaussian-copula common-factor correlation rho in [0, 1]
    T = horizon_days / 365

    per path:  z = sqrt(T) L n (L L' = cov, n ~ N(0, I)); Student-t if 2 < df < inf: z *= sqrt((df-2)/chi2_df)
               g_i = exp((mu_i - cov_ii / 2) T + z_i)
               event k YES iff sqrt(rho) M + sqrt(1-rho) eps_k < Phi^-1(p_k)
               f_k = 1 - p_k if YES else -p_k            (centred: the market price already embeds p)
               J_i = sum_k f_k Delta_ki ;  end_i = V_i g_i max(1 + J_i, 0.01)   (jump floored at -99%)
               W = sum_i end_i

    output:    percentiles p1..p99 of W (linear), histogram (40 bins between p0.5 and p99.5), expected,
               var95 = start - p5, cvar95 = start - mean(W | W <= p5), prob_loss_10pct = P(W < 0.9 start),
               prob_gain = P(W > start), event_cvar_share_k = tail loss of event k's pre-floor jump P&L divided
               by the sum of positive tail losses, elapsed_ms.

Hedges are extra assets: an outcome-token YES position of h shares at price p has value h p, zero vol and
Delta = 1/p on its own event (pays h on YES, 0 on NO); the NO side has value h (1-p) and Delta = -1/(1-p).
A short perp of notional N is an asset with value -N (plus N of cash) carrying the underlying's vol and deltas.
"""
from __future__ import annotations

import logging
import math
import time
from statistics import NormalDist
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

PCTS = (1, 5, 10, 25, 50, 75, 90, 95, 99)
BINS = 40
JUMP_FLOOR = 0.01
_CHUNK = 25_000


def _psd_factor(cov: np.ndarray) -> np.ndarray:
    """Factor F with F F' = cov, robust to zero-variance and slightly non-PSD inputs."""
    sym = 0.5 * (cov + cov.T)
    eigval, eigvec = np.linalg.eigh(sym)
    return eigvec * np.sqrt(np.clip(eigval, 0.0, None))


def _ppf(p: float) -> float:
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    return NormalDist().inv_cdf(p)


class NumpySimulator:
    """Vectorised reference implementation (also the test oracle for the Rust engine)."""

    name = "numpy"

    def _prepare(self, values, mu, cov, event_probs, event_deltas, horizon_days):
        v = np.asarray(values, dtype=float).reshape(-1)
        n = v.size
        mu_a = np.asarray(mu, dtype=float).reshape(n)
        cov_a = np.asarray(cov, dtype=float).reshape(n, n)
        p = np.clip(np.asarray(event_probs, dtype=float).reshape(-1), 0.0, 1.0)
        k = p.size
        d = np.asarray(event_deltas, dtype=float).reshape(k, n) if k else np.zeros((0, n))
        t = max(horizon_days, 1) / 365.0
        factor = _psd_factor(cov_a) * math.sqrt(t)
        drift = (mu_a - 0.5 * np.diag(cov_a)) * t
        thr = np.array([_ppf(x) for x in p])
        return v, p, d, factor, drift, thr

    def _chunks(self, v, p, d, factor, drift, thr, event_corr, paths, seed, df):
        """Yield (vg, f) per chunk: diffusion-grown values (m x N) and centred event factors (m x K)."""
        rng = np.random.default_rng(seed)
        n, k = v.size, p.size
        use_t = df is not None and 2.0 < df < math.inf
        rho = min(max(event_corr, 0.0), 1.0)
        for s in range(0, paths, _CHUNK):
            m = min(_CHUNK, paths - s)
            z = rng.standard_normal((m, n)) @ factor.T
            if use_t:
                z *= np.sqrt((df - 2.0) / rng.chisquare(df, m))[:, None]
            vg = v * np.exp(drift + z)
            if k:
                latent = math.sqrt(rho) * rng.standard_normal((m, 1)) + math.sqrt(1.0 - rho) * rng.standard_normal((m, k))
                f = np.where(latent < thr, 1.0 - p, -p)
            else:
                f = np.zeros((m, 0))
            yield vg, f

    def simulate(self, values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed,
                 student_t_df) -> dict[str, Any]:
        t0 = time.perf_counter()
        v, p, d, factor, drift, thr = self._prepare(values, mu, cov, event_probs, event_deltas, horizon_days)
        w = np.empty(paths)
        contrib = np.empty((paths, p.size))
        s = 0
        for vg, f in self._chunks(v, p, d, factor, drift, thr, event_corr, paths, seed, student_t_df):
            m = vg.shape[0]
            jump = f @ d if p.size else 0.0
            if p.size:
                contrib[s:s + m] = f * (vg @ d.T)
            w[s:s + m] = (vg * np.maximum(1.0 + jump, JUMP_FLOOR)).sum(axis=1)
            s += m
        out = summarize(w, contrib, float(v.sum()))
        out["elapsed_ms"] = (time.perf_counter() - t0) * 1e3
        return out

    def scenarios(self, values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed,
                  student_t_df) -> np.ndarray:
        """Per-asset gross returns (paths x N): end_i / V_i. Used by the CVaR optimiser."""
        v, p, d, factor, drift, thr = self._prepare(values, mu, cov, event_probs, event_deltas, horizon_days)
        unit = np.ones_like(v)
        out = np.empty((paths, v.size))
        s = 0
        for g, f in self._chunks(unit, p, d, factor, drift, thr, event_corr, paths, seed, student_t_df):
            m = g.shape[0]
            jump = f @ d if p.size else 0.0
            out[s:s + m] = g * np.maximum(1.0 + jump, JUMP_FLOOR)
            s += m
        return out


def summarize(w: np.ndarray, contrib: np.ndarray, start: float) -> dict[str, Any]:
    pct = np.percentile(w, PCTS)
    p5 = pct[1]
    tail = w <= p5
    k = contrib.shape[1]
    tail_loss = -contrib[tail].mean(axis=0) if k else np.zeros(0)
    positive = tail_loss[tail_loss > 0].sum() if k else 0.0
    if k and positive > 1e-12 * max(abs(start), 1.0):
        share = (tail_loss / positive).tolist()
    else:
        share = [0.0] * k
    lo, hi = np.percentile(w, [0.5, 99.5])
    if not hi > lo:
        lo -= 0.5
        hi = lo + 1.0
    width = (hi - lo) / BINS
    idx = np.clip(np.floor((w - lo) / width), 0, BINS - 1).astype(int)
    counts = np.bincount(idx, minlength=BINS)
    edges = lo + width * np.arange(BINS + 1)
    edges[-1] = hi
    return {
        "percentiles": {f"p{q}": float(x) for q, x in zip(PCTS, pct)},
        "histogram": [[float(edges[b]), float(edges[b + 1]), int(counts[b])] for b in range(BINS)],
        "expected": float(w.mean()),
        "var95": start - float(p5),
        "cvar95": start - float(w[tail].mean()),
        "prob_loss_10pct": float((w < 0.9 * start).mean()),
        "prob_gain": float((w > start).mean()),
        "event_cvar_share": share,
    }


class SimulationEngine:
    """Uses the Rust extension when importable, else the NumPy twin. Same inputs, same output keys."""

    def __init__(self, prefer_rust: bool = True) -> None:
        self._numpy = NumpySimulator()
        self._rust = None
        if prefer_rust:
            try:
                import sidereon_engine  # type: ignore[import-not-found]

                self._rust = sidereon_engine
            except Exception:  # noqa: BLE001 - optional native extension
                self._rust = None

    @property
    def name(self) -> str:
        return "rust" if self._rust is not None else "numpy"

    def run(self, values: list[float], mu: list[float], cov: list[list[float]], event_probs: list[float],
            event_deltas: list[list[float]], event_corr: float = 0.25, horizon_days: int = 90, paths: int = 20000,
            seed: int = 7, student_t_df: float = 5.0) -> dict[str, Any]:
        paths = int(min(max(paths, 100), 2_000_000))
        horizon_days = int(min(max(horizon_days, 1), 3650))
        event_corr = float(min(max(event_corr, 0.0), 0.999))
        args = (
            [float(x) for x in values],
            [float(x) for x in mu],
            [[float(x) for x in row] for row in cov],
            [float(min(max(x, 0.0), 1.0)) for x in event_probs],
            [[float(x) for x in row] for row in event_deltas],
            event_corr,
            horizon_days,
            paths,
            int(seed) & 0xFFFFFFFFFFFFFFFF,
            float(student_t_df),
        )
        if self._rust is not None:
            try:
                out = dict(self._rust.simulate(*args))
                out["engine"] = "rust"
                return out
            except Exception:
                log.exception("sidereon_engine failed, using numpy")
        out = self._numpy.simulate(*args)
        out["engine"] = "numpy"
        return out

    def scenarios(self, *args, **kwargs) -> np.ndarray:
        return self._numpy.scenarios(*args, **kwargs)
