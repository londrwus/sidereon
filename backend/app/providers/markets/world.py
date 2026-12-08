"""World (world.xyz): self-custodial prediction markets on Solana, Chainlink-resolved (the markets behind Phantom's
Predictions tab). Official Metadata API only (https://docs.world.xyz), every call carries `x-api-key`.

Series -> events -> markets; each market is one binary YES/NO question whose outcome tokens are Token-2022 SPL mints
(`accounts[CASH_MINT].yesMint/noMint`), so every World market is natively tradable on Solana. Prices are top-of-book
probabilities; volumes are contracts ($1 notional each, like Kalshi). Up/Down windows closing within two hours are
skipped: they flood the catalog and never move a portfolio. Without WORLD_API_KEY the provider is off and returns
nothing (the API answers 403 to keyless calls).
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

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

API_BASE = "https://api.world.xyz"
WEB_BASE = "https://world.xyz"
CASH_MINT = "CASHx9KJUStyftLFWGvEVf59SGeG9sh5FfcnZMVPCASH"
PROGRAM_ID = "prediCtPZCttYMvm2W3PtxmMxLmT1dtN7riU6Cxh6tM"
DECIMALS = 1_000_000  # CASH and outcome tokens
PAGE = 100
MAX_PER_EVENT = 12
MIN_HOURS_LEFT = 2
TRADABLE_STATUS = "active"
# our interval -> lookback seconds (None = since the market opened)
INTERVALS = {
    "1h": 3600,
    "6h": 6 * 3600,
    "1d": 86400,
    "1w": 7 * 86400,
    "1m": 30 * 86400,
    "max": None,
    "all": None,
}
# percentage-history accepts only these buckets (1 h at most) and at most 5000 points per call
RESOLUTIONS = (60, 300, 900, 3600)
MAX_POINTS_PER_CALL = 5000
TARGET_POINTS = 200
MAX_CHART_POINTS = 1500
UNKNOWN_OPEN_LOOKBACK = 365 * 86400


def history_plan(start: int, end: int) -> tuple[int, list[tuple[int, int]]]:
    """Finest bucket giving about TARGET_POINTS over [start, end], and the windows that keep each call legal."""
    span = max(end - start, 60)
    res = next((r for r in RESOLUTIONS if span / r <= TARGET_POINTS), RESOLUTIONS[-1])
    step = res * (MAX_POINTS_PER_CALL - 1)
    windows, lo = [], start
    while lo < end:
        hi = min(lo + step, end)
        windows.append((lo, hi))
        lo = hi
    return res, windows or [(start, end)]


def thin(points: list[PricePoint], limit: int = MAX_CHART_POINTS) -> list[PricePoint]:
    if len(points) <= limit:
        return points
    stride = -(-len(points) // limit)
    out = points[::stride]
    if out[-1] is not points[-1]:
        out.append(points[-1])
    return out


def event_url(event_ticker: str) -> str:
    return f"{WEB_BASE}/event/{event_ticker}"


def mints(m: dict) -> tuple[str | None, str | None]:
    acc = (m.get("accounts") or {}).get(CASH_MINT) or {}
    return acc.get("yesMint") or None, acc.get("noMint") or None


def yes_book(m: dict) -> tuple[float | None, float | None]:
    """YES bid/ask; a missing side is implied by the NO book (YES bid = 1 - NO ask)."""
    bid, ask = fnum(m.get("yesBid"), None), fnum(m.get("yesAsk"), None)
    no_bid, no_ask = fnum(m.get("noBid"), None), fnum(m.get("noAsk"), None)
    if bid is None and no_ask is not None:
        bid = 1.0 - no_ask
    if ask is None and no_bid is not None:
        ask = 1.0 - no_bid
    return bid, ask


def orderbook_mid(book: dict) -> tuple[float | None, float | None]:
    """(p, spread) from an /orderbook snapshot; (None, None) when neither side is quoted."""
    yes, no = book.get("yes") or {}, book.get("no") or {}
    bid, ask = fnum(yes.get("bid"), None), fnum(yes.get("ask"), None)
    if bid is None and fnum(no.get("ask"), None) is not None:
        bid = 1.0 - float(no["ask"])
    if ask is None and fnum(no.get("bid"), None) is not None:
        ask = 1.0 - float(no["bid"])
    if bid is None and ask is None:
        return None, None
    return clean_mid(bid, ask, None)


def contracts(fp: Any, raw: Any) -> float:
    """Fixed-point string when present (display precision), else the integer field."""
    v = fnum(fp, None)
    return v if v is not None else (fnum(raw) or 0.0)


def rules_text(rules: dict | None) -> str:
    """RulesSummary template with its tokens filled in (timestamps as UTC)."""
    if not isinstance(rules, dict):
        return ""
    text = str(rules.get("template") or "")
    for key, tok in (rules.get("tokens") or {}).items():
        value = (tok or {}).get("value")
        if (tok or {}).get("type") == "timestamp" and isinstance(value, (int, float)):
            value = datetime.fromtimestamp(value, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
        text = text.replace("{" + str(key) + "}", str(value))
    return text


def _prior_week_volume(vol: float, v24: float, opened: datetime | None, now: datetime) -> float:
    age_days = max((now - opened).total_seconds() / 86400.0, 7.0) if opened else 30.0
    return max(min(vol, 7 * v24), vol * 7.0 / age_days)


class WorldApi:
    """Keyed GETs against the Metadata API; shared by the market provider and the positions reader."""

    def __init__(self, http: httpx.AsyncClient, api_key: str | None) -> None:
        self._http = http
        self.api_key = (api_key or "").strip() or None

    @property
    def enabled(self) -> bool:
        return self.api_key is not None

    async def get(self, path: str, params: dict | None = None) -> Any:
        if not self.api_key:
            raise PermissionError("WORLD_API_KEY is not set")
        headers = {"x-api-key": self.api_key, "Accept": "application/json"}
        for attempt in range(3):
            r = await self._http.get(API_BASE + path, params=params, headers=headers)
            if r.status_code == 429 and attempt < 2:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        return {}


class WorldProvider:
    venue = "world"

    def __init__(self, http: httpx.AsyncClient, api_key: str | None, max_pages: int = 20,
                 time_budget_s: float = 15.0) -> None:
        self.api = WorldApi(http, api_key)
        self._pages = max_pages
        self._budget = time_budget_s
        self._open_ts: dict[str, int] = {}

    @property
    def enabled(self) -> bool:
        return self.api.enabled

    async def _events(self) -> list[dict]:
        out: list[dict] = []
        cursor: int | None = None
        start = time.monotonic()
        for _ in range(self._pages):
            params: dict = {"withNestedMarkets": "true", "status": "active", "limit": PAGE}
            if cursor is not None:
                params["cursor"] = cursor
            try:
                d = await self.api.get("/api/v1/events", params)
            except (httpx.HTTPError, ValueError) as exc:
                log.info("world events page failed: %s", exc)
                break
            out.extend(e for e in d.get("events") or [] if isinstance(e, dict))
            cursor = d.get("cursor")
            if cursor is None or time.monotonic() - start > self._budget:
                break
        return out

    async def fetch_markets(self, limit: int) -> list[Market]:
        if not self.enabled:
            return []
        now = datetime.now(UTC)
        seen: set[str] = set()
        out: list[Market] = []
        for ev in await self._events():
            for m in self._event_markets(ev, now):
                if m.id not in seen:
                    seen.add(m.id)
                    out.append(m)
        out.sort(key=lambda m: (m.volume_24h_usd, m.liquidity_usd), reverse=True)
        return out[:limit]

    def _event_markets(self, ev: dict, now: datetime) -> list[Market]:
        cutoff = now + timedelta(hours=MIN_HOURS_LEFT)
        markets = [
            m for m in ev.get("markets") or []
            if m.get("status") == TRADABLE_STATUS and (parse_dt(m.get("closeTime")) or cutoff) >= cutoff
            and not m.get("marketKind")
        ]
        markets = [m for m in markets if any(v is not None for v in yes_book(m))]
        markets.sort(key=lambda m: (contracts(m.get("volume24hFp"), None), contracts(m.get("volumeFp"), m.get("volume"))),
                     reverse=True)
        labels = [ev.get("category") or "", *(ev.get("tags") or [])]
        category = pick_category([str(x) for x in labels]) or "other"
        out = []
        for m in markets[:MAX_PER_EVENT]:
            try:
                out.append(self.to_market(m, ev, category, now))
            except Exception:
                log.debug("skip world market %s", m.get("ticker"), exc_info=True)
        return out

    def to_market(self, m: dict, ev: dict, category: str, now: datetime) -> Market:
        ticker = m["ticker"]
        event_ticker = m.get("eventTicker") or ev.get("ticker") or ticker
        opened = parse_dt(m.get("openTime"))
        if opened:
            self._open_ts[ticker] = int(opened.timestamp())
        bid, ask = yes_book(m)
        p, spread = clean_mid(bid, ask, None)
        n_markets = len(ev.get("markets") or [])
        ev_title = ev.get("title") or ""
        title = m.get("title") or ev_title or ticker
        sub = m.get("yesSubTitle") or m.get("subtitle") or ""
        question = f"{ev_title}: {sub}" if n_markets > 1 and sub and title == ev_title else title
        end = parse_dt(m.get("closeTime") or m.get("expirationTime"))
        days = days_until(end, now)
        vol = contracts(m.get("volumeFp"), m.get("volume"))
        v24 = contracts(m.get("volume24hFp"), None)
        oi = contracts(m.get("openInterestFp"), m.get("openInterest"))
        yes_mint, no_mint = mints(m)
        series = str(ev.get("seriesTicker") or "")
        tags = [str(t).lower() for t in (ev.get("tags") or []) if t]
        tags = list(dict.fromkeys([*tags, *([series.lower()] if series else []), *([sub.lower()] if sub else [])]))
        desc = " ".join(x for x in (ev_title, rules_text(m.get("rulesPrimary"))) if x)
        return Market(
            id=f"world:{ticker}",
            venue="world",
            question=question,
            url=event_url(event_ticker),
            image=m.get("imageUrl") or ev.get("imageUrl") or None,
            category=category,
            tags=tags,
            description=desc[:1500] or None,
            prob_yes=round(p, 4),
            prob_adj=round(adjust_probability(p, days, category, spread), 4),
            confidence=confidence(_prior_week_volume(vol, v24, opened, now), spread, days),
            volume_usd=vol,
            volume_24h_usd=v24,
            liquidity_usd=oi,
            spread=round(spread, 4) if spread is not None else None,
            end_date=end,
            outcomes=[
                Outcome(name=m.get("yesSubTitle") or "Yes", price=round(p, 4)),
                Outcome(name=m.get("noSubTitle") or "No", price=round(1 - p, 4)),
            ],
            solana=SolanaMarketInfo(yes_mint=yes_mint, no_mint=no_mint, tradable=bool(yes_mint and no_mint)),
            updated_at=now,
            start_date=opened,
            event_id=f"world:{event_ticker}",
            event_title=ev_title or None,
            outcome_label=sub or None,
            mutually_exclusive=bool(ev.get("mutuallyExclusive")) and n_markets > 1,
        )

    async def history(self, native_id: str, interval: str = "1w") -> list[PricePoint]:
        if not self.enabled:
            return []
        lookback = INTERVALS.get(interval, INTERVALS["1w"])
        end = int(time.time())
        opened = self._open_ts.get(native_id)
        start = end - (lookback or UNKNOWN_OPEN_LOOKBACK)
        if opened and opened > start:
            start = opened  # a young market: chart its whole life at a finer bucket instead of a few hourly dots
        res, windows = history_plan(start, end)
        pages = await asyncio.gather(*(
            self.api.get(f"/api/v1/market/{native_id}/percentage-history",
                         {"startTs": lo, "endTs": hi, "resolution": res})
            for lo, hi in windows))
        by_ts: dict[int, float] = {}
        for d in pages:
            for pt in (d or {}).get("points") or []:
                if pt.get("ts") is not None and pt.get("percentage") is not None:
                    by_ts[int(pt["ts"])] = round(float(pt["percentage"]), 4)
        return thin([PricePoint(t=t, p=p) for t, p in sorted(by_ts.items())])

    async def quote(self, market: Market) -> Market | None:
        if not self.enabled:
            return None
        ticker = market.id.split(":", 1)[1]
        try:
            book = await self.api.get(f"/api/v1/market/{ticker}/orderbook")
        except (httpx.HTTPError, ValueError):
            return None
        p, spread = orderbook_mid(book or {})
        if p is None:
            return None
        sol = market.solana
        if (book or {}).get("status") and book["status"] != TRADABLE_STATUS and sol is not None:
            sol = sol.model_copy(update={"tradable": False})
        return market.model_copy(
            update={
                "prob_yes": round(p, 4),
                "prob_adj": round(adjust_probability(p, days_until(market.end_date), market.category, spread), 4),
                "spread": round(spread, 4) if spread is not None else market.spread,
                "outcomes": [
                    Outcome(name=market.outcomes[0].name if market.outcomes else "Yes", price=round(p, 4)),
                    Outcome(name=market.outcomes[1].name if len(market.outcomes) > 1 else "No", price=round(1 - p, 4)),
                ],
                "solana": sol,
                "updated_at": datetime.now(UTC),
            }
        )
