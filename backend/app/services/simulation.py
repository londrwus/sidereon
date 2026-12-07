"""Monte Carlo jump-diffusion over a portfolio's terminal value (methodology section 4).

Spec (shared with the Rust crate `sidereon_engine`, engine/README.md):

    run(values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed, student_t_df,
        gamma=0.0, event_corr_vec=None, exit_ratio=None) -> dict

    values        N start values in USD (negative = short exposure)
    mu            N annual drifts
    cov           N x N annual covariance of log returns
    event_probs   K market probabilities of YES
    event_deltas  K x N, Delta_ki = return of asset i if event k resolves YES minus if NO
    event_corr    Gaussian-copula common-factor correlation rho in [0, 1]
    event_corr_vec  optional K per-event loadings rho_k (run(..., event_corr_vec=...)); latent_k uses rho_k, so
                  corr(k, l) = sqrt(rho_k rho_l); None = event_corr for every event (bit-identical to before)
    exit_ratio    optional N exit price ratios r_i (0 = none): a position that closes at r_i x today's price (a perp's
                  stop-loss or liquidation) ends at max(end_i, V_i r_i): a long's price ratio floored at r_i, a short's
                  capped at r_i. Terminal bound only (a path that touches the exit and comes back is not closed).
    T = horizon_days / 365

    per path:  z = sqrt(T) L n (L L' = cov, n ~ N(0, I))
               g_i = exp((mu_i - cov_ii / 2) T + z_i)
               Student-t if 2 < df < inf: u = sqrt((df-2)/chi2_df) per path, z_i *= k_i min(u, c_i) with
               c_i = clip(T_LOG_CAP / s_i, 1, T_SCALE_MAX), s_i = sqrt(cov_ii T), k_i = E[min(u, c_i)^2]^-1/2 (same
               variance), and g_i = exp(mu_i T - ln M_i + z_i), M_i = E[exp(k_i^2 min(u, c_i)^2 s_i^2 / 2)]
               (t_mixing_terms), so E[g_i] = exp(mu_i T) exactly. Uncapped, exp of a t-scaled normal has an infinite
               mean: `expected` rode on single paths (a 1Y what-if read +48k on a 124k portfolio, above its p95).
               event k YES iff sqrt(rho) M + sqrt(1-rho) eps_k < Phi^-1(p_k)
               f_k = 1 - p_k if YES else -p_k            (centred: the market price already embeds p)
               J_i = sum_k f_k Delta_ki ;  end_i = V_i g_i max(1 + J_i, 0.01)   (jump floored at -99%)
               end_i = max(end_i, V_i r_i) where exit_ratio r_i > 0
               W = sum_i end_i

    output:    percentiles p1..p99 of W (linear), histogram (40 bins between p0.5 and p99.5), expected,
               var95 = start - p5, cvar95 = start - mean(W | W <= p5), prob_loss_10pct = P(W < 0.9 start),
               prob_gain = P(W > start), event_cvar_share_k = tail loss of event k's pre-floor jump P&L divided
               by the sum of positive tail losses, elapsed_ms.

    path risk  (S = start, x = max(W, 1e-9 S) / S; drawdown keys are None when S <= 0):
               certainty_equivalent = CRRA certainty equivalent in USD for risk aversion gamma (None when gamma == 0):
                   gamma = 1: S exp(mean ln x); else S (mean x^(1-gamma))^(1/(1-gamma)) (log-sum-exp)
               drawdown: ln(V_t/S) as a Brownian bridge from 0 to c = ln x with variance s^2 = v'Cov v / S^2 * T
                   (times the path's Student-t scale^2); min m = (c - sqrt(c^2 - 2 s^2 ln U)) / 2, U ~ U(0, 1] from a
                   SEPARATE generator (so W is unchanged); drawdown = 1 - exp(min(m, c, 0)). Event jumps are folded
                   into the endpoint (treated as resolving at the horizon); a zero-vol portfolio gives max(0, 1 - x).
               prob_drawdown_20 = P(drawdown >= 20%), drawdown_p95 / drawdown_median (fractions of S),
               prob_recover = P(W >= S) (prob_gain is the strict P(W > S)).
               The Rust engine draws its uniforms from a different stream (xoshiro long_jump), so the twin's drawdown
               numbers agree with Rust within Monte Carlo error, like every other output.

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
# Student-t mixing caps (= sidereon_engine sim.rs T_SCALE_MAX / T_LOG_CAP / T_QUAD_NODES): a path's diffusion at most
# ~3x its usual size, and a scaled shock's sd near <= 2 log units on high-vol assets (s_i > 2/3)
T_SCALE_MAX = 3.0
T_LOG_CAP = 2.0
_T_QUAD_NODES = 2000
_CHUNK = 25_000
W_FLOOR = 1e-9
DRAWDOWN_LINE = 0.20
_BRIDGE_SALT = 0xB81D_6E5A


def _psd_factor(cov: np.ndarray) -> np.ndarray:
    """Factor F with F F' = cov, robust to zero-variance and slightly non-PSD inputs."""
    sym = 0.5 * (cov + cov.T)
    eigval, eigvec = np.linalg.eigh(sym)
    return eigvec * np.sqrt(np.clip(eigval, 0.0, None))


