"""Price provider contracts.

A *price key* names one price series across sources: "yahoo:NVDA", "cg:bitcoin", "jup:<mint>", "usd:1" (fixed).
Each provider owns one key scheme and answers batches; `PriceBook` (catalog.py) routes keys to providers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class Quote:
    price_usd: float
    change_24h_pct: float | None = None
    name: str | None = None
    currency: str = "USD"


@dataclass(frozen=True)
class AssetInfo:
    symbol: str
    name: str
    asset_class: str
    price_key: str | None
    logo_url: str | None = None


class PriceProvider(Protocol):
    scheme: str

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        """ids are the part after "<scheme>:". Missing/unknown ids are simply absent from the result."""
        ...


class SymbolSearch(Protocol):
    async def search(self, query: str) -> AssetInfo | None: ...


def split_key(key: str) -> tuple[str, str]:
    scheme, _, ident = key.partition(":")
    return scheme, ident
