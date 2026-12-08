"""Portfolio event risk, simulation and allocation entry point (RiskService).

Pipeline per (session, portfolio hash), cached ~45 s:
  holdings -> MarketMatcher (factor graph + BM25 + rerank; links reused across sessions) -> candidate markets
  -> ImpactEstimator priors for EVERY holding on every candidate (an event moves all the holdings it touches, not
  only the ones whose search found it) -> preliminary event ranking -> LLM refinement of the material pairs of the
  shortlist (cached views; missing ones are fetched in the background and the analysis is rebuilt when they land)
  -> EventRisk list (sorted by swing).
Ranking: risk = |D| sqrt(p(1-p)) x estimate confidence x relevance x market quality (liquidity + venue confidence),
so a thin niche book needs a much larger exposure to outrank a deep, clearly relevant market.
Simulation: covariance from the fitted factor model and live GARCH vols where the model pack provides them
(services/quant.py), else prior-based with diagonal-target shrinkage; event jumps from the top events oriented so that
YES is the bad state for the portfolio (a positive copula correlation then means bad outcomes cluster).
Held prediction-market shares stay out of the factor model and matching (they are event bets, not assets an event
moves) but are part of the start value and the simulation: one zero-vol column each on its market's event, worth
`shares` if its side wins and 0 otherwise (PortfolioAnalysis.bets, appended after the holdings and hedge columns).
Perps with a stop-loss / liquidation price end no worse than that exit (engine `exit_ratio`, terminal bound).
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from app.core.cache import cached
from app.domain.models import (
    AllocationSuggestion,
    EventContribution,
    EventRisk,
    Exposure,
    HistogramBin,
    Holding,
    Market,
    Portfolio,
    Simulation,
    SimulationRequest,
)
from app.services import materiality, quant
from app.services.impact import (
    DeltaEstimate,
    ImpactEstimator,
    impact_identity,
    years_to,
)
from app.services.market_quality import is_live, odds_label, quality
from app.services.matching import (
    FactorGraph,
    MarketMatch,
    TickerProfile,
    get_factor_graph,
    get_matcher,
)
from app.services.outcomes import ends_within, event_key, solana_tradable, twins
from app.services.simulation import SimulationEngine

log = logging.getLogger(__name__)

ANALYSIS_TTL = 45.0
ANALYSIS_STALE = 900.0
MIN_DELTA = 0.003
EVENT_CORR = 0.25
STUDENT_T_DF = 5.0
SIM_PATHS = 20000
SIM_SEED = 7
MODEL_HORIZONS = (30, 90, 365)
SIM_EVENTS = 12
SHRINK = 0.10
DECIDED = 0.05  # outside [5%, 95%] an event is effectively decided: little left to hedge or to worry about
MIN_HOURS_LEFT = 24.0
WARM_SESSION = "__warm__"
WARM_ROUNDS = 4
FIRST_LOAD_WAIT = 2.5
LLM_WAIT_INTERACTIVE = 1.5  # a request waits this long for missing LLM views, then shows priors and refreshes later
LLM_WAIT_FAST = 0.01  # first paint: start the LLM fetch, never wait for it
LLM_EVENTS = 16  # shortlisted events whose pairs get LLM views
LLM_MATERIAL = 0.05  # a pair is refined when it carries >= 5% of the event's dollar delta
UNMATCHED_RELEVANCE = 0.4
COMPANY_FACTORS = {"nvidia", "tesla", "apple", "microsoft", "meta", "amazon", "alphabet", "coinbase_strategy"}


# ===================================================================== covariance


class CovarianceModel:
    """Annual covariance from asset-class / sector priors.

    corr_ij = sum_f l_if l_jf (orthogonal factors: equity, crypto, rates, gold; idiosyncratic rest), identical
    underlyings get corr 0.99, then shrinkage toward the diagonal target, Sigma = (1-d) S + d diag(S) (Ledoit-Wolf
    form with a fixed intensity: with prior-based rather than sample covariance there is no sample to estimate it).
    Diffusion variance is reduced by the modelled event variance (no double counting), floored at half.
    """

    FACTORS = ("eq", "crypto", "rates", "gold")

    def __init__(self, graph: FactorGraph, shrink: float = SHRINK) -> None:
        self.g = graph
        self.shrink = shrink

    def loadings(self, prof: TickerProfile) -> np.ndarray:
        table = self.g.loadings
        if prof.asset_class in ("stablecoin", "cash"):
            row: dict[str, float] = {}
        elif prof.sectors and prof.asset_class == "etf":
            acc: dict[str, float] = {}
            total = sum(prof.sectors.values()) or 1.0
            for sec, w in prof.sectors.items():
                for k, v in (table.get(sec) or table.get("default_equity", {})).items():
                    acc[k] = acc.get(k, 0.0) + w / total * v
            # a diversified basket is more correlated with the market than its average constituent
            if "eq" in acc and prof.sector == "broad":
                acc["eq"] = max(acc["eq"], 0.95)
            row = acc
        elif prof.sector and prof.sector in table:
            row = table[prof.sector]
        elif prof.asset_class == "crypto":
            row = table.get("crypto", {"eq": 0.3, "crypto": 0.8})
        else:
            row = table.get("default_equity", {"eq": 0.7})
        vec = np.array([float(row.get(f, 0.0)) for f in self.FACTORS])
        norm = float(np.linalg.norm(vec))
        return vec * (0.98 / norm) if norm > 0.98 else vec

    def parts(self, profiles: list[TickerProfile]) -> tuple[np.ndarray, np.ndarray]:
        """(correlation, annual vol) before event-variance removal and shrinkage (the browser what-if model)."""
        n = len(profiles)
        if n == 0:
            return np.zeros((0, 0)), np.zeros(0)
        load = np.vstack([self.loadings(p) for p in profiles])
        corr = load @ load.T
        np.fill_diagonal(corr, 1.0)
        for i in range(n):
            for j in range(i + 1, n):
                if profiles[i].underlying == profiles[j].underlying:
                    corr[i, j] = corr[j, i] = 0.99
        return corr, np.array([max(p.vol, 0.0) for p in profiles])

    def parts_for(self, profiles: list[TickerProfile], risks: list[quant.AssetRisk | None] | None,
                  horizon_days: float) -> quant.CovParts:
        """(corr, vol, shrink) at a horizon: the fitted factor model and live GARCH vols (services/quant.py) where the
        model pack provides them, these priors elsewhere. With the factor correlation the shrink is 0 (B F B' + D is
        already a structured, positive definite estimate), so the browser's rebuild from (corr, vol, shrink) is exact."""
        corr, vol = self.parts(profiles)
        n = len(profiles)
        if not quant.enabled() or n == 0:
            return quant.CovParts(corr, vol, self.shrink, ["prior"] * n, vol.copy(), vol.copy())
        try:
            return quant.covariance_parts(profiles, list(risks or [None] * n), horizon_days, corr, vol, self.shrink)
        except Exception:
            log.warning("quant covariance failed; using priors", exc_info=True)
            return quant.CovParts(corr, vol, self.shrink, ["prior"] * n, vol.copy(), vol.copy())

    def build(self, profiles: list[TickerProfile], event_var: np.ndarray | None = None,
              horizon_years: float = 0.25, risks: list[quant.AssetRisk | None] | None = None,
              horizon_days: float | None = None) -> np.ndarray:
        if not profiles:
            return np.zeros((0, 0))
        cp = self.parts_for(profiles, risks, horizon_days if horizon_days is not None else horizon_years * 365.0)
        corr, vol, shrink = cp.corr, cp.vol, cp.shrink
        if event_var is not None:
            annual_event_var = event_var / max(horizon_years, 1e-6)
            var = np.maximum(vol**2 - annual_event_var, 0.5 * vol**2)
            vol = np.sqrt(var)
        cov = corr * np.outer(vol, vol)
        cov = (1.0 - shrink) * cov + shrink * np.diag(np.diag(cov))
        return cov


