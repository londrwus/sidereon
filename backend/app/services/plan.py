"""Sidereon's plan (GET /api/plan): a few small, stacked steps that make the portfolio's bad case better.

Proportionate by design: only deals that clear the bar are shown, led by what they are worth ("3 deals: $1.2k better
bad case, $85 more on average"); with none, the plan says the mix beats every deal today. The deals are a stack of steps (quant/03 sections 3.2, 4.3, 8), each judged on top of the ones before.

Every number comes from the same Monte Carlo as /risk/simulate (Rust engine, 20k paths, the model's seed) on ONE set
of engine inputs, so all runs share their random numbers and a before/after difference is the step's own effect:
  - the inputs carry a unit hedge column pair (token + premium cash leg, RiskService.sim_inputs) per protection
    candidate and one zero-vol cash column; a run switches steps on by scaling those values (0 = off).
  - protect candidates: up to 4 simulated events whose materiality tier is 'act' or 'watch' (services/materiality.py),
    'act' first then by worst-side loss, sized by HedgeService.quote (no coverage given: the cost-aware size
    theta* = 1 - W (c' - q) / (gamma q (1-q) V|Delta|); theta* = 0 means not worth insuring: no candidate).
  - trim candidates (into the user's own stablecoin/cash, never a broad index fund or cash, at most a third of a
    position): Euler-guided, the up to 3 holdings whose share of the bad tail (RC_i, worst 5% of paths) most exceeds
    their weight, trimmed toward a tail share of 1.5x the weight (quant/03 section 3.3); plus a drift trim of a single
    bet above 28% back toward 25%.
  - gain candidates (GainCandidate: steps that raise expected value; they may make the bad case worse):
      bet  a positive-EV prediction-market position: the side whose fair probability (the injected FAIR_PROB provider,
           else the calibrated Market.prob_adj) is above its ask after half spread and fees, on the simulated events
           and the markets the user already holds; sized by belief.kelly_stake with the CRRA Kelly fraction and cap
           (quant.kelly_scale: 1/gamma, 8%/gamma of the portfolio), net of shares already held, at most 2% of the
           market's liquidity. Simulated as a hedge column pair (token + premium cash leg) on the market's event, so
           the payoff keeps its correlation with the holdings; a market outside the simulated events is added as an
           extra event (a zero-delta one when no holding moves with it). Price-level (mechanical) markets are skipped:
           they are the holding's own price, not an independent event.
      add  cash/stablecoin into risky holdings: allocation.solve_min_cvar run in gain mode (buys only, funded from at
           most half of the cash, no holding past 25% unless a broad index fund) at 1/3, 2/3 and all of the largest
           achievable rise in expected return: the least-CVaR way to each return level. Each holding's buy at each
           level is one candidate; the certainty equivalent picks the dose.
      plug-ins  GAIN_SOURCES ("module:function", one line each) return GainCandidates built from BetLeg / MoveLeg /
           LockedLeg legs (locked arbitrage and fixed yield are LockedLegs: cost now, a sure payoff by the horizon).
    Gain steps spend cash: the stack's gain spend never exceeds the cash/stablecoin held plus what accepted trims raise.
  - stacking (greedy, quant/03 section 4.3): each round runs every remaining candidate ON TOP of the accepted steps and
    accepts the best marginal certainty-equivalent gain (CRRA, gamma = quant.risk_gamma(portfolio value)) while it exceeds
    max(0.05% of the portfolio, $10); protect and trim steps must also improve the bad case, gain steps only the
    certainty equivalent (so extra risk is taken only when it is worth it at this portfolio's gamma: a $1M portfolio
    rarely takes one, a $1k one more often); at most 5 steps; candidates sharing a group (one market, one holding) are
    alternatives. Without a certainty equivalent from the engine: marginal bad-case gain >= max($50, 0.5% of |bad
    case|), and no gain step. Step before/after are cumulative (the stack before it, the stack with it); with_plan is
    the full stack; `stack` lists the cumulative points from the start.
Copy is templated (no LLM). Cached 5 minutes per analysis key + horizon + coverage.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import inspect
import logging
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np

from app.core.cache import cached, get_cache
from app.domain.models import (
    HedgeQuote,
    HedgeQuoteRequest,
    Holding,
    Market,
    PlanMetrics,
    PlanResponse,
    PlanStackPoint,
    PlanStep,
    PlanTrade,
    ScenarioPnl,
)
from app.services import materiality, quant

log = logging.getLogger(__name__)

PLAN_TTL = 300
PROTECT_CANDIDATES = 4
MAX_STEPS = 5
COVERAGE_EVENTS = 3
CONCENTRATED = 0.28  # a single bet above this weight gets a drift trim candidate ...
TRIM_TO = 0.25  # ... back toward this weight
TRIM_MAX = 1 / 3  # a trim never sells more than a third of a position
EULER_TARGET = 1.5  # trim toward a bad-tail share of 1.5x the weight (quant/03 section 3.3)
EULER_TRIALS = 3
EULER_PATHS = 10_000
TAIL_BETA = 0.05
MIN_TRIM_WEIGHT = 0.04
MIN_GAIN_USD = 50.0  # bad-case rule, used only when the engine reports no certainty equivalent
MIN_GAIN_SHARE = 0.005
MIN_CE_SHARE = materiality.STEP_CE_SHARE  # a step must raise the certainty equivalent by 0.05% of the portfolio ...
MIN_CE_USD = materiality.STEP_CE_USD  # ... and by at least this much
QUOTE_WAIT = 1.2
NON_RISKY = {"cash", "stablecoin"}
GAIN_KINDS = ("bet", "add", "gain")
GAIN_CANDIDATES = 12  # gain candidates read per plan, the biggest expected profit first
ADD_CANDIDATES = 6  # of which cash-into-holding buys
BET_PRICE = (0.03, 0.97)  # outside: a lottery ticket or a nearly decided market
BET_MAX_DAYS = 365.0  # the sim books a bet's edge at its fair value: only markets that settle within a year
BET_LIQ_SHARE = 0.02  # a bet never takes more than 2% of the market's liquidity
BET_MIN_USD = 5.0  # Jupiter Prediction minimum order (profile.BOOST_MIN_USD)
ADD_MAX = 0.5  # an add never spends more than half of the cash / stablecoin
ADD_LEVELS = (1 / 3, 2 / 3, 1.0)  # shares of the largest achievable rise in expected return
ADD_SCENARIOS = 3000  # scenarios in the gain-mode CVaR LP (allocation.SCENARIOS)
SOURCE_WAIT = 2.0  # a plug-in gain source slower than this is skipped for this plan
# Plug-ins: "module:function" paths, loaded lazily (a module that is missing or fails to import is skipped). Each
# function takes a GainContext and returns GainCandidates (or an awaitable of them). One line per module, e.g.
# "app.services.fair_value:gain_candidates".
GAIN_SOURCES: tuple[str, ...] = (
    "app.services.opportunities:ladder_gain_candidates",
    "app.services.opportunities:arb_gain_candidates",
    "app.services.opportunities:drift_gain_candidates",
)
# Optional fair-probability provider, "module:function": Market -> fair P(YES) or None (no view: Market.prob_adj).
FAIR_PROB: str | None = None

_FILLERS = {"by", "in", "of", "to", "the", "a", "an", "against", "before", "on", "at", "for", "with", "and", "or",
            "x", "vs", "from", "than", "be", "will"}
_MONTHS = {m: m[:3] for m in ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                              "October", "November", "December")}
_NAME_SUFFIX = re.compile(r"[\s,]+(inc\.?|corp\.?|corporation|co\.?|ltd\.?|plc|holdings|class [a-c]|n\.?v\.?|s\.?a\.?|"
                          r"ag|se|common stock|ordinary shares)$", re.IGNORECASE)


# ------------------------------------------------------------------------------------------------ short copy
def short_event(question: str, max_chars: int = 30) -> str:
    """'Will China blockade Taiwan by December 31, 2027?' -> 'China blockade Taiwan in 2027' (word-cut, no '…')."""
    s = (question or "").strip().rstrip("?").strip()
    s = re.sub(r"^(will|does|do|is|are|can|has|have)\s+(there\s+be\s+(a|an)\s+)?(the\s+)?", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^(.{2,40}?)\s+be\s+(above|below|over|under|between|at least|at most)\b", r"\1 \2", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+(by|before)\s+(the\s+)?end\s+of\s+(\d{4})", r" in \3", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+(by|before)\s+dec(ember)?\.?\s+31,?\s+(\d{4})", r" in \3", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+(by|before)\s+dec(ember)?\.?\s+31\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(" + "|".join(_MONTHS) + r")\b", lambda m: _MONTHS[m.group(1).capitalize()], s, flags=re.IGNORECASE)
    s = re.sub(r"\$(\d{4,})(?:\.0+)?\b", lambda m: f"${int(m.group(1)):,}", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return "this event"
    s = s[0].upper() + s[1:]
    if len(s) <= max_chars:
        return s
    words: list[str] = []
    for w in s.split(" "):
        if len(" ".join([*words, w])) > max_chars:
            break
        words.append(w)
    while len(words) > 1 and words[-1].lower().strip(",") in _FILLERS:
        words.pop()
    return " ".join(words).rstrip(",") or s[:max_chars]


def short_name(h: Holding, max_chars: int = 14) -> str:
    """'NVIDIA Corporation' -> 'Nvidia'; long fund names fall back to the ticker."""
    name = (h.name or "").strip()
    for _ in range(2):
        name = _NAME_SUFFIX.sub("", name).strip()
    if not name or len(name) > max_chars or " " in name:  # "SPDR S&P 500", "Meta Platforms": the ticker reads better
        return h.symbol
    return name.capitalize() if name.isupper() and len(name) > 4 else name


def k_usd(x: float) -> str:
    """-20564 -> '−$20.6k' (UI minus sign)."""
    sign = "−" if x < 0 else ""
    v = abs(x)
    if v >= 1_000_000:
        return f"{sign}${v / 1_000_000:.1f}M"
    if v >= 1000:
        return f"{sign}${v / 1000:.1f}k"
    if v < 10:  # a small wallet's moves: "$0.04", not "$0"
        return f"{sign}${v:.2f}"
    return f"{sign}${v:,.0f}"


def usd(x: float) -> str:
    return f"${abs(x):,.0f}"


def _pct_label(w: float) -> str:
    return f"{w * 100:.0f}%" if w >= 0.095 else f"{w * 100:.1f}".rstrip("0").rstrip(".") + "%"


def why_line(gain: float, expected_cost: float | None) -> str:
    """One plain, non-advisory line for a step."""
    if expected_cost is None or expected_cost < 0.5:
        return f"Cuts your bad case by {usd(gain)} at about no expected cost."
    return f"Cuts your bad case by {usd(gain)} for {usd(expected_cost)} expected cost."


def _rank(step: Any) -> float:
    """Certainty-equivalent gain; bad-case gain when the engine reports no certainty equivalent."""
    return step.ce_gain_usd if step.ce_gain_usd is not None else step.gain_usd


def bad_side(ev: Any) -> str:
    """The outcome of an event that hurts the portfolio more."""
    return "yes" if ev.impact_yes_usd < ev.impact_no_usd else "no"


def worst_loss(ev: Any) -> float:
    return max(-min(ev.impact_yes_usd, ev.impact_no_usd), 0.0)


def hit_symbols(ev: Any, side: str, n: int = 3) -> list[str]:
    """Holdings that lose most when `side` happens, biggest first."""
    rows = sorted((x.impact_yes_usd if side == "yes" else x.impact_no_usd, x.symbol) for x in ev.exposures)
    out: list[str] = []
    for loss, sym in rows:
        if loss >= 0:
            break
        if sym not in out:
            out.append(sym)
        if len(out) == n:
            break
    return out


def gain_why_line(expected: float, bad_delta: float) -> str:
    """One plain line for a gain step: what it adds on average and what it does to the bad case."""
    head = f"Adds about {usd(expected)} on average"
    if bad_delta >= 0.5:
        return f"{head} and cuts your bad case by {usd(bad_delta)}."
    if bad_delta <= -0.5:
        return f"{head}; your bad case moves by {usd(bad_delta)}, a risk worth taking at your size."
    return f"{head} at about no extra risk."


def plan_headline(n_steps: int, gain_usd: float, expected_usd: float | None = None, n_gain: int = 0) -> str:
    """Leads with what the deals are worth: 'Your mix beats every deal today.' | '3 deals: $1.2k better bad case' |
    with gain steps '2 deals: $85 more on average' (or both: '...: $1.2k better bad case, $85 more on average')."""
    if n_steps <= 0:
        return "Your mix beats every deal today."
    head = f"{n_steps} deal{'s' if n_steps > 1 else ''}"
    better = f"{k_usd(max(gain_usd, 0.0))} better bad case"
    if n_gain <= 0 or expected_usd is None or expected_usd < 0.5:
        return f"{head}: {better}"
    more = f"{k_usd(expected_usd)} more on average"
    if n_gain >= n_steps or gain_usd < 0.5:
        return f"{head}: {more}"
    return f"{head}: {better}, {more}"


# ------------------------------------------------------------------------------------------------ gain hook
@dataclass
class BetLeg:
    """Buy `shares` outcome tokens of `side` at `price` (all-in ask per share). fair = the probability that `side`
    wins (None: the market's calibrated prob_adj); a fair probability different from the market's is simulated as a
    probability override on its event, so the holdings that move with it see the same view."""
    market: Market
    side: str  # "yes" | "no"
    shares: float
    price: float
    fair: float | None = None


@dataclass
class MoveLeg:
    """Sell `amount_usd` of one holding into another (holding ids of the analysed portfolio)."""
    from_id: str
    to_id: str
    amount_usd: float


@dataclass
class LockedLeg:
    """Pay `cost_usd` now, receive `payoff_usd` for sure by the horizon (locked arbitrage, fixed yield)."""
    cost_usd: float
    payoff_usd: float


@dataclass
class GainCandidate:
    """A gain-side plan step a source proposes; the plan simulates its legs and keeps it only when the certainty
    equivalent improves by the step bar. Copy fields are shown as is (why None: templated from the simulation)."""
    id: str
    title: str
    caption: str
    kind: str = "gain"  # "bet" | "add" | "gain"
    bets: list[BetLeg] = field(default_factory=list)
    moves: list[MoveLeg] = field(default_factory=list)
    locked: list[LockedLeg] = field(default_factory=list)
    group: str = ""  # candidates sharing a group are alternatives ("market:<id>", "holding:<id>"); "" = the id
    edge_usd: float = 0.0  # expected profit before risk: the pre-ranking key when there are too many candidates
    cost_usd: float | None = None  # shown cost (None: premiums + locked costs)
    payout_usd: float | None = None
    market_id: str | None = None
    image: str | None = None
    category: str | None = None
    prob: float | None = None
    symbol: str | None = None
    symbols: list[str] = field(default_factory=list)
    venue: str | None = None
    quote: HedgeQuote | None = None
    trade: PlanTrade | None = None
    cta: str = "Review"
    why: str | None = None

    @property
    def spend(self) -> float:
        """Cash the step uses: premiums, buys and locked costs."""
        return (sum(b.shares * b.price for b in self.bets) + sum(m.amount_usd for m in self.moves)
                + sum(x.cost_usd for x in self.locked))


@dataclass
class GainContext:
    """What a gain source sees."""
    session: str
    analysis: Any  # risk.PortfolioAnalysis
    horizon_days: int
    wealth: float
    gamma: float
    cash_usd: float  # cash + stablecoins held: the most the plan's gain steps spend together (plus trim proceeds)
    fair_yes: Callable[[Market], float]  # fair P(YES): the FAIR_PROB provider, else Market.prob_adj
    container: Any = None


GainSource = Callable[[GainContext], Any]  # -> Iterable[GainCandidate] | Awaitable[Iterable[GainCandidate]]


def load_hook(path: str | None) -> Any | None:
    """'module:attr' -> the attribute; None when the module or attribute is missing (a plug-in not written yet)."""
    if not path:
        return None
    mod, _, attr = path.partition(":")
    try:
        return getattr(importlib.import_module(mod), attr)
    except Exception:  # an optional plug-in never breaks the plan
        log.debug("plan: hook %s not available", path, exc_info=True)
        return None


def is_cash(h: Holding, prof: Any = None) -> bool:
    return h.asset_class in NON_RISKY or getattr(prof, "asset_class", None) in NON_RISKY


def bet_candidates(markets: Iterable[Market], ctx: GainContext, held: dict[tuple[str, str], float] | None = None,
                   skip: set[str] | None = None,
                   fair: Callable[[Market], float | None] | None = None) -> list[GainCandidate]:
    """Positive-EV outcome positions: per live market, the side whose fair probability beats its ask (mid + half
    spread + fee). Size: belief.kelly_stake on the fair probability with the CRRA Kelly fraction and cap
    (quant.kelly_scale), minus the shares of that side already held (held: (market_id, side) -> shares), at most
    BET_LIQ_SHARE of the market's liquidity and the cash held; under BET_MIN_USD: no candidate. A side whose
    opposite the user holds is skipped (the plan never argues against an open position). fair: a plug-in's own
    fair P(YES) (None or no view: ctx.fair_yes), so a source can reuse this sizing on its markets in one line."""
    from app.providers.markets.base import days_until
    from app.services.belief import kelly_stake
    from app.services.hedge import OUTCOME_FEE
    from app.services.market_quality import is_live
    from app.services.profile import side_ask

    held = held or {}
    skip = skip or set()
    fraction, cap = quant.kelly_scale(ctx.gamma)
    out: list[GainCandidate] = []
    seen: set[str] = set()
    for m in markets:
        if m.id in seen or m.id in skip or not is_live(m):
            continue
        seen.add(m.id)
        days = days_until(m.end_date)
        if days is None or days < 1.0 or days > BET_MAX_DAYS:
            continue
        try:
            view = fair(m) if fair is not None else None
            fair_yes = float(ctx.fair_yes(m) if view is None else view)
        except Exception:  # noqa: BLE001 - a provider error is no view
            fair_yes = float(m.prob_adj if m.prob_adj is not None else m.prob_yes)
        if not math.isfinite(fair_yes):
            continue
        fair_yes = min(max(fair_yes, 0.0), 1.0)
        for side in ("yes", "no"):
            other = "no" if side == "yes" else "yes"
            if held.get((m.id, other), 0.0) > 0:
                continue
            ask = min(side_ask(m, side) + OUTCOME_FEE, 0.99)
            p_side = fair_yes if side == "yes" else 1.0 - fair_yes
            if not BET_PRICE[0] <= ask <= BET_PRICE[1] or p_side <= ask:
                continue
            stake, _ = kelly_stake(p_side, ask, ctx.wealth, lam=1.0, fraction=fraction, cap=cap)
            stake -= held.get((m.id, side), 0.0) * ask
            if m.liquidity_usd:
                stake = min(stake, BET_LIQ_SHARE * float(m.liquidity_usd))
            stake = min(stake, ctx.cash_usd)
            if stake < BET_MIN_USD:
                continue
            shares = math.floor(stake / ask * 100) / 100
            cost = round(shares * ask, 2)
            short = short_event(m.question, 24)
            note = f"Buy {shares:,.0f} {side.upper()} shares at {ask * 100:.0f}c: pays {usd(shares)} if it happens."
            quote = HedgeQuote(
                instrument="outcome", market_id=m.id, question=m.question, side=side,  # type: ignore[arg-type]
                venue=m.venue, shares=shares, price=round(ask, 4), cost_usd=cost, payout_usd=round(shares, 2),
                protected_loss_usd=0.0, coverage=0.0, unhedged=ScenarioPnl(yes_usd=0.0, no_usd=0.0),
                hedged=ScenarioPnl(yes_usd=round((shares if side == "yes" else 0.0) - cost, 2),
                                   no_usd=round((shares if side == "no" else 0.0) - cost, 2)),
                executable_on_solana=_executable(m), note=note,
                expected_cost_usd=round(shares * (ask - p_side), 2),
            )
            out.append(GainCandidate(
                id=f"bet:{m.id}:{side}", kind="bet", title=f"{side.upper()} on {short}",
                caption=f"{p_side * 100:.0f}% FAIR · {ask * 100:.0f}C PRICE",
                bets=[BetLeg(m, side, shares, ask, p_side if abs(fair_yes - _prob_adj(m)) > 1e-9 else None)],
                group=f"market:{m.id}", edge_usd=round(shares * (p_side - ask), 2), cost_usd=cost,
                payout_usd=round(shares, 2), market_id=m.id, image=m.image, category=m.category,
                prob=round(float(m.prob_yes), 4), venue=m.venue, quote=quote,
            ))
    return out


def _prob_adj(m: Market) -> float:
    return float(m.prob_adj if m.prob_adj is not None else m.prob_yes)


def _executable(m: Market) -> bool:
    try:
        from app.services.profile import solana_executable

        return solana_executable(m)
    except Exception:  # noqa: BLE001
        return False


@dataclass(eq=False)
class _Cand:
    """A plan step candidate: a protection (index into the quoted pairs), a trim of one holding or a gain candidate
    (index into the plan's GainCandidates)."""
    kind: str  # "protect" | "rebalance" | "gain"
    pair: int | None = None
    holding: int | None = None
    w_from: float = 0.0
    w_to: float = 0.0
    reason: str = ""  # trims: "tail" (Euler) | "drift" (concentration)
    gain: int | None = None
    group: str = ""  # alternatives: once one is accepted, the others leave the pool


@dataclass
class _Accepted:
    cand: _Cand
    out: dict
    before: PlanMetrics  # the stack before this step
    after: PlanMetrics  # the stack with it
    gain: float  # marginal bad-case gain
    dce: float | None  # marginal certainty-equivalent gain


# ------------------------------------------------------------------------------------------------ service
class PlanServiceImpl:
    def __init__(self, container: Any, sources: Iterable[GainSource] | None = None,
                 fair_prob: Callable[[Market], float | None] | None = None) -> None:
        """sources / fair_prob: injected gain sources and fair-probability provider (default: GAIN_SOURCES and
        FAIR_PROB, loaded on first use)."""
        self.c = container
        self._background: set[asyncio.Future] = set()
        self._sources = list(sources) if sources is not None else None
        self._fair_prob = fair_prob

    def gain_sources(self) -> list[GainSource]:
        if self._sources is None:
            self._sources = [f for f in (load_hook(p) for p in GAIN_SOURCES) if callable(f)]
        return self._sources

    def fair_yes(self, m: Market) -> float:
        """Fair P(YES): the provider's view when it has one, else the calibrated market probability."""
        if self._fair_prob is None:
            hook = load_hook(FAIR_PROB)
            self._fair_prob = hook if callable(hook) else (lambda _m: None)
        try:
            v = self._fair_prob(m)
        except Exception:
            log.info("plan: fair probability failed for %s", m.id, exc_info=True)
            v = None
        return _prob_adj(m) if v is None or not math.isfinite(float(v)) else min(max(float(v), 0.0), 1.0)

    @property
    def risk(self):
        return self.c.risk

    async def plan(self, session: str, horizon_days: int = 90, coverage: float | None = None) -> PlanResponse:
        """coverage None (default) = automatic, cost-aware hedge sizes; a number fixes the share of each swing."""
        horizon = int(min(max(horizon_days or 90, 1), 365))
        coverage = None if coverage is None else round(float(min(max(coverage, 0.05), 1.0)), 2)
        a = await self.risk.analysis(session, fast=True)
        if not a.holdings or a.total <= 0:
            return self._empty(horizon, max(a.total, 0.0))
        key = self._key(a, horizon, coverage)

        async def compute() -> dict:
            return (await self._compute(session, a, horizon, coverage)).model_dump(mode="json")

        return PlanResponse.model_validate(await cached(key, PLAN_TTL, compute))

    @staticmethod
    def _key(a: Any, horizon: int, coverage: float | None) -> str:
        # prediction positions stay out of the risk key but count as protection already held
        held = sorted((h.market_id or "", h.symbol, round(h.quantity, 2)) for h in a.portfolio.holdings
                      if h.asset_class == "prediction")
        tag = hashlib.sha1(repr(held).encode()).hexdigest()[:10]
        return f"plan:v6:{a.key}:{tag}:{horizon}:{'auto' if coverage is None else coverage}"

    async def cached_covers(self, session: str, a: Any) -> set[str] | None:
        """Market ids the default plan (90 days, automatic sizes) covers, from the cache only (None: no plan yet).
        /risk/events and /overview settle their 'act' tiers with it (materiality.settle)."""
        raw = await get_cache().get(self._key(a, materiality.PLAN_HORIZON_DAYS, None))
        if not isinstance(raw, dict):
            return None
        return {s.get("market_id") for s in raw.get("steps") or [] if s.get("kind") == "protect" and s.get("market_id")}

    @staticmethod
    def _empty(horizon: int, start: float) -> PlanResponse:
        flat = PlanMetrics(p50_usd=round(start, 2), p5_usd=round(start, 2), bad_case_usd=0.0, prob_loss_10pct=0.0)
        return PlanResponse(horizon_days=horizon, start_value_usd=round(start, 2), baseline=flat, with_plan=flat,
                            gain_usd=0.0, cost_usd=0.0, payout_usd=0.0, coverage_now=0.0, coverage_with_plan=0.0,
                            upside_kept=1.0, steps=[], verdict="fine", headline=plan_headline(0, 0.0),
                            stack=[PlanStackPoint(label="Now", bad_case_usd=0.0, p5_usd=round(start, 2))])

    # -------------------------------------------------------------------------------- candidates
    def _sim_events(self, a: Any) -> list[Any]:
        from app.services.risk import SIM_EVENTS

        return [e for e in a.events if not e.mechanical][:SIM_EVENTS]

    async def _quotes(self, session: str, a: Any, cands: list[Any],
                      coverage: float | None) -> list[HedgeQuote | None]:
        """HedgeService quotes for the candidates, waiting at most QUOTE_WAIT: a quote still busy (a cold, throttled
        Jupiter tradability lookup) is replaced by the same sizing computed locally and finishes in the background,
        so the next plan and the hedge ticket find it cached."""
        tasks = [asyncio.ensure_future(self.c.hedge.quote(session, HedgeQuoteRequest(market_id=ev.market.id,
                                                                                      coverage=coverage)))
                 for ev in cands]
        if tasks:
            await asyncio.wait(tasks, timeout=QUOTE_WAIT)
        out: list[HedgeQuote | None] = []
        for ev, task in zip(cands, tasks):
            if not task.done():
                self._background.add(task)
                task.add_done_callback(self._settle)
                out.append(self._local_quote(a, ev, coverage))
                continue
            try:
                q = task.result()
            except Exception:
                log.warning("plan: no quote for %s", ev.market.id, exc_info=True)
                out.append(None)
                continue
            ok = q.instrument == "outcome" and q.shares > 0 and q.cost_usd > 0 and q.market_id == ev.market.id
            out.append(q if ok else None)
        return out

    def _settle(self, task: asyncio.Future) -> None:
        self._background.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.info("plan: background quote failed: %s", task.exception())

    def _local_quote(self, a: Any, ev: Any, coverage: float | None) -> HedgeQuote | None:
        """HedgeService's outcome sizing without network calls; Solana execution from the index flag."""
        from app.services.hedge import (
            DEFAULT_BUDGET_SHARE,
            jupiter_market_id,
            outcome_price,
            outcome_theta,
            size_outcome_hedge,
        )

        m = ev.market
        if abs(ev.dollar_delta) < 1.0:
            return None
        wealth = max(a.total, 0.0)
        side, price, shares, _ = size_outcome_hedge(ev.dollar_delta, m, coverage, DEFAULT_BUDGET_SHARE * wealth,
                                                    wealth=wealth)
        if shares <= 0:
            return None
        idx = self.c.market_index
        current = idx.get_cached(m.id) if hasattr(idx, "get_cached") else None
        flag = (current or m).solana
        executable = bool(flag and flag.tradable) and jupiter_market_id(m, m.id) is not None
        cost = shares * price
        hy = ev.impact_yes_usd - cost + (shares if side == "yes" else 0.0)
        hn = ev.impact_no_usd - cost + (shares if side == "no" else 0.0)
        return HedgeQuote(
            instrument="outcome", market_id=m.id, question=m.question, side=side,  # type: ignore[arg-type]
            venue="jupiter" if executable else m.venue, shares=round(shares, 2), price=round(price, 4),
            cost_usd=round(cost, 2), payout_usd=round(shares, 2), protected_loss_usd=round(shares - cost, 2),
            coverage=round(min(shares / abs(ev.dollar_delta), 1.0), 4),
            unhedged=ScenarioPnl(yes_usd=round(ev.impact_yes_usd, 2), no_usd=round(ev.impact_no_usd, 2)),
            hedged=ScenarioPnl(yes_usd=round(hy, 2), no_usd=round(hn, 2)), executable_on_solana=executable,
            note=f"Buy {shares:,.0f} {side.upper()} shares at {price * 100:.0f}c: pays {usd(shares)} if it happens.",
            theta=round(outcome_theta(ev.dollar_delta, m, wealth), 4),
            expected_cost_usd=round(shares * (price - outcome_price(ev.dollar_delta, m)[2]), 2),
        )

    # -------------------------------------------------------------------------------- trims
    @staticmethod
    def _diversifier(h: Holding, prof: Any) -> bool:
        """Cash, stablecoins and broad index funds: the holdings a trim never targets."""
        cls = getattr(prof, "asset_class", None)
        if h.asset_class in NON_RISKY or cls in NON_RISKY:
            return True
        return (h.asset_class == "etf" or cls == "etf") and getattr(prof, "sector", None) == "broad"

    def _scenarios(self, a: Any, horizon: int) -> np.ndarray | None:
        """Simple returns per holding on EULER_PATHS paths of the plan's model (paths x holdings)."""
        from app.services.risk import SIM_SEED

        try:
            inp = self.risk.sim_inputs(a, horizon)
            r = self.risk.engine.scenarios(inp["values"], inp["mu"], inp["cov"], inp["event_probs"],
                                           inp["event_deltas"], inp["event_corr"], horizon, EULER_PATHS, SIM_SEED,
                                           self.risk.t_df(horizon), event_corr_vec=inp.get("event_corr_vec"),
                                           exit_ratio=inp.get("exit_ratio")) - 1.0
        except Exception:
            log.warning("plan: no scenarios", exc_info=True)
            return None
        r = np.asarray(r, dtype=float)
        n_h = len(a.holdings)
        # held bets (columns after the holdings) are not holdings a step can trim
        return r[:, :n_h] if r.ndim == 2 and r.shape[1] == n_h + len(getattr(a, "bets", [])) else None

    def _tail_shares(self, a: Any, horizon: int, r: np.ndarray | None = None) -> np.ndarray | None:
        """Euler shares of the bad tail per holding (quant/03 section 3.3): RC_i = V_i E[-r_i | worst 5%] / CVaR."""
        r = self._scenarios(a, horizon) if r is None else r
        if r is None:
            return None
        values = np.asarray([h.value_usd for h in a.holdings], dtype=float)
        pnl = r @ values
        tail = pnl <= np.quantile(pnl, TAIL_BETA)
        cvar = -float(pnl[tail].mean())
        if not cvar > 0:
            return None
        return values * -r[tail].mean(axis=0) / cvar

    def _trim_candidates(self, a: Any, horizon: int, r: np.ndarray | None = None) -> list[_Cand]:
        """Euler-guided trims (the holdings whose share of the bad tail most exceeds their weight, toward a share of
        EULER_TARGET x the weight) plus small drift trims of a concentrated single bet back to TRIM_TO. Never a broad
        index fund or cash; at most a third of a position; into the user's stablecoin/cash."""
        total = a.total
        rc = self._tail_shares(a, horizon, r)
        out: list[_Cand] = []
        eligible = [i for i, h in enumerate(a.holdings)
                    if h.value_usd > 0 and h.value_usd / total >= MIN_TRIM_WEIGHT
                    and not self._diversifier(h, a.profiles.get(h.id))]
        if rc is not None and len(rc) == len(a.holdings):
            ratios = sorted(((float(rc[i]) / (a.holdings[i].value_usd / total), i) for i in eligible), reverse=True)
            for b, i in ratios[:EULER_TRIALS]:
                if b <= 1.0:
                    break
                w = a.holdings[i].value_usd / total
                f = min(TRIM_MAX, max(1.0 - EULER_TARGET / b, TRIM_MAX / 2))
                out.append(_Cand("rebalance", holding=i, w_from=w, w_to=round(w * (1 - f), 4), reason="tail",
                                 group=f"holding:{a.holdings[i].id}"))
        for i in eligible:
            w = a.holdings[i].value_usd / total
            if w > CONCENTRATED and not any(c.holding == i for c in out):
                out.append(_Cand("rebalance", holding=i, w_from=w, w_to=round(max(TRIM_TO, w * (1 - TRIM_MAX)), 4),
                                 reason="drift", group=f"holding:{a.holdings[i].id}"))
        return out

    # -------------------------------------------------------------------------------- gain candidates
    def _context(self, session: str, a: Any, horizon: int) -> GainContext:
        cash = sum(h.value_usd for h in a.holdings if h.value_usd > 0 and is_cash(h, a.profiles.get(h.id)))
        return GainContext(session=session, analysis=a, horizon_days=horizon, wealth=a.total,
                           gamma=quant.risk_gamma(a.total), cash_usd=float(cash), fair_yes=self.fair_yes,
                           container=self.c)

    async def _markets(self, ids: Iterable[str]) -> dict[str, Market]:
        """Markets by id: the index's cached copy, else a lookup that waits at most QUOTE_WAIT."""
        idx = getattr(self.c, "market_index", None)
        out: dict[str, Market] = {}
        if idx is None:
            return out
        for mid in dict.fromkeys(ids):
            m = idx.get_cached(mid) if hasattr(idx, "get_cached") else None
            if m is None:
                try:
                    m = await asyncio.wait_for(idx.get(mid), timeout=QUOTE_WAIT)
                except Exception:  # noqa: BLE001 - a market we cannot price is no candidate
                    m = None
            if m is not None:
                out[mid] = m
        return out

    async def _gain_candidates(self, ctx: GainContext) -> list[GainCandidate]:
        """Bets on the simulated events and the markets the user holds (net of the shares held), plus the plug-ins.
        A bet on a market a protect candidate covers is its alternative (same group): the stack keeps the better."""
        from app.services.profile import held_index

        a = ctx.analysis
        preds = [h for h in a.portfolio.holdings if h.asset_class == "prediction" and h.market_id]
        markets: dict[str, Market] = {e.market.id: e.market for e in a.events if not e.mechanical}
        fetched = await self._markets(h.market_id for h in preds)
        held: dict[tuple[str, str], float] = {}
        for h in preds:
            m = fetched.get(h.market_id or "")
            if m is None:
                continue
            side = "yes" if held_index(h, m) == 0 else "no"
            held[(m.id, side)] = held.get((m.id, side), 0.0) + max(h.quantity, 0.0)
            markets.setdefault(m.id, m)
        mechanical = {e.market.id for e in a.events if e.mechanical}
        bets = bet_candidates([m for mid, m in markets.items() if mid not in mechanical], ctx, held)
        return bets + await self._run_sources(ctx)

    async def _run_sources(self, ctx: GainContext) -> list[GainCandidate]:
        async def one(src: GainSource) -> list[GainCandidate]:
            try:
                res = src(ctx)
                if inspect.isawaitable(res):
                    res = await asyncio.wait_for(res, SOURCE_WAIT)
                return [g for g in res or [] if isinstance(g, GainCandidate)]
            except Exception:  # a plug-in never breaks the plan
                log.warning("plan: gain source %r failed", src, exc_info=True)
                return []

        found = await asyncio.gather(*(one(s) for s in self.gain_sources()))
        return [g for part in found for g in part]

    def _add_candidates(self, a: Any, r: np.ndarray | None, horizon: int = 90) -> list[GainCandidate]:
        """Cash into risky holdings: allocation.solve_min_cvar in gain mode (buys only, funded from at most ADD_MAX of
        the cash/stablecoin, no holding past TRIM_TO unless a broad index fund), the least-CVaR portfolio at each of
        ADD_LEVELS of the largest achievable rise in expected return. Each holding's buy at each level is one
        candidate (a holding's alternatives share a group), funded from the biggest cash holdings first. The LP's
        scenarios are recentred on the model's own expected returns exp(mu T) - 1: a few thousand fat-tailed paths
        put the sample mean of a crypto alt several points off, the shape of the tail is what the LP needs from them."""
        from app.services.allocation import MIN_TRADE, solve_min_cvar

        holdings = a.holdings
        total = a.total
        if r is None or total <= 0 or r.shape[1] != len(holdings):
            return []
        values = np.asarray([h.value_usd for h in holdings], dtype=float)
        w0 = values / total
        cash = [i for i, h in enumerate(holdings) if h.value_usd > 0 and is_cash(h, a.profiles.get(h.id))]
        if not cash:
            return []
        try:
            mu = np.asarray(self.risk.sim_inputs(a, horizon)["mu"][:len(holdings)], dtype=float)
        except Exception:
            log.warning("plan: no drift for the add candidates", exc_info=True)
            return []
        mean_r = np.expm1(mu * max(horizon, 1) / 365.0)
        r = r[:ADD_SCENARIOS]
        r = r - r.mean(axis=0) + mean_r
        lo, hi = w0.copy(), w0.copy()
        for i in cash:
            lo[i] = w0[i] * (1.0 - ADD_MAX)
        for i, h in enumerate(holdings):
            if i in cash or h.value_usd <= 0:  # perp shorts stay put
                continue
            cap = 1.0 if self._diversifier(h, a.profiles.get(h.id)) else TRIM_TO
            if w0[i] < cap and mean_r[i] > 0:
                hi[i] = cap
        # the largest rise in expected return the cash can buy (net of what the cash itself earns)
        try:
            from scipy.optimize import linprog

            top = linprog(-mean_r, A_eq=np.ones((1, len(holdings))), b_eq=[1.0], bounds=list(zip(lo, hi)),
                          method="highs")
        except Exception:
            log.warning("plan: no return ceiling for the add candidates", exc_info=True)
            return []
        dmax = float(-top.fun - mean_r @ w0) if top.success else 0.0
        if dmax <= 1e-9:
            return []
        floor = max(MIN_TRADE * total, BET_MIN_USD)
        box = list(zip(lo.tolist(), hi.tolist()))
        sizes: dict[int, list[float]] = {}
        for level in ADD_LEVELS:
            w = solve_min_cvar(r, w0, turnover=2.0, eps=-level * dmax * (1.0 - 1e-6), bounds=box)
            if w is None:
                continue
            for i in range(len(holdings)):
                amount = round(float(w[i] - w0[i]) * total, 2)
                if i in cash or amount < floor:
                    continue
                prev = sizes.setdefault(i, [])
                if not any(abs(amount - x) <= 0.1 * x for x in prev):
                    prev.append(amount)
        order = sorted(cash, key=lambda j: -values[j])
        src = holdings[order[0]]
        out: list[GainCandidate] = []
        for i, amounts in sizes.items():
            h = holdings[i]
            label = next((acc.label for acc in a.portfolio.accounts if acc.id == h.account_id), None)
            for amount in amounts:
                legs, need = [], amount
                for j in order:
                    take = round(min(need, values[j] * ADD_MAX), 2)
                    if take > 0:
                        legs.append(MoveLeg(holdings[j].id, h.id, take))
                        need = round(need - take, 2)
                    if need <= 0:
                        break
                w_to = (values[i] + amount) / total
                out.append(GainCandidate(
                    id=f"add:{h.symbol}", kind="add", title=f"Add {k_usd(amount)} to {short_name(h)}",
                    caption=f"FROM {src.symbol} · {_pct_label(w0[i])} → {_pct_label(w_to)}", moves=legs,
                    group=f"holding:{h.id}", edge_usd=round(amount * float(mean_r[i] - mean_r[order[0]]), 2),
                    cost_usd=0.0,
                    symbol=h.symbol, symbols=[h.symbol, src.symbol], cta="Show me",
                    trade=PlanTrade(symbol=src.symbol, into=h.symbol, amount_usd=amount,
                                    from_weight=round(float(w0[i]), 4), to_weight=round(float(w_to), 4),
                                    account_label=label),
                ))
        out.sort(key=lambda g: -g.edge_usd)
        return out[:ADD_CANDIDATES]

    def _valid_gains(self, a: Any, gains: Iterable[GainCandidate]) -> list[GainCandidate]:
        """Drop candidates the simulation cannot read faithfully (unknown holdings, price-level markets, bad numbers);
        the biggest expected profits first, at most GAIN_CANDIDATES."""
        ids = {h.id for h in a.holdings}
        mechanical = {e.market.id for e in a.events if e.mechanical}
        out: list[GainCandidate] = []
        seen: set[str] = set()
        for g in gains:
            ok_bets = all(b.market.id not in mechanical and b.side in ("yes", "no") and b.shares > 0
                          and 0 < b.price < 1 for b in g.bets)
            ok_moves = all(m.from_id in ids and m.to_id in ids and m.from_id != m.to_id and m.amount_usd > 0
                           for m in g.moves)
            ok_locked = all(x.cost_usd >= 0 and math.isfinite(x.cost_usd) and math.isfinite(x.payoff_usd)
                            for x in g.locked)
            key = f"{g.id}:{g.spend:.2f}"
            if not (ok_bets and ok_moves and ok_locked) or not (g.bets or g.moves or g.locked) or key in seen:
                continue
            if g.kind not in GAIN_KINDS:
                g.kind = "gain"
            seen.add(key)
            out.append(g)
        out.sort(key=lambda g: -g.edge_usd)
        return out[:GAIN_CANDIDATES]

    # -------------------------------------------------------------------------------- compute
    async def _compute(self, session: str, a: Any, horizon: int, coverage: float | None) -> PlanResponse:
        total = a.total
        sim_events = self._sim_events(a)
        tiers = {e.market.id: materiality.assess_event(e, total, horizon) for e in sim_events}
        cands = sorted((e for e in sim_events if worst_loss(e) > 0 and tiers[e.market.id].tier != "quiet"),
                       key=lambda e: (materiality.TIER_RANK[tiers[e.market.id].tier], worst_loss(e)),
                       reverse=True)[:PROTECT_CANDIDATES]
        ctx = self._context(session, a, horizon)
        quotes, gains = await asyncio.gather(self._quotes(session, a, cands, coverage),
                                             self._gain_candidates(ctx))
        pairs = [(ev, q) for ev, q in zip(cands, quotes) if q is not None]
        return await asyncio.to_thread(self._build, a, horizon, pairs, tiers, gains, ctx.cash_usd)

    def _build(self, a: Any, horizon: int, pairs: list[tuple[Any, HedgeQuote]], tiers: dict[str, Any],
               gains: Iterable[GainCandidate] = (), cash_usd: float = 0.0) -> PlanResponse:
        r = self._scenarios(a, horizon)
        gains = self._valid_gains(a, [*gains, *self._add_candidates(a, r, horizon)])
        runs = self._simulate(a, horizon, pairs, gains)
        runs["cash"] = cash_usd
        gains = runs["gains"]
        cands = [_Cand("protect", pair=j, group=f"market:{ev.market.id}") for j, (ev, _) in enumerate(pairs)]
        cands += self._trim_candidates(a, horizon, r)
        cands += [_Cand("gain", gain=k, group=g.group or g.id) for k, g in enumerate(gains)]
        return self._assemble(a, horizon, pairs, cands, runs, tiers, gains)

    @staticmethod
    def _flat_event(m: Market) -> Any:
        """A market no holding moves with, as a simulated event (zero deltas): only a bet on it pays."""
        from app.services.risk import EventModel

        return EventModel(market=m, factor=None, exposures=[], deltas={}, estimates={}, mechanical=False,
                          dollar_delta=0.0, impact_yes_usd=0.0, impact_no_usd=0.0, risk_score=0.0)

    def _simulate(self, a: Any, horizon: int, pairs: list[tuple[Any, HedgeQuote]],
                  gains: list[GainCandidate] | None = None) -> dict[str, Any]:
        """Engine inputs shared by every run (common random numbers): the plain baseline ('exact', the numbers the
        cone shows), the CRN baseline ('base') and a runner for any set of steps. Columns after the holdings: a unit
        hedge pair per protect candidate, then per bet leg, the held bets (always on), a zero-vol column per locked
        leg, the trims' cash."""
        from app.services.risk import SIM_PATHS, SIM_SEED

        gains = list(gains or [])
        t_df = self.risk.t_df(horizon)
        ce_kw = quant.engine_kwargs(self.risk.engine, quant.risk_gamma(a.total))
        n_h = len(a.holdings)
        n_b = len(getattr(a, "bets", []))
        held_events = getattr(a, "bet_events", {})
        unit = [{"market_id": ev.market.id, "side": q.side, "shares": 1.0, "price": q.price} for ev, q in pairs]
        sim_ids = {e.market.id for e in self._sim_events(a)}
        by_id = {e.market.id: e for e in a.events if not e.mechanical}
        extra: list[Any] = []
        overrides: dict[str, float] = {}
        bet_legs: list[tuple[int, BetLeg]] = []
        for k, g in enumerate(gains):
            for leg in g.bets:
                mid = leg.market.id
                if mid not in sim_ids and all(e.market.id != mid for e in extra):
                    extra.append(by_id.get(mid) or held_events.get(mid) or self._flat_event(leg.market))
                if leg.fair is not None:
                    overrides.setdefault(mid, leg.fair if leg.side == "yes" else 1.0 - leg.fair)
                bet_legs.append((k, leg))
        units = unit + [{"market_id": leg.market.id, "side": leg.side, "shares": 1.0, "price": leg.price}
                        for _, leg in bet_legs]
        inp = self.risk.sim_inputs(a, horizon, prob_overrides=overrides or None, hedges=units,
                                   extra_events=extra or None)
        if bet_legs and len(inp["values"]) - n_h - n_b != 2 * len(units):  # a bet without its event: drop the bets
            log.warning("plan: bet columns missing; gain bets skipped")
            gains = [g for g in gains if not g.bets]
            bet_legs, units = [], unit
            inp = self.risk.sim_inputs(a, horizon, hedges=unit)
        events = inp.pop("events")
        flat = {e.market.id for e in extra if not e.deltas}
        if bet_legs and flat:
            # a market no holding moves with has no known link to the others: copula loading 0 (independent), else
            # its YES would cluster with the portfolio's bad outcomes and a bet on it would pass for a hedge
            vec = inp.get("event_corr_vec") or [float(inp["event_corr"])] * len(events)
            inp["event_corr_vec"] = [0.0 if e.market.id in flat else float(x) for e, x in zip(events, vec)]
        values = list(inp["values"])
        if len(values) - n_h - n_b != 2 * len(units):  # a hedge without a simulated event: protect steps cannot be read
            log.warning("plan: hedge columns missing (%s values for %s holdings, %s hedges)", len(values), n_h,
                        len(units))
            pairs[:] = []
            gains = [g for g in gains if not g.bets]
            bet_legs, unit, units = [], [], []
            inp = self.risk.sim_inputs(a, horizon)
            inp.pop("events")
            values = list(inp["values"])
        unit_vals = values[n_h:]
        # one zero-vol column per locked leg, then one zero-vol cash column for the trims (value 0 when off)
        locked = [(k, leg) for k, g in enumerate(gains) for leg in g.locked]
        n = len(values)
        n_all = n + len(locked) + 1
        cov = np.zeros((n_all, n_all))
        cov[:n, :n] = np.asarray(inp["cov"], dtype=float)
        cash = n_all - 1
        held = n - n_b  # first held-bet column: those stay in every run, like the holdings
        base = ([float(v) for v in values[:n_h]] + [0.0] * (held - n_h) + [float(v) for v in values[held:]]
                + [0.0] * (n_all - n))
        mu = list(inp["mu"]) + [0.0] * (n_all - n)
        deltas = [list(row) + [0.0] * (n_all - n) for row in inp["event_deltas"]]
        common = {"mu": mu, "cov": cov.tolist(), "event_probs": inp["event_probs"], "event_deltas": deltas,
                  "event_corr": inp["event_corr"], "horizon_days": horizon, "paths": SIM_PATHS, "seed": SIM_SEED,
                  "student_t_df": t_df, **ce_kw}
        if "event_corr_vec" in inp:
            common["event_corr_vec"] = inp["event_corr_vec"]
        if "exit_ratio" in inp:
            common["exit_ratio"] = list(inp["exit_ratio"]) + [0.0] * (n_all - n)
        index = {h.id: i for i, h in enumerate(a.holdings)}
        bet_cols: dict[int, list[tuple[int, float]]] = {}
        for u, (k, leg) in enumerate(bet_legs, start=len(unit)):
            bet_cols.setdefault(k, []).append((u, leg.shares))
        lock_cols: dict[int, list[tuple[int, float]]] = {}
        for c, (k, leg) in enumerate(locked, start=n):
            lock_cols.setdefault(k, []).append((c, leg.payoff_usd - leg.cost_usd))

        def vals(protect: Iterable[int] = (), trims: Iterable[tuple[int, float]] = (),
                 gain: Iterable[int] = ()) -> list[float]:
            v = list(base)
            for j in protect:
                shares = pairs[j][1].shares
                v[n_h + 2 * j] = unit_vals[2 * j] * shares
                v[n_h + 2 * j + 1] = unit_vals[2 * j + 1] * shares
            for i, amount in trims:
                v[i] -= amount
                v[cash] += amount
            for k in gain:
                for u, shares in bet_cols.get(k, []):
                    v[n_h + 2 * u] += unit_vals[2 * u] * shares
                    v[n_h + 2 * u + 1] += unit_vals[2 * u + 1] * shares
                for mv in gains[k].moves:
                    v[index[mv.from_id]] -= mv.amount_usd
                    v[index[mv.to_id]] += mv.amount_usd
                for c, net in lock_cols.get(k, []):
                    v[c] += net
            return v

        def run(v: list[float]) -> dict:
            return self.risk.engine.run(values=v, **common)

        exact = self.risk.sim_inputs(a, horizon)  # the plain /risk/simulate inputs: the numbers the cone shows
        exact.pop("events")
        return {"exact": self.risk.engine.run(**exact, paths=SIM_PATHS, seed=SIM_SEED, student_t_df=t_df),
                "base": run(base), "vals": vals, "run": run, "gains": gains, "spend": [g.spend for g in gains]}

    @staticmethod
    def _raw(out: dict) -> tuple[float, float, float]:
        p = out["percentiles"]
        return float(p["p50"]), float(p["p5"]), float(out["prob_loss_10pct"])

    @staticmethod
    def _expected(out: dict) -> float | None:
        x = out.get("expected")
        try:
            v = float(x)
        except (TypeError, ValueError):
            return None
        return v if math.isfinite(v) else None

    def _metrics_fn(self, runs: dict[str, Any], start: float):
        """Metrics of a common-random-numbers run, shifted by (plain baseline - CRN baseline): the extra zero columns
        change the random stream a little, and the baseline shown must equal /risk/simulate (and the cone)."""
        e50, e5, ep = self._raw(runs["exact"])
        b50, b5, bp = self._raw(runs["base"])

        def metrics(out: dict) -> PlanMetrics:
            p50, p5, pl = self._raw(out)
            p50, p5, pl = p50 + e50 - b50, p5 + e5 - b5, min(max(pl + ep - bp, 0.0), 1.0)
            return PlanMetrics(p50_usd=round(p50, 2), p5_usd=round(p5, 2), bad_case_usd=round(p5 - start, 2),
                               prob_loss_10pct=round(pl, 4))

        return metrics

    def _greedy(self, a: Any, cands: list[_Cand], runs: dict[str, Any]) -> list[_Accepted]:
        """Stack steps greedily: every round runs each remaining candidate ON TOP of the accepted ones (same seed, so
        differences are paired) and accepts the best marginal certainty-equivalent gain while it exceeds the step bar
        max(0.05% of the portfolio, $10); protect and trim steps must also improve the bad case. Gain steps need the
        engine's certainty equivalent and fit the cash budget (cash held + accepted trims). At most MAX_STEPS; one
        step per group (a market, a holding)."""
        start = a.total
        metrics = self._metrics_fn(runs, start)
        cur_out = runs["base"]
        cur = metrics(cur_out)
        gamma = quant.risk_gamma(start)
        cur_ce = quant.certainty_equivalent(cur_out, gamma)
        bar = materiality.step_bar(start)
        floor = max(MIN_GAIN_USD, MIN_GAIN_SHARE * abs(cur.bad_case_usd))
        spends = runs.get("spend") or []
        cash = float(runs.get("cash") or 0.0)
        accepted: list[_Accepted] = []
        remaining = list(cands)

        def run_with(extra: _Cand) -> dict:
            chosen = [x.cand for x in accepted] + [extra]
            prot = [c.pair for c in chosen if c.pair is not None]
            trims = [(c.holding, (c.w_from - c.w_to) * start) for c in chosen if c.holding is not None]
            gain = [c.gain for c in chosen if c.gain is not None]
            return runs["run"](runs["vals"](prot, trims, gain) if gain else runs["vals"](prot, trims))

        while remaining and len(accepted) < MAX_STEPS:
            best: tuple[float, _Accepted, float | None] | None = None
            used = sum(spends[x.cand.gain] for x in accepted if x.cand.gain is not None)
            budget = cash + sum((x.cand.w_from - x.cand.w_to) * start for x in accepted if x.cand.holding is not None)
            for c in remaining:
                if c.gain is not None and (cur_ce is None or used + spends[c.gain] > budget + 0.01):
                    continue
                out = run_with(c)
                after = metrics(out)
                gain = round(after.bad_case_usd - cur.bad_case_usd, 2)
                ce = quant.certainty_equivalent(out, gamma)
                if c.gain is not None:
                    if ce is None:
                        continue
                    dce = round(ce - cur_ce, 2)
                    score, ok = dce, dce > bar
                elif ce is None or cur_ce is None:
                    score, dce, ok = gain, None, gain >= floor
                else:
                    dce = round(ce - cur_ce, 2)
                    score, ok = dce, dce > bar and gain > 0
                if ok and (best is None or score > best[0]):
                    best = (score, _Accepted(c, out, cur, after, gain, dce), ce)
            if best is None:
                break
            _, acc, ce = best
            accepted.append(acc)
            cur, cur_ce = acc.after, ce
            c = acc.cand
            remaining = [r for r in remaining if r is not c and not (c.holding is not None and r.holding == c.holding)
                         and not (c.group and r.group == c.group)]
        return accepted

    def _assemble(self, a: Any, horizon: int, pairs: list[tuple[Any, HedgeQuote]], cands: list[_Cand],
                  runs: dict[str, Any], tiers: dict[str, Any] | None = None,
                  gains: list[GainCandidate] | None = None) -> PlanResponse:
        start = a.total
        metrics = self._metrics_fn(runs, start)
        before = metrics(runs["base"])
        ce_base = quant.certainty_equivalent(runs["base"], quant.risk_gamma(start))
        into = self._cash_symbol(a)
        accepted = self._greedy(a, cands, runs)

        steps: list[PlanStep] = []
        stack = [PlanStackPoint(step_id=None, label="Now", ce_gain_usd=0.0 if ce_base is not None else None,
                                bad_case_usd=before.bad_case_usd, p5_usd=before.p5_usd, cost_usd=0.0)]
        cost = 0.0
        prev_out = runs["base"]
        for acc in accepted:
            c = acc.cand
            e0, e1 = self._expected(prev_out), self._expected(acc.out)
            expected = round(e1 - e0, 2) if e0 is not None and e1 is not None else None
            prev_out = acc.out
            if c.pair is not None:
                ev, q = pairs[c.pair]
                s = self._protect_step(ev, q, acc.before, acc.after, acc.gain, acc.dce)
                s.materiality = (tiers or {}).get(ev.market.id)
            elif c.gain is not None and gains is not None:
                s = self._gain_step(gains[c.gain], acc.before, acc.after, acc.gain, acc.dce, expected)
            else:
                s = self._rebalance_step(a, a.holdings[c.holding], c.w_from, c.w_to, acc.before, acc.after, acc.gain,
                                         acc.dce, horizon, into=into)
            ce = quant.certainty_equivalent(acc.out, quant.risk_gamma(start))
            cost += s.cost_usd
            s.rank = len(steps) + 1
            s.marginal_ce_gain_usd = acc.dce
            s.stack_ce_gain_usd = round(ce - ce_base, 2) if ce is not None and ce_base is not None else None
            s.stack_bad_case_usd = acc.after.bad_case_usd
            s.expected_gain_usd = expected
            steps.append(s)
            stack.append(PlanStackPoint(step_id=s.id, label=s.title, ce_gain_usd=s.stack_ce_gain_usd,
                                        bad_case_usd=acc.after.bad_case_usd, p5_usd=acc.after.p5_usd,
                                        cost_usd=round(cost, 2)))

        plan_out, with_plan = (accepted[-1].out, accepted[-1].after) if accepted else (runs["base"], before)
        ce_plan = quant.certainty_equivalent(plan_out, quant.risk_gamma(start))
        e_base, e_plan = self._expected(runs["base"]), self._expected(plan_out)
        expected_total = round(e_plan - e_base, 2) if e_base is not None and e_plan is not None else None
        base_up = float(runs["base"]["percentiles"]["p95"]) - start
        plan_up = float(plan_out["percentiles"]["p95"]) - start
        upside = 1.0 if base_up <= 0 else min(max(plan_up / base_up, 0.0), 1.0)
        kept = [pairs[x.cand.pair] for x in accepted if x.cand.pair is not None]
        cov_now, cov_plan = self._coverage(a, kept)
        gain_total = round(with_plan.bad_case_usd - before.bad_case_usd, 2)
        n_gain = sum(1 for s in steps if s.kind in GAIN_KINDS)
        return PlanResponse(
            horizon_days=horizon, start_value_usd=round(start, 2), baseline=before, with_plan=with_plan,
            gain_usd=gain_total, cost_usd=round(sum(s.cost_usd for s in steps), 2),
            payout_usd=round(sum(s.payout_usd or 0.0 for s in steps), 2),
            coverage_now=round(cov_now, 4), coverage_with_plan=round(cov_plan, 4), upside_kept=round(upside, 4),
            steps=steps, generated_at=datetime.now(UTC),
            ce_gain_usd=round(ce_plan - ce_base, 2) if ce_plan is not None and ce_base is not None else None,
            gamma=quant.risk_gamma(start), stack=stack, verdict="act" if steps else "fine",
            headline=plan_headline(len(steps), gain_total, expected_total, n_gain),
            expected_gain_usd=expected_total,
        )

    @staticmethod
    def _cash_symbol(a: Any) -> str:
        """Where trims go: the user's own stablecoin (the biggest), else cash, else USDC."""
        stable = sorted((h for h in a.holdings if h.asset_class == "stablecoin"), key=lambda h: h.value_usd,
                        reverse=True)
        if stable:
            return stable[0].symbol
        return "cash" if any(h.asset_class == "cash" for h in a.holdings) else "USDC"

    # -------------------------------------------------------------------------------- steps
    @staticmethod
    def _protect_step(ev: Any, q: HedgeQuote, before: PlanMetrics, after: PlanMetrics, gain: float,
                      ce_gain: float | None = None) -> PlanStep:
        m = ev.market
        side = q.side
        short = short_event(m.question, 26)
        syms = hit_symbols(ev, side)
        title = f"Cover {short}" if side == "yes" else f"Cover if no {short}"
        caption = ("HITS " + " · ".join(syms)) if syms else f"{round(m.prob_yes * 100)}% LIKELY"
        return PlanStep(
            id=f"protect:{m.id}", rank=0, kind="protect", title=title, caption=caption, image=m.image,
            category=m.category, prob=round(float(m.prob_yes), 4), market_id=m.id, symbol=syms[0] if syms else None,
            symbols=syms, before=before, after=after, gain_usd=gain, cost_usd=round(q.cost_usd, 2),
            payout_usd=round(q.payout_usd, 2), quote=q, trade=None, venue=q.venue, cta="Review",
            ce_gain_usd=ce_gain, theta=q.theta, expected_cost_usd=q.expected_cost_usd,
            why=why_line(gain, q.expected_cost_usd),
        )

    @staticmethod
    def _rebalance_step(a: Any, h: Holding, w_from: float, w_to: float, before: PlanMetrics, after: PlanMetrics,
                        gain: float, ce_gain: float | None = None, horizon: int = 90, into: str = "USDC") -> PlanStep:
        label = next((acc.label for acc in a.portfolio.accounts if acc.id == h.account_id), None)
        moves = f"{_pct_label(w_from)} → {_pct_label(w_to)}"
        caption = f"{label.upper()} · {moves}" if label else moves
        amount = (w_from - w_to) * a.total
        prof = getattr(a, "profiles", {}).get(h.id)
        given_up = round(amount * float(getattr(prof, "premium", 0.0) or 0.0) * horizon / 365.0, 2)
        return PlanStep(
            id=f"rebalance:{h.symbol}", rank=0, kind="rebalance", title=f"Trim {short_name(h)} into {into}",
            caption=caption, image=None, category=None, prob=None, market_id=None, symbol=h.symbol,
            symbols=[h.symbol, into], before=before, after=after, gain_usd=gain, cost_usd=0.0, payout_usd=None,
            quote=None, trade=PlanTrade(symbol=h.symbol, into=into, amount_usd=round(amount, 2),
                                        from_weight=round(w_from, 4), to_weight=round(w_to, 4), account_label=label),
            venue=None, cta="Show me", ce_gain_usd=ce_gain, expected_cost_usd=given_up,
            why=why_line(gain, given_up),
        )

    @staticmethod
    def _gain_step(g: GainCandidate, before: PlanMetrics, after: PlanMetrics, gain: float, ce_gain: float | None,
                   expected: float | None) -> PlanStep:
        cost = g.cost_usd if g.cost_usd is not None else (sum(b.shares * b.price for b in g.bets)
                                                         + sum(x.cost_usd for x in g.locked))
        return PlanStep(
            id=g.id, rank=0, kind=g.kind if g.kind in GAIN_KINDS else "gain",  # type: ignore[arg-type]
            title=g.title, caption=g.caption, image=g.image, category=g.category, prob=g.prob, market_id=g.market_id,
            symbol=g.symbol, symbols=list(g.symbols), before=before, after=after, gain_usd=gain,
            cost_usd=round(cost, 2), payout_usd=g.payout_usd, quote=g.quote, trade=g.trade,
            venue=g.venue, cta=g.cta, ce_gain_usd=ce_gain,  # type: ignore[arg-type]
            why=g.why or gain_why_line(expected or 0.0, gain),
        )

    # -------------------------------------------------------------------------------- coverage
    def _coverage(self, a: Any, kept: list[tuple[Any, HedgeQuote]]) -> tuple[float, float]:
        """Share of the biggest event losses paid back by protection: (already held, held + plan). Events = the top 3
        by worst-side loss plus the plan's protected events; a payout counts up to the event's loss."""
        events = sorted((e for e in self._sim_events(a) if worst_loss(e) > 0), key=worst_loss, reverse=True)
        chosen = {e.market.id: e for e in events[:COVERAGE_EVENTS]}
        for ev, _ in kept:
            chosen.setdefault(ev.market.id, ev)
        if not chosen:
            return 0.0, 0.0
        held: dict[str, float] = {}
        for h in a.portfolio.holdings:
            ev = chosen.get(h.market_id or "")
            if ev is not None and h.asset_class == "prediction" and h.symbol.lower() == bad_side(ev):
                held[ev.market.id] = held.get(ev.market.id, 0.0) + max(h.quantity, 0.0)
        plan = {ev.market.id: q.payout_usd for ev, q in kept}
        denom = sum(worst_loss(e) for e in chosen.values())
        if denom <= 0:
            return 0.0, 0.0
        now = sum(min(held.get(mid, 0.0), worst_loss(e)) for mid, e in chosen.items()) / denom
        with_plan = sum(min(held.get(mid, 0.0) + plan.get(mid, 0.0), worst_loss(e)) for mid, e in chosen.items()) / denom
        return (min(max(now, 0.0), 1.0), min(max(with_plan, 0.0), 1.0)) if math.isfinite(with_plan) else (0.0, 0.0)
