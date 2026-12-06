"""Jupiter Price v3 + Tokens v2 (keyless lite-api; ~0.5-1 rps, so batch, throttle and cache)."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

import httpx

from app.core.cache import cached
from app.providers.prices.base import Quote

log = logging.getLogger(__name__)

PRICE_URL = "https://lite-api.jup.ag/price/v3"
TOKENS_URL = "https://lite-api.jup.ag/tokens/v2/search"
BATCH = 50


@dataclass(frozen=True)
class TokenMeta:
    mint: str
    symbol: str
    name: str
    decimals: int | None = None
    icon: str | None = None
    verified: bool = False  # Jupiter's verification (isVerified / "verified" or "strict" tag)
    tags: tuple[str, ...] = ()  # e.g. ("lst", "verified")
    liquidity_usd: float | None = None  # on-chain liquidity across pools (Jupiter)
    dev: str | None = None  # deployer (identifies issuer families such as xStocks)


class _Throttle:
    def __init__(self, min_interval: float) -> None:
        self._min = min_interval
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def __aenter__(self) -> None:
        await self._lock.acquire()
        wait = self._min - (time.monotonic() - self._last)
        if wait > 0:
            await asyncio.sleep(wait)

    async def __aexit__(self, *exc) -> None:
        self._last = time.monotonic()
        self._lock.release()


class JupiterPrices:
    scheme = "jup"

    def __init__(self, http: httpx.AsyncClient, ttl: int = 60, min_interval: float = 1.0) -> None:
        self._http = http
        self._ttl = ttl
        self._throttle = _Throttle(min_interval)

    async def _get(self, url: str, params: dict) -> object | None:
        async with self._throttle:
            try:
                r = await self._http.get(url, params=params)
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.info("jupiter %s failed: %s", url, exc)
                return None

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        mints = sorted(set(ids))
        out: dict[str, Quote] = {}
        for i in range(0, len(mints), BATCH):
            chunk = mints[i : i + BATCH]

            async def fetch(chunk=chunk) -> dict | None:
                data = await self._get(PRICE_URL, {"ids": ",".join(chunk)})
                return data if isinstance(data, dict) else None

            data = await cached(f"jup:price:{','.join(chunk)}", self._ttl, fetch) or {}
            for mint, row in data.items():
                if isinstance(row, dict) and row.get("usdPrice") is not None:
                    out[mint] = Quote(price_usd=float(row["usdPrice"]), change_24h_pct=row.get("priceChange24h"))
        return out

    async def token_meta(self, mints: list[str]) -> dict[str, TokenMeta]:
        mints = sorted(set(mints))
        out: dict[str, TokenMeta] = {}
        for i in range(0, len(mints), BATCH):
            chunk = mints[i : i + BATCH]

            async def fetch(chunk=chunk) -> list | None:
                data = await self._get(TOKENS_URL, {"query": ",".join(chunk)})
                return data if isinstance(data, list) else None

            rows = await cached(f"jup:tokens:{','.join(chunk)}", 3600, fetch) or []
            for t in rows:
                if t.get("id") in chunk:
                    out[t["id"]] = TokenMeta(
                        mint=t["id"],
                        symbol=t.get("symbol") or t["id"][:4],
                        name=t.get("name") or t.get("symbol") or t["id"][:8],
                        decimals=t.get("decimals"),
                        icon=t.get("icon"),
                        verified=bool(t.get("isVerified"))
                        or bool({"verified", "strict"} & set(t.get("tags") or [])),
                        tags=tuple(str(x) for x in t.get("tags") or ()),
                        liquidity_usd=float(t["liquidity"]) if isinstance(t.get("liquidity"), int | float) else None,
                        dev=t.get("dev"),
                    )
        return out
