"""Belief -> markets (methodology section 6): compare the user's probability with the market's, size a capped bet,
and show what the belief implies for the holdings.

    legs        every matched market gets a logical reading: if it resolves YES / NO, is the claim true, false or
                unclear (strike arithmetic for price ladders, else LLM, else implied move / factor polarity / wording)
    units       outcomes of one multi-outcome event are priced together. Exclusive events (negRisk: "Fed decision in
                January: cut / no change / hike") give P(claim) = sum of the outcomes whose YES makes the claim true,
                normalised by the event's total; 1 - p is only used for a binary market whose NO *is* the claim
                ("no recession in 2027" vs "recession in 2027"). One-sided readings give bounds ("at most 2%").
    market_prob the most relevant, liquid unit; blended (relevance x liquidity) only with units asking the same
                question (Kalshi and Polymarket twins)
    EV per $1   p_user / c' - 1  on the side that pays if the user is right (c' = ask)
    Kelly       p* = c + 0.3 (p_user - c) (the market is usually right), f = (p* - c') / (1 - c'),
                stake = min(f bankroll / gamma, 8% / gamma of the portfolio), gamma = quant.risk_gamma(portfolio)
                (quarter-Kelly and a 2% cap at $100k; bolder on a small portfolio)
    holdings    (p_user - p_mkt) * Delta_claim_i * V_i
"""
from __future__ import annotations

import asyncio
import calendar
import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.cache import cached
from app.domain.models import (
    BeliefMarket,
    BeliefRequest,
    BeliefResult,
    HoldingImpact,
    Market,
)
from app.services import quant
from app.services.impact import ImpactEstimator, half_spread_of, llm_json
from app.services.market_quality import odds_label
from app.services.matching import (
    MarketMatch,
    TickerProfile,
    _optional,
    get_factor_graph,
    get_matcher,
)
from app.services.outcomes import (
    by_event,
    ends_within,
    event_key,
    is_exclusive,
    jaccard,
    parse_strike,
    rung,
    signature,
    solana_tradable,
    twins,
    when,
)

log = logging.getLogger(__name__)

SHRINK_LAMBDA = 0.3
KELLY_FRACTION = 0.25
STAKE_CAP = 0.02
LLM_TTL = 6 * 3600
MAX_STANCE_MARKETS = 24
STANCE_CHUNK = 8  # stance readings are asked in parallel chunks: latency of one short call, not one long one
NARRATIVE_WAIT = 1.2  # then the template; the LLM text finishes in the background and is cached for the next ask
MAX_SIBLINGS = 12
_bg: set[asyncio.Task] = set()
# the example beliefs offered in the app (frontend lib/fixtures.ts EXAMPLE_BELIEFS): warmed with the demo portfolio
DEMO_BELIEFS = (
    "I think AI chip stocks crash before summer",
    "The Fed will cut in January",
    "A SOL ETF gets approved this quarter",
    "We get a recession next year",
    "Tesla misses its robotaxi timeline",
)

_WEP = [  # words of estimative probability, longest first
    (r"almost certain(ly)?|definitely|for sure|guaranteed|no doubt|certainly", 0.93),
    (r"very likely|highly likely|very probabl[ey]|strongly (believe|think)|confident", 0.85),
    (r"very unlikely|highly unlikely|no way|never", 0.10),
    (r"unlikely|doubt|improbable|probably not", 0.25),
    (r"likely|probabl[ey]|expect|should|will", 0.70),
    (r"maybe|might|could|possibly|perhaps|chance", 0.45),
]
_DOWN = re.compile(r"\b(crash|crashes|fall|falls|drop|drops|dip|dips|plunge|plunges|tank|tanks|collapse|collapses|"
                   r"decline|declines|sell[- ]?off|bear|below|under|lose|loses|down|correct|correction|burst|dump)\b", re.IGNORECASE)
_UP = re.compile(r"\b(rally|rallies|rise|rises|surge|surges|soar|soars|moon|pump|pumps|above|over|outperform|beat|"
                 r"beats|gain|gains|up|higher|record|ath|all[- ]time high|boom|break out|breakout|hit|hits|reach|"
                 r"reaches)\b", re.IGNORECASE)
