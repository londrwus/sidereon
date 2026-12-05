"""CoinGecko simple/price (keyless; IP-shared limits that 429 quickly, so cache per id, batch misses, back off)."""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from app.core.cache import get_cache
from app.providers.prices.base import Quote

log = logging.getLogger(__name__)

URL = "https://api.coingecko.com/api/v3/simple/price"
BACKOFF_S = 90.0


class CoinGeckoPrices:
    scheme = "cg"

    def __init__(self, http: httpx.AsyncClient, ttl: int = 60, api_key: str | None = None) -> None:
        self._http = http
        self._ttl = ttl
        self._headers = {"x-cg-demo-api-key": api_key} if api_key else {}
        self._down_until = 0.0
        self._lock = asyncio.Lock()

    async def _fetch(self, ids: list[str]) -> dict[str, dict]:
        if time.monotonic() < self._down_until:
            return {}
        try:
            r = await self._http.get(
                URL,
                params={"ids": ",".join(ids), "vs_currencies": "usd", "include_24hr_change": "true"},
                headers=self._headers,
            )
            if r.status_code == 429:
                self._down_until = time.monotonic() + BACKOFF_S
                log.info("coingecko rate-limited; backing off %ss", BACKOFF_S)
                return {}
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("coingecko failed: %s", exc)
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("usd") is not None}

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        cache = get_cache()
        rows: dict[str, dict] = {}
        missing = []
        for cid in sorted(set(ids)):
            hit = await cache.get(f"cg:p:{cid}")
            if hit is None:
                missing.append(cid)
            else:
                rows[cid] = hit
        if missing:
            async with self._lock:  # one in-flight batch at a time keeps us under the shared IP limit
                fresh = await self._fetch(missing)
            for cid, row in fresh.items():
                rows[cid] = row
                await cache.set(f"cg:p:{cid}", row, self._ttl)
        return {
            cid: Quote(price_usd=float(row["usd"]), change_24h_pct=row.get("usd_24h_change"))
            for cid, row in rows.items()
        }
