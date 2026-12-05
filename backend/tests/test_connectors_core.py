"""Connector core: credential vault, connect-form validation, retry helper, registry/catalog, Solana and Trading 212
sources, and the generic connect flow through the service and API. No network: httpx.MockTransport everywhere."""

from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import db as dbmod
from app.core.config import Settings
from app.core.secrets import KEY_FILE_NAME, CredentialVault, resolve_key
from app.domain.models import ConnectRequest
from app.providers.portfolio.base import SourceAccount, SourceError
from app.providers.portfolio.connectors import (
    ConnectorContext,
    clean_values,
    request_with_retry,
    skip_note,
    split_addresses,
)
from app.providers.portfolio.registry import build_connectors, catalog, request_values
from app.providers.portfolio.solana_wallet import (
    STAKE_PROGRAM,
    TOKEN_2022_PROGRAM,
    TOKEN_PROGRAM,
    WSOL_MINT,
    SolanaWalletSource,
)
from app.providers.portfolio.trading212 import SPEC as T212_SPEC
from app.providers.portfolio.trading212 import Trading212Source
from app.providers.prices.base import AssetInfo, Quote
from app.providers.prices.jupiter import TokenMeta
from app.services.portfolio import PortfolioServiceImpl


async def _no_sleep(_s: float) -> None:
    return None


# ------------------------------------------------------------------ vault
def test_vault_roundtrip_key_file_and_legacy_reseal(tmp_path, monkeypatch):
    monkeypatch.delenv("SIDEREON_SECRET_KEY", raising=False)
    monkeypatch.delenv("SIDEREON_SECRET_KEY_FILE", raising=False)
    monkeypatch.setattr("app.core.secrets._configured_secret", lambda: None)
    db = dbmod.Database(tmp_path / "v.db")
    assert (tmp_path / KEY_FILE_NAME).exists()
    token = db.secrets.seal({"api_key": "SUPERSECRETKEY"})
    assert token.startswith("v2:") and "SUPERSECRETKEY" not in token
    assert db.secrets.open(token) == {"api_key": "SUPERSECRETKEY"}
    assert db.secrets.open("v2:garbage") is None
    # a row sealed by the old obfuscation scheme is readable and re-encrypted on the next start
    legacy = dbmod.SecretBox(db._secret_key()).seal({"api_key": "OLD"})
    db.accounts.add(dbmod.AccountRow(id="a1", session="s", provider="trading212", label="x", secret_ref=legacy))
    db.close()
    db2 = dbmod.Database(tmp_path / "v.db")
    ref = db2.execute("SELECT secret_ref FROM accounts WHERE id='a1'")[0][0]
    assert ref.startswith("v2:") and db2.secrets.open(ref) == {"api_key": "OLD"}
    db2.close()


def test_vault_key_from_env_passphrase_or_fernet_key(monkeypatch):
    monkeypatch.setenv("SIDEREON_SECRET_KEY", "correct horse battery staple")
    k1 = resolve_key(None)
    assert len(base64.urlsafe_b64decode(k1)) == 32 and resolve_key(None) == k1
    v = CredentialVault(k1)
    assert v.open(v.seal({"a": 1})) == {"a": 1}
    assert CredentialVault(resolve_key(None)).open(v.seal({"b": 2})) == {"b": 2}
    from cryptography.fernet import Fernet

    fk = Fernet.generate_key().decode()
    monkeypatch.setenv("SIDEREON_SECRET_KEY", fk)
    assert resolve_key(None) == fk.encode()


# ------------------------------------------------------------------ helpers
def test_clean_values_and_addresses():
    with pytest.raises(SourceError, match="API key"):
        clean_values(T212_SPEC, {})
    with pytest.raises(SourceError, match="one of"):
        clean_values(T212_SPEC, {"api_key": "abc", "env": "moon"})
    assert clean_values(T212_SPEC, {"api_key": "  abc ", "junk": "x"}) == {"api_key": "abc"}
    assert split_addresses("a, b\nc;a") == ["a", "b", "c"]
    with pytest.raises(SourceError):
        split_addresses(",".join(str(i) for i in range(30)))
    assert skip_note(dust=2, spam_tokens=0, nfts=1) == "2 dust, 1 nfts hidden" and skip_note(dust=0) is None


