"""Market providers (mocked HTTP), MarketIndex search/trending, and /api/markets routing."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.models import Market, PricePoint
from app.providers.markets.kalshi import KalshiProvider
from app.providers.markets.polymarket import PolymarketProvider
from app.services.market_index import MarketIndexImpl, expand_query, tokenize

END = (datetime.now(UTC) + timedelta(days=40)).isoformat()


def _pm_event():
    return {
        "id": "1",
        "slug": "fed-decision-in-december",
        "title": "Fed Decision in December?",
        "endDate": END,
        "image": "https://img/fed.jpg",
        "description": "FOMC statement.",
        "tags": [{"label": "Fed", "slug": "fed"}, {"label": "Economy", "slug": "economy"}],
        "markets": [
            {
                "id": "11",
                "question": "Will the Fed cut rates by 25 bps in December?",
                "slug": "fed-cut-25",
                "active": True,
                "closed": False,
                "enableOrderBook": True,
                "outcomes": '["Yes", "No"]',
                "outcomePrices": '["0.62", "0.38"]',
                "clobTokenIds": '["tokYES", "tokNO"]',
                "bestBid": 0.61,
                "bestAsk": 0.63,
                "lastTradePrice": 0.6,
                "volumeNum": 1_000_000,
                "volume24hr": 50_000,
                "volume1wk": 300_000,
                "liquidityNum": 80_000,
                "endDate": END,
                "groupItemTitle": "25 bps cut",
            },
            {
                "id": "12",
                "question": "Will the Fed hike in December?",
                "slug": "fed-hike",
                "active": True,
                "closed": True,
                "outcomes": '["Yes","No"]',
                "outcomePrices": '["0.01","0.99"]',
                "clobTokenIds": '["a","b"]',
            },
        ],
    }


def _mock_transport():
    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "gamma-api.polymarket.com/events" in url:
            offset = int(req.url.params.get("offset", 0))
            return httpx.Response(200, json=[_pm_event()] if offset == 0 else [])
        if "data-api.polymarket.com/v2/prices-history" in url:
            assert req.url.params["token_id"] == "tokYES"
            return httpx.Response(200, json={"data": [{"timestamp": 1, "price": 0.5, "resolution_seconds": 3600},
                                                      {"timestamp": 2, "price": 0.55, "resolution_seconds": 0}]})
        if "clob.polymarket.com/midpoint" in url:
            return httpx.Response(200, json={"mid": "0.64"})
        if "clob.polymarket.com/spread" in url:
            return httpx.Response(200, json={"spread": "0.02"})
        if "api.elections.kalshi.com" in url:
            assert "origin" not in {k.lower() for k in req.headers}
            if "/candlesticks" in url:
                return httpx.Response(
                    200,
                    json={
                        "candlesticks": [
                            {"end_period_ts": 10, "price": {"close_dollars": "0.30"}},
                            {
                                "end_period_ts": 20,
                                "price": {"close_dollars": None},
                                "yes_bid": {"close_dollars": "0.30"},
                                "yes_ask": {"close_dollars": "0.34"},
                            },
                        ]
                    },
                )
            if req.url.params.get("series_ticker") == "KXRECSSNBER" or "series_ticker" not in req.url.params:
                events = [
                    {
                        "event_ticker": "KXRECSSNBER-26",
                        "series_ticker": "KXRECSSNBER",
                        "title": "Recession?",
                        "category": "Economics",
                        "markets": [
                            {
                                "ticker": "KXRECSSNBER-26",
                                "title": "Will there be a recession in 2026?",
                                "status": "active",
                                "yes_bid_dollars": "0.0200",
                                "yes_ask_dollars": "0.0300",
                                "last_price_dollars": "0.0200",
                                "volume_fp": "50000",
                                "volume_24h_fp": "1200",
                                "open_interest_fp": "9000",
                                "close_time": END,
                                "open_time": "2026-01-01T00:00:00Z",
                            }
                        ],
                    },
                    {
                        "event_ticker": "KXNBA-1",
                        "series_ticker": "KXNBA",
                        "title": "NBA game",
                        "category": "Sports",
                        "markets": [
                            {
                                "ticker": "KXNBA-1-A",
                                "title": "A wins",
                                "status": "active",
                                "yes_bid_dollars": "0.5",
                                "yes_ask_dollars": "0.52",
                                "volume_fp": "999999",
                                "volume_24h_fp": "99999",
                                "close_time": END,
                            }
                        ],
                    },
                ]
                return httpx.Response(200, json={"events": events, "cursor": ""})
            return httpx.Response(200, json={"events": [], "cursor": ""})
        if "api.jup.ag/prediction" in url:
            return httpx.Response(
                200,
                json={
                    "data": [{"markets": [{"marketId": "POLY-11", "status": "open"}]}],
                    "pagination": {"hasNext": False},
                },
            )
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


def test_polymarket_parsing_and_history():
    async def run():
        async with httpx.AsyncClient(transport=_mock_transport()) as http:
            p = PolymarketProvider(http, max_pages=2)
            ms = await p.fetch_markets(10)
            assert [m.id for m in ms] == ["polymarket:11"]  # closed market dropped
            m = ms[0]
            assert m.prob_yes == pytest.approx(0.62) and m.spread == pytest.approx(0.02)
            # the fitted calibration (identity since the 2026 out-of-sample check) never leaves the quoted band
            assert 0.61 - 1e-9 <= m.prob_adj <= 0.63 + 1e-9
            assert m.url == "https://polymarket.com/event/fed-decision-in-december/fed-cut-25"
            assert m.category == "economy" and "fed" in m.tags
            assert [o.name for o in m.outcomes] == ["Yes", "No"]
            hist = await p.history("11", "1w")
            assert hist == [PricePoint(t=1, p=0.5), PricePoint(t=2, p=0.55)]
            q = await p.quote(m)
            assert q.prob_yes == pytest.approx(0.64)

    asyncio.run(run())


def test_kalshi_parsing_skips_sports_and_reads_candles():
    async def run():
        async with httpx.AsyncClient(transport=_mock_transport()) as http:
            k = KalshiProvider(http, general_pages=1)
            ms = await k.fetch_markets(10)
            assert [m.id for m in ms] == ["kalshi:KXRECSSNBER-26"]
            m = ms[0]
            assert m.prob_yes == pytest.approx(0.025)
            assert m.url == "https://kalshi.com/markets/kxrecssnber"
            assert m.category == "economy" and m.confidence > 0
            hist = await k.history("KXRECSSNBER-26", "1w")
            assert [h.p for h in hist] == [0.30, 0.32]

    asyncio.run(run())


class _FakeContainer:
    def __init__(self, tmp_path):
        self.settings = Settings(database_path=tmp_path / "t.db", market_ingest_limit=100)

    @property
    def embedder(self):
        raise ModuleNotFoundError("no embedder yet")

    @property
    def reranker(self):
        raise AttributeError("no reranker")


def _market(i: int, q: str, cat: str, vol: float, tags=()) -> Market:
    return Market(
        id=f"polymarket:{i}",
        venue="polymarket",
        question=q,
        url=f"https://polymarket.com/event/e{i}",
        category=cat,
        tags=list(tags),
        prob_yes=0.4,
        prob_adj=0.38,
        confidence=0.6,
        volume_24h_usd=vol,
    )


def _index_with(tmp_path, markets):
    idx = MarketIndexImpl(_FakeContainer(tmp_path))
    idx._install(markets)
    return idx


def test_index_search_trending_and_speed(tmp_path):
    base = [
        _market(1, "Will the Fed cut interest rates in December?", "economics", 1e6, ["fed", "fomc"]),
        _market(2, "Will Bitcoin reach $100k in 2026?", "crypto", 5e5, ["crypto", "bitcoin"]),
        _market(3, "Will NVIDIA be the largest company by market cap?", "finance", 2e5, ["stocks"]),
        _market(4, "Lakers vs Celtics", "sports", 9e6, ["nba"]),
        _market(5, "US recession in 2026?", "economics", 3e5, ["economy"]),
    ]
    filler = [
        _market(100 + i, f"Filler market number {i} about weather in city {i}", "climate", 10.0) for i in range(1500)
    ]
    idx = _index_with(tmp_path, base + filler)

    async def run():
        assert (await idx.search("fed rates", 3))[0].id == "polymarket:1"
        assert (await idx.search("btc", 3))[0].id == "polymarket:2"
        assert (await idx.search("nvda", 3))[0].id == "polymarket:3"
        trending = await idx.trending(3)
        assert "polymarket:4" not in [m.id for m in trending]  # sports excluded by default
        assert (await idx.trending(5, "sports"))[0].id == "polymarket:4"
        assert (await idx.get("polymarket:2")).question.startswith("Will Bitcoin")
        async def unknown(native_id):
            return None

        idx.polymarket.fetch_one = unknown  # the venue fallback stays offline here (tests/test_market_lookup.py)
        assert await idx.get("polymarket:nope") is None
        await idx.search("warm up")
        t = time.perf_counter()
        for q in ("recession risk", "bitcoin price", "interest rate cut", "market cap"):
            await idx.search(q, 20)
        assert (time.perf_counter() - t) / 4 < 0.05

    asyncio.run(run())


def test_index_refresh_with_mocked_venues_and_dedup(tmp_path):
    async def run():
        idx = MarketIndexImpl(_FakeContainer(tmp_path))
        await idx._http.aclose()
        idx._http = httpx.AsyncClient(transport=_mock_transport())
        idx.polymarket._http = idx.kalshi._http = idx.jupiter._http = idx._http
        n = await idx.refresh()
        assert n == 2
        await asyncio.sleep(0.05)
        await asyncio.gather(*idx._bg)
        m = await idx.get("polymarket:11")
        assert m.solana and m.solana.tradable
        snap = json.loads(idx._db().get_meta("markets:snapshot"))
        assert {x["id"] for x in snap} == {"polymarket:11", "kalshi:KXRECSSNBER-26"}

    asyncio.run(run())


def test_tokenizer_and_synonyms():
    assert tokenize("Will the Fed cut rates?") == ["fed", "cut", "rate"]
    assert "bitcoin" in expand_query("BTC")


class _StubIndex:
    async def search(self, q, limit=20):
        return [_market(1, f"hit for {q}", "crypto", 1.0)]

    async def trending(self, limit=20, category=None):
        return [_market(2, "trend", category or "economics", 1.0)]

    async def get(self, market_id):
        return _market(3, market_id, "crypto", 1.0) if market_id.startswith("polymarket:") else None

    async def history(self, market_id, interval="1w"):
        return [PricePoint(t=1, p=0.5)] if interval == "1d" else [PricePoint(t=2, p=0.6)]


def test_markets_routes_with_colon_ids():
    from app.api import markets
    from app.deps import get_container

    class C:
        market_index = _StubIndex()

    app = FastAPI()
    app.include_router(markets.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: C()
    client = TestClient(app)
    assert client.get("/api/markets/search", params={"q": "bitcoin"}).json()[0]["question"] == "hit for bitcoin"
    assert client.get("/api/markets/trending").status_code == 200
    assert client.get("/api/markets/polymarket:123").json()["question"] == "polymarket:123"
    assert client.get("/api/markets/kalshi:KXFED-26DEC-T4.25").status_code == 404
    assert client.get("/api/markets/polymarket:123/history", params={"interval": "1d"}).json() == [{"t": 1, "p": 0.5}]
    assert client.get("/api/markets/polymarket:123/history").json() == [{"t": 2, "p": 0.6}]


def test_markets_search_batch_keeps_query_order_and_limits_size():
    from app.api import markets
    from app.deps import get_container

    class C:
        market_index = _StubIndex()

    app = FastAPI()
    app.include_router(markets.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: C()
    client = TestClient(app)
    r = client.post("/api/markets/search/batch", json={"queries": ["fed cut", "bitcoin"], "limit": 8})
    assert r.status_code == 200
    assert [rows[0]["question"] for rows in r.json()] == ["hit for fed cut", "hit for bitcoin"]
    assert client.post("/api/markets/search/batch", json={"queries": ["x"] * 17}).status_code == 422
    assert client.post("/api/markets/search/batch", json={"queries": [""]}).status_code == 422
