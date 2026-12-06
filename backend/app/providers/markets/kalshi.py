"""Kalshi public market data (keyless; backend only: the API returns 403 when an Origin header is present).

Ingest = curated macro/crypto series (always present: Fed, CPI, GDP, recession, BTC/ETH/SOL yearly ranges, ...)
+ the first pages of open events. Sports and intraday (<2h) markets are skipped: they flood Kalshi and never move
a portfolio. Prices are decimal-dollar strings; volumes are contract counts ($1 notional each).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx

from app.domain.models import Market, Outcome, PricePoint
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

BASE = "https://api.elections.kalshi.com/trade-api/v2"
CURATED_SERIES = [
    "KXFED",
    "KXFEDDECISION",
    "KXRATECUTCOUNT",
    "KXCPI",
    "KXCPIYOY",
    "KXCPICORE",
    "KXGDP",
    "KXRECSSNBER",
    "KXPAYROLLS",
    "KXBTCMAXY",
    "KXBTCMINY",
    "KXETHMAXY",
    "KXSOLMAXY",
    "KXGOVTSHUTLENGTH",
    "KXIPO",
]
SKIP_CATEGORIES = {"Sports"}
MAX_PER_EVENT = 8
# our interval -> (lookback seconds or None for since-open, period minutes)
INTERVALS = {
    "1h": (3600, 1),
    "6h": (6 * 3600, 1),
    "1d": (86400, 60),
    "1w": (7 * 86400, 60),
    "1m": (30 * 86400, 1440),
    "max": (None, 1440),
    "all": (None, 1440),
}


_FED_HOLD = re.compile(r"\bHike rates by 0\s?bps\b", re.IGNORECASE)
_FED_MOVE = re.compile(r"\b(Hike|Cut) rates by (>?\d+)\s?bps\b", re.IGNORECASE)


def plain_title(title: str) -> str:
    """Kalshi's Fed-decision wording -> plain English ("Hike rates by 0bps" is a hold)."""
    title = _FED_HOLD.sub("hold rates", title)
    title = _FED_MOVE.sub(
        lambda m: f"{m.group(1).lower()} rates by {'more than ' + m.group(2)[1:] if m.group(2).startswith('>') else m.group(2)} bp",
        title,
    )
    return title.replace("Will the Federal Reserve ", "Will the Fed ").replace(" at their ", " at its ")


def day_change_pts(m: dict, p: float) -> float | None:
    """YES price change over 24h in percentage points, from Kalshi's previous_* (24h ago) fields. None when the
    market had no usable price a day ago (no trade and no tight book)."""
    prev_bid, prev_ask = fnum(m.get("previous_yes_bid_dollars"), None), fnum(m.get("previous_yes_ask_dollars"), None)
    prev_last = fnum(m.get("previous_price_dollars"), None)
    tight = prev_bid is not None and prev_ask is not None and 0 < prev_bid <= prev_ask < 1 and prev_ask - prev_bid <= 0.1
    if not tight and not (prev_last and prev_last > 0):
        return None
    prev, _ = clean_mid(prev_bid if tight else None, prev_ask if tight else None, prev_last)
    return round((p - prev) * 100, 2)


def _prior_week_volume(vol: float, v24: float, opened: datetime | None, now: datetime) -> float:
    """Kalshi has no 7d volume: take the larger of 7x the last day and the lifetime average week."""
    age_days = max((now - opened).total_seconds() / 86400.0, 7.0) if opened else 30.0
    return max(min(vol, 7 * v24), vol * 7.0 / age_days)


