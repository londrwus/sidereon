"""Fitted quant models applied at request time (docs/research/04-quant-models.md: M1, M2, M3 tails, M6, M8).

Everything here either comes from the fitted pack (backend/data/model_pack.json, written once by
backend/scripts/fit_models.py) or is estimated live from a holding's own cached 1Y daily prices, shrunk toward the
pack's class priors. No user-chosen parameters: one fixed relative risk aversion GAMMA = 4 for everyone.

Pieces (all section-by-section: a missing or malformed pack section falls back to today's heuristic):
  M1  vol now      weekly Friday closes -> GJR-GARCH(1,1) with the class alpha/gamma/beta, omega re-targeted to a
                   long-run variance shrunk between the holding's own sample variance and the class level by sample
                   length; horizon variance = average forecast variance over the horizon; equity stress from VIX
                   (log blend on the S&P factor, passed to equity holdings by their systematic share).
  M2  correlation  ridge betas on the pack's factors shrunk toward the class prior (strength beta_prior_weeks),
                   residual vol shrunk toward the class level; Sigma = B F_h B' + D, F_h = factor correlation x the
                   factors' current horizon vols.
  M3  tails        Student-t dof by horizon (t_df_by_horizon_days, interpolated in log days).
  M6  event impact Delta_i = polarity x sum_f beta_if shock_f from event_factor_shocks, with its standard error.
  M8  hedge size   theta* = 1 - W (c' - q) / (gamma q (1-q) V|Delta|), clipped to [0, 1].
Units: GARCH parameters and returns are weekly; vols in the pack are annual (weekly variance x 52); event shocks are
YES-minus-NO returns of the factor proxy for the factor's `up` reading (factors.yaml convention).

Request paths never touch the network: they read the in-memory store, filled from the price cache (and, for cache
misses, by background fetches through PortfolioHistoryImpl). SIDEREON_QUANT=0 turns all of it off.
"""
from __future__ import annotations

import asyncio
import contextlib
import inspect
import itertools
import json
import logging
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

PACK_PATH = Path(__file__).resolve().parents[2] / "data" / "model_pack.json"
GAMMA = 4.0  # relative risk aversion at a $100k portfolio (textbook moderate CRRA); risk_gamma() scales it by size
GAMMA_MIN, GAMMA_MAX = 1.5, 5.5
GAMMA_ANCHOR_USD = 1000.0  # risk_gamma = 2 at this portfolio value, +1 per tenfold
WEEKS_PER_YEAR = 52.0
WEEK_S = 7 * 86400
SAT0 = 2 * 86400  # 1970-01-03 00:00 UTC is a Saturday: buckets [Sat, Sat) close on Friday
MIN_WEEKS_GARCH = 12
MIN_WEEKS_BETA = 8
VAR_PRIOR_WEEKS = 52.0  # long-run variance: weight of the class level, in weeks of data
DEFAULT_BETA_PRIOR_WEEKS = 52.0
DIRECT_RESID_VOL = 0.02  # a holding that IS a factor (SPY, BTC, WBTC -> BTC): tracking error only
DEFAULT_RESID_VOL = 0.25
MAX_PERSISTENCE = 0.999
VIX_MAX_AGE_S = 7 * 86400
ASSET_TTL_S = 6 * 3600.0
FACTOR_TTL_S = 3600.0
SERIES_RANGE = "1Y"
EQUITY_FACTORS = ("SPY", "QQQ", "IWM", "EFA")
VIX_FACTOR = "SPY"
EQUITY_CLASSES = ("equity_single", "etf_equity")
CASH = "cash"
CRYPTO_MAJORS = {"BTC", "ETH", "SOL"}
FX_SYMBOLS = {"UUP", "UDN", "FXE", "FXY", "FXB", "FXF", "FXC", "FXA"}
DEFAULT_PROXIES = {"SPY": "yahoo:SPY", "QQQ": "yahoo:QQQ", "IWM": "yahoo:IWM", "EFA": "yahoo:EFA", "TLT": "yahoo:TLT",
                   "HYG": "yahoo:HYG", "GLD": "yahoo:GLD", "UUP": "yahoo:UUP", "USO": "yahoo:USO",
                   "BTC": "cg:bitcoin", "ETH": "cg:ethereum", "SOL": "cg:solana"}
# Crypto factors read CoinGecko's daily history (portfolio_history falls back to Yahoo's pair when it is unavailable)
CG_FACTORS = {"BTC": "cg:bitcoin", "ETH": "cg:ethereum", "SOL": "cg:solana"}
VIX_KEY = "yahoo:^VIX"
CBOE_VIX_CSV = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"


def enabled() -> bool:
    return os.environ.get("SIDEREON_QUANT", "1").strip().lower() not in ("0", "false", "off", "no")


# ===================================================================== pack


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