def test_request_with_retry_backs_off_on_429_then_succeeds():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"retry-after": "1"})
        return httpx.Response(200, json={"ok": True})

    slept: list[float] = []

    async def sleep(s: float) -> None:
        slept.append(s)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await request_with_retry(http, "GET", "https://x.test/", sleep=sleep)

    r = asyncio.run(run())
    assert r.status_code == 200 and len(calls) == 3 and len(slept) == 2 and min(slept) >= 1.0


# ------------------------------------------------------------------ registry / catalog
def _ctx(http=None):
    return ConnectorContext(settings=Settings(), http=http or httpx.AsyncClient(), yahoo=None, jupiter=None)


def test_catalog_shape_and_no_secret_defaults():
    conns = build_connectors(_ctx())
    assert {"trading212", "solana", "polymarket"} <= set(conns)
    cat = catalog(conns)
    for entry in cat:
        assert set(entry) >= {"key", "kind", "label", "logo", "fields", "instructions", "free"}
        assert entry["kind"] in ("broker", "wallet", "exchange") and entry["free"] is True
        for f in entry["fields"]:
            assert {"name", "label", "type", "secret", "help"} <= set(f)
            if f["secret"]:
                assert "default" not in f
    keys = [e["key"] for e in cat]
    assert len(keys) == len(set(keys))


def test_request_values_merges_legacy_shape():
    sol = build_connectors(_ctx())["solana"].spec
    assert request_values(sol, None, "ADDR", None, None) == {"addresses": "ADDR"}
    assert request_values(T212_SPEC, {"env": "demo"}, None, "K", "S") == {"env": "demo", "api_key": "K", "api_secret": "S"}
    with pytest.raises(SourceError):
        request_values(sol, None, None, "K", None)


# ------------------------------------------------------------------ Solana
OWNER = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
OWNER2 = "DRpbCBMxVnDK7maPM5tGv6MvB3v1sRMC86PZ8okm21hy"
JITO = "J1toso1uCk3RLmjorhTtrVwY9HJ7X8V9yYac6Y7kGCPn"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
GOOD = "GoodTokenMint1111111111111111111111111111111"
SPAM = "SpamTokenMint1111111111111111111111111111111"
DUST = "DustTokenMint1111111111111111111111111111111"
NOPRICE = "NoPriceMint11111111111111111111111111111111"
ILLQ = "IlliquidMint111111111111111111111111111111"


def _tok(mint: str, ui: float, decimals: int = 6) -> dict:
    return {"account": {"data": {"parsed": {"info": {"mint": mint, "tokenAmount": {
        "uiAmountString": str(ui), "decimals": decimals}}}}}}


def _solana_rpc(calls: list[str], rate_limit_first: bool = False):
    state = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        method, params = body["method"], body["params"]
        calls.append(method)
        state["n"] += 1
        if rate_limit_first and state["n"] == 1:
            return httpx.Response(429)
        if method == "getMultipleAccounts":
            return httpx.Response(200, json={"result": {"value": [{"lamports": 2_000_000_000}, None]}})
        if method == "getTokenAccountsByOwner":
            owner, program = params[0], params[1]["programId"]
            if owner == OWNER and program == TOKEN_PROGRAM:
                vals = [_tok(USDC, 150.0), _tok(JITO, 3.0, 9), _tok(SPAM, 1e6), _tok(DUST, 5.0), _tok(NOPRICE, 9.0), _tok(ILLQ, 1000.0),
                        _tok("NftMint111111111111111111111111111111111111", 1, 0)]
            elif owner == OWNER2 and program == TOKEN_2022_PROGRAM:
                vals = [_tok(GOOD, 10.0), _tok(USDC, 50.0)]
            else:
                vals = []
            return httpx.Response(200, json={"result": {"value": vals}})
        if method == "getProgramAccounts":
            assert params[0] == STAKE_PROGRAM
            memcmp = params[1]["filters"][1]["memcmp"]
            if memcmp["bytes"] == OWNER:  # same stake account matches staker and withdrawer: counted once
                return httpx.Response(200, json={"result": [{"pubkey": "Stake1", "account": {"lamports": 5_000_000_000}}]})
            return httpx.Response(200, json={"result": []})
        return httpx.Response(200, json={"error": {"code": -32601, "message": "nope"}})

    return handler


