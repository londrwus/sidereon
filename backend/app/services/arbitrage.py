"""Consistency scanner: price sets in the index that lock a gain whatever happens, net of spreads and fees.

    exclusive_no    outcomes of one mutually exclusive event (Polymarket negRisk, Kalshi/World mutually_exclusive): at
                    most one is YES, so NO on any k of them pays at least k-1. Locked when the NO asks sum below k-1;
                    holds even when the index lists only part of the event. Legs are added best-first and the set
                    with the highest return on the money tied up is kept.
    exclusive_yes   YES on every outcome pays exactly 1 when one of them happens. Only when `event_sizes` confirms the
                    index holds every open outcome and their mids sum to at least EXHAUSTIVE_SUM (the market itself
                    prices the list as complete): the index keeps only the busiest outcomes of an event, so a cheap
                    YES set is usually a missing outcome, not a gain.
    ladder          non-exclusive rungs of one event with the same deadline and wording ("reach $90k" / "reach $100k"):
                    the easier rung can't be less likely, so YES(easier) + NO(harder) pays at least 1 (2 in between).
                    Strikes keep their sign ("above -50,000 jobs").
    twin            the same question on two venues (outcomes.twins, then stricter: deadlines within TWIN_ARB_DAYS,
                    same signed numbers, same comparators ("more than 25 bp" is not "25 bp"), same direction and
                    negations): YES on one + NO on the other pays 1 if both resolve the same way. Never `locked`: each
                    venue writes its own rules; differing named price/data sources and implausibly wide gaps are
                    called out in `risks`.
    complement      YES ask + NO ask < 1 on one market. Index quotes derive both sides from one book, so this needs
                    real two-sided books (`books`).

Asks: real orderbook levels from `books` when given (an empty book = nothing to buy), else the index quote mid +- half spread, which is the exact
top of book when the spread is known and at most THIN_SPREAD (wider books are priced from the last trade: skipped).
Fees per share: Polymarket rate * p * (1 - p) (rate per market via `fee_rates`, else POLY_FEE_RATE, the highest
category rate today), Kalshi 0.07 * p * (1 - p) rounded up to the cent per order, World none (its makers' spread is
the cost). Jupiter adds its own fee on Polymarket-backed buys (JUPITER_FEE_MULT, `profit_on_solana_usd`).
Size: equal shares on every leg, walking the books while each extra share still clears MIN_EDGE; without books the
top level is DEPTH_SHARE of the market's liquidity (`size_basis` = "estimate").
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.domain.arb_models import ArbKind, ArbLeg, ArbOpportunity
from app.domain.models import Market
from app.providers.markets.base import THIN_SPREAD
from app.services.outcomes import (
    _STRIKE,
    by_event,
    direction,
    jaccard,
    parse_strike,
    rung,
    signature,
    solana_tradable,
    twins,
)

Book = Sequence[tuple[float, float]]  # ask levels (price, shares), best first
Books = Mapping[tuple[str, str], Book]  # (market id, "yes" | "no") -> levels

MIN_EDGE = 0.005  # per share of payout: below half a cent it is quote rounding, not a gain
MIN_INDEX_ASK = 0.01  # an index quote below a cent is a decided market's mid, rarely a resting ask (books may go lower)
POLY_FEE_RATE = 0.05
KALSHI_FEE_RATE = 0.07
WORLD_FEE_RATE = 0.0
JUPITER_FEE_MULT = 2.0  # Jupiter's docs: a fee equal to Polymarket's on top of it
DEPTH_SHARE = 0.05
TWIN_ARB_DAYS = 3.0
TWIN_MIN_SIM = 0.6
LADDER_DAYS = 1.0
LADDER_MIN_SIM = 0.8
EXHAUSTIVE_SUM = 0.95
TWIN_SUSPECT_EDGE = 0.10  # cross-venue gaps this wide are almost always two different questions
POSTING_MAX = 300  # tokens shared by more markets than this don't pick twin candidates
VENUE_NAME = {"polymarket": "Polymarket", "kalshi": "Kalshi", "world": "World"}
CHECK_NOTE = "Prices move: check each live price before buying. Sidereon never trades for you."

_DATE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?\b"
    r"|\b20\d\d\b|\b\d{1,2}(?::\d{2})?\s?(?:am|pm)\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b",
    re.IGNORECASE,
)
_NUM = re.compile(r"\d+(?:\.\d+)?")
_MINUS = re.compile(r"(?<![\w.])[-−]\s?\$?\d")
_QUALIFIER = re.compile(
    r"\b(?:more than|less than|fewer than|greater than|at least|at most|or more|or less|or fewer|or above|or below|"
    r"or higher|or lower|exactly|between)\b|[<>≥≤+]",
    re.IGNORECASE,
)
_QUALIFIER_CANON = {"greater than": "more than", "or higher": "or more", "or above": "or more", "or lower": "or less",
                    "or below": "or less", "fewer than": "less than", "or fewer": "or less", ">": "more than",
                    "<": "less than", "≥": "at least", "≤": "at most", "+": "or more"}
# named resolution sources: twins that name different ones can settle differently on the same day
_SOURCES = {
    "Binance": r"binance", "Coinbase": r"coinbase", "Kraken": r"kraken", "Chainlink": r"chainlink", "Pyth": r"pyth",
    "CF Benchmarks": r"cf benchmarks|cf [a-z]+ real-time index|cf [a-z]+ reference rate",
    "CoinGecko": r"coingecko", "CoinMarketCap": r"coinmarketcap", "Bloomberg": r"bloomberg", "Reuters": r"reuters",
    "AP": r"associated press", "BLS": r"bureau of labor statistics", "BEA": r"bureau of economic analysis",
    "NBER": r"nber", "Yahoo Finance": r"yahoo finance", "ESPN": r"espn",
}
_NEG = re.compile(r"\b(?:not|no|never|without|fail|fails|n't)\b|n't\b", re.IGNORECASE)


@dataclass
class _Leg:
    m: Market
    side: str
    levels: list[tuple[float, float]]
    from_book: bool

    @property
    def ask(self) -> float:
        return self.levels[0][0]


# ------------------------------------------------------------------ prices and fees
def index_ask(m: Market, side: str) -> float | None:
    """Top-of-book ask from the index quote; None when the book is unknown or too wide to trust the mid."""
    if m.spread is None or m.spread < 0 or m.spread > THIN_SPREAD:
        return None
    p = m.prob_yes if side == "yes" else 1.0 - m.prob_yes
    a = round(p + m.spread / 2.0, 4)
    return a if MIN_INDEX_ASK <= a < 1.0 else None


def fee_rate(m: Market, fee_rates: Mapping[str, float] | None = None) -> float:
    if fee_rates and m.id in fee_rates:
        return float(fee_rates[m.id])
    return {"polymarket": POLY_FEE_RATE, "kalshi": KALSHI_FEE_RATE}.get(m.venue, WORLD_FEE_RATE)


def order_fee(m: Market, price: float, shares: float, fee_rates: Mapping[str, float] | None = None,
              solana: bool = False) -> float:
    """Taker fee in dollars for `shares` at `price` (Kalshi rounds each order up to the cent)."""
    rate = fee_rate(m, fee_rates) * (JUPITER_FEE_MULT if solana and m.venue == "polymarket" else 1.0)
    fee = rate * price * (1.0 - price) * shares
    if m.venue == "kalshi":
        return math.ceil(round(fee * 100, 6)) / 100
    return round(fee, 5)


def leg_executable(m: Market) -> bool:
    if m.venue == "world":
        return solana_tradable(m)
    if m.venue == "polymarket":
        from app.services.hedge import jupiter_market_id  # lazy: hedge pulls in the venue clients

        return solana_tradable(m) and jupiter_market_id(m, m.id) is not None
    return False


def _leg(m: Market, side: str, books: Books | None) -> _Leg | None:
    if books is not None and (m.id, side) in books:  # a fetched book beats the index quote, even an empty one
        levels = sorted((float(p), float(s)) for p, s in books[(m.id, side)] if 0 < float(p) < 1 and float(s) > 0)
        return _Leg(m, side, levels, True) if levels else None
    a = index_ask(m, side)
    if a is None:
        return None
    return _Leg(m, side, [(a, DEPTH_SHARE * max(m.liquidity_usd, 0.0) / a)], False)


def _unit_cost(legs: Sequence[_Leg], prices: Sequence[float], fee_rates: Mapping[str, float] | None) -> float:
    return sum(p + fee_rate(lg.m, fee_rates) * p * (1.0 - p) for lg, p in zip(legs, prices))


def fill(legs: Sequence[_Leg], payout: float, fee_rates: Mapping[str, float] | None = None
         ) -> tuple[float, list[float]]:
    """Equal shares on every leg, walking each book while one more share of the basket still clears MIN_EDGE.
    Returns (shares, dollars spent per leg before fees)."""
    idx = [0] * len(legs)
    left = [lg.levels[0][1] for lg in legs]
    spent = [0.0] * len(legs)
    shares = 0.0
    while True:
        prices = [lg.levels[i][0] for lg, i in zip(legs, idx)]
        if payout - _unit_cost(legs, prices, fee_rates) < MIN_EDGE - 1e-12:
            break
        q = min(left)
        if q <= 0:
            break
        shares += q
        done = False
        for j, lg in enumerate(legs):
            spent[j] += q * prices[j]
            left[j] -= q
            if left[j] <= 1e-9:
                idx[j] += 1
                if idx[j] >= len(lg.levels):
                    done = True
                else:
                    left[j] = lg.levels[idx[j]][1]
        if done:
            break
    return shares, spent


# ------------------------------------------------------------------ building an opportunity
def _days(m: Market, now: datetime) -> float | None:
    if m.end_date is None:
        return None
    end = m.end_date if m.end_date.tzinfo else m.end_date.replace(tzinfo=UTC)
    return (end - now).total_seconds() / 86400.0


def _opp_id(kind: str, legs: Sequence[_Leg]) -> str:
    key = kind + "|" + "|".join(sorted(f"{lg.m.id}:{lg.side}" for lg in legs))
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def _usd(x: float) -> str:
    return f"${x:,.2f}" if abs(x) < 100 else f"${x:,.0f}"


def _build(kind: ArbKind, legs: list[_Leg], payout_per_share: float, title: str, risks: list[str], locked: bool,
           now: datetime, fee_rates: Mapping[str, float] | None, event_title: str | None = None
           ) -> ArbOpportunity | None:
    unit_edge = payout_per_share - _unit_cost(legs, [lg.ask for lg in legs], fee_rates)
    if unit_edge < MIN_EDGE - 1e-12:
        return None
    shares, _ = fill(legs, payout_per_share, fee_rates)
    shares = math.floor(shares * 100) / 100  # whole cents of a share: what an order can carry
    if shares <= 0:
        return None
    spent = [_spend(lg.levels, shares) for lg in legs]
    fees = [order_fee(lg.m, s / shares, shares, fee_rates) for lg, s in zip(legs, spent)]
    cost = sum(spent) + sum(fees)
    payout = payout_per_share * shares
    profit = payout - cost
    if profit <= 0:
        return None
    days = [_days(lg.m, now) for lg in legs]
    known = [d for d in days if d is not None]
    horizon = max(known) if known and len(known) == len(days) else None
    ends = [lg.m.end_date for lg in legs if lg.m.end_date is not None]
    pct = profit / cost
    executable = all(leg_executable(lg.m) for lg in legs)
    sol_profit = None
    if executable:
        sol_fees = sum(order_fee(lg.m, s / shares, shares, fee_rates, solana=True) for lg, s in zip(legs, spent))
        sol_profit = round(payout - sum(spent) - sol_fees, 2)
    if any(lg.m.venue == "polymarket" for lg in legs):
        risks = [*risks, "Polymarket can pay out days after the listed end date while a result is confirmed."]
    if executable and sol_profit is not None and sol_profit <= 0:
        risks = [*risks, "Through Jupiter on Solana the extra fee eats the gain: buy on the venue itself."]
    basis = "orderbook" if all(lg.from_book for lg in legs) else "estimate"
    if basis == "estimate":
        risks = [*risks, "Size is estimated from the market's liquidity, not read from the order book."]
    note = (f"Pay {_usd(cost)} now, get at least {_usd(payout)} back"
            + (f" by {_date(max(ends))}" if len(ends) == len(legs) else "")
            + f": {_usd(profit)} locked ({pct:.1%}). {CHECK_NOTE}")
    return ArbOpportunity(
        id=_opp_id(kind, legs), kind=kind, title=title, event_title=event_title,
        legs=[ArbLeg(market_id=lg.m.id, venue=lg.m.venue, question=lg.m.question, url=lg.m.url, side=lg.side,  # type: ignore[arg-type]
                     ask=round(lg.ask, 4), avg_price=round(s / shares, 4), shares=shares, cost_usd=round(s, 2),
                     fee_usd=round(f, 2), solana_executable=leg_executable(lg.m))
              for lg, s, f in zip(legs, spent, fees)],
        shares=shares, cost_usd=round(cost, 2), payout_usd=round(payout, 2), profit_usd=round(profit, 2),
        profit_pct=round(pct, 5), profit_per_dollar=round(unit_edge / payout_per_share, 5),
        resolves_by=max(ends) if len(ends) == len(legs) else None,
        days_to_resolution=round(horizon, 2) if horizon is not None else None,
        annualised_pct=round(pct * 365.0 / max(horizon, 1.0), 4) if horizon is not None else None,
        max_size_usd=round(cost, 2), size_basis=basis, locked=locked, executable_on_solana=executable,
        profit_on_solana_usd=sol_profit, risks=risks, note=note,
    )


def _date(d: datetime) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _spend(levels: Sequence[tuple[float, float]], shares: float) -> float:
    """Dollars to buy `shares` walking the ask levels."""
    left, spent = shares, 0.0
    for price, size in levels:
        q = min(left, size)
        spent += q * price
        left -= q
        if left <= 1e-9:
            break
    return spent


def _live(m: Market, now: datetime) -> bool:
    d = _days(m, now)
    return d is None or d > 0


# ------------------------------------------------------------------ scanners
def _exclusive(group: list[Market], books: Books | None, fee_rates: Mapping[str, float] | None,
               event_sizes: Mapping[str, int] | None, now: datetime) -> list[ArbOpportunity]:
    out: list[ArbOpportunity] = []
    event = group[0].event_title or group[0].question
    ek = group[0].event_id or ""

    # every NO: payout >= k - 1 for any k listed outcomes; best-first prefixes, highest return on money tied up
    nos = [lg for m in group if (lg := _leg(m, "no", books)) is not None]
    nos.sort(key=lambda lg: 1.0 - lg.ask - fee_rate(lg.m, fee_rates) * lg.ask * (1 - lg.ask), reverse=True)
    best: tuple[float, int] | None = None
    for k in range(2, len(nos) + 1):
        cost = _unit_cost(nos[:k], [lg.ask for lg in nos[:k]], fee_rates)
        edge = (k - 1) - cost
        if edge >= MIN_EDGE and (best is None or edge / cost > best[0]):
            best = (edge / cost, k)
    if best:
        k = best[1]
        o = _build("exclusive_no", nos[:k], float(k - 1),
                   f"Buy NO on {k} outcomes of “{event}”: at most one can win, so at least {k - 1} pay $1.",
                   [("Locked by the venue's rule that at most one outcome wins; a void or 50/50 ruling would change "
                     "the payout.")], True, now, fee_rates, event)
        if o:
            out.append(o)

    # every YES: pays 1 only if the listed outcomes cover everything
    if (event_sizes or {}).get(ek) != len(group) or sum(m.prob_yes for m in group) < EXHAUSTIVE_SUM:
        return out
    yes = [_leg(m, "yes", books) for m in group]
    if any(lg is None for lg in yes):
        return out
    legs = [lg for lg in yes if lg is not None]
    o = _build("exclusive_yes", legs, 1.0,
               f"Buy YES on all {len(legs)} outcomes of “{event}”: one of them pays $1.",
               [("Pays only if one listed outcome happens: a cancelled event, or a winner the venue adds later, "
                 "resolves every leg NO.")], True, now, fee_rates, event)
    if o:
        out.append(o)
    return out


def _template(q: str) -> frozenset[str]:
    return frozenset(t for t in signature(q) if not t.startswith("$") and not t.isdigit())


def signed_rung(m: Market) -> tuple[int, float] | None:
    """outcomes.rung with the strike's sign kept ("above -50,000 jobs" is the easiest rung, not a hard one)."""
    r = rung(m)
    if r is None:
        return None
    text = m.outcome_label if parse_strike(m.outcome_label or "") is not None else m.question
    return (r[0], -r[1]) if _MINUS.search(text or "") else r


