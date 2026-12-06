"""Opportunities (GET /api/opportunities): the gain side of the portfolio in one ranked list.

Sources (each optional; a failing one only drops its own cards):
  edge       price-threshold markets our own vol model prices away from the market (services/fair_value.py), sized
             with the CRRA Kelly fraction and cap (quant.kelly_scale) on the already-shrunk fair probability, at most
             2% of the market's liquidity; under $5 (the venue minimum) no card.
  arb        locked or near-locked baskets across outcomes, strikes and venues (services/arbitrage.py), scaled to the
             cash the user holds.
  carry      Phoenix funding carry on the user's own holdings (services/yield_ideas.py).
  idle       idle cash / stablecoins / SOL into the best risk-labelled Solana yield (services/yield_ideas.py).
  drift      NO on mid-priced event markets about one to three months out ("nothing happens by the deadline"): the one
             edge that held out of sample in the 2026 calibration refit (scripts/quant_fit/calibration.py; Polymarket,
             NO at 35-65%, 30 days out: +14.8% per $1 [+7.5, +22.5] on 389 unseen events; train +9.6%). We plan with
             half of it (DRIFT_EDGE), net of the venue fee, one market per event, price markets and crypto excluded.
  near       high-probability markets ending soon whose calibrated chance beats the ask (services/yield_ideas.py); OFF:
             out of sample on 2026 markets the rule lost 1.75% per bet (-29%/yr) with no threshold that rescues it.
Ranking: expected dollars over the card's own horizon x a risk weight (locked 1, low 0.9, medium 0.7, high 0.5).
Informational only: the user reviews and signs every trade. Cached 5 minutes per portfolio.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from datetime import UTC, datetime
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from app.core.cache import cached
from app.domain.models import Portfolio, utcnow

log = logging.getLogger(__name__)

Kind = Literal["edge", "drift", "arb", "carry", "idle", "near"]
Risk = Literal["locked", "low", "medium", "high"]
RISK_WEIGHT = {"locked": 1.0, "low": 0.9, "medium": 0.7, "high": 0.5}
NON_RISKY = {"cash", "stablecoin"}
MIN_STAKE_USD = 5.0
LIQ_SHARE = 0.02
MAX_CARDS = 12
NEAR_CERTAIN = False  # lost money out of sample (see the docstring); kept for a future calibration that beats the price
DRIFT_EDGE = 0.07  # planned NO edge per $1 before fees: half the out-of-sample +14.8%, near its lower bound
DRIFT_PRICE = (0.35, 0.65)  # YES mid
DRIFT_DAYS = (21.0, 120.0)  # the 30- and 90-day snapshots both held (90 days: +31.6%, thin)
DRIFT_MIN_LIQ = 10_000.0
DRIFT_MAX_SPREAD = 0.04
DRIFT_MAX = 10
DRIFT_PER_THEME = 2  # "average GPU rental price above X" in five months is one bet, not five
DRIFT_VENUES = {"polymarket", "kalshi"}  # measured on Polymarket; Kalshi pays its own fee (arbitrage.fee_rate)
DRIFT_SKIP_CATEGORIES = {"crypto", "sports"}
# Growth basket (growth-style portfolios, quant.risk_style): a rolling set of NO-drift bets aimed at TARGET_PCT a year
# together with the holdings' own expected return and idle yield. Sized at full Kelly on the planned (halved) edge,
# i.e. half Kelly on the edge actually measured; at most BASKET_BET_CAP of the portfolio per bet.
TARGET_PCT = 0.10
BASKET_AIM = 0.15  # the basket is scaled so the whole portfolio expects this (a typical year clears TARGET_PCT)
BASKET_MIN_ADD = 0.05  # the bets add at least this much on top of what the holdings and idle yield already expect
BASKET_TRIM = 0.30  # the basket is funded from cash plus at most this share of the largest risky holding
BASKET_MAX_SHARE = 0.40  # never more than this share of the portfolio in bets at once
BASKET_BAD_YEAR = 0.15  # the bets' 1-in-20 year never loses more than this share of the portfolio
BASKET_BET_CAP = 0.08
BASKET_RHO = 0.25  # same-category bets move together (Gaussian copula) in the basket's year simulation
BASKET_SIMS = 4000
TTL = 300


class Opportunity(BaseModel):
    id: str
    kind: Kind
    title: str
    line: str  # one plain sentence, "one option is ..." style
    expected_gain_usd: float  # over horizon_days (per year for carry / idle)
    return_pct: float | None = None  # expected return on the money put in, over the horizon
    annualised_pct: float | None = None
    horizon_days: float | None = None
    stake_usd: float | None = None  # money put in (notional for carry)
    worst_case_usd: float | None = None  # most it can lose (0 for a locked basket)
    risk: Risk
    risks: list[str] = Field(default_factory=list)
    executable_on_solana: bool = False
    market_id: str | None = None
    symbol: str | None = None
    image: str | None = None
    venue: str | None = None
    url: str | None = None
    extra_ask: float | None = Field(default=None, exclude=True)  # basket sim inputs, not part of the API
    extra_fee: float | None = Field(default=None, exclude=True)


class GrowthBasket(BaseModel):
    """A rolling set of small NO-drift bets for a growth-style portfolio, read over one year."""
    target_pct: float
    bets: list[Opportunity]
    stake_usd: float  # money in the basket at once
    funded_from_cash_usd: float
    funded_from_trim_usd: float  # the rest: a small trim of the largest risky holding
    trim_symbol: str | None = None
    bets_usd_per_year: float  # expected, replacing each bet when it settles
    holdings_usd_per_year: float  # the holdings' own expected return (the model's premium per holding)
    yield_usd_per_year: float  # idle money put to work (best option per idle holding)
    total_usd_per_year: float
    total_pct: float
    p_losing_year: float  # bets alone, from the year simulation
    p_hits_target: float  # whole portfolio reaches target_pct (bets simulated, holdings and yield at expectation)
    bad_year_usd: float  # 5th percentile of the bets' year
    measured_edge_usd_per_year: float  # the same basket at the edge measured out of sample (+14.8%)
    total_pct_measured: float  # the whole portfolio's expected year at the measured edge
    line: str
    how: list[str] = Field(default_factory=list)


class Opportunities(BaseModel):
    gamma: float
    wealth_usd: float
    cash_usd: float
    headline: str
    items: list[Opportunity] = Field(default_factory=list)
    yearly_usd: float = 0.0  # carry + idle, per year
    one_off_usd: float = 0.0  # edges + arbs + near-certain, over their own horizons
    sources: dict[str, bool] = Field(default_factory=dict)
    basket: GrowthBasket | None = None
    as_of: datetime = Field(default_factory=utcnow)


def _usd(x: float) -> str:
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.0f}" if abs(x) >= 100 else f"{sign}${abs(x):,.2f}"


def score(o: Opportunity) -> float:
    return o.expected_gain_usd * RISK_WEIGHT[o.risk]


def edge_cards(edges: list[Any], wealth: float, gamma: float) -> list[Opportunity]:
    from app.services.belief import kelly_stake
    from app.services.quant import kelly_scale

    frac, cap = kelly_scale(gamma)
    out = []
    for e in edges:
        price = e.ask + e.fee
        stake, _ = kelly_stake(e.fair, price, wealth, lam=1.0, fraction=frac, cap=cap)  # fair is already shrunk
        stake = min(stake, LIQ_SHARE * e.market.liquidity_usd)
        if stake < MIN_STAKE_USD:
            continue
        gain = stake * e.ev_per_dollar
        days = max(e.days, 1 / 24)
        out.append(Opportunity(
            id=f"edge:{e.market.id}:{e.side}", kind="edge", title=e.market.question, line=e.note,
            expected_gain_usd=round(gain, 2), return_pct=round(e.ev_per_dollar, 4),
            annualised_pct=round(e.ev_per_dollar * 365 / days, 2) if days >= 7 else None, horizon_days=round(days, 2),
            stake_usd=round(stake, 2), worst_case_usd=round(stake, 2), risk="high" if e.band > 0.04 else "medium",
            risks=[f"Our model says {e.fair:.0%}, the market says {e.ask:.0%}; the market is usually right."],
            executable_on_solana=bool(e.market.solana and e.market.solana.tradable), market_id=e.market.id,
            symbol=e.asset, image=e.market.image, venue=e.market.venue, url=e.market.url))
    return out


_MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}


def theme(question: str) -> str:
    """The question with numbers, dates and strikes removed: rungs and monthly repeats of one question share it."""
    words = re.findall(r"[a-z0-9$.,%]+", question.lower())
    return " ".join(w for w in words if not re.search(r"\d", w) and w not in _MONTHS)


def drift_markets(markets: list[Any], now: datetime | None = None) -> list[tuple[Any, float, float]]:
    """(market, NO ask incl. half spread, fee per share), the most liquid market per event first, at most DRIFT_MAX."""
    from app.providers.markets.base import days_until
    from app.services import fair_value
    from app.services.arbitrage import fee_rate
    from app.services.market_quality import is_live
    from app.services.profile import side_ask

    now = now or datetime.now(UTC)
    seen: set[str] = set()
    themes: dict[str, int] = {}
    out = []
    for m in sorted(markets, key=lambda m: -(m.liquidity_usd or 0.0)):
        key = m.event_id or m.id
        days = days_until(m.end_date, now)
        if (key in seen or m.venue not in DRIFT_VENUES or not is_live(m, now) or days is None
                or themes.get(theme(m.question), 0) >= DRIFT_PER_THEME
                or not DRIFT_DAYS[0] <= days <= DRIFT_DAYS[1] or not DRIFT_PRICE[0] <= m.prob_yes <= DRIFT_PRICE[1]
                or (m.liquidity_usd or 0.0) < DRIFT_MIN_LIQ or m.spread is None or m.spread > DRIFT_MAX_SPREAD
                or (m.category or "").lower() in DRIFT_SKIP_CATEGORIES or fair_value.parse(m, now) is not None):
            continue
        ask = side_ask(m, "no")
        fee = fee_rate(m) * ask * (1.0 - ask)
        if DRIFT_EDGE * ask - fee <= 0:
            continue
        seen.add(key)
        themes[theme(m.question)] = themes.get(theme(m.question), 0) + 1
        out.append((m, ask, fee))
        if len(out) >= DRIFT_MAX:
            break
    return out


def drift_cards(markets: list[Any], wealth: float, gamma: float, now: datetime | None = None,
                growth: bool = False) -> list[Opportunity]:
    """growth: the basket's sizing (full Kelly on the halved edge, BASKET_BET_CAP) instead of the CRRA one."""
    from app.providers.markets.base import days_until
    from app.services.belief import kelly_stake
    from app.services.quant import kelly_scale

    frac, cap = (1.0, BASKET_BET_CAP) if growth else kelly_scale(gamma)
    out = []
    for m, ask, fee in drift_markets(markets, now):
        price = ask + fee
        fair = min(ask * (1.0 + DRIFT_EDGE), 0.99)
        stake, _ = kelly_stake(fair, price, wealth, lam=1.0, fraction=frac, cap=cap)
        stake = min(stake, LIQ_SHARE * m.liquidity_usd)
        if stake < MIN_STAKE_USD:
            continue
        ev = fair / price - 1.0
        days = days_until(m.end_date, now) or DRIFT_DAYS[0]
        out.append(Opportunity(
            id=f"drift:{m.id}", kind="drift", title=m.question,
            line=(f"One option is NO at {ask * 100:.0f}c: mid-priced questions a month or more out resolved NO more "
                  f"often than priced in 2026 (about +{DRIFT_EDGE:.0%} per $1 planned)."),
            expected_gain_usd=round(stake * ev, 2), return_pct=round(ev, 4), annualised_pct=round(ev * 365 / days, 4),
            horizon_days=round(days, 1), stake_usd=round(stake, 2), worst_case_usd=round(stake, 2), risk="high",
            risks=["A statistical edge across many markets, not a view on this one: any single bet can be lost in full.",
                   "Measured on Polymarket 2026 markets; it may fade."],
            executable_on_solana=bool(m.solana and m.solana.tradable), market_id=m.id, image=m.image,
            venue=m.venue, url=m.url))
    return out


