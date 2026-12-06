"""Allocation suggestions (methodology section 5): small, explainable, risk-reducing moves.

1. Hedge card for the event that drives the tail, with its CVaR effect read on the same simulated scenarios.
2. Mean-CVaR rebalance (Rockafellar-Uryasev LP, HiGHS) with a turnover cap and an expected-return floor.
3. Tail-risk contribution flags: holdings whose share of the bad-case loss is > 2x their weight.
4. Concentration trims and a diversification nudge.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

from app.domain.models import AllocationSuggestion, HedgeQuoteRequest
from app.services.outcomes import solana_tradable

if TYPE_CHECKING:
    from app.services.risk import EventModel, PortfolioAnalysis, RiskServiceImpl

log = logging.getLogger(__name__)

BETA = 0.95
TURNOVER = 0.15
W_MAX = 0.35
EPS_RETURN = 0.002
SCENARIOS = 3000
HORIZON = 90
CONCENTRATION = 0.25
MIN_TRADE = 0.015


def cvar(losses: np.ndarray, beta: float = BETA) -> float:
    var = np.quantile(losses, beta)
    return float(losses[losses >= var].mean())


def solve_min_cvar(r: np.ndarray, w0: np.ndarray, turnover: float = TURNOVER, w_max: float = W_MAX,
                   eps: float = EPS_RETURN, beta: float = BETA,
                   bounds: list[tuple[float, float]] | None = None) -> np.ndarray | None:
    """min_w CVaR_beta(-r w)  s.t. sum w = 1, w0/2 <= w <= max(w_max, w0), sum |w - w0| <= turnover,
    mean(r) w >= mean(r) w0 - eps.   Variables [w (N), a, u (S), t (N)].

    bounds: per-holding (lo, hi) weights replacing the default box; with eps < 0 the LP finds the least-CVaR way to
    RAISE expected return by -eps (the plan's gain-side "add" candidates: buys funded from cash only)."""
    s, n = r.shape
    nv = 2 * n + 1 + s
    c = np.zeros(nv)
    c[n] = 1.0
    c[n + 1:n + 1 + s] = 1.0 / ((1.0 - beta) * s)
    scen = sparse.hstack([sparse.csr_matrix(-r), sparse.csr_matrix(-np.ones((s, 1))), -sparse.identity(s),
                          sparse.csr_matrix((s, n))])
    eye = sparse.identity(n)
    zeros_au = sparse.csr_matrix((n, 1 + s))
    t_up = sparse.hstack([eye, zeros_au, -eye])
    t_dn = sparse.hstack([-eye, zeros_au, -eye])
    turn = sparse.hstack([sparse.csr_matrix((1, n + 1 + s)), sparse.csr_matrix(np.ones((1, n)))])
    mean_r = r.mean(axis=0)
    ret = sparse.hstack([sparse.csr_matrix(-mean_r.reshape(1, -1)), sparse.csr_matrix((1, 1 + s + n))])
    a_ub = sparse.vstack([scen, t_up, t_dn, turn, ret]).tocsr()
    b_ub = np.concatenate([np.zeros(s), w0, -w0, [turnover], [-(mean_r @ w0 - eps)]])
    a_eq = sparse.hstack([sparse.csr_matrix(np.ones((1, n))), sparse.csr_matrix((1, 1 + s + n))]).tocsr()
    # retail-sized moves: never cut a position by more than half in one suggestion; perp shorts (w < 0) stay put
    box = bounds or [(float(x), float(x)) if x < 0 else (0.5 * float(x), max(w_max, float(x))) for x in w0]
    bounds = ([(float(lo), float(hi)) for lo, hi in box]
              + [(None, None)] + [(0.0, None)] * s
              + [(0.0, None)] * n)
    try:
        res = linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=[1.0], bounds=bounds, method="highs")
    except Exception:
        log.exception("CVaR LP failed")
        return None
    if not res.success:
        log.info("CVaR LP not solved: %s", res.message)
        return None
    return np.where(w0 < 0, w0, np.clip(res.x[:n], 0.0, None))


def _pct(x: float) -> str:
    return f"{x:.0%}" if abs(x) >= 0.1 else f"{x:.1%}"