# ===================================================================== analysis model


@dataclass
class EventModel:
    market: Market
    factor: str | None
    exposures: list[Exposure]
    deltas: dict[str, float]  # holding_id -> Delta
    estimates: dict[str, DeltaEstimate]
    mechanical: bool
    dollar_delta: float  # D = sum_i V_i Delta_i
    impact_yes_usd: float
    impact_no_usd: float
    risk_score: float

    @property
    def swing(self) -> float:
        return abs(self.impact_yes_usd - self.impact_no_usd)


@dataclass
class PortfolioAnalysis:
    key: str
    portfolio: Portfolio
    holdings: list[Holding]
    profiles: dict[str, TickerProfile]
    events: list[EventModel]
    matches: dict[str, list[MarketMatch]] = field(default_factory=dict)
    built_at: float = field(default_factory=time.monotonic)
    risks: dict[str, quant.AssetRisk] = field(default_factory=dict)  # holding_id -> live vol / beta estimates
    # held prediction-market shares (simulated, outside the factor model) and the event each one resolves on
    bets: list[Holding] = field(default_factory=list)
    bet_events: dict[str, EventModel] = field(default_factory=dict)
    bets_tag: str = ""

    @property
    def total(self) -> float:
        """Start value: the factor-model holdings plus the held prediction shares."""
        return float(sum(h.value_usd for h in self.holdings) + sum(b.value_usd for b in self.bets))

    def event(self, market_id: str) -> EventModel | None:
        return next((e for e in self.events if e.market.id == market_id), None)


def _opt(x: Any, digits: int) -> float | None:
    """Optional engine metric: rounded float, None when absent or not finite."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, digits) if math.isfinite(v) else None


def _fmt_usd(x: float) -> str:
    x = abs(x)
    if x >= 1_000_000:
        return f"${x / 1_000_000:.1f}M"
    if x >= 10_000:
        return f"${x / 1000:.1f}k"
    return f"${x:,.0f}"


_MONTH_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b")


def _template(question: str) -> str:
    """Question with numbers and months blanked: "CPI above 0.2% in November" and "... in December" are one series."""
    return _MONTH_RE.sub("@", re.sub(r"[\d$,.%]+", "#", question.lower())).strip()


def portfolio_hash(p: Portfolio) -> str:
    # positions, not prices: price ticks must not invalidate the analysis (it refreshes in the background anyway)
    rows = sorted((h.symbol, h.asset_class, round(h.quantity, 8)) for h in p.holdings if h.asset_class != "prediction")
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:16]



def held_bets(p: Portfolio) -> list[Holding]:
    """Prediction-market positions the forecast simulates: shares of a known market with a positive value."""
    return [h for h in p.holdings if h.asset_class == "prediction" and h.market_id and h.quantity > 0
            and h.value_usd > 0]


def bets_tag(p: Portfolio) -> str:
    """The held bets' positions (not prices): the risk key leaves prediction shares out, this tracks them."""
    rows = sorted((h.market_id or "", h.symbol, round(h.quantity, 6)) for h in held_bets(p))
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()[:12] if rows else ""


def flat_event(m: Market) -> EventModel:
    """A market no holding moves with, as a simulated event (zero deltas): only a position on it pays."""
    return EventModel(market=m, factor=None, exposures=[], deltas={}, estimates={}, mechanical=False,
                      dollar_delta=0.0, impact_yes_usd=0.0, impact_no_usd=0.0, risk_score=0.0)


def _market_from_position(h: Holding) -> Market | None:
    """A stand-in market for a held position whose market is not indexed: its own price as the probability."""
    from app.services.profile import held_index

    price = min(max(float(h.price_usd), 0.0), 1.0)
    yes = price if held_index(h, None) == 0 else 1.0 - price
    try:
        return Market(id=h.market_id or h.id, venue=(h.market_id or "").split(":")[0], question=h.name or h.symbol,
                      url="", prob_yes=yes, prob_adj=yes, confidence=0.5)
    except Exception:  # noqa: BLE001 - unknown venue
        return None


def exit_ratios(holdings: list[Holding]) -> list[float]:
    """Per holding: exit price / price for a position that closes automatically on the losing side (a perp's
    stop-loss or liquidation: above the price for a short, below for a long), else 0 (no exit)."""
    out = []
    for h in holdings:
        r = 0.0
        if h.exit_price_usd and h.exit_price_usd > 0 and h.price_usd > 0 and h.value_usd != 0:
            x = float(h.exit_price_usd) / float(h.price_usd)
            if (h.value_usd < 0 and x > 1.0) or (h.value_usd > 0 and x < 1.0):
                r = x
        out.append(r)
    return out


def counts(h: Holding) -> bool:
    """Holdings the factor model sees: positive values, plus Phoenix perp shorts (negative = short exposure)."""
    return h.value_usd > 0 or (h.source == "phoenix" and h.value_usd < 0)