def simulate_basket(bets: list[Opportunity], categories: list[str], edge: float = DRIFT_EDGE,
                    sims: int = BASKET_SIMS, seed: int = 7) -> np.ndarray:
    """Profit of the bets over one year, each bet replaced by a like one when it settles (365 / days rounds, the
    last one partial), wins drawn at P(NO) = ask x (1 + edge) with same-category bets correlated (BASKET_RHO)."""
    from scipy.special import ndtr

    if not bets:
        return np.zeros(sims)
    rng = np.random.default_rng(seed)
    stake = np.array([b.stake_usd or 0.0 for b in bets])
    ask = np.array([b.extra_ask or 0.5 for b in bets])
    price = ask + np.array([b.extra_fee or 0.0 for b in bets])  # all-in price per share
    p_win = np.minimum(ask * (1.0 + edge), 0.99)
    rounds = 365.0 / np.maximum(np.array([b.horizon_days or 30.0 for b in bets]), 1.0)
    k_max = math.ceil(rounds.max())
    cats = sorted(set(categories))
    cat_ix = np.array([cats.index(c) for c in categories])
    total = np.zeros(sims)
    for k in range(k_max):
        active = np.clip(rounds - k, 0.0, 1.0)  # 1 full round, a fraction for the last one, 0 after
        z_cat = rng.standard_normal((sims, len(cats)))
        eps = rng.standard_normal((sims, len(bets)))
        u = ndtr(math.sqrt(BASKET_RHO) * z_cat[:, cat_ix] + math.sqrt(1 - BASKET_RHO) * eps)
        on = rng.random((sims, len(bets))) < active
        win = u < p_win
        total += np.where(on, np.where(win, stake * (1.0 / price - 1.0), -stake), 0.0).sum(axis=1)
    return total


