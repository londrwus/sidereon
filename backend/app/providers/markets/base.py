"""Market provider contract + the price-quality methodology shared by all venues (docs/research/03-methodology.md §1).

- `adjust_probability`: mild horizon-aware log-odds recalibration logit(q) = b(h, cat) * logit(p), a = 0.
  b > 1 pushes prices away from 50% (longshots overpriced, favourites underpriced), shrunk toward 1 because the
  out-of-sample gain is small; ~0 within a week of resolution.
- `confidence`: Beta-concentration kappa from prior-week volume, spread and horizon, mapped to 0..1 on a log scale.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Protocol

from app.domain.models import Market, PricePoint

P_CLIP = (0.005, 0.995)
KAPPA_MIN, KAPPA_MAX, KAPPA0 = 4.0, 400.0, 100.0
THIN_SPREAD = 0.10


class MarketProvider(Protocol):
    venue: str

    async def fetch_markets(self, limit: int) -> list[Market]:
        """Active markets, most traded first, already normalised to the domain Market."""
        ...

    async def history(self, native_id: str, interval: str = "1w") -> list[PricePoint]: ...

    async def quote(self, market: Market) -> Market | None:
        """Fresh price for one market (or None to keep the indexed one)."""
        ...


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def days_until(end: datetime | None, now: datetime | None = None) -> float | None:
    if end is None:
        return None
    now = now or datetime.now(UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    return max((end - now).total_seconds() / 86400.0, 0.0)


def horizon_beta(days: float | None) -> float:
    if days is None:
        return 0.08
    if days <= 7:
        return 0.0
    if days <= 30:
        return 0.08
    if days <= 180:
        return 0.15
    return 0.25


def adjust_probability(p: float, days: float | None, category: str | None = None,
                       spread: float | None = None) -> float:
    """Fitted Tier B calibration when the model pack has it (scripts/fit_tier_b.py: a category|horizon cell that beat
    the raw price on held-out markets, else the raw price), kept inside the quoted band p +- spread/2; without the
    pack section, the hand-set horizon table below."""
    fitted = _fitted_probability(p, days, category, spread)
    if fitted is not None:
        return fitted
    b = 1.0 + horizon_beta(days) + (0.05 if (category or "").lower() in ("politics", "elections") else 0.0)
    pc = clamp(p, *P_CLIP)
    z = b * math.log(pc / (1.0 - pc))
    q = 1.0 / (1.0 + math.exp(-z))
    # Keep exact 0/1 style prices where the market is effectively resolved.
    if p <= P_CLIP[0] or p >= P_CLIP[1]:
        return clamp(p, 0.0, 1.0)
    return q


def _fitted_probability(p: float, days: float | None, category: str | None, spread: float | None) -> float | None:
    from app.services import quant  # lazy: quant imports numpy and the pack

    pack = quant.get_pack()
    if pack is None or not pack.has_calibration():
        return None
    if p <= P_CLIP[0] or p >= P_CLIP[1]:
        return clamp(p, 0.0, 1.0)
    bid = ask = None
    if spread is not None and 0.0 < spread <= THIN_SPREAD:
        bid, ask = clamp(p - spread / 2.0, 0.0, 1.0), clamp(p + spread / 2.0, 0.0, 1.0)
    q = quant.calibrate(p, normalize_category(category), days, bid, ask, pack)
    return p if q is None else q


def kappa(vol_prior_7d_usd: float, spread: float | None, days: float | None) -> float:
    liq = math.log10(1.0 + max(vol_prior_7d_usd, 0.0) / 1000.0)
    s = spread if spread is not None else THIN_SPREAD
    spread_f = 1.0 / (1.0 + (max(s, 0.0) / 0.02) ** 2)
    horizon_f = 1.0 / (1.0 + (days if days is not None else 90.0) / 90.0)
    return clamp(KAPPA0 * liq * spread_f * horizon_f, KAPPA_MIN, KAPPA_MAX)


def confidence(vol_prior_7d_usd: float, spread: float | None, days: float | None) -> float:
    k = kappa(vol_prior_7d_usd, spread, days)
    return round((math.log(k) - math.log(KAPPA_MIN)) / (math.log(KAPPA_MAX) - math.log(KAPPA_MIN)), 4)


def clean_mid(
    bid: float | None, ask: float | None, last: float | None, fallback: float | None = None
) -> tuple[float, float | None]:
    """Mid of the book; last trade when the book is empty or wider than THIN_SPREAD. Returns (p, spread)."""
    spread = None
    if bid is not None and ask is not None and ask >= bid and ask > 0:
        spread = ask - bid
        if spread <= THIN_SPREAD:
            return clamp((bid + ask) / 2.0, 0.0, 1.0), spread
    for v in (last, fallback):
        if v is not None and 0.0 <= v <= 1.0:
            return v, spread
    if bid is not None and ask is not None:
        return clamp((bid + ask) / 2.0, 0.0, 1.0), spread
    return 0.5, spread


# Category keys the API exposes (explore / categories / Market.category). Venue tags and Kalshi category labels map onto
# them; anything unmapped is "other".
CATEGORY_LABELS: dict[str, str] = {
    "politics": "Politics",
    "economy": "Economy",
    "crypto": "Crypto",
    "tech": "Tech",
    "geopolitics": "Geopolitics",
    "sports": "Sports",
    "culture": "Culture",
    "other": "Other",
}
CATEGORY_KEYS = tuple(CATEGORY_LABELS)

_ALIAS_GROUPS: dict[str, tuple[str, ...]] = {
    "crypto": ("crypto", "bitcoin", "ethereum", "solana", "cryptocurrency", "crypto prices", "crypto-prices"),
    "economy": ("economy", "economics", "fed", "fed-rates", "macro-indicators", "inflation", "economic-policy",
                "finance", "financials", "business", "stocks", "earnings", "companies", "ipos", "equities"),
    "politics": ("politics", "elections", "us-politics", "trump", "us-election", "global-elections"),
    "geopolitics": ("geopolitics", "world", "world-affairs", "middle-east", "ukraine", "israel", "iran", "russia",
                    "china", "foreign-policy"),
    "tech": ("tech", "ai", "science and technology", "science", "technology", "big-tech", "openai"),
    "sports": ("sports", "nfl", "nba", "mlb", "nhl", "soccer", "esports", "tennis", "golf", "f1", "ufc", "mma",
               "boxing", "cricket", "ncaa", "football", "basketball", "baseball", "hockey"),
    "culture": ("pop-culture", "culture", "entertainment", "movies", "music", "awards", "oscars", "tv", "celebrities",
                "mentions", "social"),
}
CATEGORY_ALIASES: dict[str, str] = {alias: key for key, aliases in _ALIAS_GROUPS.items() for alias in aliases}
# keys an older index (disk snapshot) may still carry
_LEGACY = {"economics": "economy", "finance": "economy", "world": "geopolitics", "climate": "other", "health": "other"}
CATEGORY_PRIORITY = ["crypto", "economy", "tech", "geopolitics", "politics", "culture", "sports"]
_ELECTION_LABELS = frozenset({"elections", "us-election", "global-elections", "election"})


def pick_category(labels: list[str]) -> str | None:
    """Best category key for a set of venue labels/slugs; None when nothing maps (callers store "other")."""
    found = {CATEGORY_ALIASES[lab.lower()] for lab in labels if lab and lab.lower() in CATEGORY_ALIASES}
    if "sports" in found:
        return "sports"
    if any((lab or "").lower() in _ELECTION_LABELS for lab in labels) and not found & {"crypto", "economy", "tech"}:
        return "politics"  # a foreign election is tagged "world" too, but it is an election market
    for cat in CATEGORY_PRIORITY:
        if cat in found:
            return cat
    return None


def normalize_category(value: str | None) -> str:
    """Any category string (key, legacy key, venue label) -> one of CATEGORY_KEYS."""
    v = (value or "").strip().lower()
    if v in CATEGORY_LABELS:
        return v
    return _LEGACY.get(v) or CATEGORY_ALIASES.get(v) or "other"


def parse_dt(v) -> datetime | None:
    if not v:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v, tz=UTC)
    try:
        dt = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def fnum(v, default: float | None = 0.0) -> float | None:
    try:
        return float(v) if v is not None and v != "" else default
    except (TypeError, ValueError):
        return default
