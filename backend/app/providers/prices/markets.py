"""Prices of prediction-market outcome shares, read from the market index (no network).

Key: "mkt:<market id>:<outcome index>", e.g. "mkt:polymarket:7494389:1" is the NO share of that market. A share
pays $1, so its price is the outcome probability. Markets missing from the index are simply not quoted (the stored
price from the last sync stays).
"""

from __future__ import annotations

from collections.abc import Callable

from app.domain.models import Market
from app.providers.prices.base import Quote

MarketLookup = Callable[[str], Market | None]


def outcome_price(m: Market, index: int) -> float:
    if 0 <= index < len(m.outcomes) and len(m.outcomes) > 2:
        return m.outcomes[index].price
    return m.prob_yes if index == 0 else 1.0 - m.prob_yes


def share_change_pct(m: Market, index: int) -> float | None:
    """24h % change of one outcome share, from the market's change in YES points."""
    if m.change_24h is None or len(m.outcomes) > 2:
        return None
    prev_yes = m.prob_yes - m.change_24h / 100.0
    prev = prev_yes if index == 0 else 1.0 - prev_yes
    now = outcome_price(m, index)
    return round((now / prev - 1.0) * 100.0, 4) if prev > 0 else None


def market_key(market_id: str, index: int) -> str:
    return f"mkt:{market_id}:{index}"


class MarketSharePrices:
    scheme = "mkt"

    def __init__(self, lookup: MarketLookup) -> None:
        self._lookup = lookup

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        out: dict[str, Quote] = {}
        for ident in ids:
            market_id, _, idx = ident.rpartition(":")
            try:
                index = int(idx)
                m = self._lookup(market_id)
            except (ValueError, LookupError, AttributeError):
                continue
            if m is None:
                continue
            price = outcome_price(m, index)
            if 0.0 < price <= 1.0:
                out[ident] = Quote(price_usd=price, change_24h_pct=share_change_pct(m, index))
        return out