def growth_basket(markets: list[Any], portfolio: Portfolio, gamma: float, premiums: dict[str, float],
                  idle_usd_per_year: float, now: datetime | None = None) -> GrowthBasket | None:
    """The basket for a growth-style portfolio; None when no bet qualifies."""
    wealth = float(portfolio.total_value_usd or 0.0)
    picks = {m.id: (m, ask, fee) for m, ask, fee in drift_markets(markets, now)}
    bets = drift_cards([m for m, _, _ in picks.values()], wealth, gamma, now=now, growth=True)
    if not bets or wealth <= 0:
        return None
    for b in bets:  # the simulation needs the all-in price and fee behind each card
        _, ask, fee = picks[b.market_id]
        b.extra_ask, b.extra_fee = ask, fee
    cats = [(picks[b.market_id][0].category or "other").lower() for b in bets]
    risky = [h for h in portfolio.holdings if h.asset_class not in NON_RISKY and h.asset_class != "prediction"]
    base = sum(premiums.get(h.id, 0.0) * h.value_usd for h in risky) + idle_usd_per_year
    cash = sum(h.value_usd for h in portfolio.holdings if h.asset_class in NON_RISKY)
    trim = max(risky, key=lambda h: h.value_usd, default=None)
    budget = min(cash + (BASKET_TRIM * trim.value_usd if trim else 0.0), BASKET_MAX_SHARE * wealth)
    year = simulate_basket(bets, cats)
    # profit is linear in the stakes (same random draws), so scaling the full-size basket is exact: aim for
    # BASKET_AIM, within the funding budget and the bad-year limit
    full, full_stake, full_bad = float(year.mean()), sum(b.stake_usd or 0.0 for b in bets), float(np.quantile(year, .05))
    aim = max(BASKET_AIM * wealth, base + BASKET_MIN_ADD * wealth)
    scale = min(1.0, max(aim - base, 0.0) / full) if full > 0 else 0.0
    scale = min(scale, budget / full_stake if full_stake > 0 else 0.0)
    if full_bad < 0:
        scale = min(scale, BASKET_BAD_YEAR * wealth / -full_bad)
    bets = [b for b in bets if (b.stake_usd or 0.0) * scale >= MIN_STAKE_USD] if scale > 0 else []
    if not bets:
        return None
    for b in bets:
        b.stake_usd = round((b.stake_usd or 0.0) * scale, 2)
        b.worst_case_usd = b.stake_usd
        b.expected_gain_usd = round(b.stake_usd * (b.return_pct or 0.0), 2)
    cats = [(picks[b.market_id][0].category or "other").lower() for b in bets]
    year = simulate_basket(bets, cats)
    measured = simulate_basket(bets, cats, edge=0.148)
    stake = sum(b.stake_usd or 0.0 for b in bets)
    from_cash = min(cash, stake)
    from_trim = stake - from_cash
    trim = trim if from_trim > 0.005 else None
    holdings = sum(premiums.get(h.id, 0.0) * h.value_usd for h in risky)
    if trim is not None:
        holdings -= premiums.get(trim.id, 0.0) * min(from_trim, trim.value_usd)
    bets_yr = float(year.mean())
    total = holdings + idle_usd_per_year + bets_yr
    p_target = float(np.mean(holdings + idle_usd_per_year + year >= TARGET_PCT * wealth))
    p_loss = float(np.mean(year < 0))
    bad = float(np.quantile(year, 0.05))
    line = (f"About {total / wealth:.0%} a year expected: {_usd(holdings)} from your holdings, {_usd(bets_yr)} from "
            f"{len(bets)} small NO bets, {_usd(idle_usd_per_year)} from idle money.")
    how = [
        f"{len(bets)} bets of about {_usd(stake / len(bets))}, {_usd(stake)} in total; each is replaced when it settles.",
        f"The bets lose money in about {p_loss:.0%} of years; a bad year (1 in 20) is {_usd(bad)}.",
        (f"At the edge measured on unseen 2026 markets (+14.8% per bet) the bets make about "
         f"{_usd(float(measured.mean()))} a year; we plan with half of it."),
        "Mid-priced questions a month or more out resolved NO more often than priced. Any single bet can be lost.",
    ]
    if trim is not None:
        how.append(f"Funded from {_usd(from_cash)} cash and a {_usd(from_trim)} trim of {trim.symbol}.")
    return GrowthBasket(
        target_pct=TARGET_PCT, bets=bets, stake_usd=round(stake, 2), funded_from_cash_usd=round(from_cash, 2),
        funded_from_trim_usd=round(from_trim, 2), trim_symbol=trim.symbol if trim else None,
        bets_usd_per_year=round(bets_yr, 2), holdings_usd_per_year=round(holdings, 2),
        yield_usd_per_year=round(idle_usd_per_year, 2), total_usd_per_year=round(total, 2),
        total_pct=round(total / wealth, 4), p_losing_year=round(p_loss, 3), p_hits_target=round(p_target, 3),
        bad_year_usd=round(bad, 2), measured_edge_usd_per_year=round(float(measured.mean()), 2),
        total_pct_measured=round((holdings + idle_usd_per_year + float(measured.mean())) / wealth, 4), line=line,
        how=how)


