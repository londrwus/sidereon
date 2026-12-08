"""World (world.xyz): market provider, protection orders via the Order API + Lander, and wallet positions.

Fixtures in tests/fixtures/world are shaped like the response schemas in docs.world.xyz (metadata + order OpenAPI).
No live network: every call goes through an httpx.MockTransport.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.models import HedgeTxRequest, Market, SolanaMarketInfo
from app.providers.markets.world import CASH_MINT, WorldProvider, rules_text
from app.providers.portfolio.world_positions import position_draft, scan_wallet
from app.services.venues import world as venue_mod
from app.services.venues.world import USDC_MINT, WorldVenue, message_bytes

FIX = Path(__file__).parent / "fixtures" / "world"
KEY = "test-world-key"
WALLET = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
UNSIGNED = bytes([1]) + bytes(64) + b"\x80message-bytes-of-a-world-order"
SIGNED = bytes([1]) + bytes(range(64)) + b"\x80message-bytes-of-a-world-order"


def _fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _events() -> dict:
    data = _fixture("events.json")
    data["events"][1]["markets"][0]["closeTime"] = int(time.time()) + 600  # a 15-minute Up/Down window
    return data


class Recorder:
    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []

    def transport(self, routes: dict[str, object]) -> httpx.MockTransport:
        def handler(req: httpx.Request) -> httpx.Response:
            self.calls.append(req)
            url = str(req.url)
            for frag, resp in routes.items():
                if frag in url:
                    resp = resp(req) if callable(resp) else resp
                    return resp if isinstance(resp, httpx.Response) else httpx.Response(200, json=resp)
            return httpx.Response(404, json={"msg": "not found"})

        return httpx.MockTransport(handler)


def _world_market(**kw) -> Market:
    base = {
        "id": "world:WXFIFAWCM26-26JUN15ESPFRA-ESP", "venue": "world", "question": "Spain vs France: Spain",
        "url": "https://world.xyz/event/WXFIFAWCM26-26JUN15ESPFRA", "category": "sports", "prob_yes": 0.42,
        "prob_adj": 0.42, "confidence": 0.5, "spread": 0.02, "volume_24h_usd": 21000.0,
        "solana": SolanaMarketInfo(yes_mint="EspYes11111111111111111111111111111111111111",
                                   no_mint="EspNo111111111111111111111111111111111111111", tradable=True),
    }
    return Market(**{**base, **kw})


class FakeIndex:
    def __init__(self, markets: list[Market]) -> None:
        self.by_id = {m.id: m for m in markets}

    async def all_markets(self) -> list[Market]:
        return list(self.by_id.values())

    async def get(self, market_id: str) -> Market | None:
        return self.by_id.get(market_id)

    def get_cached(self, market_id: str) -> Market | None:
        return self.by_id.get(market_id)


def _container(markets: list[Market], key: str | None = KEY, **settings) -> SimpleNamespace:
    s = SimpleNamespace(world_api_key=key, world_fee_account=None, world_platform_fee_scale=0,
                        solana_cluster="devnet", solana_rpc_url="http://localhost", helius_api_key=None, **settings)
    return SimpleNamespace(settings=s, market_index=FakeIndex(markets))


# ------------------------------------------------------------------------------------------------ market provider
def test_provider_parses_events_into_solana_markets():
    rec = Recorder()

    async def run():
        async with httpx.AsyncClient(transport=rec.transport({"/api/v1/events": _events()})) as http:
            ms = await WorldProvider(http, KEY).fetch_markets(50)
        assert [m.id for m in ms] == ["world:WXFIFAWCM26-26JUN15ESPFRA-ESP", "world:WXFIFAWCM26-26JUN15ESPFRA-FRA"]
        esp, fra = ms
        assert esp.venue == "world" and esp.prob_yes == pytest.approx(0.42) and esp.spread == pytest.approx(0.02)
        assert esp.question == "Spain vs France: Spain" and esp.outcome_label == "Spain"
        assert esp.url == "https://world.xyz/event/WXFIFAWCM26-26JUN15ESPFRA"
        assert esp.event_id == fra.event_id == "world:WXFIFAWCM26-26JUN15ESPFRA" and esp.mutually_exclusive
        assert esp.category == "sports" and "wxfifawcm26" in esp.tags
        assert esp.solana.tradable and esp.solana.no_mint == "EspNo111111111111111111111111111111111111111"
        assert esp.volume_usd == 120000 and esp.volume_24h_usd == 21000 and esp.liquidity_usd == 50000
        assert esp.image == "https://img.world.xyz/fifa/esp-fra.png" and esp.end_date.year == 2100
        assert "Spain wins" in esp.description and "UTC" in esp.description
        # a market quoted only on the NO book: YES bid/ask implied as 1 - NO ask / 1 - NO bid
        assert fra.prob_yes == pytest.approx(0.35)
        req = rec.calls[0]
        assert req.headers["x-api-key"] == KEY
        q = parse_qs(urlparse(str(req.url)).query)
        assert q["withNestedMarkets"] == ["true"] and q["status"] == ["active"]

    asyncio.run(run())


def test_provider_without_key_is_off_and_never_calls_the_api():
    rec = Recorder()

    async def run():
        async with httpx.AsyncClient(transport=rec.transport({})) as http:
            p = WorldProvider(http, None)
            assert not p.enabled
            assert await p.fetch_markets(10) == []
            assert await p.history("X", "1w") == []
            assert await p.quote(_world_market()) is None
        assert rec.calls == []

    asyncio.run(run())


def test_provider_quote_and_history():
    rec = Recorder()
    routes = {"/orderbook": _fixture("orderbook.json"), "/percentage-history": _fixture("percentage_history.json")}

    async def run():
        async with httpx.AsyncClient(transport=rec.transport(routes)) as http:
            p = WorldProvider(http, KEY)
            q = await p.quote(_world_market())
            assert q.prob_yes == pytest.approx(0.45) and q.spread == pytest.approx(0.02)
            assert [o.price for o in q.outcomes] == [pytest.approx(0.45), pytest.approx(0.55)]
            hist = await p.history("WXFIFAWCM26-26JUN15ESPFRA-ESP", "1d")
            assert [(h.t, h.p) for h in hist] == [(1765000000, 0.4), (1765003600, 0.425)]
        hq = parse_qs(urlparse(str(rec.calls[-1].url)).query)
        assert int(hq["endTs"][0]) - int(hq["startTs"][0]) == 86400 and hq["resolution"] == ["900"]

    asyncio.run(run())


def test_rules_text_fills_tokens():
    rules = {"template": "{a} at {t}", "tokens": {"a": {"type": "string", "value": "Spain"},
                                                  "t": {"type": "timestamp", "value": 0}}}
    assert rules_text(rules) == "Spain at 1970-01-01 00:00 UTC"


def test_index_ingests_world_only_with_a_key(tmp_path):
    from app.services.market_index import MarketIndexImpl

    def handler(req: httpx.Request) -> httpx.Response:
        if "api.world.xyz" in str(req.url):
            return httpx.Response(200, json=_events())
        if "gamma-api" in str(req.url) or "kalshi" in str(req.url):
            return httpx.Response(200, json=[] if "gamma-api" in str(req.url) else {"events": [], "cursor": ""})
        return httpx.Response(404, json={})

    class C:
        def __init__(self, key):
            self.settings = Settings(database_path=tmp_path / f"{key}.db", market_ingest_limit=100, world_api_key=key)

    async def run(key):
        idx = MarketIndexImpl(C(key))
        await idx._http.aclose()
        idx._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        idx.polymarket._http = idx.kalshi._http = idx.jupiter._http = idx._http
        idx.world.api._http = idx._http
        await idx.refresh()
        await asyncio.gather(*idx._bg, return_exceptions=True)
        return idx

    keyed = asyncio.run(run(KEY))
    assert "world:WXFIFAWCM26-26JUN15ESPFRA-ESP" in {m.id for m in keyed._markets}
    assert keyed.providers["world"] is keyed.world
    keyless = asyncio.run(run(None))
    assert not [m for m in keyless._markets if m.venue == "world"]


# ------------------------------------------------------------------------------------------------ protection
def _order_routes(rec_body: dict) -> dict:
    order = _fixture("order.json")
    order["transaction"] = base64.b64encode(UNSIGNED).decode()

    def lander(req: httpx.Request) -> httpx.Response:
        rec_body.update(json.loads(req.content))
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "5igWorldSig"})

    return {"quote-api.world.xyz/order": order, "lander.world.xyz": lander}


def test_world_order_then_send_through_lander(monkeypatch):
    rec, lander_body = Recorder(), {}
    client = httpx.AsyncClient(transport=rec.transport(_order_routes(lander_body)))
    monkeypatch.setattr(venue_mod, "get_client", lambda *a, **k: client)
    venue = WorldVenue(_container([_world_market()]))

    async def run():
        req = HedgeTxRequest(market_id="world:WXFIFAWCM26-26JUN15ESPFRA-ESP", side="no", shares=20, wallet=WALLET,
                             venue="world")
        tx = await venue.transaction(req, _world_market())
        assert tx.venue == "world" and tx.transaction_b64 == base64.b64encode(UNSIGNED).decode()
        assert "USDC" in tx.note and "NO" in tx.note
        q = parse_qs(urlparse(str(rec.calls[0].url)).query)
        assert rec.calls[0].headers["x-api-key"] == KEY
        assert q["inputMint"] == [USDC_MINT] and q["outputMint"] == ["EspNo111111111111111111111111111111111111111"]
        assert q["userPublicKey"] == [WALLET] and q["dynamicComputeUnitLimit"] == ["true"]
        assert q["transactionVersion"] == ["v0"] and "platformFeeScale" not in q
        assert int(q["amount"][0]) == 12_040_000  # 20 NO at the 59c ask + 2% buffer = 12.04 USDC

        sig = await venue.send(base64.b64encode(SIGNED).decode())
        assert sig == "5igWorldSig"
        assert lander_body["method"] == "sendTransaction"
        assert lander_body["params"][1] == {"encoding": "base64", "skipPreflight": True}
        assert rec.calls[-1].headers["x-api-key"] == KEY
        with pytest.raises(ValueError, match="Unknown or expired"):
            await venue.send(base64.b64encode(SIGNED).decode())  # one order, one submission

    asyncio.run(run())


def test_send_refuses_transactions_it_did_not_build(monkeypatch):
    rec = Recorder()
    client = httpx.AsyncClient(transport=rec.transport({}))
    monkeypatch.setattr(venue_mod, "get_client", lambda *a, **k: client)
    venue = WorldVenue(_container([]))

    async def run():
        with pytest.raises(ValueError, match="Unknown or expired"):
            await venue.send(base64.b64encode(bytes([1]) + bytes(64) + b"\x80someone-elses-tx").decode())
        with pytest.raises(ValueError):
            await venue.send("not base64 !!")

    asyncio.run(run())
    assert rec.calls == []


def test_builder_fee_only_when_configured(monkeypatch):
    rec = Recorder()
    client = httpx.AsyncClient(transport=rec.transport(_order_routes({})))
    monkeypatch.setattr(venue_mod, "get_client", lambda *a, **k: client)
    c = _container([_world_market()])
    c.settings.world_fee_account, c.settings.world_platform_fee_scale = "FeeAta1111111111111111111111111111111111111", 50
    venue = WorldVenue(c)

    async def run():
        await venue.transaction(HedgeTxRequest(market_id="world:X", side="yes", shares=5, wallet=WALLET), _world_market())

    asyncio.run(run())
    q = parse_qs(urlparse(str(rec.calls[0].url)).query)
    assert q["platformFeeScale"] == ["50"] and q["feeAccount"] == ["FeeAta1111111111111111111111111111111111111"]
    assert venue.status()["builder_fee"]


def test_no_key_is_honest_and_offline(monkeypatch):
    rec = Recorder()
    client = httpx.AsyncClient(transport=rec.transport({}))
    monkeypatch.setattr(venue_mod, "get_client", lambda *a, **k: client)
    venue = WorldVenue(_container([_world_market()], key=None))

    async def run():
        tx = await venue.transaction(HedgeTxRequest(market_id="world:X", side="yes", shares=5, wallet=WALLET),
                                     _world_market())
        assert tx.transaction_b64 is None and "world.xyz" in tx.note
        assert await venue.executable(_world_market()) == (False, venue_mod.NOT_CONNECTED)
        poly = _world_market(id="polymarket:1", venue="polymarket", solana=None)
        assert await venue.executable(poly) is None
        with pytest.raises(PermissionError):
            await venue.send(base64.b64encode(SIGNED).decode())

    asyncio.run(run())
    assert rec.calls == [] and venue.status() == {"venue": "world", "enabled": False, "trading": False,
                                                  "builder_fee": False, "settlement_mint": CASH_MINT}


def test_order_errors_become_plain_notes(monkeypatch):
    client = httpx.AsyncClient(transport=Recorder().transport(
        {"quote-api.world.xyz/order": httpx.Response(400, json={"msg": "Route not found", "code": "route_not_found"})}))
    monkeypatch.setattr(venue_mod, "get_client", lambda *a, **k: client)
    venue = WorldVenue(_container([_world_market()]))
    tx = asyncio.run(venue.transaction(HedgeTxRequest(market_id="world:X", side="yes", shares=5, wallet=WALLET),
                                       _world_market()))
    assert tx.transaction_b64 is None and "liquidity" in tx.note


def test_routes_polymarket_twin_to_world():
    poly = Market(id="polymarket:9", venue="polymarket", question="Will Spain beat France on June 15?",
                  url="https://polymarket.com/event/esp-fra", prob_yes=0.4, prob_adj=0.4, confidence=0.5)
    twin = _world_market(id="world:ESP", question="Will Spain beat France on June 15?")
    other = _world_market(id="world:BTC", question="Bitcoin above $150,000 on December 31?")
    venue = WorldVenue(_container([twin, other]))
    assert asyncio.run(venue.route(poly)).id == "world:ESP"
    ok, note = asyncio.run(venue.executable(poly))
    assert ok and "matching World market" in note


def test_hedge_service_dispatches_world(monkeypatch):
    from app.services.hedge import HedgeServiceImpl

    market = _world_market()
    svc = HedgeServiceImpl(_container([market]))
    calls = []

    async def fake_tx(req, m):
        calls.append((req.venue, m.id if m else None))
        return SimpleNamespace(venue="world")

    monkeypatch.setattr(svc.world, "transaction", fake_tx)
    asyncio.run(svc._outcome_tx(HedgeTxRequest(market_id=market.id, side="yes", shares=10, wallet=WALLET)))
    assert calls == [(None, market.id)]

    async def fake_event(session, market_id):
        a = SimpleNamespace(total=10_000.0)
        ev = SimpleNamespace(dollar_delta=-2_000.0, impact_yes_usd=-1_160.0, impact_no_usd=840.0)
        return a, ev, market

    monkeypatch.setattr(svc, "_event", fake_event)
    q = asyncio.run(svc._outcome_hedge("s", market.id, 0.5, 500.0))
    assert q.venue == "world" and q.executable_on_solana and "World" in q.note
    assert asyncio.run(svc.solana_tradable(market))


def test_world_api_routes(monkeypatch):
    from app.api import world as world_api
    from app.deps import get_container

    client_http = httpx.AsyncClient(transport=Recorder().transport({}))
    monkeypatch.setattr(venue_mod, "get_client", lambda *a, **k: client_http)
    c = SimpleNamespace(hedge=SimpleNamespace(world=WorldVenue(_container([]))))
    app = FastAPI()
    app.include_router(world_api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    client = TestClient(app)
    assert client.get("/api/world/status").json()["enabled"] is True
    stranger = bytes([1]) + bytes(range(64)) + b"\x80a-transaction-this-server-never-built"
    r = client.post("/api/world/send", json={"transaction": base64.b64encode(stranger).decode()})
    assert r.status_code == 400 and "expired" in r.json()["detail"]


def test_message_bytes_skips_signatures():
    assert message_bytes(UNSIGNED) == message_bytes(SIGNED) == b"\x80message-bytes-of-a-world-order"
    two = bytes([2]) + bytes(128) + b"msg"
    assert message_bytes(two) == b"msg"
    with pytest.raises(ValueError):
        message_bytes(bytes([1]) + bytes(10))


# ------------------------------------------------------------------------------------------------ positions
def test_positions_become_prediction_holdings():
    rows = _fixture("positions.json")["positions"]
    d = position_draft(rows[0])
    assert d.symbol == "NO" and d.quantity == pytest.approx(25.0) and d.price_usd == pytest.approx(0.58)
    assert d.market_id == "world:WXFIFAWCM26-26JUN15ESPFRA-ESP"
    assert d.price_key == "mkt:world:WXFIFAWCM26-26JUN15ESPFRA-ESP:1" and d.asset_class == "prediction"
    assert position_draft(rows[1]) is None  # settling, no live quote: not shown at a made-up price


def test_wallet_scan_with_key_uses_positions_api():
    rec = Recorder()

    async def rpc(method, params):
        raise AssertionError("no RPC needed with a key")

    async def run():
        async with httpx.AsyncClient(transport=rec.transport({"/api/v1/positions": _fixture("positions.json")})) as http:
            return await scan_wallet(http, KEY, [WALLET], [], rpc)

    scan = asyncio.run(run())
    assert [d.market_id for d in scan.drafts] == ["world:WXFIFAWCM26-26JUN15ESPFRA-ESP"]
    assert scan.mints == {"EspNo111111111111111111111111111111111111111", "BtcUpSettled1111111111111111111111111111111"}
    assert parse_qs(urlparse(str(rec.calls[0].url)).query)["wallet"] == [WALLET]


def test_wallet_scan_without_key_detects_world_tokens_on_chain():
    world_mint, fake_mint, other = "WorldMint111", "SpoofMint111", "RandomMint111"

    def mint_account(uri: str | None):
        ext = [{"extension": "tokenMetadata", "state": {"uri": uri, "name": "x"}}] if uri else []
        return {"data": {"parsed": {"type": "mint", "info": {"decimals": 6, "extensions": ext}}}}

    async def rpc(method, params):
        assert method == "getMultipleAccounts" and params[1] == {"encoding": "jsonParsed"}
        accounts = {world_mint: mint_account(f"https://m.world.xyz/{world_mint}"),
                    fake_mint: mint_account(f"https://m.world.xyz/{fake_mint}"), other: mint_account("https://x.io/a")}
        return {"value": [accounts[m] for m in params[0]]}

    routes = {f"m.world.xyz/{world_mint}": {"name": "BTC Up", "symbol": "BTC-UP", "description": "BTC/USD closes up"},
              f"m.world.xyz/{fake_mint}": httpx.Response(404)}

    async def run():
        async with httpx.AsyncClient(transport=Recorder().transport(routes)) as http:
            return await scan_wallet(http, None, [WALLET], [world_mint, fake_mint, other], rpc)

    scan = asyncio.run(run())
    assert scan.drafts == [] and world_mint in scan.mints and other not in scan.mints
    assert scan.note == "1 World position (BTC Up): values show once World is connected"


def test_wallet_scan_never_raises():
    async def rpc(method, params):
        raise RuntimeError("rpc down")

    async def run():
        async with httpx.AsyncClient(transport=Recorder().transport({})) as http:
            return await scan_wallet(http, None, [WALLET], ["Mint1"], rpc)

    scan = asyncio.run(run())
    assert scan.drafts == [] and scan.mints == set() and scan.note is None


def test_history_plan_stays_within_api_limits():
    from app.providers.markets.world import INTERVALS, MAX_POINTS_PER_CALL, RESOLUTIONS, history_plan

    end = 1_800_000_000
    for lookback in [*(v for v in INTERVALS.values() if v), 300 * 86400, 2 * 365 * 86400, 30]:
        res, windows = history_plan(end - lookback, end)
        assert res in RESOLUTIONS
        assert windows[0][0] == end - lookback and windows[-1][1] == end
        assert all((hi - lo) / res < MAX_POINTS_PER_CALL for lo, hi in windows)
    assert history_plan(end - 86400, end)[0] == 900
    assert len(history_plan(end - 300 * 86400, end)[1]) == 2


def test_history_of_a_young_market_starts_at_its_open():
    rec = Recorder()
    routes = {"/percentage-history": _fixture("percentage_history.json")}

    async def run():
        async with httpx.AsyncClient(transport=rec.transport(routes)) as http:
            p = WorldProvider(http, KEY)
            p._open_ts["YOUNG"] = int(time.time()) - 12 * 3600
            assert len(await p.history("YOUNG", "1m")) == 2
        q = parse_qs(urlparse(str(rec.calls[-1].url)).query)
        span = int(q["endTs"][0]) - int(q["startTs"][0])
        assert abs(span - 12 * 3600) < 60 and q["resolution"] == ["300"]

    asyncio.run(run())