def bridge_drawdown(x: np.ndarray, var: np.ndarray | float, u: np.ndarray) -> np.ndarray:
    """Max drawdown of a log-value Brownian bridge 0 -> ln x with total variance `var`; u in (0, 1]."""
    c = np.log(x)
    m = 0.5 * (c - np.sqrt(c * c - 2.0 * var * np.log(u)))
    end = np.maximum(1.0 - x, 0.0)
    return np.where(m < np.minimum(c, 0.0), -np.expm1(m), end)


def certainty_equivalent(w: np.ndarray, start: float, gamma: float) -> float | None:
    """CRRA certainty equivalent of terminal values in USD; None when gamma == 0 or start <= 0."""
    if gamma == 0.0 or not start > 0.0 or w.size == 0:
        return None
    logs = np.log(np.maximum(w / start, W_FLOOR))
    if gamma == 1.0:
        return float(start * math.exp(logs.mean()))
    a = 1.0 - gamma
    e = a * logs
    hi = e.max()
    return float(start * math.exp((hi + math.log(np.exp(e - hi).mean())) / a))


def _end_floor(values: np.ndarray, exit_ratio: list[float] | None) -> np.ndarray | None:
    """Per-asset lower bound on the end value, V_i r_i (-inf where r_i = 0); None without exit ratios."""
    if exit_ratio is None:
        return None
    r = np.asarray(exit_ratio, dtype=float).reshape(values.size)
    return np.where(r > 0, values * r, -np.inf)