def arb_cards(arbs: list[Any], cash: float) -> list[Opportunity]:
    out = []
    for a in arbs:
        if a.profit_usd <= 0 or a.cost_usd <= 0:
            continue
        scale = min(1.0, cash / a.cost_usd) if cash > 0 else 1.0
        cost = a.cost_usd * scale
        if cost < MIN_STAKE_USD:
            continue
        out.append(Opportunity(
            id=f"arb:{a.id}", kind="arb", title=a.title, line=a.note, expected_gain_usd=round(a.profit_usd * scale, 2),
            return_pct=round(a.profit_pct, 4), annualised_pct=a.annualised_pct, horizon_days=a.days_to_resolution,
            stake_usd=round(cost, 2), worst_case_usd=0.0 if a.locked else None,
            risk="locked" if a.locked else "low", risks=a.risks, executable_on_solana=a.executable_on_solana,
            market_id=a.legs[0].market_id if a.legs else None, url=a.legs[0].url if a.legs else None,
            venue=a.legs[0].venue if a.legs else None))
    return out


def yield_cards(y: Any) -> list[Opportunity]:
    out = []
    for c in y.carry:
        out.append(Opportunity(
            id=f"carry:{c.perp_symbol}:{c.side}", kind="carry", title=f"Earn funding on {c.symbol}", line=c.line,
            expected_gain_usd=round(c.yearly_usd, 2), annualised_pct=round(c.net_apy, 4), horizon_days=365,
            stake_usd=round(c.notional_usd, 2), risk=c.flip_risk, risks=c.risks, executable_on_solana=True,
            symbol=c.symbol, venue="phoenix"))
    for i in y.idle:
        out.append(Opportunity(
            id=f"idle:{i.holding_id}", kind="idle", title=f"Put idle {i.symbol} to work", line=i.line,
            expected_gain_usd=round(i.yearly_usd, 2), annualised_pct=round(i.best.apy, 4), horizon_days=365,
            stake_usd=round(i.value_usd, 2), risk=i.best.risk, risks=[i.best.risk_note],
            executable_on_solana=not i.needs_move, symbol=i.symbol, url=i.best.url))
    if NEAR_CERTAIN:
        for n in y.near_certain:
            out.append(Opportunity(
                id=f"near:{n.market_id}:{n.side}", kind="near", title=n.question, line=n.line,
                expected_gain_usd=round(n.stake_usd * n.expected_return, 2), return_pct=round(n.expected_return, 4),
                annualised_pct=round(n.expected_apy, 4), horizon_days=round(n.days, 1), stake_usd=n.stake_usd,
                worst_case_usd=n.worst_case_usd, risk="high", risks=[n.tail_note], executable_on_solana=n.on_solana,
                market_id=n.market_id, image=n.image, venue=n.venue))
    return out


