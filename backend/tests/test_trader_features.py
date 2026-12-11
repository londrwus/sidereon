"""Trader/investor features: logos, Polymarket positions import, demo predictions, market categories + 24h change,
/markets/explore and /markets/categories, and the portfolio value history."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import db as dbmod
from app.core.cache import MemoryCache
from app.core.config import Settings
from app.domain.models import ConnectRequest, Holding, Market, Outcome, Portfolio, PricePoint
from app.providers.markets.base import CATEGORY_KEYS, normalize_category, pick_category
from app.providers.markets.kalshi import day_change_pts
from app.providers.markets.polymarket import PolymarketProvider
from app.providers.portfolio.base import SourceAccount, SourceError
from app.providers.portfolio.demo import demo_accounts, demo_prediction_drafts
from app.providers.portfolio.polymarket_positions import (
    PolymarketPositionsSource,
    outcome_symbol,
    position_draft,
    validate_evm_address,
)
from app.providers.prices.logos import LogoResolver
from app.providers.prices.markets import MarketSharePrices
from app.services.market_index import MarketIndexImpl
from app.services.portfolio import PortfolioServiceImpl
from app.services.portfolio_history import RANGES, PortfolioHistoryImpl, combine
from app.services.risk import portfolio_hash

FIX = Path(__file__).parent / "fixtures"
NOW = datetime.now(UTC)
WALLET = "0x1111111111111111111111111111111111111111"


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


def mk(i: int | str, q: str, *, venue="polymarket", cat="economy", p=0.4, v24=50_000.0, vol=1e6, liq=5e4,
       change=None, end_days=30.0, start_days=10.0, event=None, image=None) -> Market:
    return Market(
        id=f"{venue}:{i}",
        venue=venue,
        question=q,
        url=f"https://{venue}.com/event/e{i}",
        image=image,
        category=cat,
        prob_yes=p,
        prob_adj=p,
        confidence=0.6,
        volume_usd=vol,
        volume_24h_usd=v24,
        liquidity_usd=liq,
        spread=0.01,
        end_date=NOW + timedelta(days=end_days) if end_days is not None else None,
        start_date=NOW - timedelta(days=start_days) if start_days is not None else None,
        change_24h=change,
        outcomes=[Outcome(name="Yes", price=p), Outcome(name="No", price=round(1 - p, 4))],
        event_id=event,
    )


class _Container:
    def __init__(self, tmp_path):
        self.settings = Settings(database_path=tmp_path / "t.db")

    @property
    def embedder(self):
        raise ModuleNotFoundError

    @property
    def reranker(self):
        raise AttributeError


# ============================================================ categories + 24h change
def test_category_keys_and_legacy_normalization():
    assert CATEGORY_KEYS == ("politics", "economy", "crypto", "tech", "geopolitics", "sports", "culture", "other")
    assert pick_category(["Financials"]) == "economy"
    assert pick_category(["World", "Elections"]) == "politics"  # an election abroad is still an election
    assert pick_category(["World", "Ukraine", "Politics"]) == "geopolitics"
    assert pick_category(["Science and Technology"]) == "tech"
    assert pick_category(["Climate and Weather"]) is None  # providers store "other"
    for legacy, key in {"economics": "economy", "finance": "economy", "world": "geopolitics", "climate": "other",
                        "health": "other", None: "other", "Crypto": "crypto", "pop-culture": "culture"}.items():
        assert normalize_category(legacy) == key


def test_polymarket_change_and_start_and_kalshi_previous_price():
    prov = PolymarketProvider(httpx.AsyncClient())
    ev = {"id": "9", "slug": "ev", "title": "T", "tags": [{"label": "Weather", "slug": "weather"}]}
    raw = {"id": "1", "question": "Will it snow?", "outcomes": '["Yes","No"]', "outcomePrices": '["0.4","0.6"]',
           "bestBid": "0.39", "bestAsk": "0.41", "oneDayPriceChange": 0.035, "startDate": "2026-11-01T00:00:00Z",
           "image": "https://img/x.png", "clobTokenIds": '["a","b"]'}
    m = prov._to_market(raw, ev, ["weather"], "other", False, NOW)
    assert m.change_24h == 3.5 and m.start_date.year == 2026 and m.image and m.category == "other"
    # Kalshi: price change in points from the previous (24h ago) book / last trade
    assert day_change_pts({"previous_yes_bid_dollars": "0.30", "previous_yes_ask_dollars": "0.32"}, 0.35) == 4.0
    assert day_change_pts({"previous_price_dollars": "0.50", "previous_yes_bid_dollars": "0",
                           "previous_yes_ask_dollars": "1"}, 0.45) == -5.0
    assert day_change_pts({"previous_price_dollars": "0", "previous_yes_bid_dollars": "0",
                           "previous_yes_ask_dollars": "1"}, 0.45) is None


def test_index_normalizes_snapshot_categories(tmp_path):
    idx = MarketIndexImpl(_Container(tmp_path))
    idx._install([mk(1, "Fed cut in December?", cat="economics"), mk(2, "Ceasefire by March?", cat="world")])
    assert {m.category for m in idx._markets} == {"economy", "geopolitics"}
    trending = asyncio.run(idx.trending(5, "economics"))  # legacy filter keys still work
    assert [m.id for m in trending] == ["polymarket:1"]


# ============================================================ explore
def _explore_index(tmp_path) -> MarketIndexImpl:
    markets = [
        mk("big", "Will the Fed cut rates in January 2027?", v24=900_000, change=1.0, end_days=40, start_days=60),
        mk("mover", "Will Bitcoin reach $150,000 by December 31, 2026?", cat="crypto", v24=40_000, change=-12.5,
           end_days=26, start_days=200),
        mk("soon", "Will Nvidia close above $200 on Friday?", cat="tech", v24=20_000, change=3.0, end_days=2,
           start_days=5),
        mk("new", "Will OpenAI release GPT-6 by June 2027?", cat="tech", v24=8_000, change=None, end_days=200,
           start_days=0.5),
        mk("ladder1", "Fed rate 3.25% in March?", v24=300_000, event="polymarket:ev-fed", end_days=100),
        mk("ladder2", "Fed rate 3.50% in March?", v24=290_000, event="polymarket:ev-fed", end_days=100),
        mk("ladder3", "Fed rate 3.75% in March?", v24=280_000, event="polymarket:ev-fed", end_days=100),
        # Kalshi twin of "mover" is dropped (Polymarket preferred); an unrelated Kalshi market stays
        mk("KXBTCMAXY-26DEC31-149999", "Will Bitcoin reach $150,000 by December 31, 2026?", venue="kalshi",
           cat="crypto", v24=70_000, end_days=26),
        mk("KXGDP-26Q4", "Will Q4 2026 GDP growth exceed 2%?", venue="kalshi", v24=5_000, change=0.5, end_days=60),
        mk("today", "Will SOL be above $60 today?", cat="crypto", v24=30_000, change=-60.0, end_days=0.25),
        # filtered out: decided, dead, expired
        mk("decided", "Decided market?", p=0.995, v24=1e6),
        mk("dead", "Dead market?", v24=0, vol=1000, liq=10),
        mk("expired", "Expired market?", v24=1e6, end_days=-1),
        mk("sport", "Lakers vs Celtics", cat="sports", v24=5e6, change=20.0),
    ]
    idx = MarketIndexImpl(_Container(tmp_path))
    idx._install(markets)
    return idx


def test_explore_filters_twins_and_quality(tmp_path):
    idx = _explore_index(tmp_path)

    async def run():
        page, total = await idx.explore(sort="trending", limit=100)
        ids = [m.id for m in page]
        assert total == len(page)
        assert not {"polymarket:decided", "polymarket:dead", "polymarket:expired"} & set(ids)
        assert "kalshi:KXBTCMAXY-26DEC31-149999" not in ids and "kalshi:KXGDP-26Q4" in ids
        assert ids[0] == "polymarket:sport"  # no category filter: everything live, by 24h volume
        assert sum(i.startswith("polymarket:ladder") for i in ids) == 2  # at most two outcomes of one event
        crypto, n = await idx.explore(category="crypto")
        assert [m.id for m in crypto] == ["polymarket:mover", "polymarket:today"] and n == 2
        legacy, _ = await idx.explore(category="economics")  # aliases map onto keys
        assert legacy and all(m.category == "economy" for m in legacy)

    asyncio.run(run())


def test_explore_sorts_and_paging(tmp_path):
    idx = _explore_index(tmp_path)

    async def run():
        movers, _ = await idx.explore(sort="movers", limit=3)
        assert [m.id for m in movers] == ["polymarket:sport", "kalshi:KXGDP-26Q4", "polymarket:mover"]  # venues mixed
        assert all(m.change_24h for m in movers)
        assert "polymarket:today" not in [m.id for m in (await idx.explore(sort="movers", limit=50))[0]]  # <24h
        ending, _ = await idx.explore(sort="ending", limit=2)
        assert [m.id for m in ending] == ["polymarket:today", "kalshi:KXGDP-26Q4"]  # soonest of each venue
        all_ending, _ = await idx.explore(sort="ending", limit=100)
        poly_ending = [m for m in all_ending if m.venue == "polymarket"]
        assert all(a.end_date <= b.end_date for a, b in pairwise(poly_ending))
        new, _ = await idx.explore(sort="new", limit=1)
        assert new[0].id == "polymarket:new"
        p1, total = await idx.explore(sort="trending", limit=3, offset=0)
        p2, total2 = await idx.explore(sort="trending", limit=3, offset=3)
        assert total == total2 and len(p1) == 3 and not {m.id for m in p1} & {m.id for m in p2}
        cats = await idx.categories()
        assert [c["key"] for c in cats] == list(CATEGORY_KEYS)
        by = {c["key"]: c["count"] for c in cats}
        assert by["crypto"] == 2 and by["tech"] == 2 and by["sports"] == 1 and by["politics"] == 0
        assert by["economy"] == 4  # big + two of the three ladder outcomes + the Kalshi GDP market
        assert sum(by.values()) == (await idx.explore(limit=1))[1]  # counts add up to the unfiltered total

    asyncio.run(run())


def test_explore_mixes_venues_in_a_fixed_rotation():
    pool = [mk(f"p{i}", f"Poly question {i}?", v24=1e6 - i) for i in range(4)]
    pool += [mk(f"k{i}", f"Kalshi question {i}?", venue="kalshi", v24=1e3 - i) for i in range(2)]
    pool += [mk("w0", "World question?", venue="world", v24=10)]
    for sort in ("trending", "ending", "new"):
        ids = [m.id for m in MarketIndexImpl.rank_explore(pool, sort)]
        assert [i.split(":")[0] for i in ids] == ["polymarket", "kalshi", "world", "polymarket", "kalshi",
                                                 "polymarket", "polymarket"], sort
    trending = [m.id for m in MarketIndexImpl.rank_explore(pool, "trending")]
    assert [i for i in trending if i.startswith("polymarket")] == [f"polymarket:p{i}" for i in range(4)]


def test_explore_and_categories_routes():
    from app.api import markets
    from app.deps import get_container

    class _Idx:
        async def explore(self, category=None, sort="trending", limit=24, offset=0):
            self.args = (category, sort, limit, offset)
            return [mk(1, "q", change=2.0)], 42

        async def categories(self):
            return [{"key": "crypto", "label": "Crypto", "count": 3}]

    class C:
        market_index = _Idx()

    app = FastAPI()
    app.include_router(markets.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: C()
    client = TestClient(app)
    r = client.get("/api/markets/explore", params={"category": "crypto", "sort": "movers", "limit": 5, "offset": 10})
    assert r.status_code == 200 and r.headers["x-total-count"] == "42"
    assert r.json()[0]["change_24h"] == 2.0 and C.market_index.args == ("crypto", "movers", 5, 10)
    assert client.get("/api/markets/explore", params={"sort": "random"}).status_code == 422
    assert client.get("/api/markets/categories").json() == [{"key": "crypto", "label": "Crypto", "count": 3}]


def test_explore_twin_drop_is_fast(tmp_path):
    poly = [mk(i, f"Will team {i} win the {i % 7} cup in 2027 season final?", v24=1000 + i) for i in range(1100)]
    kal = [mk(f"K{i}", f"Will candidate {i} lead poll number {i % 9} in 2027?", venue="kalshi", v24=500 + i)
           for i in range(400)]
    t = time.perf_counter()
    out = MarketIndexImpl.drop_kalshi_twins(poly + kal)
    assert len(out) == 1500 and time.perf_counter() - t < 1.5


# ============================================================ Polymarket positions
def _positions_transport(calls: list[str]):
    positions = json.loads((FIX / "polymarket_positions_v2.json").read_text())
    gamma = json.loads((FIX / "gamma_markets_by_condition.json").read_text())

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path == "/v2/positions":
            assert req.url.params["user"] == WALLET
            return httpx.Response(200, json=positions)
        if req.url.path == "/markets":
            wanted = set(req.url.params.get_list("condition_ids"))
            return httpx.Response(200, json=[m for m in gamma if m["conditionId"] in wanted])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_polymarket_positions_mapping_from_recorded_fixture():
    calls: list[str] = []
    src = PolymarketPositionsSource(httpx.AsyncClient(transport=_positions_transport(calls)))
    drafts = asyncio.run(src.fetch(SourceAccount(address=WALLET.upper().replace("0X", "0x"))))
    assert calls == ["/v2/positions", "/markets"]
    assert len(drafts) == 3 and all(d.asset_class == "prediction" for d in drafts)
    top = drafts[0]
    assert top.symbol == "NO" and top.name.startswith("Will Elon Musk post 160-179")
    assert top.quantity == pytest.approx(630.9) and top.price_usd == pytest.approx(0.993)
    assert top.market_id == "polymarket:7494389" and top.price_key == "mkt:polymarket:7494389:1"
    assert top.logo_url.startswith("https://polymarket-upload.s3")
    unlinked = [d for d in drafts if d.market_id is None]
    assert len(unlinked) == 1 and unlinked[0].price_key.startswith("mkt:condition:")


def test_position_mapping_v1_shape_and_labels():
    row = {"conditionId": "0xABC", "size": 10, "curPrice": 0.25, "currentValue": 2.5, "outcome": "Kansas City Chiefs",
           "outcomeIndex": 0, "title": "Super Bowl winner?", "icon": "https://i/x.png"}
    d = position_draft(row, {"0xabc": "55"})
    assert d.symbol == "KANSAS CITY" and d.market_id == "polymarket:55" and d.price_key == "mkt:polymarket:55:0"
    assert position_draft({**row, "currentValue": 0}, {}) is None  # lost / closed positions are skipped
    assert outcome_symbol("Yes") == "YES" and outcome_symbol(None) == "YES"
    with pytest.raises(SourceError):
        validate_evm_address("0x123")


def test_connect_polymarket_creates_prediction_holdings(tmp_path, monkeypatch):
    db = dbmod.Database(tmp_path / "p.db")
    monkeypatch.setattr(dbmod, "_db", db)
    svc = PortfolioServiceImpl(_Container(tmp_path))
    calls: list[str] = []
    svc.sources["polymarket"] = PolymarketPositionsSource(httpx.AsyncClient(transport=_positions_transport(calls)))

    class _NoPrices:
        async def quotes(self, keys):
            return {}

    svc.prices = _NoPrices()
    acc = asyncio.run(svc.connect("s1", ConnectRequest(provider="polymarket", address=WALLET)))
    assert acc.provider == "polymarket" and acc.status == "ok" and acc.holdings_count == 3
    assert acc.value_usd == pytest.approx(626.4837 + 491.8421 + 441.1586, abs=0.05)
    p = asyncio.run(svc.get_portfolio("s1"))
    assert len({h.id for h in p.holdings}) == 3  # three "NO" shares stay three holdings
    assert {h.symbol for h in p.holdings} == {"NO"} and all(h.logo_url for h in p.holdings)
    assert {h.market_id for h in p.holdings} == {"polymarket:7494389", "polymarket:7411783", None}
    with pytest.raises(SourceError):
        asyncio.run(svc.connect("s1", ConnectRequest(provider="polymarket", address="not-a-wallet")))
    db.close()


def test_market_share_prices_from_index():
    m = mk(7, "q", p=0.40, change=5.0)
    prices = MarketSharePrices(lambda mid: m if mid == "polymarket:7" else None)
    q = asyncio.run(prices.quotes(["polymarket:7:0", "polymarket:7:1", "polymarket:8:0", "garbage"]))
    assert q["polymarket:7:0"].price_usd == pytest.approx(0.40)
    assert q["polymarket:7:1"].price_usd == pytest.approx(0.60)
    assert q["polymarket:7:0"].change_24h_pct == pytest.approx((0.40 / 0.35 - 1) * 100, abs=1e-3)
    assert set(q) == {"polymarket:7:0", "polymarket:7:1"}


# ============================================================ demo predictions
def test_demo_predictions_from_live_markets():
    markets = [
        mk("fed", "Fed cut in January?", cat="economy", p=0.3, v24=500_000, image="https://img/fed.png",
           event="polymarket:e1"),
        mk("fed2", "Fed hike in January?", cat="economy", p=0.2, v24=400_000, event="polymarket:e1"),
        mk("btc", "Bitcoin above $120k on Dec 31?", cat="crypto", p=0.6, v24=300_000),
        mk("ai", "OpenAI IPO in 2027?", cat="tech", p=0.25, v24=100_000),
        mk("kal", "Kalshi only", venue="kalshi", cat="politics", p=0.5, v24=9e6),
        mk("far", "Long-dated", cat="politics", p=0.5, v24=9e6, end_days=900),
        mk("cheap", "Long shot", cat="economy", p=0.03, v24=9e6),
    ]
    drafts = demo_prediction_drafts(markets, NOW)
    assert [d.market_id for d in drafts] == ["polymarket:fed", "polymarket:btc", "polymarket:ai"]
    assert [d.symbol for d in drafts] == ["YES", "NO", "YES"]
    assert drafts[1].price_usd == pytest.approx(0.4) and drafts[1].price_key == "mkt:polymarket:btc:1"
    assert all(100 < d.quantity * d.price_usd < 600 for d in drafts)
    assert drafts[0].logo_url == "https://img/fed.png"
    assert [a.label for a in demo_accounts(markets)][-1] == "Polymarket"
    assert "Polymarket" not in [a.label for a in demo_accounts()]  # no index yet: no prediction account


def test_prediction_holdings_do_not_change_the_risk_key():
    def h(sym, cls, qty):
        return Holding(id=sym + cls, account_id="a", symbol=sym, name=sym, asset_class=cls, quantity=qty,
                       price_usd=1, value_usd=qty, source="demo")

    base = [h("NVDA", "equity", 10)]
    with_bets = base + [h("YES", "prediction", 1000)]
    assert portfolio_hash(Portfolio(accounts=[], holdings=base, total_value_usd=10)) == portfolio_hash(
        Portfolio(accounts=[], holdings=with_bets, total_value_usd=1010))


# ============================================================ logos
def test_logo_resolver_sources_and_cache():
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(str(req.url))
        if "parqet" in req.url.host and req.url.path.endswith(("/NVDA", "/VWRL.L")):
            return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        if "financialmodelingprep" in req.url.host and req.url.path.endswith("/OBSC.png"):
            return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        return httpx.Response(404)

    res = LogoResolver(httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run():
        out = await res.logos([
            ("NVDA", "equity", "yahoo:NVDA"),
            ("VWRL", "etf", "yahoo:VWRL.L"),
            ("OBSC", "equity", "yahoo:OBSC"),
            ("NONE", "equity", "yahoo:NONE"),
            ("SOL", "crypto", "jup:So11111111111111111111111111111111111111112"),
            ("BONK", "crypto", "cg:bonk"),
            ("USD", "cash", "usd:1"),
            ("GBP", "cash", "yahoo:GBPUSD=X"),
            ("YES", "prediction", "mkt:polymarket:1:0"),
        ])
        assert out[0] == "https://assets.parqet.com/logos/symbol/NVDA?format=png"
        assert out[1] == "https://assets.parqet.com/logos/symbol/VWRL.L?format=png"
        assert out[2] == "https://financialmodelingprep.com/image-stock/OBSC.png"
        assert out[3] is None
        assert out[4].endswith("/4128/large/solana.png") and out[5].endswith("/bonk.jpg")
        assert out[6:] == [None, None, None]
        n = len(hits)
        await res.logos([("NVDA", "equity", "yahoo:NVDA"), ("NONE", "equity", "yahoo:NONE")])
        assert len(hits) == n  # hits and misses are cached

    asyncio.run(run())


# ============================================================ history
def test_combine_scales_each_path_to_todays_value():
    end, step = 1_000_000, 100
    series = [(end - 1000, 50.0), (end - 500, 100.0)]  # doubled half-way through the window
    pts = combine([(200.0, series), (300.0, [])], end - 1000, end, step)
    assert pts[0].t == end - 1000 and pts[-1].t == end and len(pts) == 11
    assert pts[0].value_usd == pytest.approx(100.0 + 300.0)
    assert pts[-1].value_usd == pytest.approx(500.0)  # last point = today's total
    assert all(a.t < b.t for a, b in pairwise(pts))


class _FakePortfolio:
    def __init__(self, holdings, keys):
        self.holdings, self.keys = holdings, keys

    async def get_portfolio(self, session):
        return Portfolio(accounts=[], holdings=self.holdings, total_value_usd=sum(h.value_usd for h in self.holdings))

    async def price_keys(self, session):
        return self.keys


class _FakeIndex:
    async def history(self, market_id, interval="1w"):
        return [PricePoint(t=1, p=0.2), PricePoint(t=int(time.time()) - 3600, p=0.4)]


def test_history_service_shape_routing_and_cache(tmp_path):
    def h(i, sym, cls, value):
        return Holding(id=i, account_id="a", symbol=sym, name=sym, asset_class=cls, quantity=1, price_usd=value,
                       value_usd=value, source="demo")

    holdings = [h("1", "NVDA", "equity", 1000.0), h("2", "USD", "cash", 500.0), h("3", "NO", "prediction", 60.0),
                h("4", "BTC", "crypto", 400.0)]
    keys = {"1": "yahoo:NVDA", "2": "usd:1", "3": "mkt:polymarket:9:1", "4": "cg:bitcoin"}

    class C:
        settings = Settings(database_path=tmp_path / "h.db")
        portfolio = _FakePortfolio(holdings, keys)
        market_index = _FakeIndex()

    svc = PortfolioHistoryImpl(C())
    fetched: list[str] = []

    async def yahoo(symbol, spec):
        fetched.append(f"yahoo:{symbol}")
        return [(0, 50.0), (int(time.time()) - 3600, 100.0)]

    async def coingecko(cg_id, spec):
        fetched.append(f"cg:{cg_id}")
        return []  # throttled: falls back to Yahoo's BTC-USD

    svc._yahoo, svc._coingecko = yahoo, coingecko

    async def run():
        pts = await svc.history("s", "1W")
        spec = RANGES["1W"]
        assert len(pts) == spec.seconds // spec.step + 1
        assert pts[-1].value_usd == pytest.approx(1960.0)
        # start: NVDA at half (500), BTC at half (200), cash flat (500), NO share 0.8/0.6 of today (80)
        assert pts[0].value_usd == pytest.approx(500 + 500 + 80 + 200)
        assert sorted(fetched) == ["cg:bitcoin", "yahoo:BTC-USD", "yahoo:NVDA"]
        await svc.history("s", "1W")
        assert len(fetched) == 3  # served from cache
        await svc.aclose()

    asyncio.run(run())


def test_history_route():
    from app.api import portfolio
    from app.deps import get_container

    class _Hist:
        async def history(self, session, range_="1M"):
            assert range_ == "1D" and session == "sess"
            return [{"t": 1, "value_usd": 10.0}, {"t": 2, "value_usd": 11.5}]

    class C:
        portfolio_history = _Hist()

    app = FastAPI()
    app.include_router(portfolio.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: C()
    client = TestClient(app)
    r = client.get("/api/portfolio/history", params={"range": "1D"}, headers={"X-Sidereon-Session": "sess"})
    assert r.status_code == 200 and r.json() == [{"t": 1, "value_usd": 10.0}, {"t": 2, "value_usd": 11.5}]
    assert client.get("/api/portfolio/history", params={"range": "5Y"}).status_code == 422
