"""CoinGecko API: Sidereon's market-data layer for crypto and everything traded on Solana.

One client (`CoinGeckoApi`) serves:
    prices      /simple/price (cg:<id>) and, for any Solana mint, /onchain/simple/networks/solana/token_price
    history     /coins/{id}/market_chart, /coins/solana/contract/{mint}/market_chart, and pool OHLCV for long-tail
                tokens CoinGecko does not list as coins (/onchain/networks/solana/pools/{pool}/ohlcv)
    depth       /onchain/networks/solana/tokens/{mint} and its /pools by 24h volume: reserves and volume of the pools
                the token can be sold into (USDC/USDT/SOL), which drive exit-liquidity risk (services/liquidity.py)
                and liquidity-aware trim sizing (services/trim.py)

Tiers: a paid key (Analyst/Lite/Pro) uses pro-api.coingecko.com with x-cg-pro-api-key; a Demo key uses
api.coingecko.com with x-cg-demo-api-key; no key uses the public API (throttled, no on-chain endpoints). A key the
API rejects (expired plan) drops the client to the public API, so the app keeps running on prices and history.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.cache import cached, get_cache
from app.core.http import get_client
from app.providers.prices.base import Quote

log = logging.getLogger(__name__)

PUBLIC_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"
BACKOFF_S = 90.0
PUBLIC_GAP_S = 1.5  # keyless: one call at a time with a gap (IP-shared limits 429 quickly)
ONCHAIN_BATCH = 30  # addresses per on-chain token_price call
SOLANA = "solana"
ATTRIBUTION = "Data by CoinGecko API"
ATTRIBUTION_URL = "https://www.coingecko.com/en/api"

Series = list[tuple[int, float]]

# Sidereon chain key -> CoinGecko on-chain network id / coin platform id
ONCHAIN_NETWORKS = {"solana": "solana", "ethereum": "eth", "base": "base", "arbitrum": "arbitrum",
                    "optimism": "optimism", "polygon": "polygon_pos"}
COIN_PLATFORMS = {"solana": "solana", "ethereum": "ethereum", "base": "base", "arbitrum": "arbitrum-one",
                  "optimism": "optimistic-ethereum", "polygon": "polygon-pos"}


def token_key(chain: str, address: str) -> str | None:
    """Price key of a token by contract on a CoinGecko-covered chain ("cgt:base:0xabc..."), None elsewhere."""
    if chain not in ONCHAIN_NETWORKS or not address:
        return None
    return f"cgt:{chain}:{address if chain == 'solana' else address.lower()}"


@dataclass(frozen=True)
class Pool:
    address: str
    name: str
    dex: str
    reserve_usd: float
    volume_24h_usd: float
    price_usd: float | None = None

    @property
    def url(self) -> str:
        return f"https://www.geckoterminal.com/solana/pools/{self.address}"


@dataclass(frozen=True)
class TokenDepth:
    """A Solana token's on-chain market on CoinGecko: price, pool liquidity and volume across its pools."""

    mint: str
    symbol: str
    name: str
    price_usd: float | None
    liquidity_usd: float  # total reserve across the token's pools (CoinGecko total_reserve_in_usd)
    volume_24h_usd: float
    coin_id: str | None = None
    market_cap_usd: float | None = None
    pools: tuple[Pool, ...] = field(default_factory=tuple)


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None  # NaN -> None