_SUBJECTS = [
    (r"\b(ai )?chip(s| stocks)?\b|\bsemiconductors?\b|\bsemis\b", ["SOXX", "NVDA"]),
    (r"\bai stocks?\b|\bai trade\b", ["NVDA", "QQQ"]),
    (r"\btech( stocks)?\b|\bnasdaq\b", ["QQQ"]),
    (r"\bstocks?\b|\bthe market\b|\bs&p\b|\bequities\b", ["SPY"]),
    (r"\bbitcoin\b|\bbtc\b", ["BTC"]),
    (r"\bcrypto\b", ["BTC", "ETH"]),
    (r"\bethereum\b|\beth\b|\bether\b", ["ETH"]),
    (r"\bsolana\b|\bsol\b", ["SOL"]),
    (r"\bgold\b", ["GLD"]),
    (r"\boil\b|\bcrude\b", ["USO"]),
    (r"\bbonds?\b|\btreasur(y|ies)\b", ["TLT"]),
]
_NEG_WORDS = frozenset({"no", "not", "never", "won", "wont", "without", "avoid", "avoids", "fail", "fails"})
_MONTH_N = {m: i + 1 for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                            "september", "october", "november", "december"))}

_PARSE_SYSTEM = (
    "Parse a retail investor's market belief. Return ONLY JSON: {\"claim\": restated falsifiable claim (<= 20 words), "
    "\"search_query\": keywords to find prediction markets (<= 10 words), \"probability\": the user's implied "
    "probability 0..1 or null if not stated, \"assets\": up to 3 tickers most directly affected (e.g. NVDA, SOXX, BTC, "
    "SPY), \"asset_direction\": \"up\" | \"down\" | null (what the claim implies for those assets)}."
)
_STANCE_SYSTEM = (
    "You check prediction markets against a retail investor's claim. For each market answer two questions: if the "
    "market resolves YES, is the claim then \"true\", \"false\" or \"unclear\"? If it resolves NO, is the claim "
    "\"true\", \"false\" or \"unclear\"? Judge like a careful analyst, not a lawyer: answer \"true\" / \"false\" when "
    "that resolution would settle the claim in substance (an AI-bubble burst by June means AI chip stocks crashed "
    "before summer), \"unclear\" when it says little about it (another date, threshold, country or company). Markets "
    "that share an \"event\" are alternative outcomes of one question (exactly one resolves YES), so for them NO is "
    "usually \"unclear\". Use implication for thresholds: reaching $150k implies reaching $90k, so for the claim "
    "\"BTC hits $150k\" a \"reach $90k\" market has if_yes \"unclear\" and if_no \"false\". Return ONLY a JSON object "
    "{\"items\": [{\"i\": int, \"if_yes\": \"true\"|\"false\"|\"unclear\", \"if_no\": \"true\"|\"false\"|\"unclear\", "
    "\"confidence\": 0..1}]}."
)


@dataclass
class ParsedBelief:
    claim: str
    query: str
    prob: float
    explicit_prob: bool
    assets: list[str] = field(default_factory=list)
    direction: int = 0  # +1 assets up, -1 down, 0 unknown


@dataclass
class Leg:
    """A market read against the claim: is the claim true / false / unclear when it resolves YES, and when NO."""

    market: Market
    relevance: float
    if_yes: str
    if_no: str
    conf: float
    source: str  # ladder | llm | rules

    @property
    def stance(self) -> str:
        return "agrees" if self.if_yes == "true" or self.if_no == "false" else "opposes"


@dataclass
class Unit:
    """One question priced for the claim: a binary market, or the outcomes of one multi-outcome event."""

    key: str
    legs: list[Leg]
    prob: float
    bound: str  # exact | at_most | at_least
    trade: Leg | None  # the contract that pays if the user is right (None: no such contract)
    side: str  # yes | no on `trade`
    share: float  # fraction of P(claim) carried by the traded outcome
    score: float = 0.0

    @property
    def rep(self) -> Market:
        return (self.trade or max(self.legs, key=lambda x: x.relevance)).market


def rule_probability(text: str) -> tuple[float, bool]:
    m = re.search(r"(\d{1,3}(?:\.\d+)?)\s?%", text)
    if m:
        return min(max(float(m.group(1)) / 100.0, 0.01), 0.99), True
    low = text.lower()
    for pattern, p in _WEP:
        if re.search(pattern, low):
            return p, False
    return 0.65 if re.search(r"\b(i think|i believe|i reckon|i bet)\b", low) else 0.6, False


def parse_rules(text: str) -> ParsedBelief:
    prob, explicit = rule_probability(text)
    claim = re.sub(r"^\s*(i\s+(really\s+)?(think|believe|feel|reckon|bet|expect)\s+(that\s+)?)", "", text.strip(),
                   flags=re.IGNORECASE).rstrip(".!? ")
    claim = claim[:1].upper() + claim[1:] if claim else text
    assets: list[str] = []
    for pattern, tick in _SUBJECTS:
        if re.search(pattern, text, re.IGNORECASE):
            assets.extend(t for t in tick if t not in assets)
            break
    down, up = len(_DOWN.findall(text)), len(_UP.findall(text))
    direction = -1 if down > up else (1 if up > down else 0)
    if re.search(r"\b(not|won'?t|never|no)\b", text, re.IGNORECASE) and direction:
        direction = -direction
    query = re.sub(r"\b(i|think|believe|that|the|a|will|before|by|in|of|to|and|is|are)\b", " ", claim, flags=re.IGNORECASE)
    return ParsedBelief(claim, " ".join(query.split()), prob, explicit, assets[:3], direction)