def _usd(x: float) -> str:
    return f"${abs(x):,.0f}"


class AllocationAdvisor:
    def __init__(self, container: Any, risk: RiskServiceImpl) -> None:
        self.c = container
        self.risk = risk

    async def suggest(self, session: str, a: PortfolioAnalysis) -> list[AllocationSuggestion]:
        holdings = a.holdings
        total = a.total
        if not holdings or total <= 0:
            return []
        hedge_ev, top_ev = await self._hedge_event(a)
        quote = await self._quote(session, hedge_ev) if hedge_ev else None
        perp = None
        if quote is not None and not quote.executable_on_solana:
            perp = await self._perp_alternative(session, hedge_ev)
        hedges = []
        if quote is not None and quote.shares > 0:
            hedges = [{"market_id": quote.market_id, "side": quote.side, "shares": quote.shares, "price": quote.price}]
        inp = self.risk.sim_inputs(a, HORIZON, hedges=hedges)
        events = inp.pop("events")
        r_all = await asyncio.to_thread(self.risk.engine.scenarios, inp["values"], inp["mu"], inp["cov"],
                                        inp["event_probs"], inp["event_deltas"], inp["event_corr"], HORIZON,
                                        SCENARIOS, 11, 5.0,
                                        event_corr_vec=inp.get("event_corr_vec"), exit_ratio=inp.get("exit_ratio"))
        r_all = r_all - 1.0
        n = len(holdings)
        r = r_all[:, :n]
        values = np.array([h.value_usd for h in holdings])
        w0 = values / total
        base_pnl = r @ values
        cvar0 = cvar(-base_pnl)
        out: list[AllocationSuggestion] = []

        if quote is not None and hedges and r_all.shape[1] >= n + 2:
            token_value = quote.shares * quote.price
            hedged_pnl = base_pnl + token_value * r_all[:, n]  # cash leg has zero return
            improvement = cvar0 - cvar(-hedged_pnl)
            out.append(self._hedge_card(hedge_ev, quote, improvement, hedge_ev is top_ev, perp))

        out.extend(self._rebalance(a, r, w0, total, cvar0, events))
        out.extend(self._tail_flags(a, r, w0, base_pnl, cvar0, events, {s.symbol for s in out if s.symbol}))
        out.extend(self._concentration(a, w0, {s.symbol for s in out if s.symbol and s.kind == "trim"}))
        div = self._diversify(a, w0)
        if div:
            out.append(div)
        return out[:8]

    async def _hedge_event(self, a: PortfolioAnalysis) -> tuple[EventModel | None, EventModel | None]:
        """(event to hedge, top event). The highest-impact non-mechanical event that is executable on Solana
        (Jupiter-listed Polymarket, confirmed by a throttled, cached point lookup) when it carries at least 10% of the
        top event's risk; otherwise the top event itself (its card then points to the Phoenix perp route)."""
        cands = sorted((e for e in a.events if not e.mechanical), key=lambda e: e.risk_score, reverse=True)
        if not cands:
            return None, None
        top = cands[0]
        hedge = getattr(self.c, "hedge", None)
        checks = 0
        for ev in cands[:8]:
            if ev.risk_score < 0.1 * top.risk_score:
                break
            if solana_tradable(ev.market):
                return ev, top
            if ev.market.venue != "polymarket" or hedge is None or not hasattr(hedge, "solana_tradable") or checks >= 3:
                continue
            checks += 1
            try:
                if await asyncio.wait_for(hedge.solana_tradable(ev.market), timeout=6.0):
                    return ev, top
            except Exception:  # noqa: BLE001 - Jupiter slow / down: fall through to the next candidate
                log.info("jupiter check for %s failed", ev.market.id)
        return top, top

    async def _perp_alternative(self, session: str, ev: EventModel | None):
        if ev is None:
            return None
        try:
            return await asyncio.wait_for(self.c.hedge.quote(session, HedgeQuoteRequest(
                instrument="perp", market_id=ev.market.id, coverage=0.5)), timeout=6.0)
        except Exception:  # noqa: BLE001 - no perp moves with this event
            return None

    async def _quote(self, session: str, ev: EventModel):
        try:
            hedge = self.c.hedge
            return await asyncio.wait_for(
                hedge.quote(session, HedgeQuoteRequest(instrument="outcome", market_id=ev.market.id, coverage=0.5)),
                timeout=8.0)
        except Exception:
            log.warning("hedge quote for allocation failed", exc_info=True)
            return None

    def _hedge_card(self, ev: EventModel, quote, improvement: float, is_top: bool = True,
                    perp=None) -> AllocationSuggestion:
        side = quote.side.upper()
        q = ev.market.question.rstrip("?")
        lead = ("This event moves your portfolio the most." if is_top else
                "Of the events you can hedge on Solana today, this one moves your portfolio the most.")
        if quote.executable_on_solana:
            route = " Executable on Solana via Jupiter Prediction (USDC)."
        elif perp is not None and perp.perp_symbol:
            short = "Short" if "Short" in (perp.note or "") else "Long"
            route = (f" This market trades on {ev.market.venue.capitalize()}, not on Solana; the on-chain alternative is "
                     f"a Phoenix perp: {short.lower()} about {_usd(perp.perp_notional_usd or 0)} of {perp.perp_symbol}.")
        else:
            route = (f" This market trades on {ev.market.venue.capitalize()}, not on Solana; a Phoenix perp hedge on "
                     f"your largest exposure is the on-chain alternative.")
        return AllocationSuggestion(
            kind="hedge", market_id=ev.market.id,
            title=f"Hedge \"{q}\" with {quote.shares:,.0f} {side} shares",
            detail=(f"{lead} Buying {side} for about {_usd(quote.cost_usd)} pays {_usd(quote.payout_usd)} if it goes "
                    f"against you, covering about {quote.coverage:.0%} of the swing. In our simulation it trims your "
                    f"bad-case (worst 5%) loss by about {_usd(max(improvement, 0))} over {HORIZON} days.{route}"),
            cvar_improvement_usd=round(float(improvement), 2),
        )

    def _top_event_for(self, hid: str, events: list[EventModel], value: float) -> EventModel | None:
        cands = [e for e in events if hid in e.deltas and e.deltas[hid] * e.dollar_delta > 0]
        return max(cands, key=lambda e: abs(e.deltas[hid]) * value, default=None)

    def _rebalance(self, a, r, w0, total, cvar0, events) -> list[AllocationSuggestion]:
        w = solve_min_cvar(r, w0)
        if w is None:
            return []
        values = w0 * total
        cvar_new = cvar(-(r @ (w * total)))
        improvement = cvar0 - cvar_new
        if improvement < 0.001 * total:
            return []
        dw = w - w0
        trades = [(i, d) for i, d in enumerate(dw) if abs(d) >= MIN_TRADE]
        trades.sort(key=lambda x: x[1])
        out: list[AllocationSuggestion] = []
        first = True
        adds = [a.holdings[i].symbol for i, d in trades if d > 0]
        for i, d in trades:
            h = a.holdings[i]
            if d < 0:
                ev = self._top_event_for(h.id, events, values[i])
                why = f", mostly through \"{ev.market.question.rstrip('?')}\"" if ev else ""
                dest = f" into {', '.join(adds[:2])}" if adds else ""
                detail = (f"Moving {_pct(-d)} of your portfolio ({_usd(-d * total)}) out of {h.symbol}{dest} lowers "
                          f"your bad-case loss{why}.")
                if first:
                    detail += (f" Together with the other moves below, this cuts the worst-5% loss by about "
                               f"{_usd(improvement)} while keeping expected return roughly the same.")
                out.append(AllocationSuggestion(kind="trim", symbol=h.symbol, title=f"Trim {h.symbol} from "
                                                f"{_pct(w0[i])} to {_pct(w[i])}", detail=detail,
                                                current_weight=round(float(w0[i]), 4),
                                                target_weight=round(float(w[i]), 4),
                                                cvar_improvement_usd=round(float(improvement), 2) if first else None))
                first = False
            else:
                prof = a.profiles[h.id]
                role = ("a low-volatility buffer" if prof.asset_class in ("stablecoin", "cash")
                        else "a holding that tends to hold up when your other positions fall")
                out.append(AllocationSuggestion(
                    kind="add", symbol=h.symbol, title=f"Add to {h.symbol} ({_pct(w0[i])} to {_pct(w[i])})",
                    detail=f"{h.symbol} acts as {role} in the simulated bad scenarios, so a bit more of it "
                           f"balances the trims above.",
                    current_weight=round(float(w0[i]), 4), target_weight=round(float(w[i]), 4),
                    cvar_improvement_usd=round(float(improvement), 2) if first else None))
                first = False
        return out

    def _tail_flags(self, a, r, w0, pnl, cvar0, events, skip: set[str]) -> list[AllocationSuggestion]:
        if cvar0 <= 0:
            return []
        tail = pnl <= np.quantile(pnl, 1 - BETA)
        values = w0 * a.total
        rc = values * -r[tail].mean(axis=0) / cvar0  # share of the tail loss per holding (sums to ~1)
        out: list[AllocationSuggestion] = []
        for i in np.argsort(-rc):
            h = a.holdings[i]
            if h.symbol in skip or w0[i] < 0.05 or rc[i] <= 2 * w0[i] or rc[i] < 0.15:
                continue
            target = min(w0[i], 1.5 * w0[i] * w0[i] / rc[i] + 0.5 * w0[i])
            ev = self._top_event_for(h.id, events, values[i])
            why = f" The biggest driver is \"{ev.market.question.rstrip('?')}\"." if ev else ""
            out.append(AllocationSuggestion(
                kind="trim", symbol=h.symbol,
                title=f"{h.symbol} is {_pct(w0[i])} of your money but {_pct(rc[i])} of your bad-case loss",
                detail=f"In the worst 5% of simulated outcomes {h.symbol} causes an outsized share of the loss.{why} "
                       f"Bringing it toward {_pct(target)} would make the risk match its size.",
                current_weight=round(float(w0[i]), 4), target_weight=round(float(target), 4)))
            if len(out) >= 2:
                break
        return out

    def _concentration(self, a, w0, skip: set[str]) -> list[AllocationSuggestion]:
        out = []
        for i, h in enumerate(a.holdings):
            prof = a.profiles[h.id]
            if prof.asset_class in ("stablecoin", "cash") or (prof.asset_class == "etf" and prof.sector == "broad"):
                continue
            if w0[i] > CONCENTRATION and h.symbol not in skip:
                out.append(AllocationSuggestion(
                    kind="trim", symbol=h.symbol, title=f"{h.symbol} is a big single bet ({_pct(w0[i])})",
                    detail=f"More than a quarter of your portfolio rides on one name. Trimming to about 20% limits the "
                           f"damage from news that only hits {h.symbol}.",
                    current_weight=round(float(w0[i]), 4), target_weight=0.20))
        return out

    def _diversify(self, a, w0) -> AllocationSuggestion | None:
        by_class: dict[str, float] = {}
        for i, h in enumerate(a.holdings):
            cls = a.profiles[h.id].asset_class
            by_class[cls] = by_class.get(cls, 0.0) + float(w0[i])
        crypto = by_class.get("crypto", 0.0)
        if crypto > 0.5:
            return AllocationSuggestion(
                kind="diversify", title=f"Crypto is {_pct(crypto)} of your portfolio",
                detail="Crypto assets tend to fall together. A broad stock index fund or short-term bonds would give "
                       "you something that does not move in lockstep with bitcoin.",
                current_weight=round(crypto, 4))
        top_cls, top_w = max(by_class.items(), key=lambda kv: kv[1])
        if top_w > 0.85 and len(a.holdings) >= 2:
            return AllocationSuggestion(
                kind="diversify", title=f"Almost everything is in {top_cls}",
                detail="Holding a second kind of asset (bonds, gold or a little cash) cushions you when one market "
                       "has a bad quarter.", current_weight=round(top_w, 4))
        if len(a.holdings) < 4:
            return AllocationSuggestion(
                kind="diversify", title="Only a few holdings",
                detail="With fewer than four positions, a single event can swing your whole portfolio. A broad index "
                       "fund spreads that risk cheaply.")
        return None