def _ladder(group: list[Market], books: Books | None, fee_rates: Mapping[str, float] | None,
            now: datetime) -> list[ArbOpportunity]:
    rungs = [(m, r) for m in group if (r := signed_rung(m)) is not None]
    best: ArbOpportunity | None = None
    for easy, (d1, k1) in rungs:
        for hard, (d2, k2) in rungs:
            if easy is hard or d1 != d2 or k1 == k2 or (k1 > k2 if d1 > 0 else k1 < k2):
                continue  # easier rung: lower strike going up, higher strike going down
            if easy.end_date and hard.end_date and abs((easy.end_date - hard.end_date).total_seconds()) > LADDER_DAYS * 86400:
                continue
            if (easy.end_date is None) != (hard.end_date is None):
                continue
            if jaccard(_template(easy.question), _template(hard.question)) < LADDER_MIN_SIM:
                continue
            ly, ln = _leg(easy, "yes", books), _leg(hard, "no", books)
            if ly is None or ln is None:
                continue
            o = _build("ladder", [ly, ln], 1.0,
                       f"“{easy.outcome_label or easy.question}” costs less than “"
                       f"{hard.outcome_label or hard.question}” though it can't be less likely: buy YES on the "
                       f"first, NO on the second.",
                       [(f"Both rungs share one event and deadline; if it lands between {min(k1, k2):,.0f} and "
                         f"{max(k1, k2):,.0f}, both legs pay.")], True, now, fee_rates, easy.event_title)
            if o and (best is None or o.profit_pct > best.profit_pct):
                best = o
    return [best] if best else []


