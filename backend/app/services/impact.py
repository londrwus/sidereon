"""Event -> per-holding impact Delta (methodology section 3).

Delta = R_yes - R_no. Because the market price p already embeds the event, the surprise move on resolution is
    impact_yes = (1 - p) * Delta        impact_no = -p * Delta        (p * impact_yes + (1-p) * impact_no = 0)

Estimators, combined precision-weighted on the return scale:
  (A) factor route   factor prior (data/factors.yaml) x polarity from the question wording, ETF look-through
  (P) price level    for "BTC above $X" style markets the gap is mechanical: with X = log return ~ N(-s^2/2, s^2),
                     s = vol * sqrt(T) and P(YES) = p, Delta = E[e^X | top p] - E[e^X | bottom 1-p]
                       = Phi(a + s)/Phi(a) - (1 - Phi(a + s))/(1 - Phi(a)),  a = Phi^-1(p)
                     other holdings get link * Delta_underlying * vol_i / vol_underlying (a regression beta)
  (F) fitted factor route   Delta = polarity x sum_f beta_f shock_f: shocks fitted on resolved markets per factors.yaml
                     factor (model pack event_factor_shocks), betas the holding's live shrunk betas (services/quant.py);
                     blended into (A) by precision, so it dominates when the data are strong and the prior when not
  (D) LLM            optional, batched, cached 6 h: sign + magnitude + confidence; trusted for sign more than size
Blend (same sign): precision-weighted on log |Delta| (relative errors), so neither the smaller nor the larger estimate
wins by construction; opposite signs fall back to the more confident reading, shrunk.
Clamp: |Delta| <= min(0.6, 3 * vol_i * sqrt(window)), window = days to resolution in [30, 365] (mechanical: 0.9).
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import logging
import math
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from statistics import NormalDist
from typing import Any

from app.core.cache import cached, get_cache
from app.domain.models import Market
from app.services import quant
from app.services.matching import (
    FactorGraph,
    MarketMatch,
    TickerProfile,
    _optional,
    get_factor_graph,
)

log = logging.getLogger(__name__)

_N = NormalDist()
LLM_TTL = 6 * 3600
LLM_BATCH = 6
LLM_MAX_BATCHES = 16
LLM_CONCURRENCY = 6
LLM_TOKENS_BASE, LLM_TOKENS_PER_ITEM = 200, 95  # one item is ~60-75 output tokens; truncation loses the whole batch
LLM_TIMEOUT = 9.0
LLM_RETRY_S = 300.0  # a pair whose batch failed is not retried (or waited on) for 5 minutes
LOG_SD_PRIOR = 0.75  # relative error of a factor prior (about x2 either way)
LOG_SD_LLM = 0.6  # relative error of an LLM magnitude at confidence 1 (scaled by 1/sqrt(confidence))
DATA_MIN_Z = 2.0  # a fitted shock moves the estimate only when it is at least 2 standard errors from zero
DATA_MODEL_REL = 0.5  # model error of the fitted route on top of its sampling error (quant/01 6.5: >= 50% of |Delta|)
CONTESTED = 0.25  # a significant fitted shock of the opposite sign shrinks the prior, at most to this share
DATA_CONF = 0.85  # confidence the estimate approaches as the fitted route takes the weight
MENTIONED_SE_MULT = 2.0  # the fitted route has no single-name term: weaker for a company the question names
_background: set[asyncio.Task] = set()


@dataclass(frozen=True)
class DeltaEstimate:
    delta: float
    confidence: float
    factor: str | None
    rationale: str
    source: str  # factor | price_level | lexicon | llm | blend | none
    mechanical: bool = False
    polarity_conf: float = 0.0
    data_weight: float = 0.0  # share of the Delta set by the fitted factor route (0 = priors only)


def years_to(m: Market, floor_days: float = 7.0, cap_days: float = 365.0) -> float:
    if m.end_date is None:
        days = 90.0
    else:
        end = m.end_date if m.end_date.tzinfo else m.end_date.replace(tzinfo=UTC)
        days = (end - datetime.now(UTC)).total_seconds() / 86400.0
    return min(max(days, floor_days), cap_days) / 365.0


def price_level_gap(p: float, s: float) -> float:
    """YES-minus-NO conditional mean return of a lognormal asset, YES = ends in the top-p tail."""
    p = min(max(p, 0.005), 0.995)
    s = max(s, 1e-4)
    a = _N.inv_cdf(p)
    up = _N.cdf(a + s) / _N.cdf(a)
    down = (1.0 - _N.cdf(a + s)) / (1.0 - _N.cdf(a))
    return up - down


def combine_factor_route(prior: float, mean: float, se: float) -> tuple[float, float]:
    """(Delta, weight of the fitted route): precision blend of the factor prior and the fitted route.

    The route counts only when significant (|mean| >= DATA_MIN_Z se); its total error adds model error
    DATA_MODEL_REL |mean|. Same sign: blend on log |Delta| (constant relative errors, like the LLM blend), prior sd
    LOG_SD_PRIOR. Opposite sign: the route never flips the prior's economic sign (the LLM view keeps sign sanity);
    it shrinks the prior by its precision share, to at most CONTESTED of it. No prior sign: the route alone."""
    se = max(se, 1e-9)
    if abs(mean) < DATA_MIN_Z * se:
        return prior, 0.0
    if abs(prior) < 1e-12:
        return mean, 1.0
    se_tot = math.hypot(se, DATA_MODEL_REL * mean)
    if math.copysign(1, mean) == math.copysign(1, prior):
        w_a = 1.0 / LOG_SD_PRIOR**2
        w_d = (abs(mean) / se_tot) ** 2
        log_mag = (w_a * math.log(abs(prior)) + w_d * math.log(abs(mean))) / (w_a + w_d)
        return math.copysign(math.exp(log_mag), prior), w_d / (w_a + w_d)
    w_a = 1.0 / (LOG_SD_PRIOR * abs(prior)) ** 2
    w_d = 1.0 / se_tot**2
    w = w_d / (w_a + w_d)
    return prior * max(1.0 - w, CONTESTED), w


def clamp_delta(delta: float, prof: TickerProfile, market: Market, mechanical: bool = False) -> float:
    if mechanical:
        cap = 0.9
    else:
        window = years_to(market, floor_days=30.0)
        cap = min(0.6, 3.0 * max(prof.vol, 0.006) * math.sqrt(window))
    return max(-cap, min(cap, delta))


class PriorModel:
    """Estimators (A) and (P): no I/O, deterministic."""

    def __init__(self, graph: FactorGraph) -> None:
        self.g = graph

    def estimate(self, market: Market, prof: TickerProfile, match: MarketMatch | None) -> DeltaEstimate:
        factor_id = match.factor if match else None
        if factor_id is None:
            hits = self.g.detect(market)
            signed = [h for h in hits if h.polarity != 0 and (self.g.factors[h.factor].kind == "price_level"
                                                              or abs(self.g.sensitivity(h.factor, prof)) > 1e-9)]
            top = signed[0] if signed else (hits[0] if hits else None)
            factor_id = top.factor if top else None
            pol, pconf, fconf = (top.polarity, top.polarity_conf, top.confidence) if top else (0, 0.0, 0.0)
        else:
            pol, pconf, fconf = match.polarity, match.polarity_conf, match.factor_conf
        mentioned = self.g.mentions(prof, market.question)
        if factor_id is None:
            return self._lexicon(market, prof, mentioned)
        f = self.g.factors[factor_id]
        price_like = f.kind == "price_level" or (f.kind == "company" and self._price_like(market))
        if price_like and f.underlying:
            return self._price_level(market, prof, factor_id, pol, pconf)
        scale = self.g.scale(factor_id, market.question)
        sens = self.g.sensitivity(factor_id, prof, mentioned) * scale
        route = self._fitted(factor_id, f.kind, pol, prof, mentioned, scale)
        raw, w = sens * pol, 0.0
        if route is not None and pol != 0:
            raw, w = combine_factor_route(raw, route.delta, route.se)
        if pol == 0 or abs(raw) < 1e-9:
            return DeltaEstimate(0.0, 0.0, factor_id, f"Direction unclear for {f.label.lower()}.", "none")
        delta = clamp_delta(raw, prof, market)
        conf = fconf * (0.5 + 0.5 * pconf) * (0.9 if prof.known else 0.7)
        conf += w * max(DATA_CONF - conf, 0.0)
        move = "gains" if delta > 0 else "loses"
        rationale = f"{prof.name} {move} if YES: {f.mechanism(pol)}."  # the factor id travels separately
        if w >= 0.5 and route is not None and route.n_markets > 0:
            rationale += f" Size checked against {route.n_markets} past markets."
        return DeltaEstimate(delta, round(conf, 3), factor_id, rationale, "factor", False, pconf, round(w, 3))

    @staticmethod
    def _fitted(factor_id: str, kind: str, pol: int, prof: TickerProfile, mentioned: bool,
                scale: float) -> quant.FactorRoute | None:
        """Estimator (F) for macro factors (company factors are idiosyncratic: no fitted market-wide shock)."""
        if kind == "company" or pol == 0:
            return None
        try:
            r = quant.factor_route(factor_id, pol, prof)
        except Exception:
            log.debug("fitted impact route failed", exc_info=True)
            return None
        if r is None:
            return None
        se = r.se * (MENTIONED_SE_MULT if mentioned else 1.0)
        return quant.FactorRoute(r.delta * scale, se * abs(scale), r.n_markets)

    def _price_like(self, market: Market) -> bool:
        from app.services.matching import _PRICE_EXCLUDE, _PRICE_PATTERN

        return bool(_PRICE_PATTERN.search(market.question)) and not _PRICE_EXCLUDE.search(market.question)

    def _price_level(self, market: Market, prof: TickerProfile, factor_id: str, pol: int, pconf: float) -> DeltaEstimate:
        f = self.g.factors[factor_id]
        und = self.g.profile_for_symbol(f.underlying or "")
        t = years_to(market)
        s = max(und.vol, 0.05) * math.sqrt(t)
        p = market.prob_yes
        # The market's YES side is "above" (pol=+1) or "below" (pol=-1); the gap is relative to YES.
        p_up = p if pol >= 0 else 1.0 - p
        gap_up = price_level_gap(p_up, s)  # (above) minus (below)
        delta_und = gap_up if pol >= 0 else -gap_up
        if prof.underlying == und.symbol or prof.symbol == und.symbol:
            link, why = 1.0, f"a direct bet on {und.name}'s price"
        elif f.kind == "company":
            base = self.g.sensitivity(factor_id, und) or 1.0
            link = self.g.sensitivity(factor_id, prof) / base
            why = f"{prof.name} moves partly with {und.name}"
        else:
            spill = {k: float(v) for k, v in (f.raw.get("spill") or {}).items()}
            rho = 0.0
            for key in (prof.sector or "", prof.asset_class, "crypto" if prof.crypto_beta > 0 else ""):
                if key and key in spill:
                    rho = spill[key]
                    break
            link = rho * (prof.vol / max(und.vol, 1e-6)) if prof.asset_class not in ("stablecoin", "cash") else 0.0
            why = f"{prof.name} tends to move with {und.name} (correlation ~{rho:.2f})"
        delta = clamp_delta(delta_und * link, prof, market, mechanical=True)
        if abs(delta) < 1e-9:
            return DeltaEstimate(0.0, 0.0, factor_id, "No price link.", "none", True)
        side = "rises above" if pol >= 0 else "falls below"
        rationale = (f"Price-level market: YES means {und.name} {side} the strike; {why}. "
                     f"Conditional gap from {und.name}'s ~{und.vol:.0%} annual volatility.")
        conf = 0.8 * (0.5 + 0.5 * pconf)
        return DeltaEstimate(delta, round(conf, 3), factor_id, rationale, "price_level", True, pconf)

    def _lexicon(self, market: Market, prof: TickerProfile, mentioned: bool) -> DeltaEstimate:
        if not mentioned:
            return DeltaEstimate(0.0, 0.0, None, "No identified link.", "none")
        low = market.question.lower()
        pos = len(self.g.pos_re.findall(low)) if self.g.pos_re else 0
        neg = len(self.g.neg_re.findall(low)) if self.g.neg_re else 0
        if pos == neg:
            return DeltaEstimate(0.0, 0.0, None, f"Mentions {prof.name}; direction unclear.", "none")
        sign = 1 if pos > neg else -1
        if any(n.search(low) for n in self.g.negation):
            sign = -sign
        delta = clamp_delta(sign * 0.12 * max(prof.vol, 0.1), prof, market)
        rationale = f"Names {prof.name} directly; the wording reads as {'good' if sign > 0 else 'bad'} news for it."
        return DeltaEstimate(delta, 0.35, None, rationale, "lexicon", False, 0.5)


_LLM_SYSTEM = (
    "You are a cautious equity and crypto strategist. For each item, judge how the holding's price would react if "
    "the prediction-market event resolves YES compared with NO. First decide the direction of the holding's move on "
    "YES (\"up\", \"down\" or \"none\" when there is no plausible economic link), then the size of the YES-minus-NO "
    "gap in percentage points over the event window. Be realistic: most macro events move a single stock 0.5-10%; "
    "only existential events exceed 25%. Return ONLY a JSON object {\"items\": [...]} with one entry per item: "
    '{"i": int, "if_yes": "up"|"down"|"none", "magnitude_pct": number >= 0, "confidence": number 0..1, '
    '"mechanism": "<= 15 words, consistent with if_yes"}.'
)


class ViewStore:
    """LLM impact views persisted in SQLite (meta table, one JSON blob) so a restart serves the same numbers.

    Once a (market, holding) view exists it is reused for LLM_TTL; the LLM is never asked twice in that window."""

    KEY = "impact:llm:store:v3"

    def __init__(self, container: Any) -> None:
        self.c = container
        self._rows: dict[str, tuple[dict, float]] | None = None
        self._dirty = False
        self._lock = asyncio.Lock()

    def _db(self):
        path = getattr(getattr(self.c, "settings", None), "database_path", None)
        if not path:
            return None
        from app.core.db import init_db

        return init_db(path)

    async def _load(self) -> dict[str, tuple[dict, float]]:
        if self._rows is not None:
            return self._rows
        rows: dict[str, tuple[dict, float]] = {}
        db = self._db()
        if db is not None:
            try:
                raw = await asyncio.to_thread(db.get_meta, self.KEY)
                now = time.time()
                for k, (rec, ts) in (json.loads(raw) if raw else {}).items():
                    if now - float(ts) < LLM_TTL:
                        rows[k] = (rec, float(ts))
            except Exception:
                log.warning("impact view store unreadable; starting empty", exc_info=True)
        self._rows = rows
        return rows

    async def get(self, key: str) -> dict | None:
        rows = await self._load()
        hit = rows.get(key)
        if hit is None or time.time() - hit[1] >= LLM_TTL:
            return None
        return hit[0]

    async def put(self, key: str, rec: dict) -> None:
        rows = await self._load()
        rows[key] = (rec, time.time())
        self._dirty = True

    async def flush(self) -> None:
        db = self._db()
        if db is None or not self._dirty or self._rows is None:
            return
        async with self._lock:
            now = time.time()
            data = {k: [rec, ts] for k, (rec, ts) in self._rows.items() if now - ts < LLM_TTL}
            self._dirty = False
            try:
                await asyncio.to_thread(db.set_meta, self.KEY, json.dumps(data).encode())
            except Exception:
                log.warning("could not persist impact views", exc_info=True)


class LLMRefiner:
    """Estimator (D): batched Haiku calls, one stored view per (market, ticker) for 6 hours (cache + SQLite)."""

    def __init__(self, container: Any) -> None:
        self.c = container
        self.store = ViewStore(container)
        self._failed: dict[str, float] = {}
        self._sem: asyncio.Semaphore | None = None

    def recently_failed(self, market: Market, prof: TickerProfile) -> bool:
        ts = self._failed.get(self._key(market, prof))
        return ts is not None and time.monotonic() - ts < LLM_RETRY_S

    @staticmethod
    def _key(market: Market, prof: TickerProfile) -> str:
        h = hashlib.sha1(f"{market.id}|{market.question}|{prof.symbol}".encode()).hexdigest()[:16]
        return f"impact:llm:v3:{h}"

    async def lookup(self, items: list[tuple[Market, TickerProfile]]) -> list[dict | None]:
        cache = get_cache()
        out: list[dict | None] = []
        for m, p in items:
            key = self._key(m, p)
            try:
                rec = await cache.get(key)
            except Exception:  # noqa: BLE001
                rec = None
            if rec is None:
                rec = await self.store.get(key)
                if rec is not None:
                    with contextlib.suppress(Exception):
                        await cache.set(key, rec, LLM_TTL)
            out.append(rec)
        return out

    async def fetch(self, items: list[tuple[Market, TickerProfile, DeltaEstimate]]) -> None:
        llm = _optional(self.c, "llm")
        items = [x for x in items if not self.recently_failed(x[0], x[1])]
        if llm is None or not items:
            return
        if self._sem is None:
            self._sem = asyncio.Semaphore(LLM_CONCURRENCY)
        batches = [items[i:i + LLM_BATCH] for i in range(0, len(items), LLM_BATCH)]
        await asyncio.gather(*(self._batch(llm, b) for b in batches[:LLM_MAX_BATCHES]), return_exceptions=True)
        await self.store.flush()

    def _mark_failed(self, batch: list[tuple[Market, TickerProfile, DeltaEstimate]], got: set[int]) -> None:
        now = time.monotonic()
        if len(self._failed) > 5000:
            self._failed = {k: t for k, t in self._failed.items() if now - t < LLM_RETRY_S}
        for i, (m, p, _) in enumerate(batch):
            if i not in got:
                self._failed[self._key(m, p)] = now

    async def _batch(self, llm: Any, batch: list[tuple[Market, TickerProfile, DeltaEstimate]]) -> None:
        payload = [
            {"i": i, "event": m.question, "market_prob_yes": round(m.prob_yes, 3), "holding": p.symbol,
             "holding_name": p.name, "asset_class": p.asset_class, "sector": p.sector}
            for i, (m, p, est) in enumerate(batch)
        ]
        key = "impact:llm:batch:v3:" + hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:20]

        async def call() -> list | None:
            async with self._sem or contextlib.nullcontext():
                res = await llm_json(llm, _LLM_SYSTEM, json.dumps(payload),
                                     LLM_TOKENS_BASE + LLM_TOKENS_PER_ITEM * len(batch))
            if isinstance(res, dict):
                res = ([res] if "i" in res else res.get("items") or res.get("results")
                       or next((v for v in res.values() if isinstance(v, list)), None))
            return res if isinstance(res, list) else None

        try:
            res = await cached(key, LLM_TTL, call)
        except Exception:
            log.warning("LLM impact batch failed", exc_info=True)
            res = None
        got: set[int] = set()
        if not res:
            self._mark_failed(batch, got)
            return
        cache = get_cache()
        for row in res:
            try:
                i = int(row["i"])
                m, p, _ = batch[i]
                got.add(i)
                sign = {"up": 1.0, "down": -1.0}.get(str(row.get("if_yes", "none")).lower(), 0.0)
                rec = {"delta": sign * abs(float(row.get("magnitude_pct", 0.0))) / 100.0,
                       "confidence": float(min(max(row.get("confidence", 0.5), 0.0), 1.0)),
                       "mechanism": str(row.get("mechanism", ""))[:160]}
                key = self._key(m, p)
                if await self.store.get(key) is not None:
                    continue  # first stored view wins: a re-ask must not move the numbers
                await cache.set(key, rec, LLM_TTL)
                await self.store.put(key, rec)
            except (KeyError, TypeError, ValueError, IndexError):
                log.debug("bad LLM impact row %r", row)
        self._mark_failed(batch, got)


async def llm_json(llm: Any, system: str, user: str, max_tokens: int) -> Any:
    """Deterministic decoding (temperature 0) when the client supports it."""
    try:
        params = inspect.signature(llm.complete_json).parameters
    except (TypeError, ValueError):
        params = {}
    if "temperature" in params:
        return await llm.complete_json(system, user, max_tokens=max_tokens, temperature=0.0)
    return await llm.complete_json(system, user, max_tokens=max_tokens)


def blend(prior: DeltaEstimate, llm: dict, prof: TickerProfile, market: Market) -> DeltaEstimate:
    mu_d = max(-0.5, min(0.5, float(llm.get("delta", 0.0))))
    c_d = float(llm.get("confidence", 0.5))
    mech = str(llm.get("mechanism") or "").strip().rstrip(".")
    mu_a = prior.delta
    if abs(mu_d) < 1e-4:
        if c_d >= 0.6 and abs(mu_a) > 0:
            return replace(prior, delta=mu_a * 0.3, confidence=round(prior.confidence * 0.6, 3), source="blend")
        return prior
    if abs(mu_a) < 1e-9:
        delta = clamp_delta(mu_d * 0.7, prof, market)
        why = f"{mech[:1].upper()}{mech[1:]}." if mech else prior.rationale
        return DeltaEstimate(delta, round(0.5 * c_d, 3), prior.factor, why, "llm", False, c_d)
    if math.copysign(1, mu_a) != math.copysign(1, mu_d):
        if prior.polarity_conf < 0.6 and c_d >= 0.6:
            delta = clamp_delta(mu_d * 0.7, prof, market)
            return DeltaEstimate(delta, round(0.55 * c_d, 3), prior.factor,
                                 f"{mech[:1].upper()}{mech[1:]}." if mech else prior.rationale,
                                 "llm", False, c_d)
        return replace(prior, delta=mu_a * 0.25, confidence=0.25, source="blend",
                       rationale=prior.rationale + " Direction is contested, so the estimate is shrunk.")
    # Same sign: combine magnitudes on the log scale with constant relative errors. (Absolute errors proportional to
    # each estimate's own size would hand the smaller one ~all the weight and bias every blend toward zero.)
    w_a = 1.0 / LOG_SD_PRIOR**2
    w_d = max(c_d, 0.2) / LOG_SD_LLM**2
    log_mag = (w_a * math.log(abs(mu_a)) + w_d * math.log(abs(mu_d))) / (w_a + w_d)
    delta = clamp_delta(math.copysign(math.exp(log_mag), mu_a), prof, market)
    conf = min(0.95, max(prior.confidence, 0.5 * prior.confidence + 0.5 * c_d))
    rationale = f"{mech[:1].upper()}{mech[1:]}." if mech else prior.rationale
    return DeltaEstimate(delta, round(conf, 3), prior.factor, rationale, "blend", False, prior.polarity_conf)


class ImpactEstimator:
    """Orchestrates priors and optional LLM refinement for many (market, holding) pairs."""

    def __init__(self, container: Any, graph: FactorGraph | None = None) -> None:
        self.c = container
        self.g = graph or get_factor_graph()
        self.prior = PriorModel(self.g)
        self.llm = LLMRefiner(container)

    def estimate_prior(self, market: Market, prof: TickerProfile, match: MarketMatch | None = None) -> DeltaEstimate:
        return self.prior.estimate(market, prof, match)

    async def missing(self, pairs: list[tuple[Market, TickerProfile, DeltaEstimate]]) -> int:
        """How many non-mechanical pairs still have no LLM view (0 when the LLM is off)."""
        if _optional(self.c, "llm") is None:
            return 0
        todo = [(m, p) for m, p, e in pairs if not e.mechanical]
        return sum(1 for rec in await self.llm.lookup(todo) if rec is None)

    async def refine(self, pairs: list[tuple[Market, TickerProfile, DeltaEstimate]],
                     wait: float = LLM_TIMEOUT) -> list[DeltaEstimate]:
        out, _ = await self.refine_ex(pairs, wait)
        return out

    async def refine_ex(self, pairs: list[tuple[Market, TickerProfile, DeltaEstimate]],
                        wait: float = LLM_TIMEOUT) -> tuple[list[DeltaEstimate], asyncio.Task | None]:
        """Blend cached LLM views into priors. Missing views are fetched in the background; the call waits at most
        `wait` seconds for them (0 = cached views only, nothing fetched). Returns the estimates and the fetch task
        still running, if any, so the caller can rebuild once the views land."""
        todo_idx = [i for i, (_, _, e) in enumerate(pairs) if not e.mechanical]
        if not todo_idx or _optional(self.c, "llm") is None:
            return [e for _, _, e in pairs], None
        keys = [(pairs[i][0], pairs[i][1]) for i in todo_idx]
        looked = await self.llm.lookup(keys)
        missing = [pairs[i] for i, rec in zip(todo_idx, looked)
                   if rec is None and not self.llm.recently_failed(pairs[i][0], pairs[i][1])]
        task: asyncio.Task | None = None
        if missing and wait > 0:
            task = asyncio.create_task(self.llm.fetch(missing))
            _background.add(task)
            task.add_done_callback(_background.discard)
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=wait)
            except (TimeoutError, Exception):  # noqa: BLE001
                log.info("LLM impact refinement still running; using priors for now")
            looked = await self.llm.lookup(keys)
        out = [e for _, _, e in pairs]
        for i, rec in zip(todo_idx, looked):
            if rec:
                m, p, e = pairs[i]
                out[i] = blend(e, rec, p, m)
        return out, (task if task is not None and not task.done() else None)


def half_spread_of(market: Market, default: float = 0.01) -> float:
    """Half the quoted spread (0 is a valid spread; None means unknown -> default 1c spread)."""
    spread = market.spread if market.spread is not None else default
    return max(float(spread), 0.0) / 2


def impact_identity(p: float, delta: float) -> tuple[float, float]:
    """(impact_yes, impact_no) = ((1-p) Delta, -p Delta)."""
    return (1.0 - p) * delta, -p * delta