def claim_horizon(text: str, now: datetime | None = None) -> datetime | None:
    """Rough resolution date of a claim: "this year", "before summer", "in January", "by 2027"."""
    now = now or datetime.now(UTC)
    low = (text or "").lower()
    ym = re.search(r"\b(20\d\d)\b", low)
    year = int(ym.group(1)) if ym else None
    if re.search(r"\b(this year|end of (the )?year|year[- ]end)\b", low):
        return datetime(now.year, 12, 31, tzinfo=UTC)
    if "next year" in low:
        return datetime(now.year + 1, 12, 31, tzinfo=UTC)
    if re.search(r"\bsummer\b", low):
        y = year or (now.year if (now.month, now.day) < (6, 21) else now.year + 1)
        return datetime(y, 6, 21, tzinfo=UTC)
    for name, mnum in _MONTH_N.items():
        if re.search(rf"\b{name}\b", low):
            y = year or (now.year if mnum >= now.month else now.year + 1)
            return datetime(y, mnum, calendar.monthrange(y, mnum)[1], tzinfo=UTC)
    if year:
        return datetime(year, 12, 31, tzinfo=UTC)
    return None


def kelly_stake(p_user: float, price: float, bankroll: float, lam: float = SHRINK_LAMBDA,
                fraction: float = KELLY_FRACTION, cap: float = STAKE_CAP) -> tuple[float, float]:
    """(stake_usd, shrunk probability). price = all-in cost of the side that pays if the user is right."""
    c = min(max(price, 0.01), 0.99)
    p_star = c + lam * (p_user - c)
    f = (p_star - c) / (1.0 - c)
    if f <= 0 or bankroll <= 0:
        return 0.0, p_star
    return min(fraction * f * bankroll, cap * bankroll), p_star


def price_unit(key: str, legs: list[Leg], exclusive: bool, total: float = 1.0) -> Unit | None:
    """P(claim) from one question. Exclusive outcomes add up; a binary market maps through its YES / NO reading."""
    if exclusive:
        norm = total if 0.9 <= total <= 1.15 else max(total, 1.0)
        yes = [x for x in legs if x.if_yes == "true"]
        no = [x for x in legs if x.if_yes == "false"]
        unclear_mass = sum(x.market.prob_yes for x in legs if x.if_yes == "unclear") / norm
        bound_ok = unclear_mass < 0.1
        if yes and not no and len(yes) == len(legs) > 1:
            return None  # every outcome "agrees": the reading discriminates nothing (aluminium buckets vs "EU tariffs")
        if yes:
            mass = sum(x.market.prob_yes for x in yes)
            trade = max(yes, key=lambda x: (x.market.prob_yes, x.relevance))
            share = trade.market.prob_yes / max(mass, 1e-9)
            return Unit(key, legs, min(mass / norm, 1.0), "exact" if bound_ok else "at_least", trade, "yes", share)
        mass = sum(x.market.prob_yes for x in no) / norm
        if no and mass < 0.97:  # "the Fed does not hike": every hike outcome refutes it
            trade = max(no, key=lambda x: (x.market.prob_yes, x.relevance))
            return Unit(key, legs, max(0.0, 1.0 - mass), "exact" if bound_ok else "at_most", trade, "no", 1.0)
        return None
    leg = max(legs, key=lambda x: x.relevance)
    p = leg.market.prob_yes
    table = {
        ("true", "false"): (p, "exact", "yes"), ("false", "true"): (1 - p, "exact", "no"),
        ("unclear", "false"): (p, "at_most", "yes"), ("false", "unclear"): (1 - p, "at_most", "no"),
        ("true", "unclear"): (p, "at_least", ""), ("unclear", "true"): (1 - p, "at_least", ""),
    }
    hit = table.get((leg.if_yes, leg.if_no))
    if hit is None:
        return None
    prob, bound, side = hit
    return Unit(key, [leg], prob, bound, leg if side else None, side or "yes", 1.0)