def _numbers(q: str) -> frozenset[float]:
    """Every number in the question except dates and times, money normalised, minus signs kept."""
    low = _DATE.sub(" ", (q or "").lower())
    vals: set[float] = set()
    for mt in _STRIKE.finditer(low):
        v = parse_strike(mt.group(0))
        if v is not None:
            vals.add(round(-v if _MINUS.search(low[max(mt.start() - 3, 0):mt.end()]) else v, 6))
    rest = _STRIKE.sub(" ", low)
    for mt in _NUM.finditer(rest):
        neg = _MINUS.search(rest[max(mt.start() - 3, 0):mt.end()]) is not None
        vals.add(round(-float(mt.group(0)) if neg else float(mt.group(0)), 6))
    return frozenset(vals)


def _qualifiers(q: str) -> frozenset[str]:
    return frozenset(_QUALIFIER_CANON.get(w, w) for w in (mt.group(0).lower() for mt in _QUALIFIER.finditer(q or "")))


def _sources(m: Market) -> frozenset[str]:
    text = f"{m.question} {m.description or ''}".lower()
    return frozenset(name for name, pat in _SOURCES.items() if re.search(rf"\b(?:{pat})\b", text))


def strict_twins(a: Market, b: Market) -> bool:
    """outcomes.twins plus what an arb needs: deadlines within TWIN_ARB_DAYS, identical numbers (strikes, bp,
    counts) once dates are removed, same direction, same negations."""
    if a.venue == b.venue or a.end_date is None or b.end_date is None:
        return False
    if abs((a.end_date - b.end_date).total_seconds()) > TWIN_ARB_DAYS * 86400:
        return False
    if not twins(a, b, min_sim=TWIN_MIN_SIM):
        return False
    if _numbers(a.question) != _numbers(b.question):
        return False
    if _qualifiers(a.question) != _qualifiers(b.question):
        return False  # "more than 25 bp" is not "25 bp"
    if direction(a.question) != direction(b.question):
        return False
    return len(_NEG.findall(a.question)) == len(_NEG.findall(b.question))


