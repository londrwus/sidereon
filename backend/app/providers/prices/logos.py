"""Holding logos: stock/ETF marks from Parqet (fallback Financial Modeling Prep), crypto marks from CoinGecko.

Stock logo URLs are verified once (a GET with a browser User-Agent; Parqet answers 403 to bare clients and 404 for
symbols it lacks) and the verdict is cached for a week, misses for a day. Crypto uses a static CoinGecko map for the
common coins and CoinGecko's keyless search for the rest. Cash and prediction positions get no logo here (prediction
positions carry their market icon).
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from app.core.cache import get_cache
from app.providers.prices.base import BROWSER_UA, split_key
from app.providers.prices.xstocks import xstock_underlying

log = logging.getLogger(__name__)

PARQET = "https://assets.parqet.com/logos/symbol/{symbol}?format=png"
FMP = "https://financialmodelingprep.com/image-stock/{symbol}.png"
CG_SEARCH = "https://api.coingecko.com/api/v3/search"
_CG = "https://coin-images.coingecko.com/coins/images"
HIT_TTL = 7 * 86400
MISS_TTL = 86400
NO_LOGO_CLASSES = {"cash", "prediction"}

# CoinGecko id -> image (from /coins/markets, 2026-12-05)
CG_LOGOS: dict[str, str] = {
    "bitcoin": f"{_CG}/1/large/bitcoin.png",
    "ethereum": f"{_CG}/279/large/ethereum.png",
    "solana": f"{_CG}/4128/large/solana.png",
    "tether": f"{_CG}/325/large/Tether.png",
    "usd-coin": f"{_CG}/6319/large/USDC.png",
    "binancecoin": f"{_CG}/825/large/bnb-icon2_2x.png",
    "ripple": f"{_CG}/44/large/xrp-symbol-white-128.png",
    "hyperliquid": f"{_CG}/50882/large/hyperliquid.jpg",
    "dogecoin": f"{_CG}/5/large/dogecoin.png",
    "chainlink": f"{_CG}/877/large/Chainlink_Logo_500.png",
    "cardano": f"{_CG}/975/large/cardano.png",
    "dai": f"{_CG}/9956/large/Badge_Dai.png",
    "litecoin": f"{_CG}/2/large/litecoin.png",
    "avalanche-2": f"{_CG}/12559/large/Avalanche_Circle_RedWhite_Trans.png",
    "sui": f"{_CG}/26375/large/sui-ocean-square.png",
    "paypal-usd": f"{_CG}/31212/large/PYUSD_Token_Logo_2x.png",
    "polkadot": f"{_CG}/12171/large/polkadot.jpg",
    "jupiter-exchange-solana": f"{_CG}/34188/large/jup.png",
    "jito-staked-sol": f"{_CG}/28046/large/JitoSOL_Token_Logo_Green.png",
    "jito-governance-token": f"{_CG}/33228/large/jto.png",
    "pyth-network": f"{_CG}/31924/large/pyth.png",
    "raydium": f"{_CG}/13928/large/PSigc4ie_400x400.jpg",
    "bonk": f"{_CG}/28600/large/bonk.jpg",
    "msol": f"{_CG}/17752/large/mSOL.png",
    "dogwifcoin": f"{_CG}/33566/large/dogwifhat.jpg",
}


def _base_symbol(sym: str) -> str:
    return sym.split(".")[0].split("-")[0]


class LogoResolver:
    """symbol / asset class / price key -> logo URL (or None). Results are cached in the app cache."""

    def __init__(self, http: httpx.AsyncClient, concurrency: int = 6, timeout: float = 4.0) -> None:
        self._http = http
        self._sem = asyncio.Semaphore(concurrency)
        self._timeout = timeout

    # ------------------------------------------------------------ public
    async def logo(self, symbol: str, asset_class: str | None, price_key: str | None) -> str | None:
        cls = (asset_class or "other").lower()
        if cls in NO_LOGO_CLASSES:
            return None
        scheme, ident = split_key(price_key or "")
        if scheme == "usd":
            return None
        if cls in ("equity", "etf") and (under := xstock_underlying(symbol)):
            return await self._stock(under)  # xStock (NVDAx): the share's own logo
        if cls in ("crypto", "stablecoin") or scheme in ("cg", "jup"):
            return await self._crypto(symbol, ident if scheme == "cg" else None)
        if scheme == "yahoo":
            if ident.endswith("=X"):  # FX pair: cash-like
                return None
            return await self._stock(ident)
        return await self._stock(symbol) if cls in ("equity", "etf") else None

    async def logos(self, items: list[tuple[str, str | None, str | None]]) -> list[str | None]:
        """Batch of (symbol, asset_class, price_key); failures resolve to None."""
        out = await asyncio.gather(*(self.logo(*it) for it in items), return_exceptions=True)
        return [None if isinstance(x, BaseException) else x for x in out]

    # ------------------------------------------------------------ crypto
    async def _crypto(self, symbol: str, cg_id: str | None) -> str | None:
        from app.providers.prices.catalog import KNOWN  # catalog imports this module

        if cg_id and cg_id in CG_LOGOS:
            return CG_LOGOS[cg_id]
        row = KNOWN.get(symbol.upper())
        if row and row[2].startswith("cg:") and row[2][3:] in CG_LOGOS:
            return CG_LOGOS[row[2][3:]]
        return await self._cached(f"logo:cg:{symbol.upper()}", lambda: self._cg_search(symbol))

    async def _cg_search(self, symbol: str) -> str | None:
        r = await self._http.get(CG_SEARCH, params={"query": symbol}, timeout=self._timeout)
        if r.status_code == 429:
            raise httpx.HTTPError("coingecko rate-limited")  # not cached: retry on a later call
        r.raise_for_status()
        coins = [c for c in r.json().get("coins") or [] if str(c.get("symbol", "")).upper() == symbol.upper()]
        coins.sort(key=lambda c: c.get("market_cap_rank") or 10**9)
        return (coins[0].get("large") or coins[0].get("thumb")) if coins else None

    # ------------------------------------------------------------ stocks / ETFs
    async def _stock(self, yahoo_symbol: str) -> str | None:
        sym = yahoo_symbol.upper()
        base = _base_symbol(sym)
        candidates = list(dict.fromkeys([PARQET.format(symbol=sym), PARQET.format(symbol=base),
                                         FMP.format(symbol=base)]))

        async def find() -> str | None:
            for url in candidates:
                if await self._is_image(url):
                    return url
            return None

        return await self._cached(f"logo:stock:{sym}", find)

    async def _is_image(self, url: str) -> bool:
        async with self._sem:
            r = await self._http.get(url, headers={"User-Agent": BROWSER_UA}, timeout=self._timeout)
        if r.status_code >= 500 or r.status_code == 429:
            raise httpx.HTTPError(f"logo host {r.status_code}")  # transient: do not cache a miss
        return r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") and len(r.content) > 0

    # ------------------------------------------------------------ cache
    async def _cached(self, key: str, find) -> str | None:
        cache = get_cache()
        hit = await cache.get(key)
        if isinstance(hit, dict):
            return hit.get("url")
        try:
            url = await find()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("logo lookup %s failed: %s", key, exc)
            return None
        await cache.set(key, {"url": url}, HIT_TTL if url else MISS_TTL)
        return url