class _Jup:
    async def quotes(self, mints):
        table = {WSOL_MINT: 100.0, USDC: 1.0, JITO: 120.0, GOOD: 2.0, SPAM: 0.01, DUST: 0.05, ILLQ: 1.0}
        return {m: Quote(table[m], 1.5) for m in mints if m in table}

    async def token_meta(self, mints):
        meta = {
            GOOD: TokenMeta(GOOD, "good", "Good Token", 6, "https://icon/good.png", verified=True),
            SPAM: TokenMeta(SPAM, "FREE", "Claim airdrop", 6, None, verified=False),
            ILLQ: TokenMeta(ILLQ, "ILL", "Airdrop", 6, None, verified=True, liquidity_usd=50.0),
            JITO: TokenMeta(JITO, "JitoSOL", "Jito Staked SOL", 9, None, verified=True, tags=("lst",)),
        }
        return {m: meta[m] for m in mints if m in meta}


def test_solana_multi_address_tokens_stake_and_spam_filter():
    calls: list[str] = []

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_solana_rpc(calls, rate_limit_first=True))) as h:
            src = SolanaWalletSource(Settings(), h, _Jup(), sleep=_no_sleep)
            prepared = src.prepare({"addresses": f"{OWNER}\n{OWNER2}, {OWNER}"}, None)
            assert prepared.address == f"{OWNER},{OWNER2}" and prepared.credentials is None
            assert prepared.label.startswith("Solana ") and prepared.label.endswith("+1")
            return await src.fetch(SourceAccount(address=prepared.address))

    drafts = asyncio.run(run())
    by = {d.symbol: d for d in drafts}
    assert set(by) == {"SOL", "USDC", "JITOSOL", "GOOD", "SOL-STAKED"}
    assert by["SOL"].quantity == pytest.approx(2.0) and by["SOL"].price_key == f"jup:{WSOL_MINT}"
    assert by["USDC"].quantity == pytest.approx(200.0) and by["USDC"].asset_class == "stablecoin"
    assert by["JITOSOL"].name == "Jito Staked SOL" and by["JITOSOL"].price_usd == 120.0
    assert by["GOOD"].logo_url == "https://icon/good.png"
    assert by["SOL-STAKED"].quantity == pytest.approx(5.0) and "1 stake account" in by["SOL-STAKED"].name
    assert drafts.note == "1 dust, 1 spam tokens, 1 illiquid tokens, 1 unpriced tokens, 1 nfts hidden"
    assert calls.count("getMultipleAccounts") == 2  # first one was rate limited and retried
    assert calls.count("getProgramAccounts") == 4  # staker + withdrawer per address


def test_solana_validation_errors():
    src = SolanaWalletSource(Settings(), httpx.AsyncClient(), _Jup())
    with pytest.raises(SourceError, match="valid Solana"):
        src.prepare({"addresses": f"{OWNER}, nope"}, None)
    with pytest.raises(SourceError):
        src.prepare({}, None)


# ------------------------------------------------------------------ Trading 212
class _Yahoo:
    def __init__(self):
        self.searched: list[str] = []

    async def fx_to_usd(self, ccy):
        return {"USD": 1.0, "GBP": 1.25, "EUR": 1.1}.get((ccy or "USD").upper())

    async def quotes(self, syms):
        return {s: Quote(10.0) for s in syms if s in ("AAPL", "VUSA.L")}

    async def search(self, q):
        self.searched.append(q)
        return AssetInfo("ODD", "Odd plc", "equity", "yahoo:ODD.L") if q == "GB00ODD00001" else None