def headline(items: list[Opportunity], yearly: float, one_off: float) -> str:
    if not items:
        return "No trade clears the bar today."
    parts = []
    if yearly > 0:
        parts.append(f"{_usd(yearly)}/yr from carry and yield")
    if one_off > 0:
        parts.append(f"{_usd(one_off)} expected from mispriced markets")
    return f"{len(items)} ideas: " + ", ".join(parts) + "."


def assemble(items: list[Opportunity], wealth: float, cash: float, gamma: float,
             sources: dict[str, bool]) -> Opportunities:
    seen: set[str] = set()
    ranked = []
    for o in sorted(items, key=score, reverse=True):
        if o.id in seen or o.expected_gain_usd <= 0:
            continue
        seen.add(o.id)
        ranked.append(o)
    ranked = ranked[:MAX_CARDS]
    yearly = sum(o.expected_gain_usd for o in ranked if o.kind in ("carry", "idle"))
    one_off = sum(o.expected_gain_usd for o in ranked if o.kind not in ("carry", "idle"))
    return Opportunities(gamma=round(gamma, 2), wealth_usd=round(wealth, 2), cash_usd=round(cash, 2),
                         headline=headline(ranked, yearly, one_off), items=ranked, yearly_usd=round(yearly, 2),
                         one_off_usd=round(one_off, 2), sources=sources)