class CoinGeckoApi:
    """Tier-aware CoinGecko client. Responses are cached by the callers' keys; errors return None (never raise)."""

    def __init__(self, api_key: str | None = None, tier: str = "pro", http: httpx.AsyncClient | None = None,
                 timeout: float = 12.0) -> None:
        self._key = (api_key or "").strip() or None
        self._tier = "demo" if (tier or "").lower() == "demo" else "pro"
        self._http = http
        self._timeout = timeout
        self._down_until = 0.0
        self._lock = asyncio.Lock()
        self._last = 0.0
        self.calls = 0

    # ------------------------------------------------------------ plumbing
    @property
    def mode(self) -> str:
        """pro | demo | public"""
        return self._tier if self._key else "public"

    @property
    def keyed(self) -> bool:
        """On-chain endpoints (pool liquidity, token prices by mint) need a key."""
        return self._key is not None

    @property
    def base(self) -> str:
        return PRO_BASE if self.mode == "pro" else PUBLIC_BASE

    def _headers(self) -> dict[str, str]:
        if not self._key:
            return {}
        return {"x-cg-pro-api-key" if self.mode == "pro" else "x-cg-demo-api-key": self._key}

    @property
    def http(self) -> httpx.AsyncClient:
        return self._http or get_client("coingecko", timeout=self._timeout)

    async def get(self, path: str, params: dict | None = None) -> Any | None:
        """GET <base><path>; None on any failure. 429 backs off; a rejected key falls back to the public API."""
        if time.monotonic() < self._down_until:
            return None
        if not self.keyed:
            async with self._lock:
                wait = PUBLIC_GAP_S - (time.monotonic() - self._last)
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    return await self._send(path, params)
                finally:
                    self._last = time.monotonic()
        return await self._send(path, params)

    async def _send(self, path: str, params: dict | None) -> Any | None:
        try:
            self.calls += 1
            r = await self.http.get(self.base + path, params=params or {}, headers=self._headers())
        except httpx.HTTPError as exc:
            log.info("coingecko %s failed: %s", path, exc)
            return None
        if r.status_code == 429:
            self._down_until = time.monotonic() + BACKOFF_S
            log.info("coingecko rate-limited; backing off %ss", BACKOFF_S)
            return None
        if r.status_code in (401, 403) and self._key:
            log.warning("coingecko rejected the API key (%s); using the public API", r.status_code)
            self._key = None  # on-chain endpoints need a key: they switch off with it
            return None if path.startswith("/onchain") else await self.get(path, params)
        if r.status_code != 200:
            log.info("coingecko %s -> %s %s", path, r.status_code, r.text[:160])
            return None
        try:
            return r.json()
        except ValueError:
            return None

    # ------------------------------------------------------------ prices
    async def simple_price(self, ids: list[str]) -> dict[str, dict]:
        data = await self.get("/simple/price", {"ids": ",".join(ids), "vs_currencies": "usd",
                                                "include_24hr_change": "true"})
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("usd") is not None}

    async def token_prices(self, mints: list[str], network: str = SOLANA) -> dict[str, dict[str, float | None]]:
        """mint -> {price, change_24h_pct, liquidity_usd, volume_24h_usd} from on-chain pools (keyed only)."""
        if not self.keyed:
            return {}
        out: dict[str, dict[str, float | None]] = {}
        uniq = sorted(set(mints))
        for i in range(0, len(uniq), ONCHAIN_BATCH):
            chunk = uniq[i : i + ONCHAIN_BATCH]

            async def fetch(chunk=chunk) -> dict | None:
                data = await self.get(
                    f"/onchain/simple/networks/{network}/token_price/{','.join(chunk)}",
                    {"include_24hr_price_change": "true", "include_24hr_vol": "true",
                     "include_total_reserve_in_usd": "true"},
                )
                attrs = ((data or {}).get("data") or {}).get("attributes") if isinstance(data, dict) else None
                return attrs if isinstance(attrs, dict) else None

            attrs = await cached(f"cg:otp:{network}:{','.join(chunk)}", 60, fetch) or {}
            prices = attrs.get("token_prices") or {}
            chg = attrs.get("h24_price_change_percentage") or {}
            vol = attrs.get("h24_volume_usd") or {}
            res = attrs.get("total_reserve_in_usd") or {}
            for mint in chunk:
                p = _f(prices.get(mint))
                if p is None or p <= 0:
                    continue
                out[mint] = {"price": p, "change_24h_pct": _f(chg.get(mint)), "volume_24h_usd": _f(vol.get(mint)),
                             "liquidity_usd": _f(res.get(mint))}
        return out

    # ------------------------------------------------------------ depth
    async def token_depth(self, mint: str, network: str = SOLANA) -> TokenDepth | None:
        """The token's on-chain market and the pools you can exit it into (cached 5 min); None without a key."""
        if not self.keyed:
            return None

        async def token() -> dict | None:
            data = await self.get(f"/onchain/networks/{network}/tokens/{mint}")
            return data if isinstance(data, dict) and isinstance(data.get("data"), dict) else None

        async def pools() -> dict | None:  # by 24h volume: where the token actually trades
            data = await self.get(f"/onchain/networks/{network}/tokens/{mint}/pools",
                                  {"sort": "h24_volume_usd_desc"})
            return data if isinstance(data, dict) and isinstance(data.get("data"), list) else None

        tok, pls = await asyncio.gather(cached(f"cg:tok:{network}:{mint}", 300, token),
                                        cached(f"cg:pools:{network}:{mint}", 300, pools))
        return parse_depth(tok, pls) if tok else None

    async def depths(self, mints: list[str]) -> dict[str, TokenDepth]:
        res = await asyncio.gather(*(self.token_depth(m) for m in dict.fromkeys(mints)))
        return {d.mint: d for d in res if d is not None}

    # ------------------------------------------------------------ history
    async def market_chart(self, coin_id: str, days: str) -> Series:
        data = await self.get(f"/coins/{coin_id}/market_chart", {"vs_currency": "usd", "days": days})
        return _chart(data)

    async def contract_chart(self, address: str, days: str, platform: str = SOLANA) -> Series:
        data = await self.get(f"/coins/{platform}/contract/{address}/market_chart",
                              {"vs_currency": "usd", "days": days})
        return _chart(data)

    async def pool_ohlcv(self, pool: str, timeframe: str, aggregate: int, limit: int,
                         network: str = SOLANA) -> Series:
        """Close prices of a pool's OHLCV candles in USD (the pool's base token)."""
        if not self.keyed:
            return []
        data = await self.get(f"/onchain/networks/{network}/pools/{pool}/ohlcv/{timeframe}",
                              {"aggregate": aggregate, "limit": limit, "currency": "usd"})
        rows = (((data or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") if isinstance(
            data, dict) else None
        pts = [(int(r[0]), float(r[4])) for r in rows or [] if isinstance(r, list) and len(r) >= 5 and r[4]]
        return sorted(pts)

    async def token_history(self, mint: str, days: str) -> Series:
        """Any Solana token's USD price history: CoinGecko's coin chart by contract, else its deepest pool's
        candles (long-tail tokens CoinGecko tracks on chain but does not list as coins)."""
        pts = await self.contract_chart(mint, days)
        if pts:
            return pts
        depth = await self.token_depth(mint)
        if depth is None or not depth.pools:
            return []
        pool = max(depth.pools, key=lambda p: p.reserve_usd)
        tf, agg, limit = _ohlcv_spec(days)
        series = await self.pool_ohlcv(pool.address, tf, agg, limit)
        if series and pool.price_usd and depth.price_usd and abs(pool.price_usd / depth.price_usd - 1) > 0.5:
            return []  # the pool quotes the other side of the pair: not this token's price
        return series


def _chart(data: Any) -> Series:
    if not isinstance(data, dict):
        return []
    return [(int(t // 1000), float(p)) for t, p in data.get("prices") or [] if p]


def _ohlcv_spec(days: str) -> tuple[str, int, int]:
    """CoinGecko pool OHLCV (timeframe, aggregate, limit) covering `days` (market_chart's days argument)."""
    d = 365 if days == "max" else max(1, int(float(days)))
    if d <= 1:
        return "minute", 15, 96
    if d <= 7:
        return "hour", 1, 24 * d
    if d <= 31:
        return "hour", 4, 6 * d
    return "day", 1, min(d, 1000)


# What a position can be sold into on Solana: USDC, USDT, SOL and the large dollar stablecoins.
EXIT_ASSETS = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "So11111111111111111111111111111111111111112",  # SOL
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo",  # PYUSD
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA",  # USDS
}
MIN_POOL_USD = 1_000.0
MIN_TURNOVER = 0.02  # 24h volume / reserve: pools whose reported reserve no trading backs up are not depth


def _rel_id(node: dict, rel: str) -> str:
    rid = (((node.get("relationships") or {}).get(rel) or {}).get("data") or {}).get("id") or ""
    return str(rid).split("_", 1)[-1]


def exit_pool(mint: str, base: str, quote: str, reserve_usd: float, volume_usd: float) -> bool:
    """A pool that pairs the token with an exit asset, holds real money and trades (fake reserves do not)."""
    if mint not in (base, quote):
        return False
    other = quote if base == mint else base
    return (other in EXIT_ASSETS and other != mint and reserve_usd >= MIN_POOL_USD
            and volume_usd >= MIN_TURNOVER * reserve_usd)


def parse_depth(token: dict, pools: dict | None = None) -> TokenDepth | None:
    """CoinGecko `/onchain/networks/solana/tokens/{mint}` (+ its `/pools` by 24h volume, or `include=top_pools`)
    -> TokenDepth. Liquidity and volume count only exit pools (see exit_pool)."""
    node = token.get("data") or {}
    a = node.get("attributes") or {}
    mint = a.get("address") or str(node.get("id", "")).split("_", 1)[-1]
    if not mint:
        return None
    rows = (pools or {}).get("data") if pools else None
    if not isinstance(rows, list):
        rows = [x for x in token.get("included") or [] if x.get("type") == "pool"]
    out: list[Pool] = []
    for inc in rows:
        pa = inc.get("attributes") or {}
        base, quote = _rel_id(inc, "base_token"), _rel_id(inc, "quote_token")
        reserve = _f(pa.get("reserve_in_usd")) or 0.0
        volume = _f((pa.get("volume_usd") or {}).get("h24")) or 0.0
        if not exit_pool(mint, base, quote, reserve, volume):
            continue
        price = _f(pa.get("base_token_price_usd")) if base == mint else _f(pa.get("quote_token_price_usd"))
        out.append(Pool(address=pa.get("address") or str(inc.get("id", "")).split("_", 1)[-1],
                        name=pa.get("name") or "", dex=_rel_id(inc, "dex"), reserve_usd=reserve,
                        volume_24h_usd=volume, price_usd=price))
    out.sort(key=lambda p: -p.reserve_usd)
    return TokenDepth(
        mint=mint,
        symbol=a.get("symbol") or "",
        name=a.get("name") or "",
        price_usd=_f(a.get("price_usd")),
        liquidity_usd=sum(p.reserve_usd for p in out),
        volume_24h_usd=sum(p.volume_24h_usd for p in out),
        coin_id=a.get("coingecko_coin_id"),
        market_cap_usd=_f(a.get("market_cap_usd")),
        pools=tuple(out),
    )


_api: CoinGeckoApi | None = None


def get_coingecko(settings: Any | None = None) -> CoinGeckoApi:
    """The process-wide client (built from settings on first use)."""
    global _api
    if _api is None:
        if settings is None:
            from app.core.config import get_settings

            settings = get_settings()
        _api = CoinGeckoApi(getattr(settings, "coingecko_api_key", None), getattr(settings, "coingecko_tier", "pro"),
                            timeout=getattr(settings, "http_timeout_seconds", 12.0))
    return _api


def set_coingecko(api: CoinGeckoApi | None) -> None:
    """Tests: swap the process-wide client."""
    global _api
    _api = api


# ---------------------------------------------------------------- price providers (PriceBook schemes)
class CoinGeckoPrices:
    """cg:<coin id> quotes (/simple/price), cached per id; misses are batched."""

    scheme = "cg"

    def __init__(self, http: httpx.AsyncClient | None = None, ttl: int = 60, api: CoinGeckoApi | None = None) -> None:
        self._api = api
        self._ttl = ttl
        self._lock = asyncio.Lock()

    @property
    def api(self) -> CoinGeckoApi:
        return self._api or get_coingecko()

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
            async with self._lock:  # one in-flight batch at a time
                fresh = await self.api.simple_price(missing)
            for cid, row in fresh.items():
                rows[cid] = row
                await cache.set(f"cg:p:{cid}", row, self._ttl)
        return {
            cid: Quote(price_usd=float(row["usd"]), change_24h_pct=row.get("usd_24h_change"))
            for cid, row in rows.items()
        }


class SolanaTokenPrices:
    """jup:<mint> quotes, CoinGecko first:
        well-known mints (SOL, JUP, BONK...)  CoinGecko's aggregated coin price (/simple/price)
        any other mint (xStocks, long tail)   CoinGecko's on-chain price from the token's pools
        the rest / no key                     Jupiter Price
    (A single pool's on-chain price can sit a few tenths of a percent off for majors such as wrapped SOL.)"""

    scheme = "jup"

    def __init__(self, jupiter: Any, api: CoinGeckoApi | None = None) -> None:
        self._jup = jupiter
        self._api = api
        self._coins = CoinGeckoPrices(api=api)

    @property
    def api(self) -> CoinGeckoApi:
        return self._api or get_coingecko()

    @staticmethod
    def coin_ids(mints: list[str]) -> dict[str, str]:
        """mint -> CoinGecko coin id for the catalog's well-known Solana mints."""
        from app.providers.prices.catalog import KNOWN, KNOWN_MINTS

        out = {}
        for m in mints:
            row = KNOWN.get(KNOWN_MINTS.get(m, ""))
            if row and row[2].startswith("cg:"):
                out[m] = row[2][3:]
        return out

    async def token_meta(self, mints: list[str]) -> dict[str, Any]:
        """Token metadata (verification, issuer, icon) stays Jupiter's: the wallet sync's spam and xStock checks."""
        return await self._jup.token_meta(mints)

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        out: dict[str, Quote] = {}
        coins = self.coin_ids(ids)
        try:
            if coins:
                got = await self._coins.quotes(list(set(coins.values())))
                out.update({m: got[c] for m, c in coins.items() if c in got})
            rows = await self.api.token_prices([m for m in ids if m not in out])
        except Exception:  # noqa: BLE001 - never let one source break pricing
            log.info("coingecko prices failed", exc_info=True)
            rows = {}
        for mint, row in rows.items():
            out[mint] = Quote(price_usd=float(row["price"]), change_24h_pct=row.get("change_24h_pct"))
        rest = [m for m in ids if m not in out]
        if rest:
            out.update(await self._jup.quotes(rest))
        return out


class CoinGeckoTokenPrices:
    """cgt:<chain>:<contract> quotes: any token on a CoinGecko-covered chain, priced from its on-chain pools
    (EVM wallet tokens outside the catalog). Without a key nothing is returned and the stored price stands."""

    scheme = "cgt"

    def __init__(self, api: CoinGeckoApi | None = None) -> None:
        self._api = api

    @property
    def api(self) -> CoinGeckoApi:
        return self._api or get_coingecko()

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        by_chain: dict[str, list[str]] = {}
        for ident in ids:
            chain, _, addr = ident.partition(":")
            if chain in ONCHAIN_NETWORKS and addr:
                by_chain.setdefault(chain, []).append(addr)
        out: dict[str, Quote] = {}
        for chain, addrs in by_chain.items():
            try:
                rows = await self.api.token_prices(addrs, ONCHAIN_NETWORKS[chain])
            except Exception:  # noqa: BLE001
                log.info("coingecko token prices on %s failed", chain, exc_info=True)
                continue
            lower = {k.lower(): v for k, v in rows.items()}
            for addr in addrs:
                row = rows.get(addr) or lower.get(addr.lower())
                if row:
                    out[f"{chain}:{addr}"] = Quote(price_usd=float(row["price"]), change_24h_pct=row.get("change_24h_pct"))
        return out
