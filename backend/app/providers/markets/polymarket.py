"""Polymarket: Gamma events (sorted by 24h volume) -> Market; CLOB midpoint/spread; Data API prices-history.

Also marks markets that Jupiter Prediction can trade on Solana (Jupiter's marketId is "POLY-<gamma market id>").
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime

import httpx

from app.domain.models import Market, Outcome, PricePoint, SolanaMarketInfo
from app.providers.markets.base import (
    adjust_probability,
    clean_mid,
    confidence,
    days_until,
    fnum,
    parse_dt,
    pick_category,
)

log = logging.getLogger(__name__)


def _demojibake(text: str | None) -> str:
    """Repair UTF-8 text that upstream decoded as cp1252 (e.g. "â†’" -> "→")."""
    if not text or text.isascii():
        return text or ""
    try:
        fixed = text.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    return fixed

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
# CLOB /prices-history was retired (it now answers {"error": "CLOB price history has been retired"}); this replaces it.
PRICES_HISTORY = "https://data-api.polymarket.com/v2/prices-history"
JUP_PREDICTION = "https://api.jup.ag/prediction/v1"
PAGE = 100
MAX_PER_EVENT = 12
# our interval -> (Data API interval, bucket minutes)
INTERVALS = {
    "1h": ("1h", 1),
    "6h": ("6h", 5),
    "1d": ("1d", 15),
    "1w": ("1w", 60),
    "1m": ("1m", 240),
    "max": ("max", 1440),
    "all": ("max", 1440),
}


def _json_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.startswith("["):
        try:
            out = json.loads(v)
            return out if isinstance(out, list) else []
        except ValueError:
            return []
    return []


class PolymarketProvider:
    venue = "polymarket"

    def __init__(self, http: httpx.AsyncClient, max_pages: int = 21) -> None:  # Gamma rejects offset >= 2100 (422)
        self._http = http
        self._max_pages = max_pages
        self._tokens: dict[str, str] = {}  # gamma market id -> YES token id

    async def _get(self, url: str, params: dict | None = None):
        r = await self._http.get(url, params=params)
        r.raise_for_status()
        return r.json()

    async def _events_page(self, offset: int) -> list[dict]:
        params = {
            "active": "true",
            "closed": "false",
            "archived": "false",
            "order": "volume24hr",
            "ascending": "false",
            "limit": PAGE,
            "offset": offset,
        }
        try:
            data = await self._get(f"{GAMMA}/events", params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 422:  # past Gamma's deepest offset: the listing simply ends here
                log.info("polymarket events offset=%s is past the listing's end", offset)
            else:
                log.warning("polymarket events offset=%s failed: %s", offset, exc)
            return []
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("polymarket events offset=%s failed: %s", offset, exc)
            return []
        return data if isinstance(data, list) else []

    async def fetch_markets(self, limit: int) -> list[Market]:
        pages = max(1, min(self._max_pages, limit // 120 + 2))
        results = await asyncio.gather(*(self._events_page(i * PAGE) for i in range(pages)))
        out: list[Market] = []
        seen: set[str] = set()
        now = datetime.now(UTC)
        for events in results:
            for ev in events:
                for m in self._event_markets(ev, now):
                    if m.id not in seen:
                        seen.add(m.id)
                        out.append(m)
        out.sort(key=lambda m: m.volume_24h_usd, reverse=True)
        return out[:limit]

    async def fetch_one(self, native_id: str) -> Market | None:
        """One market by Gamma id, built like an indexed one (its event's tags, category, siblings), for markets
        outside the top-volume pages the index loads. None when unknown, closed or not tradable on the order book."""
        try:
            rows = await self._get(f"{GAMMA}/markets", {"id": native_id})
            m = rows[0] if isinstance(rows, list) and rows else None
            if not m or str(m.get("id")) != str(native_id):
                return None
            ev_id = ((m.get("events") or [{}])[0] or {}).get("id")
            ev = await self._get(f"{GAMMA}/events/{ev_id}") if ev_id is not None else {}
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log.info("polymarket market %s lookup failed: %s", native_id, exc)
            return None
        ev = ev if isinstance(ev, dict) else {}
        if not m.get("active") or m.get("closed"):
            return None
        full = next((x for x in ev.get("markets") or [] if str(x.get("id")) == str(native_id)), m)
        tags = [t.get("label") or t.get("slug") for t in ev.get("tags") or [] if isinstance(t, dict)]
        slugs = [t.get("slug") for t in ev.get("tags") or [] if isinstance(t, dict)]
        category = pick_category([*(s or "" for s in slugs), *(t or "" for t in tags)]) or "other"
        try:
            return self._to_market({**m, **full}, ev or (m.get("events") or [{}])[0], tags, category,
                                   len(ev.get("markets") or []) > 1, datetime.now(UTC))
        except Exception:
            log.info("polymarket market %s malformed", native_id, exc_info=True)
            return None

    def _event_markets(self, ev: dict, now: datetime) -> list[Market]:
        raw = [
            m
            for m in ev.get("markets") or []
            if m.get("active")
            and not m.get("closed")
            and m.get("enableOrderBook", True)
            and _json_list(m.get("clobTokenIds") or m.get("positionIds"))
        ]
        raw.sort(key=lambda m: fnum(m.get("volume24hr")) or 0.0, reverse=True)
        tags = [t.get("label") or t.get("slug") for t in ev.get("tags") or [] if isinstance(t, dict)]
        slugs = [t.get("slug") for t in ev.get("tags") or [] if isinstance(t, dict)]
        category = pick_category([*(s or "" for s in slugs), *(t or "" for t in tags)]) or "other"
        multi = len(ev.get("markets") or []) > 1
        out = []
        for m in raw[:MAX_PER_EVENT]:
            try:
                out.append(self._to_market(m, ev, tags, category, multi, now))
            except Exception:  # skip malformed rows, keep the rest
                log.debug("skip polymarket market %s", m.get("id"), exc_info=True)
        return out

    def _to_market(self, m: dict, ev: dict, tags: list, category: str | None, multi: bool, now: datetime) -> Market:
        mid_id = str(m["id"])
        tokens = _json_list(m.get("clobTokenIds")) or _json_list(m.get("positionIds"))
        if tokens:
            self._tokens[mid_id] = str(tokens[0])
        names = _json_list(m.get("outcomes")) or ["Yes", "No"]
        prices = [fnum(x, None) for x in _json_list(m.get("outcomePrices"))]
        bid, ask = fnum(m.get("bestBid"), None), fnum(m.get("bestAsk"), None)
        p, spread = clean_mid(bid, ask, fnum(m.get("lastTradePrice"), None), prices[0] if prices else None)
        if m.get("spread") is not None and spread is None:
            spread = fnum(m.get("spread"), None)
        end = parse_dt(m.get("endDate") or ev.get("endDate"))
        days = days_until(end, now)
        vol_1w = fnum(m.get("volume1wk")) or 0.0
        event_slug = ev.get("slug") or m.get("slug")
        url = f"https://polymarket.com/event/{event_slug}"
        if multi and m.get("slug"):
            url += f"/{m['slug']}"
        tag_list = [_demojibake(t).lower() for t in tags if t]
        if m.get("groupItemTitle"):
            tag_list.append(_demojibake(str(m["groupItemTitle"])).lower())
        desc = m.get("description") or ev.get("description") or ""
        day_change = fnum(m.get("oneDayPriceChange"), None)
        return Market(
            id=f"polymarket:{mid_id}",
            venue="polymarket",
            question=_demojibake(m.get("question") or ev.get("title") or ""),
            url=url,
            image=m.get("image") or ev.get("image") or m.get("icon"),
            category=category,
            tags=list(dict.fromkeys(tag_list))[:12],
            description=(f"{ev.get('title', '')}. {desc}" if multi else desc)[:1500],
            prob_yes=round(p, 4),
            prob_adj=round(adjust_probability(p, days, category, spread), 4),
            confidence=confidence(vol_1w, spread, days),
            volume_usd=fnum(m.get("volumeNum")) or fnum(m.get("volume")) or 0.0,
            volume_24h_usd=fnum(m.get("volume24hr")) or 0.0,
            liquidity_usd=fnum(m.get("liquidityNum")) or fnum(m.get("liquidity")) or 0.0,
            spread=round(spread, 4) if spread is not None else None,
            end_date=end,
            outcomes=[
                Outcome(name=str(n), price=round(pr if pr is not None else (p if i == 0 else 1 - p), 4))
                for i, (n, pr) in enumerate(zip(names, prices or [p, 1 - p]))
            ],
            solana=SolanaMarketInfo(tradable=False),
            updated_at=now,
            change_24h=round(day_change * 100, 2) if day_change is not None else None,
            start_date=parse_dt(m.get("startDate") or m.get("createdAt") or ev.get("startDate")),
            event_id=f"polymarket:{ev['id']}" if ev.get("id") is not None else None,
            event_title=ev.get("title") or None,
            outcome_label=str(m["groupItemTitle"]) if m.get("groupItemTitle") else None,
            mutually_exclusive=bool(multi and (ev.get("negRisk") or m.get("negRisk"))),
        )

    async def _yes_token(self, native_id: str) -> str | None:
        tok = self._tokens.get(native_id)
        if tok:
            return tok
        try:
            m = await self._get(f"{GAMMA}/markets/{native_id}")
        except (httpx.HTTPError, ValueError):
            return None
        tokens = _json_list(m.get("clobTokenIds")) or _json_list(m.get("positionIds"))
        if tokens:
            self._tokens[native_id] = str(tokens[0])
            return str(tokens[0])
        return None

    async def history(self, native_id: str, interval: str = "1w") -> list[PricePoint]:
        tok = await self._yes_token(native_id)
        if not tok:
            return []
        iv, fid = INTERVALS.get(interval, INTERVALS["1w"])
        data = await self._get(PRICES_HISTORY, {"token_id": tok, "interval": iv, "bucket_seconds": fid * 60})
        by_t: dict[int, float] = {}
        for h in (data or {}).get("data") or []:
            t, p = h.get("timestamp"), h.get("price")
            if t is not None and p is not None:
                by_t[int(t)] = float(p)
        return [PricePoint(t=t, p=p) for t, p in sorted(by_t.items())]

    async def quote(self, market: Market) -> Market | None:
        native = market.id.split(":", 1)[1]
        tok = await self._yes_token(native)
        if not tok:
            return None
        mid, spr = await asyncio.gather(
            self._get(f"{CLOB}/midpoint", {"token_id": tok}),
            self._get(f"{CLOB}/spread", {"token_id": tok}),
            return_exceptions=True,
        )
        if isinstance(mid, BaseException) or fnum((mid or {}).get("mid"), None) is None:
            return None
        p = float(mid["mid"])
        spread = None if isinstance(spr, BaseException) else fnum((spr or {}).get("spread"), None)
        if spread is not None and spread > 0.10:
            return None  # wide book: keep the indexed (last-trade based) price
        days = days_until(market.end_date)
        change = (
            round(market.change_24h + (p - market.prob_yes) * 100, 2) if market.change_24h is not None else None
        )
        return market.model_copy(
            update={
                "prob_yes": round(p, 4),
                "prob_adj": round(adjust_probability(p, days, market.category, spread), 4),
                "change_24h": change,
                "spread": spread if spread is not None else market.spread,
                "outcomes": [
                    Outcome(name=o.name, price=round(p if i == 0 else 1 - p, 4)) for i, o in enumerate(market.outcomes)
                ]
                if len(market.outcomes) == 2
                else market.outcomes,
                "updated_at": datetime.now(UTC),
            }
        )


class JupiterThrottle:
    """Keyless Jupiter Prediction allows ~0.5 req/s per IP: one process-wide queue with a minimum gap."""

    def __init__(self, gap: float) -> None:
        self.gap = gap
        self._lock: asyncio.Lock | None = None
        self._last = 0.0

    async def __aenter__(self):
        # spaces request *starts* only: a slow response (an index page can take 40 s) must not hold up quotes and orders
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            wait = self.gap - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()

    async def __aexit__(self, *exc):
        return None


jupiter_throttle = JupiterThrottle(2.05)
JUP_IDS_CACHE_KEY = "markets:jupiter:tradable:v2"


class JupiterTradableIndex:
    """Polymarket market ids that Jupiter Prediction lists as open.

    Built from the event listing (100 events per page, throttled through the shared 0.5 rps queue, cached 30 min in
    the app cache so restarts reuse it). The listing is ordered by Jupiter, not by our relevance, so it is partial:
    point lookups (hedge quotes) write their verdict back via mark(), and ids/closed tell the index both answers.
    """

    def __init__(self, http: httpx.AsyncClient, pages: int = 8, ttl: float = 1800.0) -> None:
        self._http = http
        self._pages = pages
        self._ttl = ttl
        self._ids: set[str] = set()
        self._closed: set[str] = set()
        self._complete = False
        self._at = 0.0
        self._lock: asyncio.Lock | None = None

    @property
    def ids(self) -> set[str]:
        return self._ids

    @property
    def complete(self) -> bool:
        """True when the listing was read to the end (absence then means "not on Jupiter")."""
        return self._complete

    def known(self, native_id: str) -> bool | None:
        if native_id in self._ids:
            return True
        if native_id in self._closed or self._complete:
            return False
        return None

    async def lookup(self, native_id: str) -> bool | None:
        """Point check of one market on Jupiter (the listing is partial); records the verdict. None if unreachable."""
        known = self.known(native_id)
        if known is not None:
            return known
        try:
            async with jupiter_throttle:
                r = await self._http.get(f"{JUP_PREDICTION}/markets/POLY-{native_id}", timeout=10.0)
            if r.status_code == 404:
                self.mark(native_id, False)
                return False
            r.raise_for_status()
            open_ = (r.json() or {}).get("status") in (None, "open")
        except (httpx.HTTPError, ValueError):
            return None
        self.mark(native_id, open_)
        return open_

    def mark(self, native_id: str, open_: bool) -> None:
        if open_:
            self._ids.add(native_id)
            self._closed.discard(native_id)
        else:
            self._ids.discard(native_id)
            self._closed.add(native_id)

    async def _load_cached(self) -> bool:
        try:
            from app.core.cache import get_cache

            hit = await get_cache().get(JUP_IDS_CACHE_KEY)
        except Exception:  # noqa: BLE001 - cache not initialised (tests) or unavailable
            return False
        if isinstance(hit, dict) and hit.get("ids"):
            self._ids |= set(hit["ids"])
            self._complete = bool(hit.get("complete"))
            self._at = time.monotonic()
            return True
        return False

    async def _store_cached(self) -> None:
        try:
            from app.core.cache import get_cache

            await get_cache().set(JUP_IDS_CACHE_KEY, {"ids": sorted(self._ids), "complete": self._complete},
                                  ttl=self._ttl)
        except Exception:
            log.debug("could not cache jupiter ids", exc_info=True)

    async def refresh(self) -> set[str]:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._ids and time.monotonic() - self._at < self._ttl:
                return self._ids
            if not self._ids and await self._load_cached():
                return self._ids
            ids: set[str] = set()
            complete = False
            for page in range(self._pages):
                try:
                    async with jupiter_throttle:
                        r = await self._http.get(
                            f"{JUP_PREDICTION}/events",
                            params={"provider": "polymarket", "start": page * 100, "end": (page + 1) * 100},
                            timeout=40.0,
                        )
                    r.raise_for_status()
                    body = r.json()
                except (httpx.HTTPError, ValueError) as exc:
                    log.info("jupiter prediction page %s failed: %s", page, exc)
                    break
                for ev in body.get("data") or []:
                    for m in ev.get("markets") or []:
                        mid = str(m.get("marketId") or "")
                        if mid.startswith("POLY-") and m.get("status") in (None, "open"):
                            ids.add(mid[5:])
                if not (body.get("pagination") or {}).get("hasNext"):
                    complete = True
                    break
            if ids:
                # keep point-lookup verdicts: they are fresher than a partial listing
                self._ids = (ids | self._ids) - (self._closed - ids)
                self._complete, self._at = complete, time.monotonic()
                await self._store_cached()
            return self._ids