def headline(units: list[Unit]) -> tuple[Unit, float, list[Unit]]:
    """Best unit (exact readings preferred), blended only with units that ask the same question."""
    best = units[0]
    exact = [u for u in units if u.bound == "exact"]
    if best.bound != "exact" and exact and exact[0].score >= 0.6 * best.score:
        best = exact[0]
    same = [best] + [u for u in units if u is not best and u.bound == best.bound and twins(u.rep, best.rep)]
    wsum = sum(u.score for u in same) or 1.0
    prob = sum(u.score * u.prob for u in same) / wsum
    # trade the twin you can actually buy on Solana (Jupiter-listed Polymarket) when it is nearly as good
    rank = lambda u: 2 if solana_tradable(u.rep) else (1 if u.rep.venue == "polymarket" else 0)
    alt = [u for u in same if u.trade is not None and rank(u) > rank(best) and u.score >= 0.5 * best.score]
    if alt:
        best = max(alt, key=lambda u: (rank(u), u.score))
    return best, prob, same


def _liq(m: Market) -> float:
    activity = 7 * (m.volume_24h_usd or 0.0) + 3 * (m.liquidity_usd or 0.0) + 0.05 * (m.volume_usd or 0.0)
    w = min(1.0, 0.3 + 0.12 * math.log10(1 + activity / 1000.0))
    return w * (0.6 if (m.volume_24h_usd or 0.0) < 100 else 1.0)  # untraded today: a stale quote


def _core(text: str) -> frozenset[str]:
    return frozenset(t for t in signature(text) if t not in _NEG_WORDS)


def _negations(text: str) -> int:
    return len(re.findall(r"\b(no|not|never|won't|wont|without|avoid|avoids|fails?)\b", (text or "").lower()))


def _sig(x: float, digits: int = 2) -> float:
    """Round to significant digits: prose needs "about $1,200", and stable inputs keep the narrative cache warm."""
    if not x:
        return 0.0
    return float(round(x, digits - 1 - math.floor(math.log10(abs(x)))))


def _pct(p: float) -> str:
    if 0.02 <= p <= 0.98:
        return odds_label(p)  # the same whole-percent rounding as the market cards
    return f"{p:.1%}" if p >= 0.001 else "under 0.1%"


