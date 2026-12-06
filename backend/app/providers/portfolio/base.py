"""Portfolio source contracts. A source turns an account (address / credentials / file) into position drafts;
pricing, weights and persistence are the PortfolioService's job."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class SourceError(Exception):
    """User-facing failure of a portfolio source (bad address, rejected key, unreadable file)."""


@dataclass
class PositionDraft:
    symbol: str
    quantity: float
    name: str | None = None
    asset_class: str | None = None
    price_usd: float | None = None
    change_24h_pct: float | None = None
    logo_url: str | None = None
    price_key: str | None = None
    market_id: str | None = None  # prediction positions: indexed market id
    entry_price: float | None = None  # average cost per unit, fees included (perps, prediction shares)
    exit_price: float | None = None  # perps: the price that closes it automatically (stop-loss, else liquidation)
    cash_usd: float | None = None  # perps: the position's own collateral leg; what you own = value + cash_usd
    opened_at: float | None = None  # unix seconds, when known


@dataclass
class SourceAccount:
    """What a source needs to (re)sync: address and decrypted credentials."""

    address: str | None = None
    credentials: dict[str, Any] | None = None


class PortfolioSource(Protocol):
    provider: str

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]: ...


def merge_drafts(drafts: list[PositionDraft]) -> list[PositionDraft]:
    """Sum quantities per symbol (keeps the first non-empty metadata); drops ~zero positions."""
    merged: dict[str, PositionDraft] = {}
    for d in drafts:
        key = d.symbol.upper()
        cur = merged.get(key)
        if cur is None:
            merged[key] = PositionDraft(**{**d.__dict__, "symbol": key})
            continue
        cur.quantity += d.quantity
        for f in ("name", "asset_class", "price_usd", "change_24h_pct", "logo_url", "price_key", "market_id",
                  "entry_price", "exit_price", "opened_at"):
            if getattr(cur, f) is None and getattr(d, f) is not None:
                setattr(cur, f, getattr(d, f))
    return [d for d in merged.values() if abs(d.quantity) > 1e-12]