class Pack:
    """Read-only view of model_pack.json; every accessor returns None when its section is missing or malformed."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self.raw = raw if isinstance(raw, dict) else {}
        f = self.raw.get("factors")
        self.factors: list[str] = [str(x).upper() for x in f] if isinstance(f, list) and f else []
        self.k = len(self.factors)
        self._cov = self._factor_cov()

    # -------------------------------------------------- factors
    def _factor_cov(self) -> np.ndarray | None:
        try:
            cov = np.asarray(self.raw.get("factor_cov_annual"), dtype=float)
        except (TypeError, ValueError):
            return None
        if self.k == 0 or cov.shape != (self.k, self.k) or not np.all(np.isfinite(cov)):
            return None
        cov = 0.5 * (cov + cov.T)
        if np.any(np.diag(cov) <= 0):
            return None
        w, v = np.linalg.eigh(cov)  # repair tiny negative eigenvalues from rounding
        return (v * np.clip(w, 1e-12, None)) @ v.T if w.min() < 0 else cov

    @property
    def factor_cov(self) -> np.ndarray | None:
        return self._cov

    def factor_corr(self) -> np.ndarray | None:
        if self._cov is None:
            return None
        sd = np.sqrt(np.diag(self._cov))
        corr = self._cov / np.outer(sd, sd)
        np.fill_diagonal(corr, 1.0)
        return corr

    def proxy_key(self, factor: str) -> str:
        if factor in CG_FACTORS:
            return CG_FACTORS[factor]
        raw = self._dict("factor_proxy").get(factor)
        if isinstance(raw, str) and raw:
            if ":" in raw:
                return raw
            sym = raw.upper()
            if sym in CRYPTO_MAJORS:
                sym = f"{sym}-USD"
            return f"yahoo:{sym}"
        return DEFAULT_PROXIES.get(factor, f"yahoo:{factor}")

    @staticmethod
    def _garch(row: Any) -> dict[str, float] | None:
        if not isinstance(row, dict):
            return None
        vals = {k: _num(row.get(k)) for k in ("alpha", "gamma", "beta", "long_run_vol")}
        if any(v is None for v in vals.values()):
            return None
        a, g, b, lr = vals["alpha"], vals["gamma"], vals["beta"], vals["long_run_vol"]
        if a < 0 or g < 0 or b < 0 or lr <= 0 or a + g / 2 + b >= 1.0:
            return None
        return vals  # type: ignore[return-value]

    def factor_garch(self, factor: str) -> dict[str, float] | None:
        return self._garch(self._dict("factor_garch").get(factor))

    def class_garch(self, cls: str) -> dict[str, float] | None:
        return self._garch(self._dict("class_garch").get(cls))

    def _dict(self, key: str) -> dict:
        v = self.raw.get(key)
        return v if isinstance(v, dict) else {}

    def class_beta_prior(self, cls: str) -> np.ndarray | None:
        row = self._dict("class_beta_prior").get(cls)
        if self.k == 0 or not isinstance(row, dict):
            return None
        return np.array([_num(row.get(f)) or 0.0 for f in self.factors])

    def class_factors(self, cls: str) -> list[int]:
        """Indices of the factors a class's betas are fitted on (the keys of its prior); all when unspecified."""
        row = self._dict("class_beta_prior").get(cls)
        if not isinstance(row, dict) or not row:
            return list(range(self.k))
        return [i for i, f in enumerate(self.factors) if f in row]

    def class_resid_vol(self, cls: str) -> float:
        v = _num(self._dict("class_resid_vol").get(cls))
        return v if v is not None and v >= 0 else DEFAULT_RESID_VOL

    @property
    def beta_prior_weeks(self) -> float:
        """Prior strength in weeks (0 is a valid fit: the holding's own betas win as soon as it has data)."""
        v = _num(self.raw.get("beta_prior_weeks"))
        return v if v is not None and v >= 0 else DEFAULT_BETA_PRIOR_WEEKS

    @property
    def var_prior_weeks(self) -> float:
        v = _num(self.raw.get("long_run_var_prior_weeks", self.raw.get("var_prior_weeks")))
        return v if v is not None and v >= 0 else VAR_PRIOR_WEEKS

    def vix_blend(self, cls: str) -> tuple[float, float] | None:
        """(weight, bias) of the implied-vol blend for an asset class, None when it does not apply."""
        row = self._dict("vix_blend")
        applies = row.get("applies_to")
        if not row or (isinstance(applies, list) and cls not in applies) or (applies is None
                                                                             and cls not in EQUITY_CLASSES):
            return None
        sub = row.get("by_class") if isinstance(row.get("by_class"), dict) else {}
        src = sub.get(cls) if isinstance(sub.get(cls), dict) else row
        w, bias = _num(src.get("weight")), _num(src.get("bias"))
        if w is None or bias is None or not 0.0 <= w <= 1.0:
            return None
        return w, bias

    def t_df(self, horizon_days: float) -> float | None:
        rows = self.raw.get("t_df_by_horizon_days")
        try:
            pts = sorted((float(d), float(v)) for d, v in rows if float(d) > 0 and float(v) > 2.0)
        except (TypeError, ValueError):
            return None
        return interp_log_days(pts, horizon_days) if pts else None

    def event_shock(self, factor_id: str) -> tuple[np.ndarray, np.ndarray, int] | None:
        row = self._dict("event_factor_shocks").get(factor_id)
        if self.k == 0 or not isinstance(row, dict) or not isinstance(row.get("shock"), dict):
            return None
        shock = np.array([_num(row["shock"].get(f)) or 0.0 for f in self.factors])
        se_row = row.get("se") if isinstance(row.get("se"), dict) else {}
        # a shock without a standard error is treated as weak (SE = its own size)
        se = np.array([abs(_num(se_row.get(f)) or 0.0) or abs(s) for f, s in zip(self.factors, shock)])
        if not np.any(shock):
            return None
        return shock, se, int(_num(row.get("n_markets")) or 0)

    # -------------------------------------------------- Tier B (fit_tier_b.py): odds calibration, info arrival, corr
    def has_calibration(self) -> bool:
        return isinstance(self.raw.get("calibration"), dict) and isinstance(self.raw["calibration"].get("cells"), dict)

    def calibration_cell(self, category: str | None, days: float | None) -> tuple[float, float] | None:
        """(a, b) of the shipped category|bucket cell, None = identity (cells that failed the held-out test)."""
        sec = self._dict("calibration")
        cells = sec.get("cells") if isinstance(sec.get("cells"), dict) else {}
        if not cells or days is None:
            return None
        buckets = sec.get("buckets_days") or [1, 7, 30, 90]
        edges = sec.get("bucket_edges_days") or [3, 14, 60]
        try:
            h = next((int(b) for e, b in zip(edges, buckets) if float(days) <= float(e)), int(buckets[-1]))
        except (TypeError, ValueError):
            return None
        row = cells.get(f"{(category or 'other').lower()}|{h}")
        if not isinstance(row, dict):
            return None
        a, b = _num(row.get("a")), _num(row.get("b"))
        if a is None or b is None or not 0.2 <= b <= 4.0:
            return None
        return a, b

    def info_arrival_c(self, category: str | None) -> float:
        sec = self._dict("info_arrival")
        row = sec.get((category or "other").lower())
        c = _num(row.get("c")) if isinstance(row, dict) else None
        if c is None:
            c = _num(sec.get("default"))
        return float(c) if c is not None and 0.05 <= c <= 20.0 else 1.0

    def event_corr_loading(self, category: str | None) -> float | None:
        """Per-category one-factor loading rho_k (corr(k, l) = sqrt(rho_k rho_l)); None = scalar default."""
        sec = self._dict("event_corr")
        load = sec.get("loadings") if isinstance(sec.get("loadings"), dict) else {}
        if not load:
            return None
        v = _num(load.get((category or "other").lower()))
        if v is None:
            v = _num(sec.get("default"))
        return min(max(float(v), 0.0), 0.999) if v is not None else None