def t_mixing_terms(df: float, s2: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-asset (c_i, k_i, ln M_i) for diffusion variances s2_i = cov_ii T (sidereon_engine `t_mixing_terms`):
    midpoint rule in y = ln X, X ~ chi2_df, on [ln 1e-8, ln(df + 40 sqrt(2 df) + 40)], self-normalized weights."""
    s2 = np.maximum(np.asarray(s2, dtype=float), 0.0)
    lo, hi = math.log(1e-8), math.log(df + 40.0 * math.sqrt(2.0 * df) + 40.0)
    h = (hi - lo) / _T_QUAD_NODES
    x = np.exp(lo + (np.arange(_T_QUAD_NODES) + 0.5) * h)
    lw = 0.5 * df * np.log(x) - 0.5 * x
    w = np.exp(lw - lw.max())
    w /= w.sum()
    u2 = (df - 2.0) / x
    pos = s2 > 0
    c = np.where(pos, np.clip(T_LOG_CAP / np.sqrt(np.where(pos, s2, 1.0)), 1.0, T_SCALE_MAX), T_SCALE_MAX)
    capped = np.minimum(u2[None, :], (c * c)[:, None])  # N x nodes
    k2 = 1.0 / (capped @ w)
    log_m = np.where(pos, np.log(np.exp(0.5 * (s2 * k2)[:, None] * capped) @ w), 0.0)
    return c, np.sqrt(k2), log_m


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
        self._s2 = np.maximum(np.diag(cov_a), 0.0) * t
        thr = np.array([_ppf(x) for x in p])
        self._start = start = float(v.sum())
        port_var = max(float(v @ (0.5 * (cov_a + cov_a.T)) @ v), 0.0)
        self._bridge_var = port_var / start**2 * t if start > 0 else 0.0
        return v, p, d, factor, drift, thr

    def _chunks(self, v, p, d, factor, drift, thr, event_corr, paths, seed, df, event_corr_vec=None):
        """Yield (vg, f, ts) per chunk: diffusion-grown values (m x N), centred event factors (m x K) and the
        Student-t scale per path (m, ones when Gaussian)."""
        rng = np.random.default_rng(seed)
        n, k = v.size, p.size
        use_t = df is not None and 2.0 < df < math.inf
        rho = min(max(event_corr, 0.0), 1.0)
        if use_t:
            t_cap, t_k, log_m = t_mixing_terms(df, self._s2)
            drift = drift + 0.5 * self._s2 - log_m  # mu T - ln M_i (the capped mixture's mean correction)
        rho_v = None
        if event_corr_vec is not None and len(event_corr_vec) == k:
            rho_v = np.clip(np.asarray(event_corr_vec, dtype=float), 0.0, 1.0)
        for s in range(0, paths, _CHUNK):
            m = min(_CHUNK, paths - s)
            z = rng.standard_normal((m, n)) @ factor.T
            ts = np.ones(m)
            if use_t:
                ts = np.sqrt((df - 2.0) / rng.chisquare(df, m))
                z *= t_k * np.minimum(ts[:, None], t_cap)
                ts = np.minimum(ts, T_SCALE_MAX)
            vg = v * np.exp(drift + z)
            if k:
                if rho_v is None:
                    latent = (math.sqrt(rho) * rng.standard_normal((m, 1))
                              + math.sqrt(1.0 - rho) * rng.standard_normal((m, k)))
                else:
                    latent = np.sqrt(rho_v) * rng.standard_normal((m, 1)) + np.sqrt(1.0 - rho_v) * rng.standard_normal((m, k))
                f = np.where(latent < thr, 1.0 - p, -p)
            else:
                f = np.zeros((m, 0))
            yield vg, f, ts

    def simulate(self, values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed,
                 student_t_df, gamma: float = 0.0, event_corr_vec: list[float] | None = None,
                 exit_ratio: list[float] | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        v, p, d, factor, drift, thr = self._prepare(values, mu, cov, event_probs, event_deltas, horizon_days)
        floor = _end_floor(v, exit_ratio)
        w = np.empty(paths)
        contrib = np.empty((paths, p.size))
        dd = np.empty(paths)
        start, bvar = self._start, self._bridge_var
        bridge = np.random.default_rng([seed, _BRIDGE_SALT])  # separate stream: W is unchanged
        s = 0
        for vg, f, ts in self._chunks(v, p, d, factor, drift, thr, event_corr, paths, seed, student_t_df,
                                      event_corr_vec):
            m = vg.shape[0]
            jump = f @ d if p.size else 0.0
            if p.size:
                contrib[s:s + m] = f * (vg @ d.T)
            end = vg * np.maximum(1.0 + jump, JUMP_FLOOR)
            if floor is not None:
                end = np.maximum(end, floor)
            wc = end.sum(axis=1)
            w[s:s + m] = wc
            u = 1.0 - bridge.random(m)
            if start > 0:
                dd[s:s + m] = bridge_drawdown(np.maximum(wc / start, W_FLOOR), bvar * ts * ts, u)
            s += m
        out = summarize(w, contrib, start, dd if start > 0 else None, gamma)
        out["elapsed_ms"] = (time.perf_counter() - t0) * 1e3
        return out

    def scenarios(self, values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed,
                  student_t_df, event_corr_vec: list[float] | None = None,
                  exit_ratio: list[float] | None = None) -> np.ndarray:
        """Per-asset gross returns (paths x N): end_i / V_i. Used by the CVaR optimiser. With exit ratios a long's
        return is floored at r_i and a short's (V_i < 0) capped at r_i, as in `simulate`."""
        v, p, d, factor, drift, thr = self._prepare(values, mu, cov, event_probs, event_deltas, horizon_days)
        unit = np.ones_like(v)
        lo = hi = None
        if exit_ratio is not None:
            r = np.asarray(exit_ratio, dtype=float).reshape(v.size)
            lo = np.where((r > 0) & (v > 0), r, -np.inf)
            hi = np.where((r > 0) & (v < 0), r, np.inf)
        out = np.empty((paths, v.size))
        s = 0
        for g, f, _ in self._chunks(unit, p, d, factor, drift, thr, event_corr, paths, seed, student_t_df,
                                    event_corr_vec):
            m = g.shape[0]
            jump = f @ d if p.size else 0.0
            ratio = g * np.maximum(1.0 + jump, JUMP_FLOOR)
            out[s:s + m] = ratio if lo is None else np.clip(ratio, lo, hi)
            s += m
        return out


def summarize(w: np.ndarray, contrib: np.ndarray, start: float, drawdown: np.ndarray | None = None,
              gamma: float = 0.0) -> dict[str, Any]:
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
        "certainty_equivalent": certainty_equivalent(w, start, gamma),
        "prob_drawdown_20": None if drawdown is None else float((drawdown >= DRAWDOWN_LINE - 1e-12).mean()),
        "drawdown_p95": None if drawdown is None else float(np.percentile(drawdown, 95)),
        "drawdown_median": None if drawdown is None else float(np.percentile(drawdown, 50)),
        "prob_recover": float((w >= start).mean()),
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
            seed: int = 7, student_t_df: float = 5.0, gamma: float = 0.0,
            event_corr_vec: list[float] | None = None, exit_ratio: list[float] | None = None) -> dict[str, Any]:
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
        gamma = float(gamma) if math.isfinite(gamma) else 0.0
        vec = None
        if event_corr_vec is not None and len(event_corr_vec) == len(event_probs):
            vec = [float(min(max(x, 0.0), 0.999)) for x in event_corr_vec]
        kw: dict[str, Any] = {"gamma": gamma}
        if vec is not None:
            kw["event_corr_vec"] = vec
        if exit_ratio is not None and len(exit_ratio) == len(values):
            ratios = [r if math.isfinite(r := float(x or 0.0)) and r > 0 else 0.0 for x in exit_ratio]
            if any(ratios):
                kw["exit_ratio"] = ratios
        if self._rust is not None:
            try:
                out = dict(self._rust.simulate(*args, **kw))
                out["engine"] = "rust"
                return out
            except Exception:
                log.exception("sidereon_engine failed, using numpy")
        out = self._numpy.simulate(*args, **kw)
        out["engine"] = "numpy"
        return out

    def scenarios(self, *args, **kwargs) -> np.ndarray:
        return self._numpy.scenarios(*args, **kwargs)
