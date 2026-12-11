"""PortfolioService with stubbed prices (offline), API routes, and an opt-in live smoke test."""

from __future__ import annotations

import asyncio
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import db as dbmod
from app.core.config import Settings
from app.domain.models import ConnectRequest, ManualAccountRequest, ManualHolding
from app.providers.portfolio.base import SourceError
from app.providers.prices.base import AssetInfo, Quote
from app.services.portfolio import PortfolioServiceImpl


class _Prices:
    def __init__(self, table: dict[str, Quote]):
        self.table = table

    async def quotes(self, keys):
        return {k: self.table[k] for k in keys if k in self.table}


class _Resolver:
    async def resolve_many(self, symbols):
        return {s: AssetInfo(s, f"{s} Inc", "equity", f"yahoo:{s}") for s in symbols}


class _Logos:
    async def logos(self, items):
        return [f"https://logo.test/{sym}.png" if cls in ("equity", "etf") else None for sym, cls, _ in items]


class _Container:
    def __init__(self, tmp_path):
        self.settings = Settings(database_path=tmp_path / "p.db")


@pytest.fixture
def service(tmp_path, monkeypatch):
    db = dbmod.Database(tmp_path / "p.db")
    monkeypatch.setattr(dbmod, "_db", db)
    svc = PortfolioServiceImpl(_Container(tmp_path))
    svc.prices = _Prices(
        {
            "cg:bitcoin": Quote(100_000.0, 10.0),
            "yahoo:NVDA": Quote(200.0, -5.0),
            "yahoo:AAPL": Quote(150.0, 0.0),
        }
    )
    svc.resolver = _Resolver()
    svc.logos = _Logos()
    yield svc
    db.close()


def test_demo_portfolio_prices_and_weights(service):
    p = asyncio.run(service.load_demo("s1"))
    assert {a.label for a in p.accounts} == {"Phantom", "Solflare", "Trading 212", "IBKR"}
    by = {h.symbol: h for h in p.holdings}
    assert by["BTC"].price_usd == 100_000.0 and by["BTC"].value_usd == pytest.approx(15_000.0)
    assert by["VWRL"].price_usd > 0  # static fallback when no live quote
    assert sum(h.weight for h in p.holdings) == pytest.approx(1.0, abs=1e-4)
    assert p.total_value_usd == pytest.approx(sum(h.value_usd for h in p.holdings), abs=0.05)
    assert sum(a.value_usd for a in p.accounts) == pytest.approx(p.total_value_usd, abs=0.05)
    # reloading the demo replaces it instead of duplicating
    p2 = asyncio.run(service.load_demo("s1"))
    assert len(p2.accounts) == 4 and len(p2.holdings) == len(p.holdings)
    assert asyncio.run(service.get_portfolio("other")).holdings == []


def test_change_24h_math(service):
    asyncio.run(service.add_manual("s1", ManualAccountRequest(holdings=[ManualHolding(symbol="NVDA", quantity=10)])))
    p = asyncio.run(service.get_portfolio("s1"))
    assert p.total_value_usd == 2000.0
    assert p.change_24h_usd == pytest.approx(2000 - 2000 / 0.95, abs=0.01)
    assert p.change_24h_pct == pytest.approx(-5.0, abs=1e-3)


def test_manual_csv_remove_and_sync(service):
    acc = asyncio.run(
        service.add_manual(
            "s1",
            ManualAccountRequest(
                label="Mine",
                holdings=[ManualHolding(symbol="nvda", quantity=1), ManualHolding(symbol="NVDA", quantity=2)],
            ),
        )
    )
    assert acc.holdings_count == 1 and acc.value_usd == 600.0
    csv_acc = asyncio.run(service.import_csv("s1", b"ticker,shares\nAAPL,4\n", None))
    assert csv_acc.provider == "csv" and csv_acc.value_usd == 600.0
    synced = asyncio.run(service.sync("s1", csv_acc.id))
    assert synced.status == "ok" and synced.holdings_count == 1
    asyncio.run(service.remove("s1", acc.id))
    with pytest.raises(LookupError):
        asyncio.run(service.remove("s1", acc.id))
    with pytest.raises(LookupError):
        asyncio.run(service.sync("s2", csv_acc.id))  # other session cannot touch it