def _t212_handler(calls: list[str]):
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.url.host}{req.url.path}")
        assert req.headers["authorization"] == "Basic " + base64.b64encode(b"KEY123:SEC").decode()
        if req.url.host.startswith("live."):
            return httpx.Response(401)
        if req.url.path.endswith("/equity/positions"):
            if calls.count(f"{req.url.host}{req.url.path}") == 1:
                return httpx.Response(429, headers={"x-ratelimit-reset": "0"})
            return httpx.Response(200, json=[
                {"instrument": {"ticker": "AAPL_US_EQ", "isin": "US0378331005", "name": "Apple", "currency": "USD"},
                 "quantity": 2, "quantityInPies": 1, "currentPrice": 200,
                 "walletImpact": {"currency": "GBP", "currentValue": 320.0}},
                {"instrument": {"ticker": "VUSAl_EQ", "isin": "IE00B3XXRP09", "name": "Vanguard S&P 500",
                                "currency": "GBP"}, "quantity": 5, "walletImpact": {"currency": "GBP",
                                                                                     "currentValue": 400.0}},
                {"instrument": {"ticker": "ODD_EQ", "isin": "GB00ODD00001", "name": "Odd", "currency": "GBX"},
                 "quantity": 10, "walletImpact": {"currency": "GBP", "currentValue": 50.0}},
                {"instrument": {"ticker": "ZERO_US_EQ"}, "quantity": 0},
            ])
        if req.url.path.endswith("/account/summary"):
            return httpx.Response(200, json={"currency": "GBP", "totalValue": 900,
                                             "cash": {"availableToTrade": 100.0, "inPies": 20.0,
                                                      "reservedForOrders": 0}})
        return httpx.Response(404)

    return handler


def test_trading212_demo_autodetect_positions_cash_and_isin_fallback():
    calls: list[str] = []
    yahoo = _Yahoo()

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_t212_handler(calls))) as h:
            src = Trading212Source(h, yahoo, sleep=_no_sleep)
            creds = src.prepare({"api_key": "KEY123", "api_secret": "SEC", "env": "auto"}, None).credentials
            assert creds == {"api_key": "KEY123", "api_secret": "SEC"}
            drafts = await src.fetch(SourceAccount(credentials=creds))
            return creds, drafts

    creds, drafts = asyncio.run(run())
    assert creds["env"] == "demo"  # remembered for the next sync
    by = {d.symbol: d for d in drafts}
    assert by["AAPL"].price_key == "yahoo:AAPL" and by["AAPL"].price_usd == pytest.approx(320 * 1.25 / 2)
    assert by["VUSA"].price_key == "yahoo:VUSA.L"
    assert by["ODD"].price_key == "yahoo:ODD.L" and yahoo.searched == ["GB00ODD00001"]
    assert by["GBP"].asset_class == "cash" and by["GBP"].quantity == pytest.approx(120.0)
    assert "ZERO" not in by
    assert "live.trading212.com/api/v0/equity/positions" in calls


def test_trading212_rejected_key():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403))) as h:
            src = Trading212Source(h, _Yahoo(), sleep=_no_sleep)
            await src.fetch(SourceAccount(credentials={"api_key": "KEY123", "api_secret": "SEC"}))

    with pytest.raises(SourceError, match="rejected"):
        asyncio.run(run())


# ------------------------------------------------------------------ service + API
class _Prices:
    async def quotes(self, keys):
        return {k: Quote(100.0, 0.0) for k in keys if k.startswith("jup:")}


class _Resolver:
    async def resolve_many(self, symbols):
        return {s: AssetInfo(s, s, "crypto", f"cg:{s.lower()}") for s in symbols}


class _Logos:
    async def logos(self, items):
        return [None for _ in items]


class _Container:
    def __init__(self, tmp_path):
        self.settings = Settings(database_path=tmp_path / "c.db")


