"""Portfolio value history: today's quantities applied backward to each holding's historical prices.

Series per price key (shared across sessions, cached with stale-while-revalidate):
    yahoo:<sym>   Yahoo chart API (period1/period2 + interval)
    cg:<id>       CoinGecko market_chart, falling back to Yahoo's <SYM>-USD pair when CoinGecko throttles
    jup:<mint>    known mints via their CoinGecko id
    mkt:<id>:<i>  the market's own price history (outcome share = p or 1 - p)
    usd:*, stablecoins, unpriced   flat
Each holding's path is scaled so its last point is today's value (handles FX, pence quotes and the live reprice),
then summed on a regular grid. The demo portfolio's series are warmed at startup and kept warm.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass

import httpx
import numpy as np

from app.core.cache import get_cache
from app.core.http import get_client
from app.domain.models import Holding, PortfolioPoint
from app.providers.prices.base import BROWSER_UA, split_key
from app.providers.prices.catalog import KNOWN, KNOWN_MINTS

log = logging.getLogger(__name__)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
CG_CHART = "https://api.coingecko.com/api/v3/coins/{id}/market_chart"
CG_GAP_S = 1.5
CG_BACKOFF_S = 120.0
PAD_S = 4 * 86400  # fetch a few days before the window so weekends/holidays still have a starting price
FLAT_CLASSES = {"cash", "stablecoin"}
WARM_EVERY_S = 300.0
# Yahoo tickers for coins whose symbol-USD pair is ambiguous on Yahoo
YAHOO_CRYPTO = {"jupiter-exchange-solana": "JUP29210-USD", "pyth-network": "PYTH-USD", "bonk": "BONK-USD"}


@dataclass(frozen=True)
class RangeSpec:
    seconds: int
    step: int  # grid spacing of the output
    yahoo_interval: str
    cg_days: str
    market_interval: str
    fresh: int  # serve cached series this long before refreshing in the background


RANGES: dict[str, RangeSpec] = {
    "1D": RangeSpec(86400, 300, "5m", "1", "1d", 300),
    "1W": RangeSpec(7 * 86400, 3600, "1h", "7", "1w", 1800),
    "1M": RangeSpec(30 * 86400, 4 * 3600, "1h", "30", "1m", 3600),
    "1Y": RangeSpec(365 * 86400, 86400, "1d", "365", "max", 6 * 3600),
}

Series = list[tuple[int, float]]


def combine(values: list[tuple[float, Series]], start: int, end: int, step: int) -> list[PortfolioPoint]:
    """Sum of value paths on a regular grid [start, end] (end always included).

    values: (today's value, price series). A path is value * p(t) / p(last), p(t) = last price at or before t
    (the first price before the series starts); an empty series is flat at today's value."""
    grid = np.arange(start, end, step, dtype=np.int64)
    grid = np.append(grid, end) if not grid.size or grid[-1] != end else grid
    total = np.zeros(grid.size, dtype=np.float64)
    for value, series in values:
        if not series or value == 0:
            total += value
            continue
        ts = np.fromiter((t for t, _ in series), dtype=np.int64, count=len(series))
        ps = np.fromiter((p for _, p in series), dtype=np.float64, count=len(series))
        order = np.argsort(ts, kind="stable")
        ts, ps = ts[order], ps[order]
        last = ps[-1]
        if last <= 0:
            total += value
            continue
        idx = np.clip(np.searchsorted(ts, grid, side="right") - 1, 0, ts.size - 1)
        total += value * ps[idx] / last
    return [PortfolioPoint(t=int(t), value_usd=round(float(v), 2)) for t, v in zip(grid, total)]


class PortfolioHistoryImpl:
    def __init__(self, container) -> None:
        self.c = container
        self._timeout = container.settings.http_timeout_seconds
        self._locks: dict[str, asyncio.Lock] = {}
        self._refreshing: set[str] = set()
        self._cg_lock = asyncio.Lock()
        self._cg_last = 0.0
        self._cg_down_until = 0.0
        self._bg: set[asyncio.Task] = set()
        self._warm: asyncio.Task | None = None

    @property
    def _http(self) -> httpx.AsyncClient:
        return get_client("history", timeout=self._timeout)

    # ------------------------------------------------------------ public
    async def history(self, session: str, range_: str = "1M") -> list[PortfolioPoint]:
        spec = RANGES.get(range_.upper(), RANGES["1M"])
        portfolio = await self.c.portfolio.get_portfolio(session)
        keys = await self._price_keys(session)
        return await self.for_holdings(portfolio.holdings, keys, spec)

    async def for_holdings(self, holdings: list[Holding], keys: dict[str, str | None], spec: RangeSpec,
                           now: int | None = None) -> list[PortfolioPoint]:
        now = now or int(time.time())
        series = await asyncio.gather(*(self._series_for(h.asset_class, keys.get(h.id), spec) for h in holdings))
        return combine([(h.value_usd, s) for h, s in zip(holdings, series)], now - spec.seconds, now, spec.step)

    def start_warmup(self, session: str | None = None) -> asyncio.Task:
        """Background loop keeping every range of the demo's series warm: the static demo positions from the
        start, plus whatever `session` (the risk warm-up's demo session, with its live prediction picks) holds."""
        if self._warm is None or self._warm.done():
            self._warm = asyncio.create_task(self._warm_loop(session))
        return self._warm

    # ------------------------------------------------------------ warm-up
    async def _warm_targets(self, session: str | None) -> set[tuple[str, str]]:
        from app.providers.portfolio.demo import demo_accounts

        targets = {(p.asset_class or "other", p.price_key) for a in demo_accounts() for p in a.positions
                   if p.price_key}
        if session:
            with contextlib.suppress(Exception):
                portfolio = await self.c.portfolio.get_portfolio(session)
                keys = await self._price_keys(session)
                targets |= {(h.asset_class, keys[h.id]) for h in portfolio.holdings if keys.get(h.id)}
        return targets

    async def _warm_loop(self, session: str | None) -> None:
        while True:
            t0 = time.monotonic()
            try:
                targets = await self._warm_targets(session)
                for spec in RANGES.values():
                    await asyncio.gather(*(self._series_for(cls, key, spec) for cls, key in targets))
                log.info("portfolio history warm: %s series x %s ranges in %.1fs", len(targets), len(RANGES),
                         time.monotonic() - t0)
            except Exception:
                log.exception("portfolio history warm-up failed")
            await asyncio.sleep(WARM_EVERY_S)

    async def _price_keys(self, session: str) -> dict[str, str | None]:
        get = getattr(self.c.portfolio, "price_keys", None)
        return await get(session) if get else {}

    # ------------------------------------------------------------ series routing
    async def _series_for(self, asset_class: str, price_key: str | None, spec: RangeSpec) -> Series:
        if asset_class in FLAT_CLASSES or not price_key:
            return []
        scheme, _ = split_key(price_key)
        if scheme == "usd" or (asset_class == "prediction" and scheme != "mkt"):
            return []
        try:
            return await self._series(price_key, spec)
        except Exception:  # one missing series must not break the chart: that holding is drawn flat
            log.info("history series %s failed", price_key, exc_info=True)
            return []

    async def _series(self, price_key: str, spec: RangeSpec) -> Series:
        """Cached series with stale-while-revalidate; misses fetch once per key (per-key lock)."""
        ck = f"phist:{spec.market_interval}:{price_key}"
        hit = await get_cache().get(ck)
        if isinstance(hit, dict):
            if time.time() - hit.get("at", 0) > spec.fresh and ck not in self._refreshing:
                self._refreshing.add(ck)
                self._spawn(self._fetch_store(ck, price_key, spec))
            return [(int(t), float(p)) for t, p in hit.get("pts") or []]
        return await self._fetch_store(ck, price_key, spec)

    async def _fetch_store(self, ck: str, price_key: str, spec: RangeSpec) -> Series:
        try:
            async with self._locks.setdefault(ck, asyncio.Lock()):
                hit = await get_cache().get(ck)
                if isinstance(hit, dict) and time.time() - hit.get("at", 0) <= spec.fresh:
                    return [(int(t), float(p)) for t, p in hit.get("pts") or []]
                pts = await self._fetch(price_key, spec)
                ttl = spec.fresh * 6 if pts else 120  # an empty answer is retried after two minutes
                await get_cache().set(ck, {"at": time.time(), "pts": pts}, ttl)
                return pts
        finally:
            self._refreshing.discard(ck)

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def _fetch(self, price_key: str, spec: RangeSpec) -> Series:
        scheme, ident = split_key(price_key)
        if scheme == "yahoo":
            return await self._yahoo(ident, spec)
        if scheme == "jup":
            sym = KNOWN_MINTS.get(ident)
            row = KNOWN.get(sym or "")
            if not row or not row[2].startswith("cg:"):
                return []
            scheme, ident = split_key(row[2])
        if scheme == "cg":
            pts = await self._coingecko(ident, spec)
            if pts:
                return pts
            ticker = YAHOO_CRYPTO.get(ident) or self._yahoo_pair(ident)
            return await self._yahoo(ticker, spec) if ticker else []
        if scheme == "mkt":
            return await self._market(ident, spec)
        return []

    @staticmethod
    def _yahoo_pair(cg_id: str) -> str | None:
        for sym, (_, cls, key, _) in KNOWN.items():
            if key == f"cg:{cg_id}" and cls == "crypto":
                return f"{sym}-USD"
        return None

    # ------------------------------------------------------------ sources
    async def _yahoo(self, symbol: str, spec: RangeSpec) -> Series:
        end = int(time.time())
        r = await self._http.get(
            YAHOO_CHART.format(symbol=symbol),
            params={"period1": end - spec.seconds - PAD_S, "period2": end, "interval": spec.yahoo_interval},
            headers={"User-Agent": BROWSER_UA},
        )
        r.raise_for_status()
        res = ((r.json().get("chart") or {}).get("result") or [None])[0] or {}
        ts = res.get("timestamp") or []
        closes = (((res.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
        return [(int(t), float(c)) for t, c in zip(ts, closes) if t is not None and c]

    async def _coingecko(self, cg_id: str, spec: RangeSpec) -> Series:
        if time.monotonic() < self._cg_down_until:
            return []
        async with self._cg_lock:  # keyless CoinGecko throttles hard: one call at a time with a gap
            wait = CG_GAP_S - (time.monotonic() - self._cg_last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                r = await self._http.get(CG_CHART.format(id=cg_id), params={"vs_currency": "usd", "days": spec.cg_days})
            finally:
                self._cg_last = time.monotonic()
        if r.status_code == 429:
            self._cg_down_until = time.monotonic() + CG_BACKOFF_S
            log.info("coingecko market_chart rate-limited; using Yahoo for %ss", CG_BACKOFF_S)
            return []
        if r.status_code != 200:
            return []
        return [(int(t // 1000), float(p)) for t, p in r.json().get("prices") or [] if p]

    async def _market(self, ident: str, spec: RangeSpec) -> Series:
        market_id, _, idx = ident.rpartition(":")
        index = getattr(self.c, "market_index", None)
        if index is None or not market_id.startswith(("polymarket:", "kalshi:", "world:")):
            return []
        pts = await index.history(market_id, spec.market_interval)
        flip = idx not in ("", "0")
        return [(p.t, (1.0 - p.p) if flip else p.p) for p in pts]

    async def aclose(self) -> None:
        for task in list(self._bg):
            task.cancel()
        if self._warm is not None:
            self._warm.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._warm
        await self._http.aclose()