class KalshiProvider:
    venue = "kalshi"

    def __init__(self, http: httpx.AsyncClient, general_pages: int = 12, time_budget_s: float = 12.0) -> None:
        self._http = http
        self._pages = general_pages
        self._budget = time_budget_s
        self._series: dict[str, str] = {}  # market ticker -> series ticker
        self._open_ts: dict[str, int] = {}

    async def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(3):
            r = await self._http.get(BASE + path, params=params, headers={"Accept": "application/json"})
            if r.status_code == 429 and attempt < 2:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        return {}

    async def _series_events(self, series: str, sem: asyncio.Semaphore) -> list[dict]:
        async with sem:
            try:
                d = await self._get(
                    "/events", {"status": "open", "series_ticker": series, "with_nested_markets": "true", "limit": 50}
                )
            except (httpx.HTTPError, ValueError) as exc:
                log.info("kalshi series %s failed: %s", series, exc)
                return []
        return d.get("events") or []

    async def _general_events(self) -> list[dict]:
        out: list[dict] = []
        cursor = None
        start = time.monotonic()
        for _ in range(self._pages):
            params = {"status": "open", "with_nested_markets": "true", "limit": 200}
            if cursor:
                params["cursor"] = cursor
            try:
                d = await self._get("/events", params)
            except (httpx.HTTPError, ValueError) as exc:
                log.info("kalshi events page failed: %s", exc)
                break
            out.extend(d.get("events") or [])
            cursor = d.get("cursor")
            if not cursor or time.monotonic() - start > self._budget:
                break
        return out

    async def fetch_markets(self, limit: int) -> list[Market]:
        sem = asyncio.Semaphore(3)
        curated, general = await asyncio.gather(
            asyncio.gather(*(self._series_events(s, sem) for s in CURATED_SERIES)), self._general_events()
        )
        now = datetime.now(UTC)
        seen: set[str] = set()
        boosted: list[Market] = []
        rest: list[Market] = []
        for bucket, events in ((boosted, [e for evs in curated for e in evs]), (rest, general)):
            for ev in events:
                for m in self._event_markets(ev, now):
                    if m.id not in seen:
                        seen.add(m.id)
                        bucket.append(m)
        rest.sort(key=lambda m: (m.volume_24h_usd, m.liquidity_usd), reverse=True)
        boosted.sort(key=lambda m: (m.volume_24h_usd, m.liquidity_usd), reverse=True)
        return (boosted + rest)[:limit]

    async def fetch_one(self, ticker: str) -> Market | None:
        """One market by ticker, built like an indexed one (event, series, category), for markets outside the pages
        the index loads. None when unknown or no longer open."""
        try:
            m = (await self._get(f"/markets/{ticker}")).get("market") or {}
            ev_ticker = m.get("event_ticker")
            ev = ((await self._get(f"/events/{ev_ticker}", {"with_nested_markets": "true"})).get("event") or {}
                  if ev_ticker else {})
        except (httpx.HTTPError, ValueError) as exc:
            log.info("kalshi market %s lookup failed: %s", ticker, exc)
            return None
        if not m.get("ticker") or m.get("status") not in ("active", "open"):
            return None
        cat_label = ev.get("category") or ""
        siblings = ev.get("markets") or [m]
        series = ev.get("series_ticker") or (ev.get("event_ticker") or ticker).split("-")[0]
        try:
            return self._to_market(m, ev, series, pick_category([cat_label]) or "other", cat_label,
                                   Counter(x.get("title") for x in siblings), datetime.now(UTC))
        except Exception:
            log.info("kalshi market %s malformed", ticker, exc_info=True)
            return None

    def _event_markets(self, ev: dict, now: datetime) -> list[Market]:
        cat_label = ev.get("category") or ""
        if cat_label in SKIP_CATEGORIES:
            return []
        markets = [m for m in ev.get("markets") or [] if m.get("status") in ("active", "open")]
        cutoff = now + timedelta(hours=2)
        markets = [m for m in markets if (parse_dt(m.get("close_time")) or cutoff) >= cutoff]
        markets = [
            m for m in markets if (fnum(m.get("volume_fp")) or 0) > 0 or (fnum(m.get("open_interest_fp")) or 0) > 0
        ]
        markets.sort(
            key=lambda m: (fnum(m.get("volume_24h_fp")) or 0, fnum(m.get("open_interest_fp")) or 0), reverse=True
        )
        titles = Counter(m.get("title") for m in markets)
        series = ev.get("series_ticker") or (ev.get("event_ticker") or "").split("-")[0]
        category = pick_category([cat_label]) or "other"
        out = []
        for m in markets[:MAX_PER_EVENT]:
            try:
                out.append(self._to_market(m, ev, series, category, cat_label, titles, now))
            except Exception:
                log.debug("skip kalshi market %s", m.get("ticker"), exc_info=True)
        return out

    def _to_market(
        self, m: dict, ev: dict, series: str, category: str | None, cat_label: str, titles: Counter, now: datetime
    ) -> Market:
        ticker = m["ticker"]
        self._series[ticker] = series
        opened = parse_dt(m.get("open_time"))
        if opened:
            self._open_ts[ticker] = int(opened.timestamp())
        bid, ask = fnum(m.get("yes_bid_dollars"), None), fnum(m.get("yes_ask_dollars"), None)
        p, spread = clean_mid(bid, ask, fnum(m.get("last_price_dollars"), None))
        title = plain_title(m.get("title") or ev.get("title") or ticker)
        sub = m.get("yes_sub_title") or m.get("subtitle")
        question = (
            f"{title}: {sub}"
            if sub and titles.get(m.get("title"), 0) > 1 and sub.lower() not in title.lower()
            else title
        )
        event_ticker = m.get("event_ticker") or ev.get("event_ticker")
        end = parse_dt(m.get("close_time") or m.get("expected_expiration_time"))
        days = days_until(end, now)
        vol = fnum(m.get("volume_fp")) or 0.0
        v24 = fnum(m.get("volume_24h_fp")) or 0.0
        oi = fnum(m.get("open_interest_fp")) or 0.0
        tags = [
            t
            for t in (cat_label.lower(), series.lower(), (sub or "").lower(), (ev.get("sub_title") or "").lower())
            if t
        ]
        desc = " ".join(x for x in (ev.get("title"), m.get("rules_primary")) if x)
        return Market(
            id=f"kalshi:{ticker}",
            venue="kalshi",
            question=question,
            url=f"https://kalshi.com/markets/{series.lower()}",
            image=None,
            category=category,
            tags=list(dict.fromkeys(tags)),
            description=desc[:1500],
            prob_yes=round(p, 4),
            prob_adj=round(adjust_probability(p, days, category, spread), 4),
            confidence=confidence(_prior_week_volume(vol, v24, opened, now), spread, days),
            volume_usd=vol,
            volume_24h_usd=v24,
            liquidity_usd=fnum(m.get("liquidity_dollars")) or oi,
            spread=round(spread, 4) if spread is not None else None,
            end_date=end,
            outcomes=[
                Outcome(name=m.get("yes_sub_title") or "Yes", price=round(p, 4)),
                Outcome(name=m.get("no_sub_title") or "No", price=round(1 - p, 4)),
            ],
            solana=None,
            updated_at=now,
            change_24h=day_change_pts(m, p),
            start_date=opened,
            event_id=f"kalshi:{event_ticker}" if event_ticker else None,
            event_title=ev.get("title") or None,
            outcome_label=sub or None,
            mutually_exclusive=bool(ev.get("mutually_exclusive")) and len(ev.get("markets") or []) > 1,
        )

    async def _series_for(self, ticker: str) -> str | None:
        if ticker in self._series:
            return self._series[ticker]
        try:
            m = (await self._get(f"/markets/{ticker}")).get("market") or {}
            ev = (await self._get(f"/events/{m['event_ticker']}")).get("event") or {}
        except (httpx.HTTPError, ValueError, KeyError):
            return None
        series = ev.get("series_ticker")
        if series:
            self._series[ticker] = series
            opened = parse_dt(m.get("open_time"))
            if opened:
                self._open_ts[ticker] = int(opened.timestamp())
        return series

    async def history(self, native_id: str, interval: str = "1w") -> list[PricePoint]:
        series = await self._series_for(native_id)
        if not series:
            return []
        lookback, period = INTERVALS.get(interval, INTERVALS["1w"])
        end = int(time.time())
        start = end - lookback if lookback else self._open_ts.get(native_id, end - 365 * 86400)
        if period == 1440:
            start = max(start, end - 4900 * 86400)
        elif period == 60:
            start = max(start, end - 4900 * 3600)
        else:
            start = max(start, end - 4900 * 60)
        d = await self._get(
            f"/series/{series}/markets/{native_id}/candlesticks",
            {"start_ts": start, "end_ts": end, "period_interval": period},
        )
        pts: list[PricePoint] = []
        last = None
        for c in d.get("candlesticks") or []:
            price = c.get("price") or {}
            p = fnum(price.get("close_dollars"), None)
            if p is None:
                bid = fnum((c.get("yes_bid") or {}).get("close_dollars"), None)
                ask = fnum((c.get("yes_ask") or {}).get("close_dollars"), None)
                p = (bid + ask) / 2 if bid is not None and ask is not None else last
            if p is None:
                continue
            last = p
            pts.append(PricePoint(t=int(c["end_period_ts"]), p=round(p, 4)))
        return pts

    async def quote(self, market: Market) -> Market | None:
        ticker = market.id.split(":", 1)[1]
        try:
            m = (await self._get(f"/markets/{ticker}")).get("market") or {}
        except (httpx.HTTPError, ValueError):
            return None
        bid, ask = fnum(m.get("yes_bid_dollars"), None), fnum(m.get("yes_ask_dollars"), None)
        if bid is None and ask is None:
            return None
        p, spread = clean_mid(bid, ask, fnum(m.get("last_price_dollars"), None))
        return market.model_copy(
            update={
                "prob_yes": round(p, 4),
                "change_24h": day_change_pts(m, p),
                "prob_adj": round(adjust_probability(p, days_until(market.end_date), market.category, spread), 4),
                "spread": round(spread, 4) if spread is not None else market.spread,
                "outcomes": [
                    Outcome(name=market.outcomes[0].name if market.outcomes else "Yes", price=round(p, 4)),
                    Outcome(name=market.outcomes[1].name if len(market.outcomes) > 1 else "No", price=round(1 - p, 4)),
                ],
                "updated_at": datetime.now(UTC),
            }
        )