def test_connect_validation_and_failed_sync_is_reported(service):
    with pytest.raises(SourceError):
        asyncio.run(service.connect("s1", ConnectRequest(provider="solana", address="not-an-address")))
    with pytest.raises(SourceError):
        asyncio.run(service.connect("s1", ConnectRequest(provider="trading212")))
    with pytest.raises(SourceError):
        asyncio.run(service.connect("s1", ConnectRequest(provider="evm", address="0xabc")))

    class _Broken:
        provider = "trading212"

        async def fetch(self, account):
            assert account.credentials == {"api_key": "KEY", "api_secret": "SECRET"}
            raise SourceError("Trading 212 rejected the API key (HTTP 401)")

    service.sources["trading212"] = _Broken()
    acc = asyncio.run(service.connect("s1", ConnectRequest(provider="trading212", api_key="KEY", api_secret="SECRET")))
    assert acc.status == "error" and "401" in acc.error
    raw = service.db.execute("SELECT secret_ref FROM accounts WHERE id=?", (acc.id,))[0][0]
    assert "KEY" not in raw and "SECRET" not in raw


def test_connecting_the_same_wallet_again_resyncs_instead_of_adding(service):
    class _Wallet:
        provider = "solana"
        calls = 0

        async def fetch(self, account):
            _Wallet.calls += 1
            return []

    async def no_link(acc):
        return None

    service.sources["solana"] = _Wallet()
    service._link_phoenix = no_link
    addr = "So11111111111111111111111111111111111111112"
    first = asyncio.run(service.connect("s1", ConnectRequest(provider="solana", address=addr, label="Phantom")))
    again = asyncio.run(service.connect("s1", ConnectRequest(provider="solana", address=addr, label="Phantom")))
    assert again.id == first.id and _Wallet.calls == 2
    assert [a.id for a in service.db.accounts.list("s1") if a.provider == "solana"] == [first.id]
    other = asyncio.run(service.connect("s2", ConnectRequest(provider="solana", address=addr, label="Phantom")))
    assert other.id != first.id  # sessions stay separate


def test_portfolio_and_account_routes(service):
    from app.api import accounts, portfolio
    from app.deps import get_container

    class C:
        pass

    C.portfolio = service
    app = FastAPI()
    app.include_router(portfolio.router, prefix="/api")
    app.include_router(accounts.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: C()
    client = TestClient(app)
    h = {"X-Sidereon-Session": "route-test"}
    assert client.post("/api/portfolio/demo", headers=h).json()["total_value_usd"] > 0
    r = client.post(
        "/api/accounts/import-csv",
        headers=h,
        files={"file": ("pos.csv", b"symbol,quantity\nAAPL,2\n")},
        data={"label": "Broker"},
    )
    assert r.status_code == 200 and r.json()["label"] == "Broker"
    assert (
        client.post("/api/accounts/import-csv", headers=h, files={"file": ("x.csv", b"a,b\n1,2\n")}).status_code == 400
    )
    acc = client.post("/api/accounts/manual", headers=h, json={"holdings": [{"symbol": "NVDA", "quantity": 1}]}).json()
    assert client.post(f"/api/accounts/{acc['id']}/sync", headers=h).json()["status"] == "ok"
    assert client.delete(f"/api/accounts/{acc['id']}", headers=h).json() == {"ok": True}
    assert client.delete(f"/api/accounts/{acc['id']}", headers=h).status_code == 404
    assert (
        client.post("/api/accounts/connect", headers=h, json={"provider": "solana", "address": "x"}).status_code == 400
    )
    port = client.get("/api/portfolio", headers=h).json()
    assert len(port["accounts"]) == 1 and all("weight" in x for x in port["holdings"])


@pytest.mark.skipif(not os.environ.get("SIDEREON_LIVE_TESTS"), reason="set SIDEREON_LIVE_TESTS=1 to hit live APIs")
def test_live_smoke(tmp_path):
    from app.services.market_index import MarketIndexImpl

    class C2:
        settings = Settings(database_path=tmp_path / "live.db", market_ingest_limit=300)
        embedder = None
        reranker = None

    async def run():
        idx = MarketIndexImpl(C2())
        assert await idx.refresh() > 50
        venues = {m.venue for m in await idx.all_markets()}
        assert venues == {"polymarket", "kalshi"}
        hits = await idx.search("bitcoin", 5)
        assert hits and await idx.history(hits[0].id, "1w")
        svc = PortfolioServiceImpl(C2())
        prices = await svc.prices.quotes(
            ["yahoo:NVDA", "cg:bitcoin", "jup:So11111111111111111111111111111111111111112"]
        )
        assert len(prices) == 3

    asyncio.run(run())


def test_real_account_replaces_demo_and_clear_demo(service):
    asyncio.run(service.load_demo("s1"))
    asyncio.run(service.add_manual("s1", ManualAccountRequest(holdings=[ManualHolding(symbol="NVDA", quantity=10)])))
    p = asyncio.run(service.get_portfolio("s1"))
    assert [a.provider for a in p.accounts] == ["manual"]
    asyncio.run(service.load_demo("s1"))
    p = asyncio.run(service.clear_demo("s1"))
    assert [a.provider for a in p.accounts] == ["manual"]
