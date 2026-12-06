"""Markets outside the loaded top-volume pages (a held bet, a link from anywhere) are fetched from their venue by id,
built like indexed ones, cached, and checked for Solana tradability on Jupiter."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.providers.markets.kalshi import KalshiProvider
from app.providers.markets.polymarket import JupiterTradableIndex, PolymarketProvider
from app.services.market_index import MarketIndexImpl

GAMMA_MARKET = {
    "id": "691340", "question": "AI bubble burst in 2026?", "slug": "ai-industry-downturn-by-december-31-2026-857",
    "active": True, "closed": False, "enableOrderBook": True, "clobTokenIds": '["111", "222"]',
    "outcomes": '["Yes", "No"]', "outcomePrices": '["0.182", "0.818"]', "bestBid": 0.175, "bestAsk": 0.189,
    "endDate": "2027-01-01T04:59:00Z", "volumeNum": 3925091, "volume24hr": 1200, "liquidityNum": 50000,
    "groupItemTitle": "December 31, 2026", "events": [{"id": "85299", "title": "AI bubble burst by...?"}],
}
GAMMA_EVENT = {
    "id": "85299", "title": "AI bubble burst by...?", "slug": "ai-bubble-burst-by",
    "tags": [{"slug": "business", "label": "Business"}, {"slug": "ai-bubble", "label": "AI Bubble"}],
    "markets": [GAMMA_MARKET, {**GAMMA_MARKET, "id": "691336"}],
}


def gamma(calls: list[str], market: dict | None = GAMMA_MARKET):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path == "/markets":
            return httpx.Response(200, json=[market] if market else [])
        if req.url.path == "/events/85299":
            return httpx.Response(200, json=GAMMA_EVENT)
        return httpx.Response(404, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_polymarket_fetch_one_builds_an_indexed_style_market():
    calls: list[str] = []
    m = asyncio.run(PolymarketProvider(gamma(calls)).fetch_one("691340"))
    assert m.id == "polymarket:691340" and m.question == "AI bubble burst in 2026?"
    assert m.prob_yes == pytest.approx(0.182, abs=0.01) and m.event_title == "AI bubble burst by...?"
    assert m.event_id == "polymarket:85299" and m.url.endswith("/ai-bubble-burst-by/" + GAMMA_MARKET["slug"])
    assert calls == ["/markets", "/events/85299"]
    assert asyncio.run(PolymarketProvider(gamma([], None)).fetch_one("1")) is None
    closed = {**GAMMA_MARKET, "closed": True}
    assert asyncio.run(PolymarketProvider(gamma([], closed)).fetch_one("691340")) is None


def test_kalshi_fetch_one():
    market = {"ticker": "KXFED-26DEC-T3.75", "event_ticker": "KXFED-26DEC", "status": "active",
              "title": "Fed funds rate above 3.75%?", "yes_bid_dollars": "0.40", "yes_ask_dollars": "0.42",
              "close_time": "2026-12-17T19:00:00Z", "volume_fp": "1000", "open_interest_fp": "500"}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/markets/KXFED-26DEC-T3.75"):
            return httpx.Response(200, json={"market": market})
        if req.url.path.endswith("/events/KXFED-26DEC"):
            return httpx.Response(200, json={"event": {"event_ticker": "KXFED-26DEC", "series_ticker": "KXFED",
                                                       "category": "Economics", "title": "Fed decision",
                                                       "markets": [market]}})
        return httpx.Response(404, json={})

    k = KalshiProvider(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    m = asyncio.run(k.fetch_one("KXFED-26DEC-T3.75"))
    assert m.id == "kalshi:KXFED-26DEC-T3.75" and m.prob_yes == pytest.approx(0.41, abs=0.01)
    assert asyncio.run(k.fetch_one("NOPE")) is None


class _Container:
    def __init__(self, tmp_path):
        from app.core.config import Settings

        self.settings = Settings(database_path=tmp_path / "t.db", market_ingest_limit=100)


def test_index_get_falls_back_to_the_venue_and_caches(tmp_path):
    idx = MarketIndexImpl(_Container(tmp_path))
    idx._install([])

    async def loaded():
        return None

    idx._ensure_loaded = loaded  # no ingest: only the on-demand path runs
    calls: list[str] = []
    idx.polymarket = PolymarketProvider(gamma(calls))
    idx.providers["polymarket"] = idx.polymarket
    jup_calls: list[str] = []

    def jup(req: httpx.Request) -> httpx.Response:
        jup_calls.append(req.url.path)
        return httpx.Response(200, json={"marketId": "POLY-691340", "status": "open"})

    idx.jupiter = JupiterTradableIndex(httpx.AsyncClient(transport=httpx.MockTransport(jup)))

    async def run():
        assert idx.get_cached("polymarket:691340") is None
        a, b = await asyncio.gather(idx.get("polymarket:691340"), idx.get("polymarket:691340"))
        assert a is not None and a.id == b.id == "polymarket:691340"
        assert a.solana and a.solana.tradable  # Jupiter lists it: protect/trade buttons work
        assert idx.get_cached("polymarket:691340") is not None  # sync callers (risk, prices) see it now
        await idx.get("polymarket:691340")
        assert await idx.get("polymarket:999") is None
        assert await idx.get("unknownvenue:1") is None

    asyncio.run(run())
    assert calls.count("/markets") == 2 and calls.count("/events/85299") == 1  # one venue call per id, then cached
    assert jup_calls == ["/prediction/v1/markets/POLY-691340"]