def _twin_pairs(markets: list[Market]) -> list[tuple[Market, Market]]:
    sigs = {m.id: signature(m.question) for m in markets}
    postings: dict[str, list[Market]] = defaultdict(list)
    for m in markets:
        for t in sigs[m.id]:
            postings[t].append(m)
    seen: set[tuple[str, str]] = set()
    pairs: list[tuple[Market, Market]] = []
    for a in markets:
        cands: dict[str, int] = defaultdict(int)
        by_id: dict[str, Market] = {}
        for t in sigs[a.id]:
            post = postings[t]
            if len(post) > POSTING_MAX:
                continue
            for b in post:
                if b.venue != a.venue:
                    cands[b.id] += 1
                    by_id[b.id] = b
        for bid, n in cands.items():
            key = (min(a.id, bid), max(a.id, bid))
            if n < 2 or key in seen:
                continue
            seen.add(key)
            if strict_twins(a, by_id[bid]):
                pairs.append((a, by_id[bid]))
    return pairs


def _twin(a: Market, b: Market, books: Books | None, fee_rates: Mapping[str, float] | None,
          now: datetime) -> ArbOpportunity | None:
    best: ArbOpportunity | None = None
    for x, y in ((a, b), (b, a)):
        ly, ln = _leg(x, "yes", books), _leg(y, "no", books)
        if ly is None or ln is None:
            continue
        gap = abs((a.end_date - b.end_date).total_seconds()) / 86400.0 if a.end_date and b.end_date else 0.0
        risks = [(f"{VENUE_NAME[a.venue]} and {VENUE_NAME[b.venue]} write their own rules: check both settle on "
                  "the same source, date and threshold. If they settle differently both legs can lose.")]
        if gap >= 0.5:
            risks.append(f"Deadlines differ by {gap:.1f} days: news in between pays one side only.")
        if "kalshi" in {a.venue, b.venue}:
            risks.append("Kalshi pays in US dollars, the other venue in stablecoins: you need money on both.")
        sa, sb = _sources(a), _sources(b)
        if sa != sb and (sa or sb):
            risks.append(f"They settle on different sources ({', '.join(sorted(sa)) or 'unnamed'} vs "
                         f"{', '.join(sorted(sb)) or 'unnamed'}): a brief move on one may not count on the other.")
        if 1.0 - ly.ask - ln.ask > TWIN_SUSPECT_EDGE:
            risks.append("A gap this wide usually means the two questions differ: read both rules first.")
        o = _build("twin", [ly, ln], 1.0,
                   f"The same question costs {ly.ask * 100:.1f}c YES on {VENUE_NAME[x.venue]} and "
                   f"{ln.ask * 100:.1f}c NO on {VENUE_NAME[y.venue]}: together under $1.",
                   risks, False, now, fee_rates, x.event_title)
        if o and (best is None or o.profit_usd > best.profit_usd):
            best = o
    return best


