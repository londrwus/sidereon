"""Small NumPy reference of the sidereon_engine.simulate spec (test oracle, not the production twin)."""

import math
import time
from statistics import NormalDist

import numpy as np

PCTS = (1, 5, 10, 25, 50, 75, 90, 95, 99)
BINS = 40
JUMP_FLOOR = 0.01


def _psd_factor(cov: np.ndarray) -> np.ndarray:
    sym = 0.5 * (cov + cov.T)
    eigval, eigvec = np.linalg.eigh(sym)
    return eigvec * np.sqrt(np.clip(eigval, 0.0, None))


def _t_terms(df, s2):
    """(c_i, k_i, ln M_i) by scipy-free fine quadrature in X ~ chi2_df (independent of sim.rs's grid)."""
    x = np.linspace(1e-6, df + 60.0 * math.sqrt(2.0 * df) + 60.0, 400_001)
    w = np.exp((0.5 * df - 1.0) * np.log(x) - 0.5 * x)
    w /= w.sum()
    u2 = (df - 2.0) / x
    out = []
    for v in s2:
        c = min(max(2.0 / math.sqrt(v), 1.0), 3.0) if v > 0 else 3.0
        capped = np.minimum(u2, c * c)
        k2 = 1.0 / (capped @ w)
        out.append((c, math.sqrt(k2), math.log(np.exp(0.5 * v * k2 * capped) @ w) if v > 0 else 0.0))
    return tuple(np.array(col) for col in zip(*out))


def _ppf(p: float) -> float:
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    return NormalDist().inv_cdf(p)


def simulate_ref(values, mu, cov, event_probs, event_deltas, event_corr, horizon_days, paths, seed,
                 student_t_df, chunk=50_000):
    t0 = time.perf_counter()
    v = np.asarray(values, dtype=float)
    n = v.size
    mu = np.asarray(mu, dtype=float)
    cov = np.asarray(cov, dtype=float).reshape(n, n)
    p = np.asarray(event_probs, dtype=float).reshape(-1)
    k = p.size
    d = np.asarray(event_deltas, dtype=float).reshape(k, n)
    t = horizon_days / 365.0
    factor = _psd_factor(cov) * math.sqrt(t)
    drift = (mu - 0.5 * np.diag(cov)) * t
    thr = np.array([_ppf(x) for x in p])
    use_t = student_t_df > 2 and math.isfinite(student_t_df)
    if use_t:  # capped, variance-kept mixing with the exact mean correction (sim.rs t_mixing_terms)
        t_cap, t_k, log_m = _t_terms(student_t_df, np.diag(cov) * t)
        drift = mu * t - log_m
    rng = np.random.default_rng(seed)

    w = np.empty(paths)
    contrib = np.empty((paths, k))
    for s in range(0, paths, chunk):
        m = min(chunk, paths - s)
        z = rng.standard_normal((m, n)) @ factor.T
        if use_t:
            z *= t_k * np.minimum(np.sqrt((student_t_df - 2.0) / rng.chisquare(student_t_df, m))[:, None], t_cap)
        vg = v * np.exp(drift + z)
        if k:
            latent = (math.sqrt(event_corr) * rng.standard_normal((m, 1))
                      + math.sqrt(1.0 - event_corr) * rng.standard_normal((m, k)))
            f = np.where(latent < thr, 1.0 - p, -p)
            jump = f @ d
            contrib[s:s + m] = f * (vg @ d.T)
        else:
            jump = 0.0
        w[s:s + m] = (vg * np.maximum(1.0 + jump, JUMP_FLOOR)).sum(axis=1)
    out = summarize(w, contrib, float(v.sum()))
    out["elapsed_ms"] = (time.perf_counter() - t0) * 1e3
    return out


def summarize(w: np.ndarray, contrib: np.ndarray, start: float) -> dict:
    pct = np.percentile(w, PCTS)
    p5 = pct[1]
    tail = w <= p5
    tail_loss = -contrib[tail].mean(axis=0) if contrib.shape[1] else np.zeros(0)
    positive = tail_loss[tail_loss > 0].sum()
    if positive > 1e-12 * max(abs(start), 1.0):
        share = (tail_loss / positive).tolist()
    else:
        share = [0.0] * contrib.shape[1]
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


def synthetic(paths: int, seed: int = 1) -> dict:
    """Same synthetic 10-asset / 8-event portfolio as sidereon_engine.benchmark."""
    n, k = 10, 8
    vols = [0.15 + 0.05 * i for i in range(n)]
    cov = [[vols[i] ** 2 if i == j else 0.3 * vols[i] * vols[j] for j in range(n)] for i in range(n)]
    deltas = [[(-1.0 if (i + e) % 3 == 0 else 1.0) * 0.02 * (1 + (i * 7 + e * 3) % 5) for i in range(n)]
              for e in range(k)]
    return dict(values=[5000.0 + 1000.0 * i for i in range(n)], mu=[0.05] * n, cov=cov,
                event_probs=[0.15 + 0.1 * e for e in range(k)], event_deltas=deltas, event_corr=0.3,
                horizon_days=90, paths=paths, seed=seed, student_t_df=5.0)
