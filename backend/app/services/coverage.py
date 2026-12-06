"""What is already protected, read from the chain (GET /api/coverage).

Positions come from the user's Solana wallets (the session's Solana accounts plus the connected browser wallet):
  - Jupiter Prediction outcome tokens: GET /prediction/v1/positions?ownerPubkey=... (keyless, shared 0.5 rps budget);
  - Phoenix perps: GET /v1/users/{wallet}/positions?traderPdaIndex=0&status=open (keyless; cross + subaccounts).

Coverage uses the plan's basis (services/plan.py `_coverage`): the top 3 simulated events by worst-side loss plus any
event a position touches; per event, protection = what the positions pay in the bad outcome relative to the good one
(outcome token on the bad side: its contract count; perp: signed notional x (impact_bad - impact_good) of its
underlying on the event, impact_identity), counted up to the event's loss. The bad case (p5 - start, 90 days) before
and after counting the positions is read on common random numbers exactly like a plan step: tokens are hedge columns
(RiskService.sim_inputs), perps are a signed-notional asset plus an opposite cash leg.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from app.core.cache import cached
from app.core.http import get_client
from app.domain.models import Holding
from app.services.hedge import JUP_BASE, PHX_BASE, VenueClient, _jup_throttle
from app.services.impact import impact_identity
from app.services.plan import COVERAGE_EVENTS, bad_side, short_event, worst_loss

log = logging.getLogger(__name__)

HORIZON_DAYS = 90
MAX_WALLETS = 3
POSITIONS_TTL = 30
RESPONSE_TTL = 20
PROTECTED_SHARE = 0.5
PARTIAL_MIN = 0.05
MIN_PERP_DELTA = 0.003
MAX_LOOKUPS = 3
MICRO = 1_000_000


class ProtectionPosition(BaseModel):
    venue: Literal["jupiter", "phoenix"]
    wallet: str
    label: str
    venue_market_id: str
    market_id: str | None = None
    side: Literal["yes", "no", "long", "short"]
    size: float
    value_usd: float
    cost_usd: float | None = None
    pays_usd: float | None = None
    pnl_usd: float | None = None
    image: str | None = None
    covers: list[str] = Field(default_factory=list)


class CoveredRisk(BaseModel):
    market_id: str
    question: str
    title: str
    image: str | None = None
    category: str | None = None
    prob_yes: float
    bad_side: Literal["yes", "no"]
    loss_usd: float
    covered_usd: float
    share: float
    status: Literal["protected", "partial", "open"]
    top: bool
    venues: list[Literal["jupiter", "phoenix"]] = Field(default_factory=list)


class CoverageResponse(BaseModel):
    state: Literal["ok", "no_wallet", "no_portfolio"]
    wallets: list[str] = Field(default_factory=list)
    headline: str
    protected_count: int = 0
    top_count: int = 0
    covered_usd: float = 0.0
    at_risk_usd: float = 0.0
    share: float = 0.0
    bad_case_before_usd: float | None = None
    bad_case_after_usd: float | None = None
    risks: list[CoveredRisk] = Field(default_factory=list)
    positions: list[ProtectionPosition] = Field(default_factory=list)
    other_positions: int = 0
    sources: dict[str, bool] = Field(default_factory=dict)
    as_of: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _f(x: Any, scale: float = 1.0) -> float:
    try:
        v = float(x) / scale
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def index_market_ids(jup_market_id: str) -> list[str]:
    """Jupiter's marketId -> candidate ids in our index: 'POLY-123' -> polymarket:123; 'BISON-..' -> jupiter:BISON-..
    Per-outcome ids ('POLY-123-1', team markets) have no single YES/NO in our index and stay unmapped."""
    if jup_market_id.startswith("POLY-"):
        rest = jup_market_id[5:]
        return [f"polymarket:{rest}"] if rest.isdigit() else []
    if jup_market_id.startswith("BISON-"):
        return [f"jupiter:{jup_market_id}"]
    return []


def parse_jupiter_positions(owner: str, body: Any) -> list[ProtectionPosition]:
    out: list[ProtectionPosition] = []
    for row in (body or {}).get("data") or []:
        contracts = _f(row.get("contractsDecimal")) or _f(row.get("contractsMicro"), MICRO)
        if contracts <= 0 or row.get("claimed"):
            continue
        mid = str(row.get("marketId") or "")
        ev = row.get("eventMetadata") or {}
        mk = row.get("marketMetadata") or {}
        title = str(ev.get("title") or mk.get("title") or mid)
        sub = str(mk.get("title") or "")
        if sub and sub.lower() not in title.lower() and sub.lower() not in ("yes", "no"):
            title = f"{title} · {sub}"
        ids = index_market_ids(mid)
        out.append(ProtectionPosition(
            venue="jupiter", wallet=owner, label=title, venue_market_id=mid, market_id=ids[0] if ids else None,
            side="yes" if row.get("isYes", True) else "no", size=round(contracts, 4),
            value_usd=round(_f(row.get("valueUsd"), MICRO), 2), cost_usd=round(_f(row.get("totalCostUsd"), MICRO), 2),
            pays_usd=round(_f(row.get("payoutUsd"), MICRO) or contracts, 2),
            pnl_usd=round(_f(row.get("pnlUsd"), MICRO), 2), image=ev.get("imageUrl") or None,
        ))
    return out


def parse_phoenix_positions(owner: str, body: Any, marks: dict[str, float]) -> list[ProtectionPosition]:
    by_sym: dict[str, dict[str, float]] = {}
    for row in (body or {}).get("data") or []:
        if row.get("status", "open") != "open":
            continue
        sym = str(row.get("marketSymbol") or "").upper().removesuffix("-PERP")
        size = _f(row.get("entrySize")) - _f(row.get("exitSize"))
        if not sym or size <= 0:
            continue
        sign = -1.0 if row.get("side") == "short" else 1.0
        agg = by_sym.setdefault(sym, {"qty": 0.0, "cost": 0.0, "fees": 0.0})
        agg["qty"] += sign * size
        agg["cost"] += sign * size * _f(row.get("avgEntryPrice"))
        agg["fees"] += _f(row.get("fees"))
    out: list[ProtectionPosition] = []
    for sym, agg in by_sym.items():
        qty = agg["qty"]
        if abs(qty) < 1e-12:
            continue
        entry = agg["cost"] / qty
        mark = marks.get(sym) or entry
        short = qty < 0
        out.append(ProtectionPosition(
            venue="phoenix", wallet=owner, label=f"{'Short' if short else 'Long'} {sym}-PERP", venue_market_id=sym,
            side="short" if short else "long", size=round(abs(qty), 6), value_usd=round(abs(qty) * mark, 2),
            pnl_usd=round(qty * (mark - entry) - agg["fees"], 2),
        ))
    return out


class PositionReader:
    """Keyless reads of a wallet's open Jupiter Prediction and Phoenix perp positions (cached briefly)."""

    def __init__(self, venues: VenueClient | None = None, timeout: float = 8.0) -> None:
        self.venues = venues or VenueClient()
        self.timeout = timeout

    async def _get(self, url: str, params: dict) -> Any:
        r = await get_client("venues", follow_redirects=False).get(url, params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    async def jupiter(self, owner: str, fresh: bool = False) -> list[ProtectionPosition] | None:
        async def fetch():
            try:
                async with _jup_throttle:
                    body = await self._get(f"{JUP_BASE}/positions", {"ownerPubkey": owner, "start": 0, "end": 50})
            except Exception:
                log.info("jupiter positions for %s unavailable", owner[:6], exc_info=True)
                return None
            return [p.model_dump(mode="json") for p in parse_jupiter_positions(owner, body)]

        rows = await (fetch() if fresh else cached(f"coverage:jup:{owner}", POSITIONS_TTL, fetch))
        return None if rows is None else [ProtectionPosition.model_validate(r) for r in rows]

    async def phoenix(self, owner: str, fresh: bool = False) -> list[ProtectionPosition] | None:
        async def fetch():
            try:
                body = await self._get(f"{PHX_BASE}/v1/users/{owner}/positions",
                                       {"traderPdaIndex": 0, "status": "open", "limit": 50})
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:  # no Phoenix trader account: nothing held
                    return []
                log.info("phoenix positions for %s unavailable", owner[:6])
                return None
            except Exception:
                log.info("phoenix positions for %s unavailable", owner[:6], exc_info=True)
                return None
            syms = {str(r.get("marketSymbol") or "").upper().removesuffix("-PERP") for r in body.get("data") or []}
            marks = {s: m for s in syms if s and (m := await self.venues.phoenix_mark(s))}
            return [p.model_dump(mode="json") for p in parse_phoenix_positions(owner, body, marks)]

        rows = await (fetch() if fresh else cached(f"coverage:phx:{owner}", POSITIONS_TTL, fetch))
        return None if rows is None else [ProtectionPosition.model_validate(r) for r in rows]


def _status(share: float) -> Literal["protected", "partial", "open"]:
    if share >= PROTECTED_SHARE:
        return "protected"
    return "partial" if share >= PARTIAL_MIN else "open"



def without_held_perps(a: Any) -> Any:
    """The analysis without Phoenix perp holdings (services/portfolio sync): coverage reads those positions from the
    chain and counts them as protection against the loss of everything else, so they must not also shrink that loss."""
    held = {h.id for h in a.holdings if h.source == "phoenix"}
    if not held:
        return a
    events = []
    for ev in a.events:
        exps = [e for e in ev.exposures if e.holding_id not in held]
        yes, no = sum(e.impact_yes_usd for e in exps), sum(e.impact_no_usd for e in exps)
        events.append(replace(ev, exposures=exps, deltas={k: v for k, v in ev.deltas.items() if k not in held},
                              impact_yes_usd=yes, impact_no_usd=no, dollar_delta=yes - no))
    return replace(a, holdings=[h for h in a.holdings if h.id not in held], events=events,
                   profiles={k: v for k, v in a.profiles.items() if k not in held})

class CoverageServiceImpl:
    def __init__(self, container: Any, reader: PositionReader | None = None) -> None:
        self.c = container
        self.reader = reader or PositionReader(getattr(getattr(container, "hedge", None), "venues", None))

    async def wallets(self, session: str, extra: str | None) -> list[str]:
        from app.providers.portfolio.base import SourceError
        from app.providers.portfolio.solana_wallet import validate_address, validate_addresses

        out: list[str] = []
        raw = ([extra] if extra else []) + [acc.address for acc in (await self.c.portfolio.get_portfolio(session)).accounts
                                            if acc.provider in ("solana", "phoenix") and acc.address]
        for i, value in enumerate(raw):
            try:
                out += [validate_address(value)] if i == 0 and extra else validate_addresses(value)
            except (SourceError, ValueError):
                log.debug("coverage: skipping invalid Solana address")
        return list(dict.fromkeys(out))[:MAX_WALLETS]

    async def coverage(self, session: str, wallet: str | None = None, fresh: bool = False) -> CoverageResponse:
        wallets = await self.wallets(session, wallet)
        if not wallets:
            return CoverageResponse(state="no_wallet", headline="Connect a wallet to see what's protected.")
        key = "coverage:v1:" + hashlib.sha1(f"{session}:{','.join(wallets)}".encode()).hexdigest()[:16]

        async def compute() -> dict:
            return (await self._compute(session, wallets, fresh)).model_dump(mode="json")

        if fresh:
            out = await compute()
            from app.core.cache import get_cache

            await get_cache().set(key, out, RESPONSE_TTL)
            return CoverageResponse.model_validate(out)
        return CoverageResponse.model_validate(await cached(key, RESPONSE_TTL, compute))

    async def _compute(self, session: str, wallets: list[str], fresh: bool) -> CoverageResponse:
        reads = await asyncio.gather(*[self.reader.jupiter(w, fresh) for w in wallets],
                                     *[self.reader.phoenix(w, fresh) for w in wallets])
        jup_reads, phx_reads = reads[:len(wallets)], reads[len(wallets):]
        sources = {"jupiter": any(r is not None for r in jup_reads), "phoenix": any(r is not None for r in phx_reads)}
        positions = [p for r in reads if r for p in r]

        a = without_held_perps(await self.c.risk.analysis(session))
        if not a.holdings or a.total <= 0:
            return CoverageResponse(state="no_portfolio", wallets=wallets, positions=positions, sources=sources,
                                    headline="Add holdings to see what's protected.",
                                    other_positions=len(positions))
        events = self._sim_events(a)
        by_id = {e.market.id: e for e in a.events}
        chosen = [e for e in sorted((e for e in events if worst_loss(e) > 0), key=worst_loss, reverse=True)]
        top = chosen[:COVERAGE_EVENTS]
        top_ids = {e.market.id for e in top}
        extra = await self._touched_events(session, positions, by_id)
        considered = {e.market.id: e for e in [*top, *extra.values()] if worst_loss(e) > 0}

        perps = [p for p in positions if p.venue == "phoenix"]
        perp_deltas = self._perp_deltas(a, perps, list({**{e.market.id: e for e in events}, **considered}.values()))
        covered: dict[str, float] = dict.fromkeys(considered, 0.0)
        venues: dict[str, set[str]] = {mid: set() for mid in considered}
        for p in positions:
            if p.venue == "jupiter" and p.market_id in considered:
                ev = considered[p.market_id]
                if p.side == bad_side(ev):
                    covered[ev.market.id] += p.size
                    venues[ev.market.id].add("jupiter")
                    p.covers.append(ev.market.id)
        for p in perps:
            signed = p.value_usd * (-1.0 if p.side == "short" else 1.0)
            for mid, ev in considered.items():
                dp = perp_deltas.get((p.venue_market_id, mid))
                if dp is None:
                    continue
                my, mn = impact_identity(ev.market.prob_yes, dp)
                gain = signed * ((my - mn) if bad_side(ev) == "yes" else (mn - my))
                if gain > 0:
                    covered[mid] += gain
                    venues[mid].add("phoenix")
                    p.covers.append(mid)

        risks: list[CoveredRisk] = []
        for mid, ev in considered.items():
            loss = worst_loss(ev)
            cov = min(max(covered[mid], 0.0), loss)
            share = cov / loss if loss > 0 else 0.0
            if mid not in top_ids and cov <= 0:
                continue
            m = ev.market
            risks.append(CoveredRisk(
                market_id=mid, question=m.question, title=short_event(m.question, 40), image=m.image,
                category=m.category,
                prob_yes=round(m.prob_yes, 4), bad_side=bad_side(ev),  # type: ignore[arg-type]
                loss_usd=round(loss, 2), covered_usd=round(cov, 2), share=round(share, 4), status=_status(share),
                top=mid in top_ids, venues=sorted(venues[mid]),  # type: ignore[arg-type]
            ))
        risks.sort(key=lambda r: (not r.top, -r.loss_usd))
        top_risks = [r for r in risks if r.top]
        at_risk = sum(r.loss_usd for r in top_risks)
        cov_top = sum(r.covered_usd for r in top_risks)
        n_prot = sum(1 for r in top_risks if r.status == "protected")
        linked = [p for p in positions if p.covers]
        before = after = None
        if linked:
            try:
                before, after = await asyncio.to_thread(self._bad_case, a, events, considered, linked, perp_deltas)
            except Exception:
                log.warning("coverage bad case failed", exc_info=True)
        return CoverageResponse(
            state="ok", wallets=wallets, headline=self._headline(n_prot, len(top_risks), linked, positions),
            protected_count=n_prot, top_count=len(top_risks), covered_usd=round(cov_top, 2),
            at_risk_usd=round(at_risk, 2), share=round(cov_top / at_risk, 4) if at_risk > 0 else 0.0,
            bad_case_before_usd=before, bad_case_after_usd=after, risks=risks,
            positions=sorted(positions, key=lambda p: (not p.covers, -p.value_usd)),
            other_positions=len(positions) - len(linked), sources=sources,
        )

    @staticmethod
    def _headline(n_prot: int, n_top: int, linked: list, positions: list) -> str:
        if not n_top:
            return "No big event risks to protect."
        if not positions:
            return "Nothing protected on-chain yet."
        if not linked:
            return "Your positions don't cover these risks."
        return f"{n_prot} of {n_top} top risks protected"

    def _sim_events(self, a: Any) -> list[Any]:
        from app.services.risk import SIM_EVENTS

        return [e for e in a.events if not e.mechanical][:SIM_EVENTS]

    async def _touched_events(self, session: str, positions: list[ProtectionPosition],
                              by_id: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        lookups: list[str] = []
        for p in positions:
            if p.venue != "jupiter" or not p.market_id or p.market_id in out:
                continue
            if p.market_id in by_id:
                out[p.market_id] = by_id[p.market_id]
            elif len(lookups) < MAX_LOOKUPS and p.market_id not in lookups:
                lookups.append(p.market_id)

        async def one(mid: str):
            try:
                _, ev = await asyncio.wait_for(self.c.risk.event_for_market(session, mid), 8.0)
                return ev
            except Exception:  # noqa: BLE001
                return None

        for mid, ev in zip(lookups, await asyncio.gather(*[one(m) for m in lookups])):
            if ev is not None:
                out[mid] = ev
        return out

    def _perp_deltas(self, a: Any, perps: list[ProtectionPosition], events: list[Any]) -> dict[tuple[str, str], float]:
        graph = self.c.hedge.graph
        impact = self.c.risk.impact
        out: dict[tuple[str, str], float] = {}
        for sym in {p.venue_market_id for p in perps}:
            prof = graph.profile_for_symbol(sym)
            for ev in events:
                dp = impact.estimate_prior(ev.market, prof).delta
                if abs(dp) >= MIN_PERP_DELTA:
                    out[(sym, ev.market.id)] = dp
        return out

    def _bad_case(self, a: Any, sim_events: list[Any], considered: dict[str, Any],
                  linked: list[ProtectionPosition], perp_deltas: dict[tuple[str, str], float]) -> tuple[float, float]:
        """(bad case without, with the positions), p5 - start over 90 days, on common random numbers."""
        from app.services.risk import SIM_PATHS, SIM_SEED

        risk = self.c.risk
        graph = self.c.hedge.graph
        t_df = risk.t_df(HORIZON_DAYS)
        start = a.total
        a2 = a
        perps: dict[str, float] = {}
        for p in linked:
            if p.venue == "phoenix":
                perps[p.venue_market_id] = perps.get(p.venue_market_id, 0.0) + (
                    p.value_usd * (-1.0 if p.side == "short" else 1.0))
        if perps:
            holdings = list(a.holdings)
            profiles = dict(a.profiles)
            for sym, signed in perps.items():
                hid = f"perp:{sym}"
                prof = graph.profile_for_symbol(sym)
                cls = prof.asset_class if prof.asset_class in ("equity", "etf", "crypto") else "other"
                holdings.append(Holding(id=hid, account_id="phoenix", symbol=sym, name=f"{sym}-PERP",
                                        asset_class=cls, quantity=0, price_usd=0, value_usd=signed,
                                        source="manual"))
                profiles[hid] = prof
            cash = Holding(id="perp:cash", account_id="phoenix", symbol="USDC", name="Perp margin offset",
                           asset_class="stablecoin", quantity=0, price_usd=1, value_usd=-sum(perps.values()),
                           source="manual")
            holdings.append(cash)
            profiles[cash.id] = graph.profile(cash)
            evs = [replace(ev, deltas={**ev.deltas, **{f"perp:{s}": perp_deltas[(s, ev.market.id)]
                                                       for s in perps if (s, ev.market.id) in perp_deltas}})
                   for ev in a.events]
            a2 = replace(a, holdings=holdings, profiles=profiles, events=evs)
        sim_ids = {e.market.id for e in sim_events}
        extra = [ev for mid, ev in considered.items() if mid not in sim_ids]
        if perps:
            extra = [next((e for e in a2.events if e.market.id == ev.market.id), ev) for ev in extra]
        hedges = [{"market_id": p.market_id, "side": p.side, "shares": p.size,
                   "price": (p.cost_usd / p.size) if p.cost_usd and p.size else 0.0}
                  for p in linked if p.venue == "jupiter"]
        inp = risk.sim_inputs(a2, HORIZON_DAYS, hedges=hedges, extra_events=extra)
        inp.pop("events")
        values = [float(v) for v in inp.pop("values")]
        n_h = len(a.holdings)
        n_b = len(getattr(a, "bets", []))  # held bets: the last columns, in every run like the holdings
        base = values[:n_h] + [0.0] * (len(values) - n_h - n_b) + values[len(values) - n_b:]
        kw = {"paths": SIM_PATHS, "seed": SIM_SEED, "student_t_df": t_df}
        exact = risk.sim_inputs(a, HORIZON_DAYS)
        exact.pop("events")
        e5 = float(risk.engine.run(**exact, **kw)["percentiles"]["p5"])
        b5 = float(risk.engine.run(values=base, **inp, **kw)["percentiles"]["p5"])
        f5 = float(risk.engine.run(values=values, **inp, **kw)["percentiles"]["p5"])
        return round(e5 - start, 2), round(e5 + f5 - b5 - start, 2)