class OpportunitiesService:
    def __init__(self, container: Any) -> None:
        self.c = container

    async def opportunities(self, session: str) -> Opportunities:
        portfolio: Portfolio = await self.c.portfolio.get_portfolio(session)
        tag = hashlib.sha1(repr(sorted((h.id, round(h.value_usd, 0)) for h in portfolio.holdings)).encode()).hexdigest()

        async def compute() -> dict:
            return (await self.for_portfolio(portfolio, await self._premiums(session))).model_dump(mode="json")

        return Opportunities.model_validate(await cached(f"opps:v2:{tag[:16]}", TTL, compute))

    async def _premiums(self, session: str) -> dict[str, float]:
        """holding id -> the risk model's expected annual return (TickerProfile.premium)."""
        try:
            a = await self.c.risk.analysis(session, fast=True)
            return {hid: float(p.premium) for hid, p in a.profiles.items()}
        except Exception:
            log.info("opportunities: no expected returns", exc_info=True)
            return {}

    async def _markets(self) -> list[Any]:
        try:
            return await self.c.market_index.all_markets()
        except Exception:
            log.info("opportunities: market index unavailable", exc_info=True)
            return []

    async def _edges(self, markets: list[Any]) -> list[Any] | None:
        from app.services import fair_value

        try:
            spots = await fair_value.warm(self.c, markets)
            return fair_value.ladder_edges(markets, spots, now=datetime.now(UTC))
        except Exception:
            log.info("opportunities: ladder edges failed", exc_info=True)
            return None

    @staticmethod
    def _arbs(markets: list[Any]) -> list[Any] | None:
        from app.services import arbitrage

        try:
            return arbitrage.scan(markets)
        except Exception:
            log.info("opportunities: arbitrage scan failed", exc_info=True)
            return None

    async def _yield(self, portfolio: Portfolio) -> Any | None:
        from app.services.yield_ideas import YieldIdeasService

        try:
            return await YieldIdeasService(self.c).for_portfolio(portfolio)
        except Exception:
            log.info("opportunities: yield ideas failed", exc_info=True)
            return None

    async def for_portfolio(self, portfolio: Portfolio, premiums: dict[str, float] | None = None) -> Opportunities:
        from app.services.quant import risk_gamma, risk_style

        wealth = float(portfolio.total_value_usd or 0.0)
        cash = sum(h.value_usd for h in portfolio.holdings if h.asset_class in NON_RISKY)
        gamma = risk_gamma(wealth)
        markets = await self._markets()
        edges, y = await asyncio.gather(self._edges(markets), self._yield(portfolio))
        arbs = self._arbs(markets)
        items: list[Opportunity] = []
        basket = None
        try:
            if risk_style(gamma) == "growth":
                idle = sum(i.yearly_usd for i in y.idle) if y is not None else 0.0
                basket = growth_basket(markets, portfolio, gamma, premiums or {}, idle)
                items += basket.bets if basket else []
            else:
                items += drift_cards(markets, wealth, gamma)
        except Exception:
            log.info("opportunities: drift ideas failed", exc_info=True)
        if edges:
            items += edge_cards(edges, wealth, gamma)
        if arbs:
            items += arb_cards(arbs, cash)
        if y is not None:
            items += yield_cards(y)
        sources = {"edges": edges is not None, "arbs": arbs is not None, "yield": y is not None,
                   **({f"yield_{k}": v for k, v in y.sources.items()} if y is not None else {})}
        out = assemble(items, wealth, cash, gamma, sources)
        if basket is not None:
            out.basket = basket
            out.headline = basket.line
        return out