def _complement(m: Market, books: Books, fee_rates: Mapping[str, float] | None,
                now: datetime) -> ArbOpportunity | None:
    if not books.get((m.id, "yes")) or not books.get((m.id, "no")):
        return None
    ly, ln = _leg(m, "yes", books), _leg(m, "no", books)
    if ly is None or ln is None:
        return None
    return _build("complement", [ly, ln], 1.0,
                  f"YES and NO on “{m.question}” together cost under $1.",
                  [], True, now, fee_rates, m.event_title)


def scan(markets: Sequence[Market], *, books: Books | None = None, fee_rates: Mapping[str, float] | None = None,
         event_sizes: Mapping[str, int] | None = None, now: datetime | None = None) -> list[ArbOpportunity]:
    """Every locked or near-locked gain in `markets`, largest dollar profit first.

    books        real ask levels per (market id, side); overrides the index quote and sizes from real depth
    fee_rates    exact taker fee rate per market id (Polymarket feeSchedule.rate); else the venue default
    event_sizes  open outcomes the venue lists per event id: confirms a buy-every-YES basket is complete
    """
    now = now or datetime.now(UTC)
    live = list({m.id: m for m in markets if _live(m, now)}.values())
    out: list[ArbOpportunity] = []
    for group in by_event(live).values():
        if len(group) < 2:
            continue
        if all(m.event_id for m in group) and any(m.mutually_exclusive for m in group):
            out += _exclusive(group, books, fee_rates, event_sizes, now)
        elif all(m.event_id for m in group) and not any(m.mutually_exclusive for m in group):
            out += _ladder(group, books, fee_rates, now)
    for a, b in _twin_pairs(live):
        if (o := _twin(a, b, books, fee_rates, now)) is not None:
            out.append(o)
    if books:
        out += [o for m in live if (o := _complement(m, books, fee_rates, now)) is not None]
    out.sort(key=lambda o: (o.locked, o.profit_usd, o.annualised_pct or 0.0), reverse=True)
    return out
