"""Tool registry shared by the chat agent (Anthropic tool use) and the MCP server.

Handlers return compact JSON-serialisable summaries (not full domain objects) to keep token usage low.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import orjson

from app.domain.models import (
    BeliefRequest,
    EventRisk,
    HedgeQuoteRequest,
    Market,
    SimulationRequest,
)

log = logging.getLogger(__name__)

Handler = Callable[[Any, str, dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    read_only: bool = True

    def to_anthropic(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


class ToolInputError(ValueError):
    pass


def _r(x: float | None, nd: int = 2) -> float | None:
    return None if x is None else round(float(x), nd)


def _pct(p: float | None) -> float | None:
    return None if p is None else round(float(p) * 100, 1)


def _date(d: datetime | None) -> str | None:
    return d.date().isoformat() if d else None


def _short(text: str | None, n: int = 160) -> str | None:
    if not text:
        return text
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def market_summary(m: Market) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": m.id,
        "venue": m.venue,
        "question": m.question,
        "odds_yes_pct": _pct(m.prob_yes),
        "odds_adjusted_pct": _pct(m.prob_adj),
        "confidence": _r(m.confidence),
        "volume_usd": round(m.volume_usd),
        "volume_24h_usd": round(m.volume_24h_usd),
        "liquidity_usd": round(m.liquidity_usd),
        "end_date": _date(m.end_date),
        "url": m.url,
    }
    if m.category:
        out["category"] = m.category
    if m.outcomes and len(m.outcomes) > 2:
        out["outcomes"] = [
            {"name": o.name, "pct": _pct(o.price)} for o in m.outcomes[:6]
        ]
    if m.solana is not None:
        out["tradable_on_solana"] = m.solana.tradable
    return out


def event_risk_summary(e: EventRisk, max_exposures: int = 3) -> dict[str, Any]:
    exposures = sorted(
        e.exposures, key=lambda x: -abs(x.impact_yes_usd - x.impact_no_usd)
    )
    return {
        "headline": e.headline,
        "severity": e.severity,
        "market": market_summary(e.market),
        "portfolio_impact_if_yes_usd": round(e.portfolio_impact_yes_usd),
        "portfolio_impact_if_no_usd": round(e.portfolio_impact_no_usd),
        "swing_usd": round(e.swing_usd),
        "top_exposures": [
            {
                "symbol": x.symbol,
                "delta_pct": _pct(x.delta),
                "impact_if_yes_usd": round(x.impact_yes_usd),
                "impact_if_no_usd": round(x.impact_no_usd),
                "factor": x.factor,
                "why": _short(x.rationale, 140),
            }
            for x in exposures[:max_exposures]
        ],
    }


def _clamp_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _prob(value: Any) -> float:
    try:
        p = float(str(value).strip().rstrip("%"))
    except (TypeError, ValueError) as exc:
        raise ToolInputError(f"probability must be a number, got {value!r}") from exc
    if p > 1.0:
        p /= 100.0
    if not 0.0 <= p <= 1.0:
        raise ToolInputError(f"probability out of range: {value!r}")
    return p


async def _resolve_market(container: Any, ref: str) -> Market | None:
    market = await container.market_index.get(ref)
    if market is not None:
        return market
    hits = await container.market_index.search(ref, limit=1)
    return hits[0] if hits else None


# ---------------------------------------------------------------- handlers


async def get_portfolio(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    limit = _clamp_int(args.get("limit"), 15, 1, 50)
    p = await container.portfolio.get_portfolio(session)
    holdings = sorted(p.holdings, key=lambda h: -h.value_usd)
    return {
        "total_value_usd": round(p.total_value_usd, 2),
        "change_24h_usd": round(p.change_24h_usd, 2),
        "change_24h_pct": _r(p.change_24h_pct),
        "accounts": [
            {
                "label": a.label,
                "provider": a.provider,
                "value_usd": round(a.value_usd),
                "status": a.status,
            }
            for a in p.accounts
        ],
        "holdings": [
            {
                "symbol": h.symbol,
                "name": h.name,
                "asset_class": h.asset_class,
                "value_usd": round(h.value_usd),
                "weight_pct": _pct(h.weight),
                "change_24h_pct": _r(h.change_24h_pct),
            }
            for h in holdings[:limit]
        ],
        "holdings_count": len(holdings),
        "empty": not holdings,
    }


async def get_event_risks(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    limit = _clamp_int(args.get("limit"), 6, 1, 12)
    risks = await container.risk.event_risks(session, limit=limit)
    return {
        "events": [event_risk_summary(e) for e in risks[:limit]],
        "count": len(risks[:limit]),
    }


async def get_holding_events(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    symbol = str(args["symbol"]).strip().upper()
    risks = await container.risk.holding_events(session, symbol)
    return {"symbol": symbol, "events": [event_risk_summary(e, 2) for e in risks[:8]]}


async def search_markets(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    query = str(args["query"]).strip()
    limit = _clamp_int(args.get("limit"), 6, 1, 15)
    markets = await container.market_index.search(query, limit=limit)
    return {"query": query, "markets": [market_summary(m) for m in markets]}


def _history_summary(points: list[Any]) -> dict[str, Any] | None:
    if not points:
        return None
    ps = [pt.p for pt in points]
    first, last = points[0], points[-1]
    return {
        "points": len(points),
        "from": datetime.fromtimestamp(first.t).date().isoformat(),
        "to": datetime.fromtimestamp(last.t).date().isoformat(),
        "start_pct": _pct(first.p),
        "end_pct": _pct(last.p),
        "change_pts": _r((last.p - first.p) * 100, 1),
        "low_pct": _pct(min(ps)),
        "high_pct": _pct(max(ps)),
    }


async def get_market(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    market_id = str(args["market_id"]).strip()
    interval = str(args.get("interval") or "1w")
    market = await container.market_index.get(market_id)
    if market is None:
        raise ToolInputError(
            f"unknown market_id {market_id!r}; use search_markets first"
        )
    out = market_summary(market)
    if market.description:
        out["rules"] = _short(market.description, 400)
    try:
        history = await container.market_index.history(market.id, interval=interval)
        out["history"] = _history_summary(history)
    except Exception as exc:  # noqa: BLE001 - provider failure falls back
        log.info("history unavailable for %s: %s", market.id, exc)
        out["history"] = None
    return out


def _sim_summary(sim: Any) -> dict[str, Any]:
    pct = sim.percentiles
    return {
        "horizon_days": sim.horizon_days,
        "start_value_usd": round(sim.start_value_usd),
        "expected_end_usd": round(sim.expected_usd),
        "p5_end_usd": round(pct.get("p5", 0)),
        "p50_end_usd": round(pct.get("p50", 0)),
        "p95_end_usd": round(pct.get("p95", 0)),
        "var95_loss_usd": round(sim.var95_usd),
        "cvar95_loss_usd": round(sim.cvar95_usd),
        "prob_loss_over_10pct": _pct(sim.prob_loss_10pct),
        "prob_gain": _pct(sim.prob_gain),
        "top_risk_contributors": [
            {
                "market_id": c.market_id,
                "question": c.question,
                "share_of_tail_risk_pct": _pct(c.cvar_share),
            }
            for c in sorted(sim.event_contributions, key=lambda c: -c.cvar_share)[:4]
        ],
        "engine": sim.engine,
    }


async def simulate_portfolio(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    horizon = _clamp_int(args.get("horizon_days"), 90, 1, 730)
    include_hedges = bool(args.get("include_hedges", False))
    raw_overrides = args.get("prob_overrides") or {}
    if not isinstance(raw_overrides, dict):
        raise ToolInputError(
            "prob_overrides must be an object of market_id -> probability"
        )
    overrides: dict[str, float] = {}
    resolved: list[dict[str, Any]] = []
    for ref, value in raw_overrides.items():
        market = await _resolve_market(container, str(ref))
        if market is None:
            raise ToolInputError(
                f"could not find a market for {ref!r}; use search_markets first"
            )
        p = _prob(value)
        overrides[market.id] = p
        resolved.append(
            {
                "market_id": market.id,
                "question": market.question,
                "from_pct": _pct(market.prob_adj),
                "to_pct": _pct(p),
            }
        )
    paths = 10000
    base_req = SimulationRequest(
        horizon_days=horizon, paths=paths, include_hedges=include_hedges
    )
    if not overrides:
        sim = await container.risk.simulate(session, base_req)
        return {"scenario": "baseline (current market odds)", **_sim_summary(sim)}
    scen_req = base_req.model_copy(update={"prob_overrides": overrides})
    base, scen = await asyncio.gather(
        container.risk.simulate(session, base_req),
        container.risk.simulate(session, scen_req),
    )
    b, s = _sim_summary(base), _sim_summary(scen)
    return {
        "overrides": resolved,
        "baseline": b,
        "scenario": s,
        "change": {
            "expected_end_usd": s["expected_end_usd"] - b["expected_end_usd"],
            "p5_end_usd": s["p5_end_usd"] - b["p5_end_usd"],
            "cvar95_loss_usd": s["cvar95_loss_usd"] - b["cvar95_loss_usd"],
            "prob_loss_over_10pct_pts": _r(
                (s["prob_loss_over_10pct"] or 0) - (b["prob_loss_over_10pct"] or 0), 1
            ),
        },
    }


async def get_allocation_suggestions(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    items = await container.risk.allocation(session)
    return {
        "suggestions": [
            {
                "kind": s.kind,
                "title": s.title,
                "detail": _short(s.detail, 240),
                "symbol": s.symbol,
                "market_id": s.market_id,
                "current_weight_pct": _pct(s.current_weight),
                "target_weight_pct": _pct(s.target_weight),
                "tail_risk_reduction_usd": None
                if s.cvar_improvement_usd is None
                else round(s.cvar_improvement_usd),
            }
            for s in items[:8]
        ]
    }


async def quote_hedge(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    coverage = args.get("coverage")  # None = automatic, cost-aware size
    try:
        coverage = max(0.05, min(1.0, float(coverage))) if coverage not in (None, "") else None
    except (TypeError, ValueError):
        coverage = None
    budget = args.get("budget_usd")
    req = HedgeQuoteRequest(
        instrument=args.get("instrument") or "outcome",
        market_id=str(args["market_id"]).strip(),
        coverage=coverage,
        budget_usd=float(budget) if budget not in (None, "") else None,
    )
    q = await container.hedge.quote(session, req)
    return {
        "instrument": q.instrument,
        "market_id": q.market_id,
        "question": q.question,
        "venue": q.venue,
        "buy_side": q.side,
        "shares": _r(q.shares),
        "price": _r(q.price, 3),
        "cost_usd": _r(q.cost_usd),
        "payout_if_hit_usd": _r(q.payout_usd),
        "protected_loss_usd": _r(q.protected_loss_usd),
        "coverage_pct": _pct(q.coverage),
        "unhedged": {
            "if_yes_usd": round(q.unhedged.yes_usd),
            "if_no_usd": round(q.unhedged.no_usd),
        },
        "hedged": {
            "if_yes_usd": round(q.hedged.yes_usd),
            "if_no_usd": round(q.hedged.no_usd),
        },
        "executable_on_solana": q.executable_on_solana,
        "perp_symbol": q.perp_symbol,
        "perp_notional_usd": _r(q.perp_notional_usd),
        "note": q.note,
    }


async def analyze_belief(
    container: Any, session: str, args: dict[str, Any]
) -> dict[str, Any]:
    conviction = args.get("conviction")
    req = BeliefRequest(
        text=str(args["text"]),
        conviction=_prob(conviction) if conviction is not None else None,
    )
    r = await container.belief.analyze(session, req)
    return {
        "interpretation": r.interpretation,
        "direction": r.direction,
        "market_odds_pct": _pct(r.market_prob),
        "your_odds_pct": _pct(r.user_prob),
        "gap_pts": _r(r.gap_pts, 1),
        "markets": [
            {
                **market_summary(bm.market),
                "relevance": _r(bm.relevance),
                "stance": bm.stance,
            }
            for bm in r.markets[:3]
        ],
        "holdings_affected": [
            {"symbol": h.symbol, "impact_usd": round(h.impact_usd)}
            for h in r.holdings_affected[:6]
        ],
        "portfolio_impact_usd": round(r.portfolio_impact_usd),
        "ev_per_dollar": _r(r.ev_per_dollar, 3),
        "kelly_stake_usd": _r(r.kelly_stake_usd),
        "narrative": r.narrative,
    }


# ---------------------------------------------------------------- registry

_EMPTY: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}

async def get_for_you(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    f = await container.foryou.foryou(session)
    p = f.profile
    out: dict[str, Any] = {
        "profile": {"label": p.label, "style": p.style, "size_tier": p.size_tier, "mix": p.mix,
                    "risk_aversion_gamma": p.gamma, "max_single_bet_pct": _pct(p.stake_cap_share), "why": p.why,
                    "focus": p.focus},
        "headline": f.headline,
        "good_case_90d_usd": _r(f.good_case_usd), "bad_case_90d_usd": _r(f.bad_case_usd),
        "upside": [
            {"event": u.question, "market_id": u.market_id, "venue": u.venue, "good_outcome": u.side.upper(),
             "chance_pct": _pct(u.prob), "gain_if_it_happens_usd": _r(u.gain_usd), "holdings": u.symbols,
             "boost": None if u.boost is None else {
                 "stake_usd": u.boost.stake_usd, "pays_usd": u.boost.payout_usd, "multiple": u.boost.multiple,
                 "average_cost_usd": u.boost.expected_cost_usd}}
            for u in f.upside
        ],
        "idle": [{"symbol": i.symbol, "value_usd": i.value_usd, "staking_apy_pct": _pct(i.apy),
                  "per_year_usd": i.yearly_usd} for i in f.idle],
    }
    if f.book is not None:
        b = f.book
        out["prediction_book"] = {
            "headline": b.headline, "value_usd": b.value_usd, "max_payout_usd": b.max_payout_usd,
            "expected_usd": b.expected_usd, "settling_7d": b.settling_7d,
            "positions": [{"question": _short(x.question, 100), "outcome": x.outcome, "value_usd": x.value_usd,
                           "pays_if_right_usd": x.payout_usd, "market_chance_pct": _pct(x.chance),
                           "fair_chance_pct": _pct(x.fair_chance), "ends_in_days": x.ends_in_days, "read": x.read,
                           "read_line": x.read_line} for x in b.positions[:8]],
        }
    return out


TOOLS: list[Tool] = [
    Tool(
        name="get_portfolio",
        description=(
            "Get the user's connected portfolio: total value, 24h change, accounts, and the largest holdings "
            "(symbol, asset class, USD value, weight). Call this first when you need to know what the user owns."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "description": "Max holdings (default 15).",
                }
            },
            "additionalProperties": False,
        },
        handler=get_portfolio,
    ),
    Tool(
        name="get_event_risks",
        description=(
            "List the real-world events (from prediction markets) that would move the user's portfolio the most, "
            "sorted by dollar swing. Each item has the market odds, venue, volume, the portfolio impact in USD if the "
            "event happens (YES) or not (NO), and the holdings most exposed. Use for 'biggest risk', 'what should I "
            "worry about', 'what moves my money'."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 12,
                    "description": "Number of events (default 6).",
                }
            },
            "additionalProperties": False,
        },
        handler=get_event_risks,
    ),
    Tool(
        name="get_holding_events",
        description="List the prediction-market events that affect one specific holding (by ticker/symbol, e.g. NVDA, BTC).",
        input_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "Holding symbol, e.g. 'NVDA'.",
                }
            },
            "required": ["symbol"],
            "additionalProperties": False,
        },
        handler=get_holding_events,
    ),
    Tool(
        name="search_markets",
        description=(
            "Search live prediction markets (Polymarket, Kalshi, World) by keywords. Returns market ids, questions, odds, "
            "venue and volume. Use to find the market id for an event the user mentions."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keywords, e.g. 'fed rate cut march'.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 15,
                    "description": "Max results (default 6).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=search_markets,
    ),
    Tool(
        name="get_market",
        description="Get one prediction market by id with its resolution rules and a summary of how its odds moved over the interval.",
        input_schema={
            "type": "object",
            "properties": {
                "market_id": {
                    "type": "string",
                    "description": "Market id, e.g. 'polymarket:12345', 'kalshi:TICKER' or 'world:TICKER'.",
                },
                "interval": {
                    "type": "string",
                    "enum": ["1d", "1w", "1m", "max"],
                    "description": "History window (default 1w).",
                },
            },
            "required": ["market_id"],
            "additionalProperties": False,
        },
        handler=get_market,
    ),
    Tool(
        name="simulate_portfolio",
        description=(
            "Monte Carlo simulation of the portfolio's value over a horizon, including event jumps at market odds. "
            "Returns expected value, 5th/50th/95th percentile outcomes, VaR/CVaR and probability of a >10% loss. "
            "For 'what if' questions pass prob_overrides (market id or search phrase -> probability 0..1, e.g. "
            "{\"polymarket:123\": 0.8}; use 1.0 for 'it happens', 0.0 for 'it doesn't'); the result then compares "
            "the scenario against the baseline."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "horizon_days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 730,
                    "description": "Default 90.",
                },
                "prob_overrides": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                    },
                    "description": "Market id -> assumed probability of YES (0..1).",
                },
                "include_hedges": {
                    "type": "boolean",
                    "description": "Include the user's existing hedges (default false).",
                },
            },
            "additionalProperties": False,
        },
        handler=simulate_portfolio,
    ),
    Tool(
        name="get_for_you",
        description=(
            "What matters most for THIS portfolio: its profile (size, mix, risk style from portfolio size: growth for "
            "small portfolios, protect for large ones), upside events that would lift the holdings (with optional small "
            "upside bets and their average cost), a read on prediction-market positions (payout, market vs fair "
            "chance, hold/even/sell) and idle SOL that could earn staking yield. Use it for 'what should I focus on', "
            "'how can this grow', 'how are my bets' and to pitch answers at the right risk level."
        ),
        input_schema=_EMPTY,
        handler=get_for_you,
    ),
    Tool(
        name="get_allocation_suggestions",
        description=(
            "Rebalancing and hedging ideas from a tail-risk (CVaR) optimiser: trims, adds, diversification and hedges, "
            "each with the estimated tail-risk reduction in USD."
        ),
        input_schema=_EMPTY,
        handler=get_allocation_suggestions,
    ),
    Tool(
        name="quote_hedge",
        description=(
            "Price a hedge against one event: which side to buy, shares, cost, payout and how the portfolio looks "
            "hedged vs unhedged in both outcomes. instrument 'outcome' buys prediction-market shares (Solana via "
            "Jupiter when executable); 'perp' shorts a Phoenix perpetual (market_id 'phoenix:<SYMBOL>'); 'trim' sells part of "
            "a position held in the user's Solana wallet (e.g. an xStock like NVDAx) into USDC via Jupiter. Quotes only; "
            "nothing is executed."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "market_id": {"type": "string"},
                "coverage": {
                    "type": "number",
                    "minimum": 0.05,
                    "maximum": 1,
                    "description": "Fraction of the loss to protect. Omit for the automatic, cost-aware size.",
                },
                "instrument": {"type": "string", "enum": ["outcome", "perp", "trim"]},
                "budget_usd": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Optional spending cap.",
                },
            },
            "required": ["market_id"],
            "additionalProperties": False,
        },
        handler=quote_hedge,
    ),
    Tool(
        name="analyze_belief",
        description=(
            "Compare a belief or thesis the user states (e.g. 'I think the Fed won't cut in March') with what the "
            "markets price: matching markets, market vs user odds, the gap, holdings affected, expected value per "
            "dollar and a capped Kelly stake."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The belief in the user's words.",
                },
                "conviction": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": "User's probability it is true, if stated.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
        handler=analyze_belief,
    ),
]

REGISTRY: dict[str, Tool] = {t.name: t for t in TOOLS}

_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}


def validate_args(tool: Tool, args: Any) -> str | None:
    """Minimal JSON-schema check (types, required, enum). Returns an error message or None."""
    schema = tool.input_schema
    if not isinstance(args, dict):
        return "arguments must be a JSON object"
    for key in schema.get("required", []):
        if args.get(key) in (None, ""):
            return f"missing required argument {key!r}"
    props = schema.get("properties", {})
    for key, value in args.items():
        spec = props.get(key)
        if spec is None:
            if schema.get("additionalProperties") is False:
                return f"unknown argument {key!r}"
            continue
        if value is None:
            continue
        expected = _TYPES.get(spec.get("type", ""), (object,))
        if isinstance(value, bool) and spec.get("type") in ("integer", "number"):
            return f"argument {key!r} must be a {spec['type']}"
        if not isinstance(value, expected):
            return f"argument {key!r} must be a {spec.get('type')}"
        if "enum" in spec and value not in spec["enum"]:
            return f"argument {key!r} must be one of {spec['enum']}"
    return None


async def run_tool(
    container: Any, session: str, name: str, args: Any
) -> tuple[Any, bool]:
    """Execute a registry tool. Returns (result, is_error); errors are returned as {"error": ...}."""
    tool = REGISTRY.get(name)
    if tool is None:
        return {"error": f"unknown tool {name!r}"}, True
    problem = validate_args(tool, args)
    if problem:
        return {"error": problem}, True
    try:
        return await tool.handler(container, session, args), False
    except (ToolInputError, KeyError, ValueError) as exc:
        return {"error": str(exc)}, True
    except Exception as exc:
        log.exception("tool %s failed", name)
        return {"error": f"{name} failed: {type(exc).__name__}"}, True


def dumps(result: Any) -> str:
    return orjson.dumps(result, default=str).decode()


def preview(result: Any, limit: int = 280) -> str:
    text = dumps(result)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def anthropic_tools() -> list[dict[str, Any]]:
    return [t.to_anthropic() for t in TOOLS]
