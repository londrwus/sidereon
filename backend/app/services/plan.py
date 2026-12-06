"""Sidereon's plan (GET /api/plan): a few small, stacked steps that make the portfolio's bad case better.

Proportionate by design: most days nothing clears the bar and the plan says so calmly ("Nothing urgent."). When
something does, it is a stack of small steps (quant/03 sections 3.2, 4.3, 8), each judged on top of the ones before.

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
  - stacking (greedy, quant/03 section 4.3): each round runs every remaining candidate ON TOP of the accepted steps and
    accepts the best marginal certainty-equivalent gain (CRRA, gamma = quant.risk_gamma(portfolio value)) while it exceeds
    max(0.05% of the portfolio, $10) and the bad case improves; at most 5 steps. Without a certainty equivalent from
    the engine: marginal bad-case gain >= max($50, 0.5% of |bad case|). Step before/after are cumulative (the stack
    before it, the stack with it); with_plan is the full stack; `stack` lists the cumulative points from the start.
Copy is templated (no LLM). Cached 5 minutes per analysis key + horizon + coverage.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np

from app.core.cache import cached, get_cache
from app.domain.models import (
    HedgeQuote,
    HedgeQuoteRequest,
    Holding,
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


def plan_headline(n_steps: int, gain_usd: float) -> str:
    """'Nothing urgent. Your plan is in good shape.' | '3 small steps, $1.2k better bad case'."""
    if n_steps <= 0:
        return "Nothing urgent. Your plan is in good shape."
    return f"{n_steps} small step{'s' if n_steps > 1 else ''}, {k_usd(max(gain_usd, 0.0))} better bad case"


@dataclass(eq=False)
class _Cand:
    """A plan step candidate: a protection (index into the quoted pairs) or a trim of one holding."""
    kind: str  # "protect" | "rebalance"
    pair: int | None = None
    holding: int | None = None
    w_from: float = 0.0
    w_to: float = 0.0
    reason: str = ""  # trims: "tail" (Euler) | "drift" (concentration)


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
    def __init__(self, container: Any) -> None:
        self.c = container
        self._background: set[asyncio.Future] = set()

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
        return f"plan:v5:{a.key}:{tag}:{horizon}:{'auto' if coverage is None else coverage}"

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

    def _tail_shares(self, a: Any, horizon: int) -> np.ndarray | None:
        """Euler shares of the bad tail per holding (quant/03 section 3.3): RC_i = V_i E[-r_i | worst 5%] / CVaR."""
        from app.services.risk import SIM_SEED

        try:
            inp = self.risk.sim_inputs(a, horizon)
            r = self.risk.engine.scenarios(inp["values"], inp["mu"], inp["cov"], inp["event_probs"],
                                           inp["event_deltas"], inp["event_corr"], horizon, EULER_PATHS, SIM_SEED,
                                           self.risk.t_df(horizon),
                                           event_corr_vec=inp.get("event_corr_vec")) - 1.0
        except Exception:
            log.warning("plan: no tail shares", exc_info=True)
            return None
        values = np.asarray(inp["values"], dtype=float)
        pnl = r @ values
        tail = pnl <= np.quantile(pnl, TAIL_BETA)
        cvar = -float(pnl[tail].mean())
        if not cvar > 0:
            return None
        return values * -r[tail].mean(axis=0) / cvar

    def _trim_candidates(self, a: Any, horizon: int) -> list[_Cand]:
        """Euler-guided trims (the holdings whose share of the bad tail most exceeds their weight, toward a share of
        EULER_TARGET x the weight) plus small drift trims of a concentrated single bet back to TRIM_TO. Never a broad
        index fund or cash; at most a third of a position; into the user's stablecoin/cash."""
        total = a.total
        rc = self._tail_shares(a, horizon)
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
                out.append(_Cand("rebalance", holding=i, w_from=w, w_to=round(w * (1 - f), 4), reason="tail"))
        for i in eligible:
            w = a.holdings[i].value_usd / total
            if w > CONCENTRATED and not any(c.holding == i for c in out):
                out.append(_Cand("rebalance", holding=i, w_from=w, w_to=round(max(TRIM_TO, w * (1 - TRIM_MAX)), 4),
                                 reason="drift"))
        return out

    # -------------------------------------------------------------------------------- compute
    async def _compute(self, session: str, a: Any, horizon: int, coverage: float | None) -> PlanResponse:
        total = a.total
        sim_events = self._sim_events(a)
        tiers = {e.market.id: materiality.assess_event(e, total, horizon) for e in sim_events}
        cands = sorted((e for e in sim_events if worst_loss(e) > 0 and tiers[e.market.id].tier != "quiet"),
                       key=lambda e: (materiality.TIER_RANK[tiers[e.market.id].tier], worst_loss(e)),
                       reverse=True)[:PROTECT_CANDIDATES]
        quotes = await self._quotes(session, a, cands, coverage)
        pairs = [(ev, q) for ev, q in zip(cands, quotes) if q is not None]
        return await asyncio.to_thread(self._build, a, horizon, pairs, tiers)

    def _build(self, a: Any, horizon: int, pairs: list[tuple[Any, HedgeQuote]],
               tiers: dict[str, Any]) -> PlanResponse:
        runs = self._simulate(a, horizon, pairs)
        cands = [_Cand("protect", pair=j) for j in range(len(pairs))] + self._trim_candidates(a, horizon)
        return self._assemble(a, horizon, pairs, cands, runs, tiers)

    def _simulate(self, a: Any, horizon: int, pairs: list[tuple[Any, HedgeQuote]]) -> dict[str, Any]:
        """Engine inputs shared by every run (common random numbers): the plain baseline ('exact', the numbers the
        cone shows), the CRN baseline ('base') and a runner for any set of steps."""
        from app.services.risk import SIM_PATHS, SIM_SEED

        t_df = self.risk.t_df(horizon)
        ce_kw = quant.engine_kwargs(self.risk.engine, quant.risk_gamma(a.total))
        unit = [{"market_id": ev.market.id, "side": q.side, "shares": 1.0, "price": q.price} for ev, q in pairs]
        inp = self.risk.sim_inputs(a, horizon, hedges=unit)
        inp.pop("events")
        n_h = len(a.holdings)
        values = list(inp["values"])
        if len(values) - n_h != 2 * len(unit):  # a hedge without a simulated event: protect steps cannot be read
            log.warning("plan: hedge columns missing (%s values for %s holdings, %s hedges)", len(values), n_h,
                        len(unit))
            pairs[:] = []
            unit = []
            inp = self.risk.sim_inputs(a, horizon)
            inp.pop("events")
            values = list(inp["values"])
        unit_vals = values[n_h:]
        # one zero-vol cash column receives the trims (value 0 when off)
        n = len(values)
        cov = np.zeros((n + 1, n + 1))
        cov[:n, :n] = np.asarray(inp["cov"], dtype=float)
        cash = n
        base = [float(v) for v in values[:n_h]] + [0.0] * (len(unit_vals) + 1)
        mu = list(inp["mu"]) + [0.0]
        deltas = [list(row) + [0.0] for row in inp["event_deltas"]]
        common = {"mu": mu, "cov": cov.tolist(), "event_probs": inp["event_probs"], "event_deltas": deltas,
                  "event_corr": inp["event_corr"], "horizon_days": horizon, "paths": SIM_PATHS, "seed": SIM_SEED,
                  "student_t_df": t_df, **ce_kw}
        if "event_corr_vec" in inp:
            common["event_corr_vec"] = inp["event_corr_vec"]

        def vals(protect: Iterable[int] = (), trims: Iterable[tuple[int, float]] = ()) -> list[float]:
            v = list(base)
            for j in protect:
                shares = pairs[j][1].shares
                v[n_h + 2 * j] = unit_vals[2 * j] * shares
                v[n_h + 2 * j + 1] = unit_vals[2 * j + 1] * shares
            for i, amount in trims:
                v[i] -= amount
                v[cash] += amount
            return v

        def run(v: list[float]) -> dict:
            return self.risk.engine.run(values=v, **common)

        exact = self.risk.sim_inputs(a, horizon)  # the plain /risk/simulate inputs: the numbers the cone shows
        exact.pop("events")
        return {"exact": self.risk.engine.run(**exact, paths=SIM_PATHS, seed=SIM_SEED, student_t_df=t_df),
                "base": run(base), "vals": vals, "run": run}

    @staticmethod
    def _raw(out: dict) -> tuple[float, float, float]:
        p = out["percentiles"]
        return float(p["p50"]), float(p["p5"]), float(out["prob_loss_10pct"])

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
        max(0.05% of the portfolio, $10) and the bad case improves; at most MAX_STEPS, one trim per holding."""
        start = a.total
        metrics = self._metrics_fn(runs, start)
        cur_out = runs["base"]
        cur = metrics(cur_out)
        gamma = quant.risk_gamma(start)
        cur_ce = quant.certainty_equivalent(cur_out, gamma)
        bar = materiality.step_bar(start)
        floor = max(MIN_GAIN_USD, MIN_GAIN_SHARE * abs(cur.bad_case_usd))
        accepted: list[_Accepted] = []
        remaining = list(cands)

        def run_with(extra: _Cand) -> dict:
            chosen = [x.cand for x in accepted] + [extra]
            prot = [c.pair for c in chosen if c.pair is not None]
            trims = [(c.holding, (c.w_from - c.w_to) * start) for c in chosen if c.holding is not None]
            return runs["run"](runs["vals"](prot, trims))

        while remaining and len(accepted) < MAX_STEPS:
            best: tuple[float, _Accepted, float | None] | None = None
            for c in remaining:
                out = run_with(c)
                after = metrics(out)
                gain = round(after.bad_case_usd - cur.bad_case_usd, 2)
                ce = quant.certainty_equivalent(out, gamma)
                if ce is None or cur_ce is None:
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
            remaining = [r for r in remaining if r is not c and not (c.holding is not None and r.holding == c.holding)]
        return accepted

    def _assemble(self, a: Any, horizon: int, pairs: list[tuple[Any, HedgeQuote]], cands: list[_Cand],
                  runs: dict[str, Any], tiers: dict[str, Any] | None = None) -> PlanResponse:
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
        for acc in accepted:
            c = acc.cand
            if c.pair is not None:
                ev, q = pairs[c.pair]
                s = self._protect_step(ev, q, acc.before, acc.after, acc.gain, acc.dce)
                s.materiality = (tiers or {}).get(ev.market.id)
            else:
                s = self._rebalance_step(a, a.holdings[c.holding], c.w_from, c.w_to, acc.before, acc.after, acc.gain,
                                         acc.dce, horizon, into=into)
            ce = quant.certainty_equivalent(acc.out, quant.risk_gamma(start))
            cost += s.cost_usd
            s.rank = len(steps) + 1
            s.marginal_ce_gain_usd = acc.dce
            s.stack_ce_gain_usd = round(ce - ce_base, 2) if ce is not None and ce_base is not None else None
            s.stack_bad_case_usd = acc.after.bad_case_usd
            steps.append(s)
            stack.append(PlanStackPoint(step_id=s.id, label=s.title, ce_gain_usd=s.stack_ce_gain_usd,
                                        bad_case_usd=acc.after.bad_case_usd, p5_usd=acc.after.p5_usd,
                                        cost_usd=round(cost, 2)))

        plan_out, with_plan = (accepted[-1].out, accepted[-1].after) if accepted else (runs["base"], before)
        ce_plan = quant.certainty_equivalent(plan_out, quant.risk_gamma(start))
        base_up = float(runs["base"]["percentiles"]["p95"]) - start
        plan_up = float(plan_out["percentiles"]["p95"]) - start
        upside = 1.0 if base_up <= 0 else min(max(plan_up / base_up, 0.0), 1.0)
        kept = [pairs[x.cand.pair] for x in accepted if x.cand.pair is not None]
        cov_now, cov_plan = self._coverage(a, kept)
        gain_total = round(with_plan.bad_case_usd - before.bad_case_usd, 2)
        return PlanResponse(
            horizon_days=horizon, start_value_usd=round(start, 2), baseline=before, with_plan=with_plan,
            gain_usd=gain_total, cost_usd=round(sum(s.cost_usd for s in steps), 2),
            payout_usd=round(sum(s.payout_usd or 0.0 for s in steps), 2),
            coverage_now=round(cov_now, 4), coverage_with_plan=round(cov_plan, 4), upside_kept=round(upside, 4),
            steps=steps, generated_at=datetime.now(UTC),
            ce_gain_usd=round(ce_plan - ce_base, 2) if ce_plan is not None and ce_base is not None else None,
            gamma=quant.risk_gamma(start), stack=stack, verdict="act" if steps else "fine",
            headline=plan_headline(len(steps), gain_total),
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