class BeliefServiceImpl:
    def __init__(self, container: Any) -> None:
        self.c = container
        self.graph = get_factor_graph()
        self.matcher = get_matcher(container)
        self.impact = ImpactEstimator(container, self.graph)

    async def warm(self, session: str, texts: tuple[str, ...] = DEMO_BELIEFS) -> None:
        """Run the example beliefs once so their LLM parse, stance and narrative calls are cached for every session."""
        for text in texts:
            try:
                await self.analyze(session, BeliefRequest(text=text))
            except Exception:
                log.warning("belief warm-up failed for %r", text, exc_info=True)
        if _bg:
            await asyncio.gather(*list(_bg), return_exceptions=True)  # let the narratives land in the cache

    # ------------------------------------------------------------ parsing
    async def _parse(self, text: str) -> ParsedBelief:
        base = parse_rules(text)
        llm = _optional(self.c, "llm")
        if llm is None:
            return base
        key = "belief:parse:v1:" + hashlib.sha1(text.encode()).hexdigest()[:20]

        async def call():
            fast = getattr(llm, "complete_json_fast", None)  # extraction: no thinking (~1 s instead of 3-10 s)
            return await fast(_PARSE_SYSTEM, text, 300) if callable(fast) else await llm_json(llm, _PARSE_SYSTEM, text, 300)

        try:
            res = await asyncio.wait_for(cached(key, LLM_TTL, call), timeout=8.0)
        except Exception:  # noqa: BLE001
            return base
        if not isinstance(res, dict):
            return base
        prob = res.get("probability")
        explicit = base.explicit_prob
        if isinstance(prob, (int, float)) and 0 < float(prob) < 1 and not explicit:
            base_prob = float(prob)
        else:
            base_prob = base.prob
        direction = {"up": 1, "down": -1}.get(str(res.get("asset_direction") or "").lower(), base.direction)
        assets = [self.graph.normalize_symbol(str(a)) for a in (res.get("assets") or []) if a][:3] or base.assets
        return ParsedBelief(str(res.get("claim") or base.claim)[:200], str(res.get("search_query") or base.query)[:120],
                            base_prob, explicit, assets, direction)

    # ------------------------------------------------------------ legs (logical readings)
    def _rule_stance(self, pb: ParsedBelief, mm: MarketMatch, refs: list[TickerProfile]) -> tuple[str, float]:
        if refs and pb.direction:
            d = sum(self.impact.estimate_prior(mm.market, p).delta for p in refs)
            if abs(d) > 0.002:
                agrees = (d > 0) == (pb.direction > 0)
                return ("agrees" if agrees else "opposes"), min(1.0, abs(d) / 0.03)
        claim_hits = {h.factor: h for h in self.graph.detect_text(pb.claim)}
        if mm.factor and mm.factor in claim_hits and claim_hits[mm.factor].polarity and mm.polarity:
            return ("agrees" if claim_hits[mm.factor].polarity == mm.polarity else "opposes"), 0.7
        hits = {h.factor: h for h in self.graph.detect(mm.market)}
        shared = [f for f in claim_hits if f in hits and claim_hits[f].polarity and hits[f].polarity]
        if shared:
            f = shared[0]
            return ("agrees" if claim_hits[f].polarity == hits[f].polarity else "opposes"), 0.65
        neg = lambda s: len(self.graph.neg_re.findall(s.lower())) if self.graph.neg_re else 0
        same = (neg(pb.claim) % 2) == (neg(mm.market.question) % 2)
        return ("agrees" if same else "opposes"), 0.3

    def _ladder_leg(self, pb: ParsedBelief, m: Market) -> tuple[str, str] | None:
        """Strike arithmetic for "BTC hits $150k" against rungs of the same underlying and horizon."""
        k = parse_strike(pb.claim)
        r = rung(m)
        if k is None or r is None:
            return None
        kinds = self.graph.factors
        claim_pl = {h.factor for h in self.graph.detect_text(pb.claim) if kinds[h.factor].kind == "price_level"}
        mkt_pl = {h.factor for h in self.graph.detect(m) if kinds[h.factor].kind == "price_level"}
        if not claim_pl or not (claim_pl & mkt_pl):
            return None
        d = pb.direction or 1
        md, mk = r
        if md != d:
            return "unclear", "unclear"
        horizon = claim_horizon(pb.claim)
        if horizon and m.end_date and abs((m.end_date - horizon).total_seconds()) > 20 * 86400:
            return "unclear", "unclear"
        if abs(mk - k) <= 0.005 * k:
            return "true", "false"
        claim_is_stronger = (k > mk) if d > 0 else (k < mk)
        # a stronger claim ($150k) implies the weaker rung ($90k): that rung's NO refutes it, so P(claim) <= p
        return ("unclear", "false") if claim_is_stronger else ("true", "unclear")

    def _rule_leg(self, pb: ParsedBelief, mm: MarketMatch, refs: list[TickerProfile], sibling: bool) -> Leg:
        """Offline reading (no LLM): conservative. Wrong dates read as unclear, and an outcome of a multi-outcome
        event only counts toward the claim when it shares the claim's wording ("decrease ... January")."""
        st, conf = self._rule_stance(pb, mm, refs)
        if parse_strike(pb.claim) is None and rung(mm.market) is not None:
            conf *= 0.4  # a strike market says little about a claim without a level ("crash" vs "cap < $4T")
        claim_sig, mkt_sig = _core(pb.claim), _core(mm.market.question)
        (cm, cy), (mmo, my) = when(claim_sig), when(mkt_sig)
        if (cm and mmo and not cm & mmo) or (cy and my and not cy & my):
            return Leg(mm.market, mm.relevance, "unclear", "unclear", 0.0, "rules")
        sim = jaccard(claim_sig, mkt_sig)
        if sibling:  # one outcome of several: its NO says nothing about the claim
            if sim < 0.2:  # an unrelated bucket ("OpenAI market cap" vs "chip stocks crash") is no evidence either way
                return Leg(mm.market, mm.relevance, "unclear", "unclear", 0.0, "rules")
            return Leg(mm.market, mm.relevance, "true" if st == "agrees" else "false", "unclear", conf, "rules")
        if sim >= 0.5:  # same question, possibly negated ("no recession in 2027" vs "recession in 2027?")
            negated = _negations(pb.claim) % 2 != _negations(mm.market.question) % 2
            return Leg(mm.market, mm.relevance, *(("false", "true") if negated else ("true", "false")),
                       max(conf, 0.7), "rules")
        if st == "agrees" and (sim >= 0.1 or conf >= 0.5):
            return Leg(mm.market, mm.relevance, "true", "false", conf * (1.0 if sim >= 0.3 else 0.7), "rules")
        if st == "opposes" and sim >= 0.25:  # a contradicting market on the same subject bounds the claim
            return Leg(mm.market, mm.relevance, "false", "unclear", conf, "rules")
        return Leg(mm.market, mm.relevance, "unclear", "unclear", 0.0, "rules")

    async def _llm_legs(self, claim: str, markets: list[Market]) -> dict[str, tuple[str, str, float]]:
        llm = _optional(self.c, "llm")
        if llm is None or not markets:
            return {}
        chunks = [markets[i:i + STANCE_CHUNK] for i in range(0, len(markets), STANCE_CHUNK)]
        parts = await asyncio.gather(*(self._llm_legs_chunk(llm, claim, ch) for ch in chunks))
        out: dict[str, tuple[str, str, float]] = {}
        for part in parts:
            out.update(part)
        return out

    async def _llm_legs_chunk(self, llm: Any, claim: str, markets: list[Market]) -> dict[str, tuple[str, str, float]]:
        rows = [{"i": i, "question": m.question, **({"event": m.event_title} if m.event_title else {})}
                for i, m in enumerate(markets)]
        payload = json.dumps({"claim": claim, "today": datetime.now(UTC).date().isoformat(), "markets": rows})
        key = "belief:legs:v4:" + hashlib.sha1(payload.encode()).hexdigest()[:20]

        async def call():
            return await llm_json(llm, _STANCE_SYSTEM, payload, 120 + 50 * len(markets))

        try:
            res = await asyncio.wait_for(cached(key, LLM_TTL, call), timeout=9.0)
        except Exception:  # noqa: BLE001
            return {}
        if isinstance(res, dict):
            res = [res] if "i" in res else next((v for v in res.values() if isinstance(v, list)), None)
        out: dict[str, tuple[str, str, float]] = {}
        ok = {"true", "false", "unclear"}
        for row in res or []:
            try:
                i = int(row["i"])
                y, n = str(row.get("if_yes", "")).lower(), str(row.get("if_no", "")).lower()
                if y in ok and n in ok and 0 <= i < len(markets):
                    out[markets[i].id] = (y, n, float(row.get("confidence", 0.6)))
            except (KeyError, TypeError, ValueError):
                log.debug("bad stance row %r", row)
        return out

    # ------------------------------------------------------------ units (pricing)
    def _score(self, u: Unit, horizon: datetime | None) -> float:
        rel = max(x.relevance for x in u.legs)
        conf = sum(x.conf for x in u.legs) / len(u.legs)
        liq = max(_liq(x.market) for x in u.legs)
        fit = 1.0
        if horizon is not None and u.rep.end_date is not None:
            days = abs((u.rep.end_date - horizon).total_seconds()) / 86400.0
            fit = 1.0 if days <= 45 else max(0.5, 1.0 - days / 730.0)
        return rel * (0.5 + 0.5 * conf) * liq * fit * (1.0 if u.bound == "exact" else 0.6)

    async def _units(self, pb: ParsedBelief, matches: list[MarketMatch], refs: list[TickerProfile]) -> list[Unit]:
        try:
            everything = await self.c.market_index.all_markets()
        except Exception:  # noqa: BLE001
            everything = [mm.market for mm in matches]
        now = datetime.now(UTC)
        events = by_event(everything)
        by_id = {mm.market.id: mm for mm in matches}
        groups: dict[str, list[MarketMatch]] = {}
        for mm in matches:
            groups.setdefault(event_key(mm.market), []).append(mm)
        plan: list[tuple[str, list[MarketMatch], bool, float]] = []
        for key, mms in groups.items():
            sibs = [m for m in events.get(key, []) if not ends_within(m, 12.0, now)]
            if not sibs:
                continue
            if is_exclusive(sibs):
                top = max(mm.relevance for mm in mms)
                outcome = [by_id.get(m.id) or MarketMatch(m, round(top * 0.9, 3), mms[0].factor, mms[0].factor_conf, 0,
                                                          0.0, False, 0.0, "Outcome of the same event.")
                           for m in sorted(sibs, key=lambda m: -m.prob_yes)[:MAX_SIBLINGS]]
                plan.append((key, outcome, True, sum(m.prob_yes for m in sibs)))
            else:
                plan.extend((f"{key}|{mm.market.id}", [mm], False, 0.0) for mm in mms)
        plan.sort(key=lambda r: -max(mm.relevance for mm in r[1]))
        ask: list[Market] = []
        for _, mms, _, _ in plan:
            for mm in mms:
                if len(ask) < MAX_STANCE_MARKETS and mm.market.id not in {m.id for m in ask}:
                    ask.append(mm.market)
        llm = await self._llm_legs(pb.claim, ask)
        horizon = claim_horizon(pb.claim)
        strike = parse_strike(pb.claim)  # without one, a strike market cannot settle the claim (ETF vs "SOL > $150")
        units: list[Unit] = []
        for key, mms, exclusive, total in plan:
            legs: list[Leg] = []
            for mm in mms:
                lad = self._ladder_leg(pb, mm.market)
                if lad is not None and lad != ("unclear", "unclear"):
                    legs.append(Leg(mm.market, mm.relevance, lad[0], lad[1], 0.85, "ladder"))
                elif mm.market.id in llm:
                    y, n, conf = llm[mm.market.id]
                    if strike is None and rung(mm.market) is not None:
                        y, n = "unclear", "unclear"  # a strike market cannot settle a claim without a level
                    if exclusive and y == "unclear" and n == "false":
                        y = "true"  # one outcome of several whose NO refutes the claim: its YES is the claim
                    legs.append(Leg(mm.market, mm.relevance, y, n, conf, "llm"))
                elif lad is None and not llm:  # rules only when the LLM gave no reading at all
                    legs.append(self._rule_leg(pb, mm, refs, sibling=exclusive))
            if not legs:
                continue
            u = price_unit(key, legs, exclusive, total)
            if u is not None and ((u.bound == "at_most" and u.prob > 0.85) or (u.bound == "at_least" and u.prob < 0.15)):
                u = None  # "at most 95%" says nothing
            if u is not None:
                u.score = self._score(u, horizon)
                units.append(u)
        units.sort(key=lambda u: u.score, reverse=True)
        return units

    # ------------------------------------------------------------ main
    async def analyze(self, session: str, req: BeliefRequest) -> BeliefResult:
        text = (req.text or "").strip()
        analysis_task = asyncio.create_task(self._analysis(session))  # independent of the parse: start it now
        pb = await self._parse(text)
        if req.conviction is not None:
            pb.prob = float(min(max(req.conviction, 0.01), 0.99))
        refs = [self.graph.profile_for_symbol(s) for s in pb.assets]
        extra = [pb.query] + [p.name for p in refs]
        strike = parse_strike(pb.claim)
        if strike:
            extra.append(f"{strike:,.0f}")
        matches, analysis = await asyncio.gather(
            self.matcher.match_text(pb.claim, limit=10, extra_terms=extra, min_prob=0.002), analysis_task)
        units = await self._units(pb, matches, refs) if matches else []
        # weak rule readings (a strike market for a claim without a level, wording parity only) do not price a claim
        units = [u for u in units if sum(x.conf for x in u.legs) / len(u.legs) >= 0.25 or u.legs[0].source != "rules"]
        user_p = pb.prob
        if not units:
            return BeliefResult(
                interpretation=f"You believe: {pb.claim} (about {user_p:.0%} likely).", direction="yes", markets=[],
                market_prob=0.5, user_prob=round(user_p, 4), gap_pts=round((user_p - 0.5) * 100, 1),
                holdings_affected=[], portfolio_impact_usd=0.0, ev_per_dollar=0.0, kelly_stake_usd=0.0,
                narrative="No live prediction market matches this belief closely enough to price it.")
        best, market_p, used = headline(units)
        shown: list[Leg] = []
        seen: set[str] = set()
        for u in used + [u for u in units if u not in used]:
            for leg in sorted(u.legs, key=lambda x: (x.stance != "agrees", -x.market.prob_yes)):
                if leg.market.id not in seen and (u in used or leg.relevance >= 0.3):
                    seen.add(leg.market.id)
                    shown.append(leg)
        shown = shown[:6]
        total = analysis.total if analysis else 0.0
        trade = best.trade
        if trade is not None:
            direction = best.side
            p_yes = trade.market.prob_yes
            price = min(max((p_yes if direction == "yes" else 1 - p_yes) + half_spread_of(trade.market), 0.01), 0.99)
            # the traded outcome carries `share` of the claim; a necessary rung pays whenever the claim is true
            p_trade = user_p if best.bound == "at_most" else user_p * best.share
            fraction, cap = quant.kelly_scale(quant.risk_gamma(total))  # bolder on a small portfolio
            stake, p_star = kelly_stake(p_trade, price, total, fraction=fraction, cap=cap)
            ev = p_trade / price - 1.0
            focus, stance = trade.market, ("agrees" if direction == "yes" else "opposes")
        else:  # only a one-sided reading: it prices the claim, but no contract pays exactly when the user is right
            direction, price, stake, p_star, ev = "yes", 0.5, 0.0, user_p, 0.0
            focus, stance = best.rep, "agrees"
        affected = self._holdings_effect(analysis, focus, stance, user_p, market_p) if analysis else []
        port = sum(h.impact_usd for h in affected)
        bound_word = {"exact": "", "at_most": "at most ", "at_least": "at least "}[best.bound]
        summed = [x.market for x in best.legs if x.if_yes == "true"] if len(best.legs) > 1 and best.side == "yes" else []
        result = BeliefResult(
            interpretation=f"You believe: {pb.claim} (about {user_p:.0%} likely).",
            direction=direction,  # type: ignore[arg-type]
            markets=[BeliefMarket(market=x.market, relevance=round(min(1.0, x.relevance), 3), stance=x.stance)  # type: ignore[arg-type]
                     for x in shown],
            market_prob=round(market_p, 4), user_prob=round(user_p, 4), gap_pts=round((user_p - market_p) * 100, 1),
            holdings_affected=affected, portfolio_impact_usd=round(port, 2), ev_per_dollar=round(ev, 4),
            kelly_stake_usd=round(stake, 2), narrative="",
        )
        result.narrative = await self._narrative(pb, result, focus, price, p_star, total, bound_word, summed,
                                                 tradable=trade is not None)
        return result

    async def _analysis(self, session: str):
        try:
            return await asyncio.wait_for(self.c.risk.analysis(session), timeout=12.0)
        except Exception:
            log.warning("belief: portfolio analysis unavailable", exc_info=True)
            return None

    def _holdings_effect(self, a, market: Market, stance: str, p_user: float, p_mkt: float) -> list[HoldingImpact]:
        out = []
        ev = a.event(market.id)
        for h in a.holdings:
            d = ev.deltas.get(h.id) if ev else None
            if d is None:
                d = self.impact.estimate_prior(market, a.profiles[h.id]).delta
            if stance == "opposes":
                d = -d
            usd = (p_user - p_mkt) * d * h.value_usd
            if abs(usd) >= 1.0:
                out.append(HoldingImpact(symbol=h.symbol, impact_usd=round(usd, 2)))
        out.sort(key=lambda x: abs(x.impact_usd), reverse=True)
        return out[:8]

    async def _narrative(self, pb: ParsedBelief, r: BeliefResult, market: Market, price: float, p_star: float,
                         total: float, bound_word: str = "", summed: list[Market] | None = None,
                         tradable: bool = True) -> str:
        side = r.direction.upper()
        gap = r.gap_pts
        lean = "more" if gap > 0 else "less"
        hold = ""
        if r.holdings_affected:
            top = r.holdings_affected[0]
            sign = "gain" if top.impact_usd > 0 else "lose"
            hold = (f" If you are right, your portfolio would {sign} about ${abs(r.portfolio_impact_usd):,.0f} relative "
                    f"to what the market expects, mostly through {top.symbol}.")
        if not tradable:
            stake = " No single contract pays exactly when you are right, so there is no bet to size."
        elif r.kelly_stake_usd > 0:
            stake = (f" A cautious bet would be {side} on \"{market.question}\" at {price * 100:.0f}c with about "
                     f"${r.kelly_stake_usd:,.0f} (quarter-Kelly after leaning 70% toward the market, capped at 2% of "
                     f"your portfolio).")
        else:
            stake = " After leaning toward the market's view, the edge is too small to bet on."
        how = ""
        if summed and len(summed) > 1:
            how = f" (the sum of {len(summed)} outcomes of \"{market.event_title or market.question}\")"
        template = (f"Markets put this at {bound_word}{_pct(r.market_prob)}{how}; you are {abs(gap):.0f} points "
                    f"{lean} confident.{hold}{stake}")
        llm = _optional(self.c, "llm")
        if llm is None:
            return template
        facts = json.dumps({"claim": pb.claim, "user_prob": r.user_prob, "market_prob": r.market_prob,
                            "market_prob_is": bound_word.strip() or "estimate",
                            "summed_outcomes": [m.question for m in (summed or [])][:4],
                            "best_market": market.question, "side_to_buy": side if tradable else None,
                            "price": round(price, 3) if tradable else None,
                            "ev_per_dollar": round(r.ev_per_dollar, 2), "suggested_stake_usd": _sig(r.kelly_stake_usd),
                            "portfolio_impact_usd": _sig(r.portfolio_impact_usd),
                            "holdings_affected": [{"symbol": h.symbol, "impact_usd": _sig(h.impact_usd)}
                                                  for h in r.holdings_affected[:3]]})
        system = ("Write 2-3 short plain-English sentences for a retail investor comparing their belief with the "
                  "prediction market, what it means for their holdings, and the suggested capped stake. If "
                  "market_prob_is says \"at most\" or \"at least\", say so. No hype, no advice disclaimers, no "
                  "markdown. Use only the numbers given.")
        key = "belief:narr:v3:" + hashlib.sha1(facts.encode()).hexdigest()[:20]
        task = asyncio.create_task(cached(key, LLM_TTL, lambda: llm.complete_text(system, facts, max_tokens=220)))
        _bg.add(task)
        task.add_done_callback(_bg.discard)
        try:
            txt = await asyncio.wait_for(asyncio.shield(task), timeout=NARRATIVE_WAIT)
        except Exception:  # noqa: BLE001 - slow or failed: the template now, the LLM text (cached) next time
            txt = None
        return txt.strip() if isinstance(txt, str) and txt.strip() else template