class EventRiskBuilder:
    """Turns matches + impact estimates into EventModels and the API's EventRisk objects."""

    def __init__(self, impact: ImpactEstimator) -> None:
        self.impact = impact

    def build_event(self, market: Market, holdings: list[Holding], profiles: dict[str, TickerProfile],
                    ests: dict[str, DeltaEstimate], relevance: dict[str, float]) -> EventModel | None:
        p = market.prob_yes
        exposures: list[Exposure] = []
        deltas: dict[str, float] = {}
        for h in holdings:
            est = ests.get(h.id)
            if est is None or abs(est.delta) < MIN_DELTA or not counts(h):
                continue
            iy, ino = impact_identity(p, est.delta)
            conf = round(min(market.confidence if market.confidence else 0.5, est.confidence), 3)
            exposures.append(Exposure(
                symbol=h.symbol, holding_id=h.id, relevance=round(relevance.get(h.id, 0.5), 3),
                delta=round(est.delta, 5), impact_yes_pct=round(iy, 5), impact_no_pct=round(ino, 5),
                impact_yes_usd=round(iy * h.value_usd, 2), impact_no_usd=round(ino * h.value_usd, 2),
                confidence=conf, factor=est.factor, rationale=est.rationale, logo_url=h.logo_url,
            ))
            deltas[h.id] = est.delta
        if not exposures:
            return None
        exposures.sort(key=lambda e: abs(e.impact_yes_usd - e.impact_no_usd), reverse=True)
        yes = sum(e.impact_yes_usd for e in exposures)
        no = sum(e.impact_no_usd for e in exposures)
        dollar_delta = yes - no
        weights = [abs(e.impact_yes_usd - e.impact_no_usd) for e in exposures]
        wsum = max(sum(weights), 1e-9)
        avg_conf = sum(e.confidence * w for e, w in zip(exposures, weights)) / wsum
        avg_rel = sum(e.relevance * w for e, w in zip(exposures, weights)) / wsum
        risk = (abs(dollar_delta) * math.sqrt(max(p * (1 - p), 1e-4)) * (0.5 + 0.5 * avg_conf)
                * (0.6 + 0.4 * avg_rel) * (0.35 + 0.65 * quality(market)))
        mech = any(ests[e.holding_id].mechanical for e in exposures)
        factor = next((ests[e.holding_id].factor for e in exposures if ests[e.holding_id].factor), None)
        return EventModel(market, factor, exposures, deltas, {h: ests[h] for h in deltas}, mech, dollar_delta,
                          yes, no, risk)

    @staticmethod
    def _venue_rank(m: Market) -> int:
        """Solana-executable first (Jupiter-listed Polymarket), then other Polymarket, then the rest."""
        return 2 if solana_tradable(m) else (1 if m.venue == "polymarket" else 0)

    @classmethod
    def select(cls, events: list[EventModel], limit: int) -> list[EventModel]:
        """Top events by risk score with diversity.

        Skips decided (< 5% / > 95%) and about-to-resolve (< 24 h) markets. One outcome per multi-outcome event (the
        most informative: highest risk score); one market per question across venues, swapping in the Solana-tradable
        twin when it carries at least half the risk; <= 1 per question template; <= 3 per macro factor, 2 per company.
        Price-level markets restate the asset's own volatility: they rank at 0.6x, at most 1 per underlying and
        max(1, limit // 6) in total (2 of 12), so a list is never a price ladder.
        """
        pool = [ev for ev in events if DECIDED <= ev.market.prob_yes <= 1 - DECIDED
                and not ends_within(ev.market, MIN_HOURS_LEFT) and is_live(ev.market)]
        pool.sort(key=lambda e: e.risk_score * (0.6 if e.mechanical else 1.0), reverse=True)
        chosen: list[EventModel] = []
        templates: set[str] = set()
        event_keys: set[str] = set()
        per_factor: dict[str, int] = {}
        mech_cap = max(1, limit // 6)
        n_mech = 0
        used: set[str] = set()
        for ev in pool:
            if ev.market.id in used:
                continue
            used.add(ev.market.id)
            twin = [t for t in pool if t.market.id not in used and twins(ev.market, t.market)]
            better = [t for t in twin if cls._venue_rank(t.market) > cls._venue_rank(ev.market)
                      and t.risk_score >= 0.5 * ev.risk_score]
            used.update(t.market.id for t in twin)
            if better:
                ev = max(better, key=lambda t: (cls._venue_rank(t.market), t.risk_score))
            ek = event_key(ev.market)
            if ek in event_keys or any(twins(ev.market, c.market) for c in chosen):
                continue
            tpl = _template(ev.market.question)
            if tpl in templates:
                continue
            fid = ev.factor or f"none:{ev.market.id}"
            if ev.mechanical:
                cap = 1
            elif fid in COMPANY_FACTORS:
                cap = 2
            else:
                cap = 3
            if per_factor.get(fid, 0) >= cap or (ev.mechanical and n_mech >= mech_cap):
                continue
            templates.add(tpl)
            event_keys.add(ek)
            per_factor[fid] = per_factor.get(fid, 0) + 1
            n_mech += ev.mechanical
            chosen.append(ev)
            if len(chosen) >= limit:
                break
        return chosen

    @staticmethod
    def severity(ev: EventModel, total: float) -> str:
        worst = max(-ev.impact_yes_usd, -ev.impact_no_usd, 0.0) / max(total, 1.0)
        if worst >= 0.03:
            return "high"
        if worst >= 0.01:
            return "moderate"
        return "low"

    @staticmethod
    def headline(ev: EventModel, total: float, exposures: list[Exposure] | None = None) -> str:
        exps = exposures or ev.exposures
        p = ev.market.prob_yes
        yes = sum(e.impact_yes_usd for e in exps)
        no = sum(e.impact_no_usd for e in exps)
        names = ", ".join(dict.fromkeys(e.symbol for e in exps[:3]))
        pct = lambda x: f"{abs(x) / max(total, 1.0):.1%}"
        if yes < 0:
            return (f"{odds_label(p)} likely. If it happens you could lose about {_fmt_usd(yes)} ({pct(yes)}), mostly "
                    f"via {names}; if not, about +{_fmt_usd(no)}.")
        return (f"{odds_label(p)} likely. A YES would add about {_fmt_usd(yes)} ({pct(yes)}) via {names}; a NO would cost "
                f"about {_fmt_usd(no)}.")

    def to_api(self, ev: EventModel, total: float, only_holding: str | None = None) -> EventRisk:
        exps = [e for e in ev.exposures if only_holding is None or e.holding_id == only_holding]
        yes = sum(e.impact_yes_usd for e in exps)
        no = sum(e.impact_no_usd for e in exps)
        sub = ev if only_holding is None else EventModel(ev.market, ev.factor, exps, {}, {}, ev.mechanical,
                                                         yes - no, yes, no, ev.risk_score)
        return EventRisk(
            market=ev.market, exposures=exps,
            portfolio_impact_yes_usd=round(yes, 2), portfolio_impact_no_usd=round(no, 2),
            swing_usd=round(abs(yes - no), 2), severity=self.severity(sub, total),  # type: ignore[arg-type]
            headline=self.headline(sub, total, exps),
            materiality=materiality.assess_event(ev, total),  # the whole portfolio's view, also on a holding's page
        )


# ===================================================================== service


class RiskServiceImpl:
    def __init__(self, container: Any) -> None:
        self.c = container
        self.graph = get_factor_graph()
        self.matcher = get_matcher(container)
        self.impact = ImpactEstimator(container, self.graph)
        self.builder = EventRiskBuilder(self.impact)
        self.cov_model = CovarianceModel(self.graph)
        self.engine = SimulationEngine()
        self._analyses: dict[str, PortfolioAnalysis] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._refreshing: set[str] = set()
        self._tasks: set[asyncio.Task] = set()
        self._warm: asyncio.Task | None = None
        self.rebuild_listeners: list = []  # callables(session) run after a background rebuild lands

    # ------------------------------------------------------------ warm-up
    def start_warmup(self) -> asyncio.Task:
        """Background: build the demo portfolio's analysis with every LLM impact view fetched (cached 6 h, persisted),
        so the first demo load already shows final numbers instead of rules-only values that change a minute later."""
        if self._warm is None or self._warm.done():
            self._warm = asyncio.create_task(self._warmup())
        return self._warm

    async def _warmup(self) -> None:
        t0 = time.monotonic()
        try:
            portfolio = await self.c.portfolio.load_demo(WARM_SESSION)
            key = f"{WARM_SESSION}:{portfolio_hash(portfolio)}"
            analysis = await self._build(key, portfolio, llm_wait=45.0, rounds=WARM_ROUNDS, quant_wait=True)
            self._analyses[key] = analysis
            hedge = getattr(self.c, "hedge", None)
            if hedge is not None and hasattr(hedge, "solana_tradable"):
                for ev in [e for e in analysis.events if e.market.venue == "polymarket"][:6]:
                    await hedge.solana_tradable(ev.market)  # throttled point lookups, written back to the index
            log.info("risk warm-up: demo analysis ready (%s events) in %.1fs", len(analysis.events),
                     time.monotonic() - t0)
            self._spawn(self._warm_extras())  # separate task: first loads wait on the analysis only
        except Exception:
            log.exception("risk warm-up failed")

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _warm_extras(self) -> None:
        """The demo's daily brief and example beliefs, so their LLM text is cached for every demo session."""
        for name, call in (("brief", lambda svc: svc.brief(WARM_SESSION)), ("belief", lambda svc: svc.warm(WARM_SESSION))):
            try:
                svc = getattr(self.c, name, None)
                if svc is not None:
                    await call(svc)
            except Exception:
                log.warning("warm-up of %s failed", name, exc_info=True)

    async def _await_warmup(self) -> None:
        if self._warm is not None and not self._warm.done():
            with contextlib.suppress(TimeoutError, Exception):
                await asyncio.wait_for(asyncio.shield(self._warm), FIRST_LOAD_WAIT)

    # ------------------------------------------------------------ analysis
    async def analysis(self, session: str, fast: bool = False) -> PortfolioAnalysis:
        """fast: a first build does not wait for the demo warm-up or for missing LLM views (rules first; the views
        are fetched in the background and the analysis is rebuilt when they land)."""
        portfolio = await self.c.portfolio.get_portfolio(session)
        key = f"{session}:{portfolio_hash(portfolio)}"
        hit = self._analyses.get(key)
        if hit and time.monotonic() - hit.built_at < ANALYSIS_TTL:
            return await self._current_bets(key, hit, portfolio)
        if hit and time.monotonic() - hit.built_at < ANALYSIS_STALE:  # stale-while-revalidate
            if key not in self._refreshing:
                self._refreshing.add(key)
                task = asyncio.create_task(self._rebuild(key, portfolio))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
            return await self._current_bets(key, hit, portfolio)
        if not fast:
            await self._await_warmup()
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self._analyses.get(key)
            if hit and time.monotonic() - hit.built_at < ANALYSIS_TTL:
                return await self._current_bets(key, hit, portfolio)
            analysis = await self._build(key, portfolio, interactive_wait=LLM_WAIT_FAST if fast else None)
            if len(self._analyses) > 200:
                self._analyses.clear()
            self._analyses[key] = analysis
            return analysis

    async def _rebuild(self, key: str, portfolio: Portfolio) -> None:
        try:
            async with self._locks.setdefault(key, asyncio.Lock()):
                self._analyses[key] = await self._build(key, portfolio)
        except Exception:
            log.exception("background risk analysis refresh failed")
            return
        finally:
            self._refreshing.discard(key)
        session = key.rsplit(":", 1)[0]
        if session != WARM_SESSION:
            for listener in list(self.rebuild_listeners):
                try:
                    listener(session)
                except Exception:
                    log.warning("rebuild listener failed", exc_info=True)

    def _rebuild_when_done(self, key: str, portfolio: Portfolio, pending: asyncio.Task) -> None:
        """Rules-first: once the LLM views a build was missing have landed, rebuild so the next read is final."""
        if key in self._refreshing:
            return
        self._refreshing.add(key)

        async def run() -> None:
            with contextlib.suppress(Exception):
                await pending
            await self._rebuild(key, portfolio)

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _current_bets(self, key: str, a: PortfolioAnalysis, portfolio: Portfolio) -> PortfolioAnalysis:
        """The cached analysis with the portfolio's current prediction positions (bought or sold since the build:
        the risk key leaves them out, so they never trigger a full rebuild)."""
        if a.bets_tag == bets_tag(portfolio):
            return a
        fresh = await self._with_bets(a, portfolio)
        if self._analyses.get(key) is a:
            self._analyses[key] = fresh
        return fresh

    async def _with_bets(self, a: PortfolioAnalysis, portfolio: Portfolio) -> PortfolioAnalysis:
        """Attach the held prediction shares and the event each resolves on (see `_bet_event`)."""
        bets = held_bets(portfolio)
        events: dict[str, EventModel] = {}
        for b in bets:
            mid = b.market_id or ""
            if mid in events:
                continue
            try:
                ev = await self._bet_event(a, b)
            except Exception:
                log.warning("held bet on %s could not be modelled", mid, exc_info=True)
                ev = None
            if ev is not None:
                events[mid] = ev
        return replace(a, portfolio=portfolio, bets=[b for b in bets if b.market_id in events], bet_events=events,
                       bets_tag=bets_tag(portfolio))

    async def _bet_event(self, a: PortfolioAnalysis, h: Holding) -> EventModel | None:
        """The event a held bet resolves on: the analysis' own event for its market, else one built from the same
        priors and cached LLM views as any other market (the holdings it moves), else a flat event (no holding moves
        with it). Price-level markets are flat too: their link to the holdings is the diffusion itself."""
        mid = h.market_id or ""
        own = next((e for e in a.events if e.market.id == mid), None)
        if own is not None and not own.mechanical:
            return own
        market = own.market if own is not None else await self._lookup_market(mid)
        if market is None:
            market = _market_from_position(h)
        if market is None:
            return None
        if own is None and a.holdings:
            ests, rel = self.estimates_for(market, a.holdings, a.profiles, a.matches)
            hids = [hid for hid, e in ests.items() if abs(e.delta) >= MIN_DELTA]
            if hids:
                refined = await self.impact.refine([(market, a.profiles[hid], ests[hid]) for hid in hids], wait=0)
                for hid, e in zip(hids, refined):
                    ests[hid] = e
            ev = self.builder.build_event(market, a.holdings, a.profiles, ests, rel)
            if ev is not None and not ev.mechanical:
                return ev
        return flat_event(market)

    async def _lookup_market(self, market_id: str) -> Market | None:
        idx = getattr(self.c, "market_index", None)
        if idx is None:
            return None
        getter = getattr(idx, "get_cached", None)
        m = getter(market_id) if getter else None
        if m is None:
            try:
                m = await idx.get(market_id)
            except Exception:  # noqa: BLE001
                m = None
        return m

    def estimates_for(self, market: Market, holdings: list[Holding], profiles: dict[str, TickerProfile],
                      matches: dict[str, list[MarketMatch]] | dict[str, MarketMatch]
                      ) -> tuple[dict[str, DeltaEstimate], dict[str, float]]:
        """Prior Delta and relevance of every holding for one market. A holding whose retrieval linked the market uses
        that link (factor, polarity, relevance); the others get the factor graph's reading of the question."""
        ests: dict[str, DeltaEstimate] = {}
        rel: dict[str, float] = {}
        for h in holdings:
            got = matches.get(h.id)
            mm = got if isinstance(got, MarketMatch) else next((x for x in got or [] if x.market.id == market.id), None)
            prof = profiles[h.id]
            ests[h.id] = self.impact.estimate_prior(market, prof, mm)
            rel[h.id] = mm.relevance if mm else (0.6 if self.graph.mentions(prof, market.question)
                                                 else UNMATCHED_RELEVANCE)
        return ests, rel

    async def _quant(self, key: str, holdings: list[Holding], profiles: dict[str, TickerProfile],
                     wait: bool) -> dict[str, quant.AssetRisk]:
        """Live vol/beta estimates from cached prices (misses fetched in the background); {} when switched off."""
        if not quant.enabled() or not holdings:
            return {}
        try:
            return await quant.store().prepare(self.c, key.rsplit(":", 1)[0], holdings, profiles, wait=wait)
        except Exception:
            log.warning("quant estimates failed; using priors", exc_info=True)
            return {}

    async def _build(self, key: str, portfolio: Portfolio, llm_wait: float | None = None,
                     rounds: int = 1, interactive_wait: float | None = None,
                     quant_wait: bool = False) -> PortfolioAnalysis:
        # prediction shares are event bets themselves, not assets an event moves: they stay out of the factor model
        holdings = [h for h in portfolio.holdings if counts(h) and h.asset_class != "prediction"]
        profiles = {h.id: self.graph.profile(h) for h in holdings}
        if not holdings:
            return await self._with_bets(PortfolioAnalysis(key, portfolio, holdings, profiles, []), portfolio)
        risks = await self._quant(key, holdings, profiles, quant_wait)  # first: impact priors read the betas
        matches = await self.matcher.match_holdings(holdings)
        per_market: dict[str, dict[str, MarketMatch]] = {}
        markets: dict[str, Market] = {}
        for h in holdings:
            for mm in matches.get(h.id, []):
                per_market.setdefault(mm.market.id, {})[h.id] = mm
                markets[mm.market.id] = mm.market

        prior_ests: dict[str, dict[str, DeltaEstimate]] = {}
        rel: dict[str, dict[str, float]] = {}
        for mid, linked in per_market.items():
            prior_ests[mid], rel[mid] = self.estimates_for(markets[mid], holdings, profiles, linked)
        prelim = [ev for mid in per_market
                  if (ev := self.builder.build_event(markets[mid], holdings, profiles, prior_ests[mid], rel[mid]))]
        shortlist = self.builder.select(prelim, 28)

        # LLM views for the pairs that matter: the top events, exposures carrying a material share of the event
        values = {h.id: h.value_usd for h in holdings}
        pairs: list[tuple[Market, TickerProfile, DeltaEstimate]] = []
        index: list[tuple[str, str]] = []
        for ev in shortlist[:LLM_EVENTS]:
            mid = ev.market.id
            floor = LLM_MATERIAL * abs(ev.dollar_delta)
            for hid, est in prior_ests[mid].items():
                if est.mechanical or abs(est.delta) < MIN_DELTA or abs(values[hid] * est.delta) < floor:
                    continue
                pairs.append((ev.market, profiles[hid], est))
                index.append((mid, hid))
        if llm_wait is not None:
            wait = llm_wait
        else:
            wait = LLM_WAIT_INTERACTIVE if interactive_wait is None else interactive_wait
        refined, pending = [e for _, _, e in pairs], None
        for _ in range(max(rounds, 1)):  # each round fetches the views still missing
            refined, pending = await self.impact.refine_ex(pairs, wait)
            if rounds == 1 or not await self.impact.missing(pairs):
                break
        for (mid, hid), est in zip(index, refined):
            prior_ests[mid][hid] = est
        final = [ev for e in shortlist
                 if (ev := self.builder.build_event(e.market, holdings, profiles, prior_ests[e.market.id],
                                                    rel[e.market.id]))]
        final = self.builder.select(final, 30)
        if pending is not None and llm_wait is None:
            self._rebuild_when_done(key, portfolio, pending)
        return await self._with_bets(PortfolioAnalysis(key, portfolio, holdings, profiles, final, matches, risks=risks),
                                     portfolio)

    # ------------------------------------------------------------ held bets in the event list
    @staticmethod
    def _bet_exposure(b: Holding, market: Market) -> Exposure:
        """A held position as an exposure to its own market: `shares` pay out if its side wins, its value is lost
        otherwise (impacts relative to today's value)."""
        from app.services.profile import held_index

        v, s = float(b.value_usd), float(b.quantity)
        yes = held_index(b, market) == 0
        iy, ino = (s - v, -v) if yes else (-v, s - v)
        side = "YES" if yes else "NO"
        return Exposure(
            symbol=b.symbol, holding_id=b.id, relevance=1.0, delta=round((iy - ino) / v, 5) if v else 0.0,
            impact_yes_pct=round(iy / v, 5) if v else 0.0, impact_no_pct=round(ino / v, 5) if v else 0.0,
            impact_yes_usd=round(iy, 2), impact_no_usd=round(ino, 2), confidence=1.0, factor=None,
            rationale=f"Your {s:,.0f} {side} shares pay ${s:,.0f} if {side} wins and nothing otherwise.",
            logo_url=b.logo_url,
        )

    def _event_api(self, a: PortfolioAnalysis, ev: EventModel) -> EventRisk:
        """EventRisk for the API: the holdings an event moves plus any held position on that very market (the
        simulation already pays those as their own columns; the analysis' events leave them out of the exposures)."""
        bets = self._bets_on(a, ev)
        if not bets:
            return self.builder.to_api(ev, a.total)
        yes, no = self._impacts_with_bets(ev, bets)
        own = replace(ev, exposures=[*bets, *ev.exposures], impact_yes_usd=yes, impact_no_usd=no)
        out = self.builder.to_api(own, a.total)
        # Materiality stays the rest of the portfolio's view: a position the user chose is not a risk to cover with
        # its own opposite side. A market that only the position rides on is one to watch.
        base = materiality.assess_event(ev, a.total)
        if base.tier == "quiet":
            won = sum(max(x.impact_yes_usd, x.impact_no_usd) for x in bets)
            base = base.model_copy(update={"tier": "watch", "note": f"Your position: +{_fmt_usd(won)} if it wins"})
        out.materiality = base
        return out

    def _bets_on(self, a: PortfolioAnalysis, ev: EventModel) -> list[Exposure]:
        return [self._bet_exposure(b, ev.market) for b in a.bets if b.market_id == ev.market.id]

    @staticmethod
    def _impacts_with_bets(ev: EventModel, bets: list[Exposure]) -> tuple[float, float]:
        return (ev.impact_yes_usd + sum(x.impact_yes_usd for x in bets),
                ev.impact_no_usd + sum(x.impact_no_usd for x in bets))

    def _with_bet_events(self, a: PortfolioAnalysis, events: list[EventModel], limit: int) -> list[EventModel]:
        """The shortlist plus the markets of held positions it misses (a held bet is always one of the portfolio's
        events), biggest swing first."""
        seen = {ev.market.id for ev in events}
        held = [ev for mid, ev in a.bet_events.items() if mid not in seen]

        def swing(ev: EventModel) -> float:
            yes, no = self._impacts_with_bets(ev, self._bets_on(a, ev))
            return abs(yes - no)

        return sorted([*events, *held], key=swing, reverse=True)[:max(limit, len(events))]

    # ------------------------------------------------------------ RiskService
    async def event_risks(self, session: str, limit: int = 12, fast: bool = False) -> list[EventRisk]:
        a = await self.analysis(session, fast=fast)
        events = self._with_bet_events(a, self.builder.select(a.events, max(limit, 1)), max(limit, 1))
        return await self._settle([self._event_api(a, ev) for ev in events], session, a)

    async def _settle(self, risks: list[EventRisk], session: str, a: PortfolioAnalysis) -> list[EventRisk]:
        """'act' only with a plan step (materiality.settle), from the cached default plan when there is one."""
        plan = getattr(self.c, "plan", None)
        try:
            covered = await plan.cached_covers(session, a) if plan is not None else None
        except Exception:
            log.debug("no cached plan for materiality", exc_info=True)
            covered = None
        if covered is not None:
            for r in risks:
                r.materiality = materiality.settle(r.materiality, r.market.id in covered)
        return risks

    async def holding_events(self, session: str, symbol: str) -> list[EventRisk]:
        a = await self.analysis(session)
        sym = symbol.upper()
        hs = [h for h in a.holdings if h.symbol.upper() == sym or a.profiles[h.id].symbol == sym]
        if not hs:
            return []
        out: list[EventRisk] = []
        seen: set[str] = set()
        for h in hs:
            evs = [ev for ev in a.events if h.id in ev.deltas]
            # holding-specific links that did not make the portfolio shortlist: same priors and cached LLM views as
            # a hedge quote on that market would use, so the two screens agree
            extra = [mm for mm in a.matches.get(h.id, [])[:12] if a.event(mm.market.id) is None]
            priors = [self.impact.estimate_prior(mm.market, a.profiles[h.id], mm) for mm in extra]
            ests = await self.impact.refine([(mm.market, a.profiles[h.id], e) for mm, e in zip(extra, priors)], wait=0)
            for mm, est in zip(extra, ests):
                ev = self.builder.build_event(mm.market, [h], a.profiles, {h.id: est}, {h.id: mm.relevance})
                if ev:
                    evs.append(ev)
            for ev in self.builder.select(evs, 10):
                if ev.market.id in seen:
                    continue
                seen.add(ev.market.id)
                out.append(self.builder.to_api(ev, a.total, only_holding=h.id))
        out.sort(key=lambda r: r.swing_usd, reverse=True)
        return await self._settle(out[:10], session, a)

    async def event_risk(self, session: str, market_id: str) -> EventRisk | None:
        """EventRisk for any market (None: it moves none of the holdings), materiality settled like the shortlist."""
        a = await self.analysis(session)
        ev = a.event(market_id) or a.bet_events.get(market_id)
        if ev is None:
            a, ev = await self.event_for_market(session, market_id)
        if ev is None:
            return None
        return (await self._settle([self._event_api(a, ev)], session, a))[0]

    async def event_for_market(self, session: str, market_id: str) -> tuple[PortfolioAnalysis, EventModel | None]:
        """The EventModel for any market (shortlisted or not), for hedging and beliefs."""
        a = await self.analysis(session)
        ev = a.event(market_id)
        if ev is not None:
            return a, ev
        try:
            market = await self.c.market_index.get(market_id)
        except Exception:  # noqa: BLE001
            market = None
        if market is None:
            return a, None
        ests, rel = self.estimates_for(market, a.holdings, a.profiles, a.matches)
        hids = [hid for hid, e in ests.items() if abs(e.delta) >= MIN_DELTA]
        refined = await self.impact.refine([(market, a.profiles[hid], ests[hid]) for hid in hids], wait=6.0)
        for hid, e in zip(hids, refined):
            ests[hid] = e
        return a, self.builder.build_event(market, a.holdings, a.profiles, ests, rel)

    # ------------------------------------------------------------ simulation inputs
    def sim_inputs(self, a: PortfolioAnalysis, horizon_days: int, prob_overrides: dict[str, float] | None = None,
                   hedges: list[dict] | None = None, max_events: int = SIM_EVENTS,
                   extra_events: list[EventModel] | None = None) -> dict[str, Any]:
        """Build engine arguments. hedges: [{"market_id", "side": "yes"|"no", "shares", "price"}] as extra assets.

        Columns: the holdings, a (token, premium cash) pair per hedge, then one column per held bet (a.bets).
        Events: the top events, `extra_events`, then the held bets' markets not already among them. A held bet's
        market no holding moves with gets copula loading 0 (independent of the rest). `exit_ratio` (only when a
        holding has an exit price): the perps' stop-loss / liquidation as a ratio to today's price, 0 elsewhere.

        Price-level markets are excluded: they describe the diffusion itself and would double count it.
        """
        from app.services.profile import held_index

        overrides = prob_overrides or {}
        holdings = a.holdings
        n_h = len(holdings)
        events = [e for e in a.events if not e.mechanical][:max_events]
        events += [e for e in extra_events or [] if e.market.id not in {x.market.id for x in events}]
        bets = list(a.bets)
        for b in bets:
            mid = b.market_id or ""
            if all(e.market.id != mid for e in events):
                ev = next((e for e in a.events if e.market.id == mid and not e.mechanical), None) or a.bet_events.get(mid)
                if ev is not None:
                    events.append(ev)
        t = max(horizon_days, 1) / 365.0
        values = [h.value_usd for h in holdings]
        mu = [a.profiles[h.id].premium for h in holdings]
        probs: list[float] = []
        rows: list[list[float]] = []
        event_var = np.zeros(n_h)
        scales: list[float] = []
        loadings: list[float | None] = []
        for ev in events:
            p_mkt = ev.market.prob_yes
            q = float(overrides.get(ev.market.id, ev.market.prob_adj or p_mkt))
            q = min(max(q, 0.0), 1.0)
            d = np.array([ev.deltas.get(h.id, 0.0) for h in holdings])
            # resolution inside the horizon: full jump; later: only part of the information arrives,
            # F = 1 - (1 - T/tau)^c with the category's fitted c (Tier B; c = 1 -> T/tau)
            frac = quant.arrival_fraction(t, years_to(ev.market, floor_days=1.0, cap_days=3650.0),
                                          quant.info_arrival_c(ev.market.category))
            loadings.append(quant.event_corr_loading(ev.market.category))
            d = d * math.sqrt(frac)
            scales.append(math.sqrt(frac))
            for i in range(n_h):  # belief / de-bias drift: E[jump] moves from 0 to (q - p) Delta
                mu[i] += (q - p_mkt) * d[i] / t
            event_var += q * (1 - q) * d**2
            if ev.dollar_delta > 0:  # orient: YES = bad for the portfolio
                q, d = 1.0 - q, -d
            probs.append(q)
            rows.append(d.tolist())
        profiles = [a.profiles[h.id] for h in holdings]
        cov = self.cov_model.build(profiles, event_var, t, risks=[a.risks.get(h.id) for h in holdings],
                                   horizon_days=max(horizon_days, 1))
        # hedge assets (value 0 in the base run keeps common random numbers between runs)
        hedge_cols: list[tuple[float, float, list[float]]] = []
        for hg in hedges or []:
            k = next((j for j, ev in enumerate(events) if ev.market.id == hg["market_id"]), None)
            if k is None:
                continue
            ev = events[k]
            shares, price = float(hg["shares"]), float(hg["price"])
            # The token is an asset worth `shares` if its side wins and 0 otherwise. On the oriented event (simulated
            # probability q, centred jump f = 1-q | -q) that is value h q with Delta 1/q when it pays on the oriented
            # YES, value h (1-q) with Delta -1/(1-q) when it pays on the oriented NO. The premium actually paid
            # (h x ask, spread included) is a separate cash leg, so hedged P&L = payoff - premium in every path.
            q = min(max(probs[k], 1e-3), 1.0 - 1e-3)
            pays_on_oriented_yes = (hg["side"] == "yes") != (ev.dollar_delta > 0)
            if pays_on_oriented_yes:
                token, dk = shares * q, 1.0 / q
            else:
                token, dk = shares * (1.0 - q), -1.0 / (1.0 - q)
            dk *= scales[k]  # late-resolving events: the token only marks part of the way to 0 / 1
            col = [0.0] * len(events)
            col[k] = dk
            hedge_cols.append((token, -shares * price, col))
        # held bets: the same token as a hedge without the premium leg (paid already; its value today is part of the
        # start value). Value V = shares x p0 today; the drift takes its expected end value from p0 to the simulated
        # chance m of its side (partly for late events: e = p0 + (m - p0) s), so it ends at `shares` or 0 when the
        # event resolves inside the horizon (engine/src/whatif.rs builds the same columns in the browser).
        bet_cols: list[tuple[float, float, list[float]]] = []
        for b in bets:
            k = next((j for j, ev in enumerate(events) if ev.market.id == b.market_id), None)
            if k is None:
                continue
            ev = events[k]
            q = min(max(probs[k], 1e-3), 1.0 - 1e-3)
            yes = held_index(b, ev.market) == 0
            if yes != (ev.dollar_delta > 0):  # pays on the oriented YES
                m, dk = q, scales[k] / q
            else:
                m, dk = 1.0 - q, -scales[k] / (1.0 - q)
            p0 = min(max(b.value_usd / b.quantity, 1e-6), 1.0)
            e = p0 + (m - p0) * scales[k]
            col = [0.0] * len(events)
            col[k] = dk
            bet_cols.append((float(b.value_usd), math.log(e / p0) / t, col))
        n_extra = 2 * len(hedge_cols) + len(bet_cols)
        if n_extra:
            n = n_h + n_extra
            cov_full = np.zeros((n, n))
            cov_full[:n_h, :n_h] = cov
            cov = cov_full
            for token, cash, col in hedge_cols:
                values += [token, cash]
                mu += [0.0, 0.0]
                for k, row in enumerate(rows):
                    row += [col[k], 0.0]
            for value, drift, col in bet_cols:
                values.append(value)
                mu.append(drift)
                for k, row in enumerate(rows):
                    row.append(col[k])
        out = {"values": values, "mu": mu, "cov": cov.tolist(), "event_probs": probs, "event_deltas": rows,
               "event_corr": EVENT_CORR, "horizon_days": horizon_days, "events": events}
        flat = [not any(ev.deltas.get(h.id, 0.0) for h in holdings) for ev in events]
        if bet_cols and any(flat):
            # a market no holding moves with has no known link to the others: loading 0 (independent), else its YES
            # would cluster with the portfolio's bad outcomes
            loadings = [0.0 if f else (EVENT_CORR if x is None else x) for f, x in zip(flat, loadings)]
        if loadings and all(x is not None for x in loadings):  # fitted per-category copula loadings (Tier B)
            out["event_corr_vec"] = [float(x) for x in loadings]
        exits = exit_ratios(holdings)
        if any(exits):
            out["exit_ratio"] = exits + [0.0] * (len(values) - n_h)
        return out

    async def simulate(self, session: str, req: SimulationRequest, fast: bool = False) -> Simulation:
        a = await self.analysis(session, fast=fast)
        horizon = int(min(max(req.horizon_days or 90, 1), 1825))
        paths = int(min(max(req.paths or SIM_PATHS, 1000), 200_000))
        hedges = await self._default_hedges(session, a) if req.include_hedges else []
        extra = await self._override_events(session, a, req.prob_overrides)
        key = "risk:sim:" + hashlib.sha1(json.dumps(
            [a.key, round(a.built_at, 3), a.bets_tag, horizon, paths, sorted(req.prob_overrides.items()), hedges],
            default=str).encode()).hexdigest()

        async def compute() -> dict:
            inp = self.sim_inputs(a, horizon, req.prob_overrides, hedges, extra_events=extra)
            events = inp.pop("events")
            out = await asyncio.to_thread(self.engine.run, **inp, paths=paths, seed=SIM_SEED,
                                          student_t_df=self.t_df(horizon),
                                          **quant.engine_kwargs(self.engine, quant.risk_gamma(a.total)))
            return self._to_simulation(out, events, horizon, paths, a.total).model_dump(mode="json")

        return Simulation.model_validate(await cached(key, 60, compute))

    @staticmethod
    def t_df(horizon_days: float) -> float:
        """Student-t degrees of freedom of the diffusion at this horizon (fitted table, else STUDENT_T_DF)."""
        return quant.t_df(horizon_days, STUDENT_T_DF)

    # ------------------------------------------------------------ browser what-if model
    async def model(self, session: str, horizon_days: int = 90, fast: bool = False,
                    market_ids: list[str] | None = None) -> dict[str, Any]:
        """Simulation inputs for the in-browser engine (WebAssembly build of sidereon_engine): the exact inputs
        POST /risk/simulate uses for `horizon_days` (no overrides, no hedges) plus the parts its `buildInputs` needs
        to redo `sim_inputs` for any horizon and probability overrides (engine/src/whatif.rs).

        market_ids: markets outside the simulated top events to model as extra events (appended after them), the
        same on-the-fly events POST /risk/simulate adds for an override on such a market."""
        a = await self.analysis(session, fast=fast)
        horizon = int(min(max(horizon_days or 90, 1), 1825))
        ids = list(dict.fromkeys(m for m in market_ids or [] if m))[:6]
        extra = await self._override_events(session, a, dict.fromkeys(ids, 0.0)) if ids else []
        key = f"risk:model:{a.key}:{a.built_at:.3f}:{a.bets_tag}:{horizon}:{','.join(e.market.id for e in extra)}"

        async def compute() -> dict:
            return self._model(a, horizon, extra)

        return await cached(key, 300, compute)

    def _model(self, a: PortfolioAnalysis, horizon: int, extra: list[EventModel] | None = None) -> dict[str, Any]:
        from app.services.profile import held_index

        holdings = a.holdings
        inp = self.sim_inputs(a, horizon, extra_events=extra)
        events: list[EventModel] = inp.pop("events")
        profiles = [a.profiles[h.id] for h in holdings]
        risks = [a.risks.get(h.id) for h in holdings]
        cp = self.cov_model.parts_for(profiles, risks, horizon)
        corr, vol = cp.corr, cp.vol
        t_df = self.t_df(horizon)
        spec = []
        for ev in events:
            p = float(ev.market.prob_yes)
            spec.append({
                "market_id": ev.market.id, "question": ev.market.question, "prob_market": p,
                "prob": min(max(float(ev.market.prob_adj or p), 0.0), 1.0),
                "years_to_resolution": float(years_to(ev.market, floor_days=1.0, cap_days=3650.0)),
                "info_c": quant.info_arrival_c(ev.market.category),
                "flip": bool(ev.dollar_delta > 0),
                "deltas": [float(ev.deltas.get(h.id, 0.0)) for h in holdings],
            })
            if "event_corr_vec" in inp:
                spec[-1]["corr_loading"] = inp["event_corr_vec"][len(spec) - 1]
        index = {ev.market.id: k for k, ev in enumerate(events)}
        bets = [{"holding_id": b.id, "symbol": b.symbol, "market_id": b.market_id, "event": index[b.market_id],
                 "value_usd": float(b.value_usd), "shares": float(b.quantity),
                 "side": "yes" if held_index(b, events[index[b.market_id]].market) == 0 else "no"}
                for b in a.bets if b.market_id in index]
        exits = exit_ratios(holdings)
        return {
            "version": 1,
            "portfolio_key": a.key,
            "start_value_usd": round(a.total, 2),
            "horizon_days": horizon,
            "horizons": list(MODEL_HORIZONS),
            "paths": SIM_PATHS,
            "seed": SIM_SEED,
            "student_t_df": t_df,
            "event_corr": EVENT_CORR,
            "shrink": float(cp.shrink),
            "assets": [{"holding_id": h.id, "symbol": h.symbol, "name": h.name, "value_usd": float(h.value_usd)}
                       for h in holdings],
            "values": [float(h.value_usd) for h in holdings],
            "mu": [float(a.profiles[h.id].premium) for h in holdings],
            "vol": [float(x) for x in vol],
            "corr": [[float(x) for x in row] for row in corr],
            "events": spec,
            **({"exit_ratio": exits} if any(exits) else {}),
            "bets": bets,
            "inputs": {
                "values": [float(x) for x in inp["values"]],
                "mu": [float(x) for x in inp["mu"]],
                "cov": [[float(x) for x in row] for row in inp["cov"]],
                "event_probs": [float(x) for x in inp["event_probs"]],
                "event_deltas": [[float(x) for x in row] for row in inp["event_deltas"]],
                "event_corr": float(inp["event_corr"]),
                **({"event_corr_vec": inp["event_corr_vec"]} if "event_corr_vec" in inp else {}),
                **({"exit_ratio": inp["exit_ratio"]} if "exit_ratio" in inp else {}),
                "horizon_days": horizon,
                "paths": SIM_PATHS,
                "seed": SIM_SEED,
                "student_t_df": t_df,
                "market_ids": [e["market_id"] for e in spec],
                "questions": [e["question"] for e in spec],
            },
            "quant": self._quant_info(profiles, risks, cp),
        }

    def _quant_info(self, profiles: list[TickerProfile], risks: list[quant.AssetRisk | None],
                    cp: quant.CovParts) -> dict[str, Any]:
        """Where each vol came from, plus the horizon-dependent parts: `vol` and `student_t_df` hold for
        `horizon_days`; other horizons use vol_by_horizon / t_df_by_horizon (vols move from today's level toward
        the long run as the horizon grows)."""
        by_h = {str(h): [round(float(x), 6) for x in self.cov_model.parts_for(profiles, risks, h).vol]
                for h in MODEL_HORIZONS}
        return {
            "enabled": quant.enabled() and quant.get_pack() is not None,
            "gamma": quant.GAMMA,
            "vol_source": list(cp.sources),
            "vol_now": [round(float(x), 6) for x in cp.vol_now],
            "vol_long_run": [round(float(x), 6) for x in cp.vol_long_run],
            "vol_by_horizon": by_h,
            "t_df_by_horizon": {str(h): float(self.t_df(h)) for h in MODEL_HORIZONS},
            "history_weeks": [int(r.n_weeks) if r is not None else 0 for r in risks],
        }

    async def _override_events(self, session: str, a: PortfolioAnalysis,
                               overrides: dict[str, float]) -> list[EventModel]:
        """What-ifs on markets outside the simulated top events ("what if the Fed cuts in March?") are modelled on the
        fly: exposures from the same priors + cached LLM views, so the override actually moves the distribution."""
        simulated = {e.market.id for e in [e for e in a.events if not e.mechanical][:SIM_EVENTS]} | {
            b.market_id for b in a.bets}  # a held bet's market is always simulated
        out: list[EventModel] = []
        for mid in list(overrides)[:6]:
            if mid in simulated:
                continue
            try:
                _, ev = await self.event_for_market(session, mid)
            except Exception:
                log.warning("what-if market %s could not be modelled", mid, exc_info=True)
                ev = None
            if ev is not None:
                out.append(ev)
        return out

    def _to_simulation(self, out: dict, events: list[EventModel], horizon: int, paths: int, start: float) -> Simulation:
        shares = list(out.get("event_cvar_share") or [])
        contrib = [EventContribution(market_id=ev.market.id, question=ev.market.question,
                                     cvar_share=round(float(shares[k]), 4) if k < len(shares) else 0.0)
                   for k, ev in enumerate(events)]
        contrib.sort(key=lambda c: c.cvar_share, reverse=True)
        hist = [HistogramBin(lo=round(b[0], 2), hi=round(b[1], 2), count=int(b[2])) for b in out["histogram"]]
        return Simulation(
            horizon_days=horizon, paths=paths, start_value_usd=round(start, 2),
            percentiles={k: round(float(v), 2) for k, v in out["percentiles"].items()},
            histogram=hist, expected_usd=round(float(out["expected"]), 2),
            var95_usd=round(max(float(out["var95"]), 0.0), 2), cvar95_usd=round(max(float(out["cvar95"]), 0.0), 2),
            prob_loss_10pct=round(float(out["prob_loss_10pct"]), 4), prob_gain=round(float(out["prob_gain"]), 4),
            event_contributions=contrib, engine=out.get("engine", self.engine.name),
            elapsed_ms=round(float(out.get("elapsed_ms", 0.0)), 2),
            certainty_equivalent=_opt(out.get("certainty_equivalent"), 2),
            prob_drawdown_20=_opt(out.get("prob_drawdown_20"), 4),
            drawdown_p95=_opt(out.get("drawdown_p95"), 4),
            drawdown_median=_opt(out.get("drawdown_median"), 4),
            prob_recover=_opt(out.get("prob_recover"), 4),
        )

    async def _default_hedges(self, session: str, a: PortfolioAnalysis, n: int = 3) -> list[dict]:
        """The default hedge quote (automatic cost-aware size, 2% premium budget) on the top simulated events: the
        same sizing function as HedgeService, without network calls."""
        from app.services.hedge import DEFAULT_BUDGET_SHARE, size_outcome_hedge

        out = []
        for ev in [e for e in a.events if not e.mechanical][:n]:
            side, price, shares, _ = size_outcome_hedge(ev.dollar_delta, ev.market, None,
                                                        DEFAULT_BUDGET_SHARE * max(a.total, 0.0), wealth=a.total)
            if shares > 0:
                out.append({"market_id": ev.market.id, "side": side, "shares": shares, "price": round(price, 4)})
        return out

    async def allocation(self, session: str) -> list[AllocationSuggestion]:
        from app.services.allocation import AllocationAdvisor

        a = await self.analysis(session)
        key = f"risk:alloc:{a.key}"

        async def compute() -> list[dict]:
            advisor = AllocationAdvisor(self.c, self)
            return [s.model_dump(mode="json") for s in await advisor.suggest(session, a)]

        return [AllocationSuggestion.model_validate(x) for x in (await cached(key, 60, compute) or [])]