_pack_cache: dict[str, Any] = {"path": None, "mtime": None, "pack": None}
_pack_override: list[Pack | None] = []


def set_pack(raw: dict | None) -> None:
    """Test hook: use this pack (None = no pack) instead of the file; reset with clear_pack_override()."""
    _pack_override[:] = [Pack(raw) if raw is not None else None]
    store().reset()


def clear_pack_override() -> None:
    _pack_override.clear()
    store().reset()


def get_pack() -> Pack | None:
    """The fitted pack, re-read when the file changes (the fit script may land while the server runs)."""
    if not enabled():
        return None
    if _pack_override:
        return _pack_override[0]
    path = Path(os.environ.get("SIDEREON_MODEL_PACK") or PACK_PATH)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if _pack_cache["path"] != str(path) or _pack_cache["mtime"] != mtime:
        try:
            pack = Pack(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            log.warning("model pack %s unreadable; using heuristics", path, exc_info=True)
            pack = None
        _pack_cache.update(path=str(path), mtime=mtime, pack=pack)
    return _pack_cache["pack"]


# ===================================================================== maths (pure)


def interp_log_days(pts: list[tuple[float, float]], days: float) -> float:
    """Piecewise-linear in log(days), flat outside the table."""
    days = max(float(days), 1e-6)
    if days <= pts[0][0]:
        return pts[0][1]
    if days >= pts[-1][0]:
        return pts[-1][1]
    for (d0, v0), (d1, v1) in itertools.pairwise(pts):
        if d0 <= days <= d1:
            w = (math.log(days) - math.log(d0)) / (math.log(d1) - math.log(d0)) if d1 > d0 else 0.0
            return v0 + w * (v1 - v0)
    return pts[-1][1]


def week_bucket(t: int) -> int:
    return (int(t) - SAT0) // WEEK_S


def weekly_closes(series: list[tuple[int, float]]) -> dict[int, float]:
    """Last price per Saturday-to-Friday week (UTC): {week bucket: close}."""
    out: dict[int, tuple[int, float]] = {}
    for t, p in series or []:
        if p is None or not p > 0:
            continue
        b = week_bucket(t)
        if b not in out or t >= out[b][0]:
            out[b] = (int(t), float(p))
    return {b: p for b, (_, p) in sorted(out.items())}


def weekly_returns(series: list[tuple[int, float]]) -> dict[int, float]:
    """{week bucket: log return from the previous week's close} for consecutive weeks."""
    closes = weekly_closes(series)
    keys = list(closes)
    return {b: math.log(closes[b] / closes[a]) for a, b in itertools.pairwise(keys) if b == a + 1}


def trailing_rms(returns: dict[int, float], weeks: int = 52) -> float | None:
    x = np.array(list(returns.values())[-weeks:])
    return float(np.sqrt(np.mean(x * x))) if x.size else None


def persistence(alpha: float, gamma: float, beta: float) -> float:
    return min(alpha + 0.5 * gamma + beta, MAX_PERSISTENCE)


def gjr_garch_next(returns: np.ndarray | list[float], alpha: float, gamma: float, beta: float,
                   long_run_var: float) -> float:
    """One-step-ahead variance after running GJR-GARCH(1,1) over `returns` (as given; callers demean), started at
    the long-run variance, with omega = long_run_var (1 - alpha - gamma/2 - beta) (variance targeting):
        s2_{t+1} = omega + (alpha + gamma 1[r_t < 0]) r_t^2 + beta s2_t"""
    omega = long_run_var * (1.0 - alpha - 0.5 * gamma - beta)
    s2 = long_run_var
    for r in returns:
        s2 = omega + (alpha + (gamma if r < 0 else 0.0)) * r * r + beta * s2
    return float(s2)


def term_variance(next_var: float, long_run_var: float, p: float, periods: float) -> float:
    """Average forecast variance over the next `periods`: E[s2_{t+k}] = vbar + p^(k-1) (s2_{t+1} - vbar)."""
    periods = max(float(periods), 1.0)
    if p <= 0:
        return long_run_var + (next_var - long_run_var) / periods
    return long_run_var + (next_var - long_run_var) * (1.0 - p**periods) / ((1.0 - p) * periods)


def shrink_var(sample_var: float, n: int, prior_var: float, n0: float) -> float:
    return (n * sample_var + n0 * prior_var) / (n + n0)


def vix_blend_vol(vol: float, vix_vol: float, weight: float, bias: float) -> float:
    """log sigma = w log sigma_garch + (1 - w) (log IV - bias): implied vol runs above realised by `bias` (log).
    For an asset IV = VIX x s, s = its trailing 52-week RMS weekly return / the S&P factor's (the pack's formula,
    in variance units: log var = w log var_garch + (1 - w) (log (VIX s)^2 - 2 bias))."""
    return math.exp(weight * math.log(max(vol, 1e-6)) + (1.0 - weight) * (math.log(max(vix_vol, 1e-6)) - bias))


def ridge_betas(y: np.ndarray, x: np.ndarray, prior: np.ndarray, n0: float, factor_var: np.ndarray,
                prior_resid_var: float) -> tuple[np.ndarray, np.ndarray, float]:
    """Betas shrunk toward `prior`: b = (X'X + L)^-1 (X'y + L b0), L = n0 diag(Var f) (Vasicek, multivariate).

    Returns (beta, posterior variance of each beta, residual variance per period shrunk toward prior_resid_var)."""
    n = len(y)
    lam = n0 * np.diag(np.maximum(factor_var, 1e-12))
    if n == 0:
        return prior.copy(), prior_resid_var / np.diag(lam), prior_resid_var
    xc = x - x.mean(axis=0)
    yc = y - y.mean()
    a = xc.T @ xc + lam
    inv = np.linalg.pinv(a + 1e-12 * np.eye(len(prior)))
    beta = inv @ (xc.T @ yc + lam @ prior)
    resid = yc - xc @ beta
    s2 = shrink_var(float(resid @ resid) / max(n, 1), n, prior_resid_var, n0)
    return beta, s2 * np.diag(inv), s2


def risk_gamma(wealth: float | None) -> float:
    """Relative risk aversion for a portfolio worth `wealth`: clip(2 + log10(W / $1k), 1.5, 5.5).

    $1k -> 2 (growth), $10k -> 3, $100k -> 4 (the textbook moderate value), $1M -> 5. A small portfolio is a small part
    of its owner's total wealth (savings plus future earnings), so the same percentage loss costs less utility and more
    risk is rational (decreasing relative risk aversion over the portfolio). Unknown / empty wealth: GAMMA."""
    try:
        w = float(wealth or 0.0)
    except (TypeError, ValueError):
        return GAMMA
    if not math.isfinite(w) or w <= 0:
        return GAMMA
    return round(min(max(2.0 + math.log10(w / GAMMA_ANCHOR_USD), GAMMA_MIN), GAMMA_MAX), 3)


def risk_style(gamma: float) -> str:
    """'growth' | 'balanced' | 'protect' for a risk_gamma value."""
    return "growth" if gamma < 2.75 else "balanced" if gamma < 4.25 else "protect"


def kelly_scale(gamma: float) -> tuple[float, float]:
    """(Kelly fraction, stake cap as a share of the portfolio) for a CRRA(gamma) investor: fraction 1/gamma (the
    growth-optimal bet scaled by risk aversion), cap 8% / gamma (2% at gamma 4, 4% at gamma 2)."""
    g = max(float(gamma), 1.0)
    return 1.0 / g, 0.08 / g


def hedge_theta(wealth: float, price: float, q: float, dollar_move: float, gamma: float | None = None) -> float:
    """Cost-aware hedge ratio (quant/03 section 4.2): theta* = 1 - W (c' - q) / (gamma q (1-q) V|Delta|) in [0, 1].

    wealth W, price c' paid per share incl. spread and fees, q = calibrated probability of the bad outcome,
    dollar_move = V|Delta| (what the bad outcome costs relative to the good one). gamma None = risk_gamma(wealth)."""
    gamma = risk_gamma(wealth) if gamma is None else gamma
    move = abs(dollar_move)
    if move <= 0 or wealth <= 0 or gamma <= 0:
        return 0.0
    q = min(max(q, 1e-4), 1.0 - 1e-4)
    theta = 1.0 - wealth * (price - q) / (gamma * q * (1.0 - q) * move)
    return float(min(max(theta, 0.0), 1.0))


def crra_ce(values: np.ndarray, weights: np.ndarray, gamma: float = GAMMA) -> float:
    """Certainty equivalent of terminal wealth under CRRA(gamma), probability weights."""
    w = np.asarray(weights, dtype=float)
    v = np.maximum(np.asarray(values, dtype=float), 1e-6)
    w = w / max(w.sum(), 1e-300)
    if abs(gamma - 1.0) < 1e-9:
        return float(np.exp(w @ np.log(v)))
    scale = float(v.max())  # scale-free: avoids under/overflow of W^(1-gamma)
    return float(scale * (w @ (v / scale) ** (1.0 - gamma)) ** (1.0 / (1.0 - gamma)))


def certainty_equivalent(out: dict, gamma: float = GAMMA) -> float | None:
    """The engine's certainty equivalent, else one from its 40-bin histogram (bin midpoints)."""
    ce = _num(out.get("certainty_equivalent"))
    if ce is not None:
        return ce
    hist = out.get("histogram") or []
    if not hist:
        return None
    mids = np.array([0.5 * (float(b[0]) + float(b[1])) for b in hist])
    counts = np.array([float(b[2]) for b in hist])
    if counts.sum() <= 0:
        return None
    return crra_ce(mids, counts, gamma)


def engine_kwargs(engine: Any, gamma: float = GAMMA) -> dict[str, float]:
    """{"gamma": gamma} when the engine's run() accepts it (the certainty-equivalent output), else {}."""
    try:
        params = inspect.signature(engine.run).parameters
    except (TypeError, ValueError, AttributeError):
        return {}
    return {"gamma": gamma} if "gamma" in params else {}


# ===================================================================== classes


def quant_class(prof: Any) -> str:
    """equity_single | etf_equity | bond | commodity | fx | crypto_major | crypto_alt | cash (no vol)."""
    cls, sector = prof.asset_class, prof.sector or ""
    und = (prof.underlying or prof.symbol or "").upper()
    if cls in ("cash", "stablecoin") or sector in ("stablecoin", "cash"):
        return CASH
    if und in CRYPTO_MAJORS or sector == "crypto_major":
        return "crypto_major"
    if cls == "crypto":
        return "crypto_alt"
    if sector.startswith("bonds"):
        return "bond"
    if sector in ("gold", "silver", "oil") and cls == "etf":
        return "commodity"
    if prof.symbol in FX_SYMBOLS or sector == "fx":
        return "fx"
    if cls == "etf":
        return "etf_equity"
    return "equity_single"


# ===================================================================== store


@dataclass(frozen=True)
class AssetRisk:
    """One holding's live estimates (weekly units unless named annual)."""

    cls: str
    n_weeks: int
    next_var: float | None  # GJR-GARCH one-week-ahead variance (own series), None without one
    long_run_var: float | None  # shrunk long-run weekly variance
    persistence: float | None
    betas: np.ndarray | None  # one per pack factor
    beta_var: np.ndarray | None
    resid_var_annual: float | None
    source: str  # "own" (own price history) | "prior" (class priors only)
    at: float = 0.0
    rms: float | None = None  # trailing 52-week RMS weekly return (scales VIX for this asset)


@dataclass
class FactorState:
    returns: dict[str, dict[int, float]]
    next_var: dict[str, float]  # weekly
    vix: float | None  # annual vol (VIX / 100)
    at: float
    rms: dict[str, float] | None = None  # trailing 52-week RMS weekly return per factor


class QuantStore:
    """In-memory estimates; filled from the price cache and background fetches, read synchronously by requests."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.assets: dict[str, AssetRisk] = {}  # "SYMBOL|price_key"
        self.by_symbol: dict[str, AssetRisk] = {}
        self.factors: FactorState | None = None
        self._factor_task: asyncio.Task | None = None
        self._pending: set[str] = set()
        self._bg: set[asyncio.Task] = set()

    def _spawn(self, coro) -> None:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    # -------------------------------------------------- data access (cache first, network only in background)
    @staticmethod
    def _spec():
        from app.services.portfolio_history import RANGES

        return RANGES[SERIES_RANGE]

    async def _cached_series(self, price_key: str) -> list[tuple[int, float]] | None:
        from app.core.cache import get_cache

        try:
            hit = await get_cache().get(f"phist:{self._spec().market_interval}:{price_key}")
        except Exception:  # noqa: BLE001
            return None
        if isinstance(hit, dict) and hit.get("pts"):
            return [(int(t), float(p)) for t, p in hit["pts"]]
        return None

    async def _fetch_series(self, container: Any, price_key: str) -> list[tuple[int, float]]:
        history = getattr(container, "portfolio_history", None)
        fetch = getattr(history, "_series", None)
        if fetch is None:
            return []
        try:
            return list(await fetch(price_key, self._spec()))
        except Exception:
            log.info("quant: series %s unavailable", price_key, exc_info=True)
            return []

    async def series(self, container: Any, price_key: str, wait: bool) -> list[tuple[int, float]] | None:
        """Cached series now; a miss starts a background fetch (or awaits it when `wait`)."""
        hit = await self._cached_series(price_key)
        if hit is not None:
            return hit
        if wait:
            return await self._fetch_series(container, price_key)
        if price_key not in self._pending:
            self._pending.add(price_key)

            async def bg() -> None:
                try:
                    await self._fetch_series(container, price_key)
                finally:
                    self._pending.discard(price_key)

            self._spawn(bg())
        return None

    # -------------------------------------------------- factors
    def ensure_factors(self, container: Any, pack: Pack) -> None:
        """Refresh the factor state in the background when it is missing or older than FACTOR_TTL_S."""
        if getattr(container, "portfolio_history", None) is None:
            return
        stale = self.factors is None or time.time() - self.factors.at > FACTOR_TTL_S
        if stale and (self._factor_task is None or self._factor_task.done()):
            try:
                self._factor_task = asyncio.get_running_loop().create_task(self.refresh_factors(container, pack))
            except RuntimeError:
                pass

    async def refresh_factors(self, container: Any, pack: Pack, wait: bool = True) -> FactorState:
        rets: dict[str, dict[int, float]] = {}
        nxt: dict[str, float] = {}
        rms: dict[str, float] = {}
        series = await asyncio.gather(*(self.series(container, pack.proxy_key(f), wait) for f in pack.factors))
        for f, s in zip(pack.factors, series):
            r = weekly_returns(s or [])
            if not r:
                continue
            rets[f] = r
            rms[f] = trailing_rms(r)
            g = pack.factor_garch(f)
            if g is not None and len(r) >= MIN_WEEKS_GARCH:
                x = np.array(list(r.values()))
                nxt[f] = gjr_garch_next(x - x.mean(), g["alpha"], g["gamma"], g["beta"],
                                        g["long_run_vol"] ** 2 / WEEKS_PER_YEAR)
        vix = await self._vix(container, wait)
        self.factors = FactorState(rets, nxt, vix, time.time(), rms)
        return self.factors

    async def _vix(self, container: Any, wait: bool) -> float | None:
        s = await self.series(container, VIX_KEY, wait)
        now = time.time()
        if s:
            t, v = max(s)
            if now - t < VIX_MAX_AGE_S and v > 0:
                return v / 100.0
        if not wait or getattr(container, "portfolio_history", None) is None:
            return None
        with contextlib.suppress(Exception):  # Cboe's own history CSV: DATE,OPEN,HIGH,LOW,CLOSE
            from app.core.http import get_client

            r = await get_client("history").get(CBOE_VIX_CSV, timeout=8.0)
            if r.status_code == 200:
                last = [x for x in r.text.strip().splitlines() if x and x[0].isdigit()][-1].split(",")
                v = float(last[-1])
                return v / 100.0 if v > 0 else None
        return None

    # -------------------------------------------------- holdings
    def prior_risk(self, prof: Any, pack: Pack) -> AssetRisk:
        cls = quant_class(prof)
        if cls == CASH:
            return AssetRisk(cls, 0, None, None, None, np.zeros(pack.k), np.zeros(pack.k), 0.0, "prior")
        b0, resid = self._prior_betas(prof, cls, pack)
        var_f = np.diag(pack.factor_cov) / WEEKS_PER_YEAR if pack.factor_cov is not None else np.ones(pack.k) * 1e-3
        # prior uncertainty: what a regression on max(n0, 52) weeks would leave (n0 = 0 would mean "unknown")
        n0 = max(pack.beta_prior_weeks, DEFAULT_BETA_PRIOR_WEEKS)
        bvar = None if b0 is None else (resid**2 / WEEKS_PER_YEAR) / (n0 * np.maximum(var_f, 1e-12))
        g = pack.class_garch(cls)
        lr = g["long_run_vol"] ** 2 / WEEKS_PER_YEAR if g else None
        return AssetRisk(cls, 0, None, lr, persistence(g["alpha"], g["gamma"], g["beta"]) if g else None, b0, bvar,
                         resid**2, "prior")

    @staticmethod
    def _prior_betas(prof: Any, cls: str, pack: Pack) -> tuple[np.ndarray | None, float]:
        und = (prof.underlying or prof.symbol or "").upper()
        if und in pack.factors:  # the holding is a factor (SPY, BTC) or wraps one (WBTC, JITOSOL, IBIT)
            b = np.zeros(pack.k)
            b[pack.factors.index(und)] = 1.0
            return b, DIRECT_RESID_VOL
        b0 = pack.class_beta_prior(cls)
        if b0 is not None and cls == "equity_single" and prof.known and prof.beta > 0:
            b0 = b0 * prof.beta  # today's hand-set market beta scales the class prior
        return b0, pack.class_resid_vol(cls)

    def estimate(self, prof: Any, series: list[tuple[int, float]] | None, pack: Pack) -> AssetRisk:
        prior = self.prior_risk(prof, pack)
        if prior.cls == CASH or not series:
            return prior
        r = weekly_returns(series)
        n = len(r)
        if n < MIN_WEEKS_BETA:
            return prior
        x = np.array(list(r.values()))
        xc = x - x.mean()
        next_var = lr = pers = None
        g = pack.class_garch(prior.cls)
        if g is not None and n >= MIN_WEEKS_GARCH:
            lr = shrink_var(float(xc @ xc) / n, n, g["long_run_vol"] ** 2 / WEEKS_PER_YEAR, pack.var_prior_weeks)
            pers = persistence(g["alpha"], g["gamma"], g["beta"])
            next_var = gjr_garch_next(xc, g["alpha"], g["gamma"], g["beta"], lr)
        betas, bvar, resid_annual = prior.betas, prior.beta_var, prior.resid_var_annual
        fs = self.factors
        if prior.betas is not None and fs is not None and pack.factor_cov is not None:
            direct = (prof.underlying or prof.symbol or "").upper()
            allowed = [pack.factors.index(direct)] if direct in pack.factors else pack.class_factors(prior.cls)
            cols = [i for i in allowed if pack.factors[i] in fs.returns]
            weeks = [w for w in r if all(w in fs.returns[pack.factors[i]] for i in cols)]
            if cols and len(weeks) >= max(MIN_WEEKS_BETA, 4 * len(cols)):
                y = np.array([r[w] for w in weeks])
                xm = np.array([[fs.returns[pack.factors[i]][w] for i in cols] for w in weeks])
                # factors without a series keep their prior beta and prior uncertainty
                var_f = np.diag(pack.factor_cov)[cols] / WEEKS_PER_YEAR
                b, bv, s2 = ridge_betas(y, xm, prior.betas[cols], pack.beta_prior_weeks, var_f,
                                        (prior.resid_var_annual or 0.0) / WEEKS_PER_YEAR)
                betas = prior.betas.copy()
                bvar = prior.beta_var.copy() if prior.beta_var is not None else np.zeros(pack.k)
                betas[cols], bvar[cols] = b, bv
                resid_annual = s2 * WEEKS_PER_YEAR
        return AssetRisk(prior.cls, n, next_var, lr if lr is not None else prior.long_run_var,
                         pers if pers is not None else prior.persistence, betas, bvar, resid_annual, "own",
                         time.time(), trailing_rms(r))

    async def prepare(self, container: Any, session: str, holdings: list[Any], profiles: dict[str, Any],
                      wait: bool = False) -> dict[str, AssetRisk]:
        """Per-holding estimates from cached prices. Cache misses are fetched in the background (or awaited when
        `wait`, used by warm-ups); until then the holding uses its class priors."""
        pack = get_pack()
        if pack is None:
            return {}
        if wait and self.factors is None:
            await self.refresh_factors(container, pack, wait=True)
        else:
            self.ensure_factors(container, pack)
        keys: dict[str, str | None] = {}
        get_keys = getattr(getattr(container, "portfolio", None), "price_keys", None)
        if get_keys is not None:
            with contextlib.suppress(Exception):
                keys = await get_keys(session) or {}
        out: dict[str, AssetRisk] = {}
        for h in holdings:
            prof = profiles[h.id]
            key = keys.get(h.id)
            if quant_class(prof) == CASH or not key or str(key).startswith(("usd:", "mkt:")):
                out[h.id] = self.prior_risk(prof, pack)
                continue
            sk = f"{prof.symbol}|{key}"
            hit = self.assets.get(sk)
            if hit is not None and time.time() - hit.at < ASSET_TTL_S:
                out[h.id] = hit
                continue
            series = await self.series(container, key, wait)
            if series is None:
                out[h.id] = hit or self.prior_risk(prof, pack)
                continue
            est = self.estimate(prof, series, pack)
            if est.source == "own" and (self.factors is not None or not pack.factors):
                self.assets[sk] = est
                self.by_symbol[prof.symbol] = est
            out[h.id] = est
        return out

    def risk_for(self, prof: Any, pack: Pack) -> AssetRisk:
        hit = self.by_symbol.get(prof.symbol)
        return hit if hit is not None else self.prior_risk(prof, pack)


_store = QuantStore()


def store() -> QuantStore:
    return _store


# ===================================================================== covariance (M1 + M2)


def horizon_weeks(horizon_days: float) -> float:
    return max(float(horizon_days), 1.0) / 7.0


def vix_scale(rms: float | None, fs: FactorState | None) -> float | None:
    """s = an asset's trailing RMS weekly return / the S&P factor's; None without both or without a VIX level."""
    if fs is None or fs.vix is None or not rms or not fs.rms or not fs.rms.get(VIX_FACTOR):
        return None
    return rms / fs.rms[VIX_FACTOR]


def blended(vol: float, cls: str, rms: float | None, pack: Pack, fs: FactorState | None) -> float:
    """GARCH vol blended with VIX x s for the classes the pack's blend applies to; unchanged otherwise."""
    vb = pack.vix_blend(cls)
    sc = vix_scale(rms, fs) if vb is not None else None
    if vb is None or sc is None or vol <= 0:
        return vol
    return vix_blend_vol(vol, fs.vix * sc, *vb)  # type: ignore[union-attr]


def factor_horizon_vols(pack: Pack, horizon_days: float, fs: FactorState | None = None) -> np.ndarray:
    """Annual factor vols averaged over the horizon: GARCH now -> long run; equity factors blended with VIX."""
    fs = fs if fs is not None else store().factors
    cov = pack.factor_cov
    base = np.sqrt(np.diag(cov)) if cov is not None else np.full(pack.k, 0.2)
    h = horizon_weeks(horizon_days)
    out = base.copy()
    for i, f in enumerate(pack.factors):
        g = pack.factor_garch(f)
        if g is None:
            continue
        lr = g["long_run_vol"] ** 2 / WEEKS_PER_YEAR
        nxt = fs.next_var.get(f, lr) if fs is not None else lr
        out[i] = math.sqrt(max(term_variance(nxt, lr, persistence(g["alpha"], g["gamma"], g["beta"]), h), 0.0)
                           * WEEKS_PER_YEAR)
        if f in EQUITY_FACTORS and fs is not None and fs.rms:
            out[i] = blended(out[i], "etf_equity", fs.rms.get(f), pack, fs)
    return out


@dataclass
class CovParts:
    corr: np.ndarray
    vol: np.ndarray
    shrink: float
    sources: list[str]  # per asset: "garch" | "factor" | "prior"
    vol_now: np.ndarray  # annual, one week ahead (for display)
    vol_long_run: np.ndarray


def covariance_parts(profiles: list[Any], risks: list[AssetRisk | None], horizon_days: float,
                     legacy_corr: np.ndarray, legacy_vol: np.ndarray, legacy_shrink: float,
                     pack: Pack | None = None) -> CovParts:
    """(corr, vol, shrink) for the simulator; whatever the pack cannot provide comes from the legacy model."""
    pack = pack if pack is not None else get_pack()
    n = len(profiles)
    corr, vol, shrink = legacy_corr.copy(), legacy_vol.astype(float).copy(), legacy_shrink
    sources = ["prior"] * n
    vol_now, vol_lr = vol.copy(), vol.copy()
    if pack is None or n == 0:
        return CovParts(corr, vol, shrink, sources, vol_now, vol_lr)
    st = store()
    risks = [r if r is not None else st.risk_for(p, pack) for p, r in zip(profiles, risks)]
    fs = st.factors
    sigma = None
    if pack.factor_cov is not None and all(r.betas is not None for r in risks):
        fvol = factor_horizon_vols(pack, horizon_days, fs)
        f_h = pack.factor_corr() * np.outer(fvol, fvol)
        b = np.vstack([r.betas for r in risks])
        d = np.array([0.0 if r.cls == CASH else (r.resid_var_annual or 0.0) for r in risks])
        sigma = b @ f_h @ b.T + np.diag(d)
        sd = np.sqrt(np.clip(np.diag(sigma), 0.0, None))
        with np.errstate(divide="ignore", invalid="ignore"):
            c = sigma / np.outer(sd, sd)
        c[~np.isfinite(c)] = 0.0
        np.fill_diagonal(c, 1.0)
        for i in range(n):  # identical underlyings move together (same rule as the legacy model)
            for j in range(i + 1, n):
                if profiles[i].underlying == profiles[j].underlying and sd[i] > 0 and sd[j] > 0:
                    c[i, j] = c[j, i] = max(c[i, j], 0.99)
        corr, shrink = c, 0.0
        for i, (p, r) in enumerate(zip(profiles, risks)):
            if r.cls != CASH and not p.known:
                vol[i] = vol_now[i] = vol_lr[i] = sd[i]
                sources[i] = "factor"
    h = horizon_weeks(horizon_days)
    for i, r in enumerate(risks):
        if r.cls == CASH or r.next_var is None or r.long_run_var is None or r.persistence is None:
            continue
        garch_h = math.sqrt(max(term_variance(r.next_var, r.long_run_var, r.persistence, h), 0.0) * WEEKS_PER_YEAR)
        vol[i] = blended(garch_h, r.cls, r.rms, pack, fs)
        vol_now[i] = blended(math.sqrt(r.next_var * WEEKS_PER_YEAR), r.cls, r.rms, pack, fs)
        vol_lr[i] = math.sqrt(r.long_run_var * WEEKS_PER_YEAR)
        sources[i] = "garch"
    return CovParts(corr, vol, shrink, sources, vol_now, vol_lr)


def t_df(horizon_days: float, default: float) -> float:
    pack = get_pack()
    v = pack.t_df(horizon_days) if pack is not None else None
    return float(v) if v is not None else default


# ===================================================================== event impact (M6)


@dataclass(frozen=True)
class FactorRoute:
    delta: float
    se: float
    n_markets: int


def factor_route(factor_id: str | None, polarity: int, prof: Any, pack: Pack | None = None) -> FactorRoute | None:
    """Data-fitted impact: Delta = polarity x sum_f beta_f shock_f, SE^2 = sum b^2 se^2 + sum shock^2 var(b)."""
    pack = pack if pack is not None else get_pack()
    if pack is None or not factor_id or polarity == 0:
        return None
    sh = pack.event_shock(factor_id)
    if sh is None:
        return None
    shock, se, n_mk = sh
    r = store().risk_for(prof, pack)
    if r.cls == CASH or r.betas is None:
        return None
    bvar = r.beta_var if r.beta_var is not None else np.zeros(pack.k)
    delta = float(polarity) * float(r.betas @ shock)
    var = float((r.betas**2) @ (se**2) + (shock**2) @ bvar)
    return FactorRoute(delta, math.sqrt(max(var, 1e-12)), n_mk)


# ===================================================================== Tier B: odds and event dynamics (M4, M5)


def calibrate(p: float, category: str | None, days_to_close: float | None, bid: float | None = None,
              ask: float | None = None, pack: Pack | None = None) -> float | None:
    """Fitted recalibration logit q = a + b logit p for the market's category|horizon cell, or None when that cell
    stayed identity (it did not beat the raw price on held-out markets). Never leaves the executable [bid, ask]."""
    pack = pack if pack is not None else get_pack()
    cell = pack.calibration_cell(category, days_to_close) if pack is not None else None
    if cell is None:
        return None
    a, b = cell
    pc = min(max(float(p), 0.005), 0.995)
    q = 1.0 / (1.0 + math.exp(-(a + b * math.log(pc / (1.0 - pc)))))
    if bid is not None and ask is not None and 0.0 <= bid <= ask <= 1.0:
        q = min(max(q, bid), ask)
    return q


def info_arrival_c(category: str | None, pack: Pack | None = None) -> float:
    """Information-arrival exponent c for the category (1.0 = today's linear rule)."""
    pack = pack if pack is not None else get_pack()
    return pack.info_arrival_c(category) if pack is not None else 1.0


def arrival_fraction(t_years: float, years_to_resolution: float, c: float = 1.0) -> float:
    """Share of an event's uncertainty resolved by the horizon: F = 1 - (1 - min(T/tau, 1))^c (c = 1: T/tau)."""
    frac = min(1.0, t_years / max(years_to_resolution, 1e-6))
    if c == 1.0:
        return frac
    return 1.0 - (1.0 - frac) ** c


def event_corr_loading(category: str | None, pack: Pack | None = None) -> float | None:
    pack = pack if pack is not None else get_pack()
    return pack.event_corr_loading(category) if pack is not None else None
