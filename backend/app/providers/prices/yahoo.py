"""Yahoo Finance chart endpoint (unofficial, keyless; needs a browser User-Agent; no CORS -> backend only)."""

from __future__ import annotations

import asyncio
import logging

import httpx

from app.core.cache import cached
from app.providers.prices.base import BROWSER_UA, AssetInfo, Quote

log = logging.getLogger(__name__)

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
_QUOTE_TYPES = {"EQUITY": "equity", "ETF": "etf", "MUTUALFUND": "etf", "CRYPTOCURRENCY": "crypto", "INDEX": "other"}


class YahooPrices:
    scheme = "yahoo"

    def __init__(self, http: httpx.AsyncClient, ttl: int = 60, concurrency: int = 6) -> None:
        self._http = http
        self._ttl = ttl
        self._sem = asyncio.Semaphore(concurrency)

    async def _chart_meta(self, symbol: str) -> dict | None:
        async def fetch() -> dict | None:
            async with self._sem:
                try:
                    r = await self._http.get(
                        CHART_URL.format(symbol=symbol),
                        params={"range": "5d", "interval": "1d"},
                        headers={"User-Agent": BROWSER_UA},
                    )
                    r.raise_for_status()
                    res = (r.json().get("chart") or {}).get("result") or []
                except (httpx.HTTPError, ValueError) as exc:
                    log.info("yahoo chart %s failed: %s", symbol, exc)
                    return None
            if not res:
                return None
            meta = res[0].get("meta") or {}
            closes = [c for c in ((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or [] if c]
            price = meta.get("regularMarketPrice")
            if not price:
                return None
            prev = closes[-2] if len(closes) >= 2 else meta.get("chartPreviousClose")
            return {
                "price": float(price),
                "prev": float(prev) if prev else None,
                "currency": meta.get("currency") or "USD",
                "name": meta.get("longName") or meta.get("shortName"),
                "type": meta.get("instrumentType"),
            }

        return await cached(f"yahoo:chart:{symbol}", self._ttl, fetch)

    async def fx_to_usd(self, currency: str) -> float | None:
        """Multiplier converting one unit of `currency` into USD. Handles pence quotes (GBp/GBX)."""
        if not currency or currency.upper() == "USD":
            return 1.0
        scale = 1.0
        if currency in ("GBp", "GBX"):
            currency, scale = "GBP", 0.01
        elif currency == "ILA":
            currency, scale = "ILS", 0.01
        elif currency == "ZAc":
            currency, scale = "ZAR", 0.01
        meta = await self._chart_meta(f"{currency.upper()}USD=X")
        return meta["price"] * scale if meta else None

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        metas = await asyncio.gather(*(self._chart_meta(s) for s in ids))
        out: dict[str, Quote] = {}
        for sym, meta in zip(ids, metas):
            if not meta:
                continue
            fx = await self.fx_to_usd(meta["currency"])
            if fx is None:
                continue
            chg = (meta["price"] / meta["prev"] - 1.0) * 100 if meta["prev"] else None
            out[sym] = Quote(price_usd=meta["price"] * fx, change_24h_pct=chg, name=meta["name"], currency="USD")
        return out

    async def search(self, query: str) -> AssetInfo | None:
        async def fetch() -> dict | None:
            try:
                r = await self._http.get(
                    SEARCH_URL,
                    params={"q": query, "quotesCount": 5, "newsCount": 0},
                    headers={"User-Agent": BROWSER_UA},
                )
                r.raise_for_status()
                quotes = r.json().get("quotes") or []
            except (httpx.HTTPError, ValueError) as exc:
                log.info("yahoo search %s failed: %s", query, exc)
                return None
            quotes = [q for q in quotes if q.get("quoteType") in _QUOTE_TYPES and q.get("symbol")]
            if not quotes:
                return {}
            exact = [q for q in quotes if q["symbol"].split(".")[0].upper() == query.upper()]
            best = (exact or quotes)[0]
            return best

        best = await cached(f"yahoo:search:{query.upper()}", 86400, fetch)
        if not best:
            return None
        sym = best["symbol"]
        cls = _QUOTE_TYPES.get(best.get("quoteType", ""), "other")
        return AssetInfo(
            symbol=query.upper(),
            name=best.get("longname") or best.get("shortname") or sym,
            asset_class=cls,
            price_key=f"yahoo:{sym}",
        )