@pytest.fixture
def service(tmp_path, monkeypatch):
    db = dbmod.Database(tmp_path / "c.db")
    monkeypatch.setattr(dbmod, "_db", db)
    svc = PortfolioServiceImpl(_Container(tmp_path))
    svc.prices, svc.resolver, svc.logos = _Prices(), _Resolver(), _Logos()
    yield svc
    db.close()


class _FakeSource:
    provider = "solana"

    def __init__(self):
        self.seen: list[SourceAccount] = []

    async def fetch(self, account):
        from app.providers.portfolio.base import PositionDraft
        from app.providers.portfolio.connectors import SyncResult

        self.seen.append(account)
        return SyncResult([PositionDraft("SOL", 3.0, "Solana", "crypto", price_key=f"jup:{WSOL_MINT}")],
                          note="2 dust hidden")


def test_generic_connect_stores_encrypted_credentials_and_note(service):
    fake = _FakeSource()
    service.sources["solana"] = fake
    acc = asyncio.run(service.connect("s1", ConnectRequest(provider="solana",
                                                           credentials={"addresses": f"{OWNER},{OWNER2}"})))
    assert acc.status == "ok" and acc.note == "2 dust hidden" and acc.value_usd == 300.0
    assert acc.address == f"{OWNER},{OWNER2}" and fake.seen[0].credentials is None

    class _T212:
        provider = "trading212"

        async def fetch(self, account):
            assert account.credentials == {"api_key": "KEY123", "api_secret": "SEC", "env": "demo"}
            account.credentials["env"] = "demo"
            return []

    service.sources["trading212"] = _T212()
    acc2 = asyncio.run(service.connect("s1", ConnectRequest(
        provider="trading212", label="ISA", credentials={"api_key": "KEY123", "api_secret": "SEC", "env": "demo"})))
    assert acc2.label == "ISA" and acc2.status == "ok"
    raw = service.db.execute("SELECT secret_ref FROM accounts WHERE id=?", (acc2.id,))[0][0]
    assert raw.startswith("v2:") and "KEY123" not in raw and "SEC" not in raw
    assert "KEY123" not in acc2.model_dump_json()
    with pytest.raises(SourceError):
        asyncio.run(service.connect("s1", ConnectRequest(provider="trading212", credentials={"api_key": "a b c"})))


def test_providers_route_and_connect_route(service):
    from app.api import accounts
    from app.deps import get_container

    class C:
        pass

    C.portfolio = service
    service.sources["solana"] = _FakeSource()
    app = FastAPI()
    app.include_router(accounts.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: C()
    client = TestClient(app)
    h = {"X-Sidereon-Session": "route"}
    cat = client.get("/api/accounts/providers").json()
    assert cat[0]["key"] == "trading212" and any(e["key"] == "solana" and e["kind"] == "wallet" for e in cat)
    r = client.post("/api/accounts/connect", headers=h, json={"provider": "solana", "address": OWNER})
    assert r.status_code == 200 and r.json()["note"] == "2 dust hidden" and "credentials" not in r.json()
    acc_id = r.json()["id"]
    assert client.post(f"/api/accounts/{acc_id}/sync", headers=h).json()["holdings_count"] == 1
    bad = client.post("/api/accounts/connect", headers=h, json={"provider": "trading212", "credentials": {}})
    assert bad.status_code == 400 and "API key" in bad.json()["detail"]


def test_httpx_log_lines_never_carry_tokens(caplog):
    import logging

    from app.core.secrets import redact

    assert redact("https://h/SendRequest?t=SECRET&q=1&v=3") == "https://h/SendRequest?t=***&q=1&v=3"
    assert redact("https://mainnet.helius-rpc.com/?api-key=abc") == "https://mainnet.helius-rpc.com/?api-key=***"
    with caplog.at_level(logging.INFO, logger="httpx"):
        logging.getLogger("httpx").info("HTTP Request: %s %s", "GET", httpx.URL("https://h/x?token=SECRET&a=1"))
    assert "SECRET" not in caplog.text and "token=***" in caplog.text
