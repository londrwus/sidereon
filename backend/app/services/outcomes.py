"""How markets relate to each other: multi-outcome events, price ladders and cross-venue twins.

    event_key       markets sharing it are outcomes of one question (Polymarket event, Kalshi event ticker)
    exclusive       Polymarket negRisk / Kalshi mutually_exclusive: at most one outcome is YES, so P(any of a set of
                    outcomes) is the sum of their prices (normalised by the event's total, which spreads push above 1)
    ladder          non-exclusive siblings with strikes ("reach $90k", "reach $100k"): nested, never summed
    twins           the same question asked twice (Kalshi and Polymarket "recession in 2027"): same strike, same
                    month/year, similar wording, resolution within ~45 days
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from functools import lru_cache

from app.domain.models import Market

_STRIKE = re.compile(
    r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?([kmbt])?(?![a-z])|(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?![\d%])"
    r"|(?<![\w.$])(\d+(?:\.\d+)?)\s?k\b",
    re.IGNORECASE,
)
_SCALE = {"k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12}
_UP = re.compile(r"\b(above|over|exceed|exceeds|reach|reaches|hit|hits|higher|greater|at least|all[- ]time high|"
                 r"ath|surpass|top|high)\b|[>≥↑]", re.IGNORECASE)
_DOWN = re.compile(r"\b(below|under|dip|dips|drop|drops|fall|falls|lower|less|crash|crashes|sink|plunge|low)\b|[<≤↓]",
                   re.IGNORECASE)
_RANGE = re.compile(r"\bbetween\b|\d\s?(?:-|–|to)\s?\$?\d", re.IGNORECASE)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
_MONTH_ABBR = {m[:3]: m for m in _MONTHS}
_CANON = {
    "hike": "increase", "hikes": "increase", "raise": "increase", "raises": "increase", "increases": "increase",
    "cut": "decrease", "cuts": "decrease", "lower": "decrease", "lowers": "decrease", "decreases": "decrease",
    "reduce": "decrease", "hold": "unchanged", "holds": "unchanged", "maintain": "unchanged", "maintains": "unchanged",
    "pause": "unchanged", "bps": "bp", "basis": "bp", "federal": "fed", "fomc": "fed", "btc": "bitcoin",
    "eth": "ethereum", "sol": "solana", "recessions": "recession",
    # price direction: "below $45k by Jan 1" (Kalshi) and "dip to $45k by Dec 31" (Polymarket) ask the same thing
    "dip": "down", "dips": "down", "below": "down", "under": "down", "fall": "down", "falls": "down", "drop": "down",
    "low": "down", "above": "up", "over": "up", "reach": "up", "reaches": "up", "hit": "up", "hits": "up",
    "exceed": "up", "high": "up",
}
_DROP = frozenset([
    "will", "the", "a", "an", "be", "by", "in", "of", "at", "its", "their", "there", "after", "before", "on", "to",
    "for", "is", "are", "this", "that", "than", "rate", "rates", "interest", "meeting", "us", "end", "what", "price",
    "point", "points", "any", "more", "and", "or", "with", "from", "during", "do", "does", "happen",
])
_TOKEN = re.compile(r"[a-z]+|\d+")
TWIN_DAYS = 45


def event_key(m: Market) -> str:
    """Venue event id; falls back to the URL / ticker structure for markets ingested before event ids existed."""
    if m.event_id:
        return m.event_id
    if m.venue == "polymarket" and "/event/" in m.url:
        tail = m.url.split("/event/", 1)[1]
        slug, _, sub = tail.partition("/")
        return f"polymarket:slug:{slug}" if sub else m.id
    if m.venue == "kalshi":
        ticker = m.id.split(":", 1)[1]
        return f"kalshi:{ticker.rsplit('-', 1)[0]}" if ticker.count("-") >= 2 else m.id
    return m.id


def parse_strike(text: str) -> float | None:
    """First money-like number: "$150,000", "150k", "$4.00T", "47,500". Basis points and percentages are not strikes."""
    for mt in _STRIKE.finditer(text or ""):
        if mt.group(1):
            v = float(mt.group(1).replace(",", ""))
            return v * _SCALE.get((mt.group(2) or "").lower(), 1.0)
        if mt.group(3):
            return float(mt.group(3).replace(",", ""))
        if mt.group(4):
            return float(mt.group(4)) * 1e3
    return None


def direction(text: str) -> int:
    """+1 for "reach / above / ↑", -1 for "dip / below / ↓", 0 when unclear or both."""
    low = (text or "").lower()
    up, down = bool(_UP.search(low)), bool(_DOWN.search(low))
    if "↑" in low or (up and not down):
        return 1
    if "↓" in low or (down and not up):
        return -1
    return 0


def rung(m: Market) -> tuple[int, float] | None:
    """(direction, strike) for a price-ladder style market, None for ranges and anything without a strike."""
    if _RANGE.search(m.question):
        return None
    k = parse_strike(m.outcome_label or "") or parse_strike(m.question)
    d = direction(m.outcome_label or "") or direction(m.question)
    if k is None or d == 0 or k <= 0:
        return None
    return d, k


@lru_cache(maxsize=8192)
def signature(text: str) -> frozenset[str]:
    """Content tokens with synonyms folded, money normalised to its value: the comparable core of a question."""
    low = (text or "").lower().replace("**", "").replace("no change", "unchanged")
    k = parse_strike(low)
    low = _STRIKE.sub(" ", low)
    toks: set[str] = set()
    for t in _TOKEN.findall(low):
        t = _MONTH_ABBR.get(t, t) if len(t) == 3 else t
        t = _CANON.get(t, t)
        if t in _DROP or (len(t) == 1 and not t.isdigit()):
            continue
        toks.add(t)
    if k is not None:
        toks.add(f"${k:g}")
    return frozenset(toks)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def when(sig: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
    months = frozenset(t for t in sig if t in _MONTHS)
    years = frozenset(t for t in sig if len(t) == 4 and t.isdigit() and t.startswith("20"))
    return months, years


def _days_apart(a: Market, b: Market) -> float:
    if a.end_date is None or b.end_date is None:
        return 0.0
    ea = a.end_date if a.end_date.tzinfo else a.end_date.replace(tzinfo=UTC)
    eb = b.end_date if b.end_date.tzinfo else b.end_date.replace(tzinfo=UTC)
    return abs((ea - eb).total_seconds()) / 86400.0


def twins(a: Market, b: Market, min_sim: float = 0.4) -> bool:
    """Same question, possibly on another venue (siblings of one event are different outcomes, not twins)."""
    if a.id == b.id or event_key(a) == event_key(b):
        return False
    if _days_apart(a, b) > TWIN_DAYS:
        return False
    ka, kb = parse_strike(a.question), parse_strike(b.question)
    if (ka is None) != (kb is None) or (ka and kb and abs(ka - kb) > 0.01 * max(ka, kb)):
        return False
    sa, sb = signature(a.question), signature(b.question)
    (ma, ya), (mb, yb) = when(sa), when(sb)
    if _days_apart(a, b) <= 7:  # same deadline written differently ("Dec 31, 2026" vs "Jan 1, 2027 12:00am")
        dates = ma | mb | ya | yb | {t for t in sa | sb if t.isdigit() and len(t) <= 2}
        sa, sb = sa - dates, sb - dates
    else:
        if (ma or mb) and ma != mb:
            return False
        if ya and yb and ya != yb:
            return False
    return jaccard(sa, sb) >= min_sim


def by_event(markets: list[Market]) -> dict[str, list[Market]]:
    out: dict[str, list[Market]] = {}
    for m in markets:
        out.setdefault(event_key(m), []).append(m)
    return out


def is_exclusive(group: list[Market]) -> bool:
    """Outcomes of one mutually exclusive question. Flags win; otherwise prices that sum to ~1 without strikes."""
    if len(group) < 2:
        return False
    if any(m.mutually_exclusive for m in group):
        return True
    if any(m.event_id for m in group):
        return False  # the venue told us it is not exclusive
    if all(rung(m) for m in group):
        return False
    total = sum(m.prob_yes for m in group)
    return 0.9 <= total <= 1.12


def ends_within(m: Market, hours: float, now: datetime | None = None) -> bool:
    if m.end_date is None:
        return False
    now = now or datetime.now(UTC)
    end = m.end_date if m.end_date.tzinfo else m.end_date.replace(tzinfo=UTC)
    return (end - now).total_seconds() < hours * 3600.0


def solana_tradable(m: Market) -> bool:
    return bool(m.solana and m.solana.tradable)