# ------------------------------------------------------------------------------------------------ plan plug-ins
async def ladder_gain_candidates(ctx: Any) -> list[Any]:
    """plan GAIN_SOURCES hook: mispriced price-threshold markets as bets, sized by the plan's own Kelly rule on our
    shrunk fair probability (the plan keeps one only when it raises the certainty equivalent)."""
    from app.services import fair_value
    from app.services.plan import bet_candidates

    container = ctx.container
    if container is None:
        return []
    markets = await container.market_index.all_markets()
    spots = await fair_value.warm(container, markets)
    edges = fair_value.ladder_edges(markets, spots, now=datetime.now(UTC))
    fair_yes = {e.market.id: (e.fair if e.side == "yes" else 1.0 - e.fair) for e in edges}
    return bet_candidates([e.market for e in edges], ctx, fair=lambda m: fair_yes.get(m.id))


async def drift_gain_candidates(ctx: Any) -> list[Any]:
    """plan GAIN_SOURCES hook: the out-of-sample NO drift (DRIFT_EDGE) as bets the plan sizes and CE-tests."""
    from app.services.plan import bet_candidates

    container = ctx.container
    if container is None:
        return []
    picks = drift_markets(await container.market_index.all_markets())
    fair_yes = {m.id: 1.0 - min(ask * (1.0 + DRIFT_EDGE) - fee, 0.99) for m, ask, fee in picks}
    return [c for c in bet_candidates([m for m, _, _ in picks], ctx, fair=lambda m: fair_yes.get(m.id))
            if c.bets and c.bets[0].side == "no"]


async def arb_gain_candidates(ctx: Any) -> list[Any]:
    """plan GAIN_SOURCES hook: baskets locked by the venues' own rules, as a sure payoff for their cost."""
    from app.services import arbitrage
    from app.services.plan import GainCandidate, LockedLeg

    container = ctx.container
    if container is None or ctx.cash_usd < MIN_STAKE_USD:
        return []
    out = []
    for a in arbitrage.scan(await container.market_index.all_markets()):
        if not a.locked or a.profit_usd <= 0 or a.cost_usd <= 0:
            continue
        if a.days_to_resolution is not None and a.days_to_resolution > ctx.horizon_days:
            continue
        scale = min(1.0, ctx.cash_usd / a.cost_usd)
        cost, payoff = a.cost_usd * scale, a.payout_usd * scale
        if cost < MIN_STAKE_USD:
            continue
        out.append(GainCandidate(
            id=f"arb:{a.id}", kind="gain", title="Locked basket", caption=f"+{_usd(payoff - cost)} LOCKED",
            locked=[LockedLeg(cost_usd=cost, payoff_usd=payoff)], group=f"arb:{a.id}", edge_usd=payoff - cost,
            cost_usd=round(cost, 2), payout_usd=round(payoff, 2), market_id=a.legs[0].market_id if a.legs else None,
            why=a.note))
    return out
