"""Broker connectors (IBKR Flex, Alpaca, Tradier, eToro) against recorded/synthetic fixtures; no network."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.providers.portfolio.alpaca import AlpacaSource, crypto_base, option_underlying
from app.providers.portfolio.base import SourceAccount, SourceError
from app.providers.portfolio.connectors import ConnectorContext
from app.providers.portfolio.etoro import EToroSource, etoro_yahoo
from app.providers.portfolio.ibkr_flex import IbkrFlexSource, safe_xml, yahoo_symbol
from app.providers.portfolio.tradier import TradierSource, as_list

FIX = Path(__file__).parent / "fixtures" / "connectors"


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


async def _nosleep(_s: float) -> None:
    return None


class FakeYahoo:
    def __init__(self, table: dict[str, float] | None = None) -> None:
        self.table = table or {"GBP": 1.27, "EUR": 1.08}
        self.calls: list[str] = []

    async def fx_to_usd(self, ccy: str) -> float | None:
        self.calls.append(ccy)
        return 1.0 if ccy == "USD" else self.table.get(ccy)


def ctx_for(handler, yahoo=None) -> ConnectorContext:
    return ConnectorContext(
        settings=None, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), yahoo=yahoo or FakeYahoo()
    )


def by_symbol(drafts) -> dict:
    return {d.symbol: d for d in drafts}


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------------------------------ specs / prepare
@pytest.mark.parametrize("cls", [IbkrFlexSource, AlpacaSource, TradierSource, EToroSource])
def test_spec_shape(cls):
    d = cls.spec.as_dict()
    assert d["key"] == cls.provider and d["kind"] == "broker" and d["free"] is True
    assert d["label"] and d["instructions"] and d["logo"].startswith("https://")
    assert all({"name", "label", "type", "secret", "help"} <= set(f) for f in d["fields"])
    assert any(f["secret"] for f in d["fields"])


def test_prepare_validation_keeps_secrets_in_credentials():
    src = IbkrFlexSource(ctx_for(lambda r: httpx.Response(500)))
    acc = src.prepare({"token": " 123456789012345678901234 ", "query_id": "987654"}, None)
    assert acc.address is None and acc.label == "Interactive Brokers"
    assert acc.credentials == {"token": "123456789012345678901234", "query_id": "987654"}
    with pytest.raises(SourceError):
        src.prepare({"token": "abc", "query_id": "1"}, None)
    with pytest.raises(SourceError):
        src.prepare({"token": "123456789012", "query_id": "12ab"}, None)
    with pytest.raises(SourceError):
        src.prepare({"query_id": "1"}, None)

    alp = AlpacaSource(ctx_for(lambda r: httpx.Response(500)))
    a = alp.prepare({"api_key_id": "PKTEST12345678", "api_secret_key": "s3cretS3cretS3cret", "env": "paper"}, "")
    assert a.label == "Alpaca (paper)" and a.credentials["env"] == "paper"
    assert (
        alp.prepare({"api_key_id": "AKTEST12345678", "api_secret_key": "s3cretS3cret"}, "Mine").credentials["env"]
        == "live"
    )
    with pytest.raises(SourceError):
        alp.prepare({"api_key_id": "PK TEST", "api_secret_key": "x" * 20}, None)
    with pytest.raises(SourceError):
        alp.prepare({"api_key_id": "PKTEST12345678", "api_secret_key": "x" * 20, "env": "staging"}, None)

    tr = TradierSource(ctx_for(lambda r: httpx.Response(500)))
    assert tr.prepare({"access_token": "abcDEF123456", "env": "sandbox"}, None).label == "Tradier (sandbox)"
    with pytest.raises(SourceError):
        tr.prepare({"access_token": "bad token!"}, None)

    et = EToroSource(ctx_for(lambda r: httpx.Response(500)))
    p = et.prepare({"public_api_key": "pubKey-123456", "user_key": "userKey_ABCDEF==", "env": "demo"}, None)
    assert p.label == "eToro (demo)" and p.credentials["user_key"] == "userKey_ABCDEF=="
    with pytest.raises(SourceError):
        et.prepare({"public_api_key": "short", "user_key": "userKey_ABCDEF"}, None)


# ------------------------------------------------------------------------------------------ IBKR
def test_ibkr_symbol_helpers_and_xml_guard():
    assert yahoo_symbol("BRK B", "NYSE") == ("BRK.B", "BRK-B")
    assert yahoo_symbol("VUSA", "LSEETF") == ("VUSA", "VUSA.L")
    assert yahoo_symbol("SAP", "IBIS") == ("SAP", "SAP.DE")
    assert yahoo_symbol("SHOP", "TSE") == ("SHOP", "SHOP.TO")
    with pytest.raises(SourceError):
        safe_xml('<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
    with pytest.raises(SourceError):
        safe_xml("<not-closed>")


def _ibkr_handler(get_sequence: list[str], seen: list[str], send_body: str | None = None):
    seq = list(get_sequence)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("user-agent", "").startswith("Sidereon")
        assert request.url.params["v"] == "3"
        seen.append(request.url.path.rsplit("/", 1)[-1])
        if request.url.path.endswith("/SendRequest"):
            assert request.url.params["q"] == "987654"
            return httpx.Response(200, text=send_body or fx("ibkr_send_success.xml"))
        assert request.url.params["q"] == "9876543210"
        return httpx.Response(200, text=seq.pop(0) if len(seq) > 1 else seq[0])

    return handler


def test_ibkr_polls_through_1019_and_maps_positions():
    seen: list[str] = []
    handler = _ibkr_handler([fx("ibkr_get_1019.xml"), fx("ibkr_get_1019.xml"), fx("ibkr_flex_statement.xml")], seen)
    src = IbkrFlexSource(ctx_for(handler), sleep=_nosleep)
    drafts = run(src.fetch(SourceAccount(credentials={"token": "123456789012345678901234", "query_id": "987654"})))
    assert seen == ["SendRequest", "GetStatement", "GetStatement", "GetStatement"]
    d = by_symbol(drafts)
    assert d["AAPL"].quantity == 10 and d["AAPL"].price_key == "yahoo:AAPL"  # SUMMARY wins over its LOT rows
    assert d["AAPL"].price_usd == pytest.approx(190.5)
    assert d["BRK.B"].quantity == 2 and d["BRK.B"].price_key == "yahoo:BRK-B"  # LOT-only rows are summed
    assert d["VUSA"].price_key == "yahoo:VUSA.L" and d["VUSA"].asset_class == "etf"
    assert d["VUSA"].price_usd == pytest.approx(80 * 1.25)  # base USD -> fxRateToBase is the USD rate
    assert d["AAPL OPT"].quantity == 1 and d["AAPL OPT"].price_usd == pytest.approx(2800)
    assert d["AAPL OPT"].asset_class == "other"
    assert "TSLA OPT" not in d and "EUR.USD" not in d  # short option skipped, FX position duplicates cash
    assert d["USD"].quantity == 4500 and d["USD"].price_key == "usd:1" and d["USD"].asset_class == "cash"
    assert d["EUR"].quantity == 1000 and d["EUR"].price_usd == pytest.approx(1.1)
    assert d["EUR"].price_key == "yahoo:EURUSD=X"
    assert "JPY" not in d and "BASE_SUMMARY" not in d
    assert drafts.note == "1 short derivatives hidden"


def test_ibkr_non_usd_base_uses_yahoo_fx():
    xml = fx("ibkr_flex_statement.xml").replace(
        'currency="USD" name="Synthetic Test"', 'currency="EUR" name="Synthetic Test"'
    )
    yahoo = FakeYahoo({"GBP": 1.3, "EUR": 1.05})
    src = IbkrFlexSource(ctx_for(lambda r: httpx.Response(500), yahoo=yahoo))
    drafts = run(src.parse_statement(safe_xml(xml)))
    d = by_symbol(drafts)
    assert d["VUSA"].price_usd == pytest.approx(80 * 1.3)
    assert d["EUR"].price_usd == pytest.approx(1.05)


def test_ibkr_errors_are_mapped():
    seen: list[str] = []
    src = IbkrFlexSource(ctx_for(_ibkr_handler([], seen, send_body=fx("ibkr_send_1015.xml"))), sleep=_nosleep)
    with pytest.raises(SourceError, match="token is invalid"):
        run(src.fetch(SourceAccount(credentials={"token": "123456789012", "query_id": "987654"})))
    assert seen == ["SendRequest"]

    src2 = IbkrFlexSource(ctx_for(_ibkr_handler([fx("ibkr_get_1019.xml")], [])), sleep=_nosleep)
    with pytest.raises(SourceError, match="still generating"):
        run(src2.fetch(SourceAccount(credentials={"token": "123456789012", "query_id": "987654"})))

    src3 = IbkrFlexSource(ctx_for(lambda r: httpx.Response(503)), sleep=_nosleep)
    with pytest.raises(SourceError, match="HTTP 503"):
        run(src3.fetch(SourceAccount(credentials={"token": "123456789012", "query_id": "987654"})))
    with pytest.raises(SourceError):
        run(src3.fetch(SourceAccount(credentials={})))


def test_ibkr_query_without_sections_is_explained():
    empty = "<FlexQueryResponse><FlexStatements><FlexStatement accountId='U1'/></FlexStatements></FlexQueryResponse>"
    src = IbkrFlexSource(ctx_for(_ibkr_handler([empty], [])), sleep=_nosleep)
    with pytest.raises(SourceError, match="Open Positions"):
        run(src.fetch(SourceAccount(credentials={"token": "123456789012", "query_id": "987654"})))


# ------------------------------------------------------------------------------------------ Alpaca
def test_alpaca_helpers():
    assert crypto_base("BTC/USD") == "BTC" and crypto_base("ETHUSD") == "ETH" and crypto_base("SOLUSDT") == "SOL"
    assert option_underlying("AAPL270115C00200000") == "AAPL"


def test_alpaca_positions_cash_and_env():
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        assert request.headers["APCA-API-KEY-ID"] == "PKTEST12345678"
        if request.url.path == "/v2/positions":
            return httpx.Response(200, text=fx("alpaca_positions.json"))
        if request.url.path == "/v2/account":
            return httpx.Response(200, text=fx("alpaca_account.json"))
        return httpx.Response(404)

    src = AlpacaSource(ctx_for(handler), sleep=_nosleep)
    creds = {"api_key_id": "PKTEST12345678", "api_secret_key": "secret12345678", "env": "paper"}
    drafts = run(src.fetch(SourceAccount(credentials=creds)))
    assert set(hosts) == {"paper-api.alpaca.markets"}
    d = by_symbol(drafts)
    assert d["AAPL"].quantity == 5 and d["AAPL"].price_key == "yahoo:AAPL"
    assert d["AAPL"].change_24h_pct == pytest.approx(1.23)
    assert d["BRK.B"].price_key == "yahoo:BRK-B"
    assert d["BTC"].asset_class == "crypto" and d["BTC"].price_key == "cg:bitcoin" and d["BTC"].quantity == 0.05
    assert d["AAPL OPT"].price_usd == 1250
    assert "TSLA" not in d
    assert d["USD"].quantity == pytest.approx(1234.56) and d["USD"].price_key == "usd:1"
    assert drafts.note == "1 short positions hidden"


def test_alpaca_auth_error_and_empty():
    src = AlpacaSource(ctx_for(lambda r: httpx.Response(403, json={"message": "forbidden"})), sleep=_nosleep)
    with pytest.raises(SourceError, match="rejected"):
        run(src.fetch(SourceAccount(credentials={"api_key_id": "AKX12345678", "api_secret_key": "y" * 20})))

    def empty(request):
        return httpx.Response(200, json=[] if request.url.path == "/v2/positions" else {"cash": "0"})

    out = run(
        AlpacaSource(ctx_for(empty), sleep=_nosleep).fetch(
            SourceAccount(credentials={"api_key_id": "AKX12345678", "api_secret_key": "y" * 20})
        )
    )
    assert list(out) == [] and out.note is None


def test_alpaca_retries_429_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "1"})
        return httpx.Response(200, json=[] if request.url.path == "/v2/positions" else {"cash": "10"})

    out = run(
        AlpacaSource(ctx_for(handler), sleep=_nosleep).fetch(
            SourceAccount(credentials={"api_key_id": "AKX12345678", "api_secret_key": "y" * 20})
        )
    )
    assert by_symbol(out)["USD"].quantity == 10 and calls["n"] == 3


# ------------------------------------------------------------------------------------------ Tradier
def test_tradier_as_list():
    assert as_list("null") == [] and as_list(None) == [] and as_list({"a": 1}) == [{"a": 1}]


def test_tradier_positions_quotes_and_balances():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok123456789"
        assert request.url.host == "sandbox.tradier.com"
        p = request.url.path
        if p == "/v1/user/profile":
            return httpx.Response(200, text=fx("tradier_profile.json"))
        if p == "/v1/accounts/VA000001/positions":
            return httpx.Response(200, text=fx("tradier_positions.json"))
        if p == "/v1/accounts/VA000001/balances":
            return httpx.Response(200, text=fx("tradier_balances.json"))
        if p == "/v1/markets/quotes":
            assert set(request.url.params["symbols"].split(",")) == {"SPY", "AAPL270115C00200000"}
            return httpx.Response(200, text=fx("tradier_quotes.json"))
        return httpx.Response(404)

    drafts = run(
        TradierSource(ctx_for(handler), sleep=_nosleep).fetch(
            SourceAccount(credentials={"access_token": "tok123456789", "env": "sandbox"})
        )
    )
    d = by_symbol(drafts)
    assert d["SPY"].quantity == 10 and d["SPY"].price_usd == 600 and d["SPY"].asset_class == "etf"
    assert d["SPY"].price_key == "yahoo:SPY" and d["SPY"].name == "SPDR S&P 500"
    assert d["AAPL OPT"].price_usd == pytest.approx(12.5 * 2 * 100)
    assert d["USD"].quantity == 2500


def test_tradier_empty_positions_and_bad_token():
    def handler(request):
        p = request.url.path
        if p == "/v1/user/profile":
            return httpx.Response(200, json={"profile": {"account": [{"account_number": "A1"}]}})
        if p.endswith("/positions"):
            return httpx.Response(200, json={"positions": "null"})
        if p.endswith("/balances"):
            return httpx.Response(200, json={"balances": {"total_cash": 0}})
        return httpx.Response(404)

    out = run(
        TradierSource(ctx_for(handler), sleep=_nosleep).fetch(
            SourceAccount(credentials={"access_token": "tok123456789"})
        )
    )
    assert list(out) == []
    bad = TradierSource(ctx_for(lambda r: httpx.Response(401)), sleep=_nosleep)
    with pytest.raises(SourceError, match="rejected"):
        run(bad.fetch(SourceAccount(credentials={"access_token": "tok123456789"})))


# ------------------------------------------------------------------------------------------ eToro
def test_etoro_symbol_mapping():
    assert etoro_yahoo("BRK.B") == "BRK-B" and etoro_yahoo("BARC.L") == "BARC.L" and etoro_yahoo("AAPL") == "AAPL"


def _etoro_handler(seen: list[str], rates_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "pubKey-123456" and request.headers["x-user-key"] == "userKey_ABCDEF"
        assert request.headers["x-request-id"]
        p = request.url.path
        seen.append(p)
        if p == "/api/v1/trading/info/portfolio":
            return httpx.Response(200, text=fx("etoro_portfolio.json"))
        if p == "/api/v1/market-data/instruments":
            assert set(request.url.params["instrumentIds"].split(",")) == {"1001", "100000", "2001"}
            return httpx.Response(200, text=fx("etoro_instruments.json"))
        if p == "/api/v1/market-data/instruments/rates":
            ids = request.url.params["instrumentIds"]
            if "," in ids and rates_status != 200:
                return httpx.Response(rates_status)
            rows = json.loads(fx("etoro_rates.json"))["rates"]
            return httpx.Response(200, json={"rates": [r for r in rows if str(r["instrumentID"]) in ids.split(",")]})
        return httpx.Response(404)

    return handler


@pytest.mark.parametrize("rates_status", [200, 400])
def test_etoro_portfolio_mapping(rates_status):
    seen: list[str] = []
    src = EToroSource(ctx_for(_etoro_handler(seen, rates_status)), sleep=_nosleep)
    creds = {"public_api_key": "pubKey-123456", "user_key": "userKey_ABCDEF", "env": "real"}
    drafts = run(src.fetch(SourceAccount(credentials=creds)))
    d = by_symbol(drafts)
    assert d["AAPL"].quantity == 7 and d["AAPL"].price_usd == pytest.approx(190.1)
    assert d["AAPL"].price_key == "yahoo:AAPL" and d["AAPL"].asset_class == "equity"
    assert d["AAPL"].logo_url.endswith("150x150.png")
    assert d["BTC"].price_key == "cg:bitcoin" and d["BTC"].quantity == 0.01
    assert d["BARC.L"].price_usd == pytest.approx(2.01 * 1.25) and d["BARC.L"].price_key == "yahoo:BARC.L"
    assert d["USD"].quantity == pytest.approx(1700.25)  # credit + copy-trading available amount
    assert drafts.note == "2 short or leveraged hidden"
    if rates_status == 400:
        assert seen.count("/api/v1/market-data/instruments/rates") == 4  # batch, then one per instrument


def test_etoro_demo_env_and_auth_error():
    seen: list[str] = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"clientPortfolio": {"positions": [], "credit": 0}})

    out = run(
        EToroSource(ctx_for(handler), sleep=_nosleep).fetch(
            SourceAccount(credentials={"public_api_key": "pubKey-123456", "user_key": "userKey_ABCDEF", "env": "demo"})
        )
    )
    assert list(out) == [] and seen == ["/api/v1/trading/info/demo/portfolio"]
    bad = EToroSource(ctx_for(lambda r: httpx.Response(401)), sleep=_nosleep)
    with pytest.raises(SourceError, match="rejected the keys"):
        run(bad.fetch(SourceAccount(credentials={"public_api_key": "pubKey-123456", "user_key": "userKey_ABCDEF"})))
