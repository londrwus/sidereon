"""EVM (Blockscout + RPC fallback), Bitcoin (mempool.space, xpub) and CCXT exchange connectors. No network."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import ClassVar

import httpx
import pytest

from app.providers.portfolio.base import SourceAccount, SourceError
from app.providers.portfolio.bitcoin_wallet import (
    BitcoinWalletSource,
    XPubDeriver,
    is_bitcoin_address,
    parse_xpub,
)
from app.providers.portfolio.connectors import ConnectorContext
from app.providers.portfolio.evm_wallet import CHAINS, EvmWalletSource
from app.providers.portfolio.exchanges import EXCHANGE_KEYS, CcxtExchangeSource, normalise_symbol
from app.providers.prices.base import Quote

FIX = Path(__file__).parent / "fixtures" / "connectors"
A = "0xd8da6bf26964af9d7eed9e03e53415d37aa96045"
B = "0x00000000219ab540356cbb839cbe05303d7705fa"
ZPUB = "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUUkgDKf31mGDtKsAYz2oz2AGutZYs"


def _json(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class FakePrices:
    def __init__(self, table: dict[str, float]):
        self.table = table
        self.calls: list[list[str]] = []

    async def quotes(self, keys):
        self.calls.append(list(keys))
        return {k: Quote(self.table[k], 1.0) for k in keys if k in self.table}


def _ctx(handler, prices=None) -> ConnectorContext:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ConnectorContext(settings=None, http=http, prices=prices)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------------------------------- EVM
def _evm_handler(calls: list[str]):
    base_usdc = next(t for t in CHAINS[1].tokens if t.symbol == "USDC").address.lower()

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.method} {req.url.host}{req.url.path}")
        host, path = req.url.host, req.url.path
        if host == "eth.blockscout.com":
            if path == f"/api/v2/addresses/{A}":
                return httpx.Response(200, json=_json("blockscout_eth_address.json"))
            if path == f"/api/v2/addresses/{A}/tokens":
                return httpx.Response(200, json=_json("blockscout_eth_tokens.json"))
            if path == f"/api/v2/addresses/{B}":
                return httpx.Response(200, json={"hash": B, "coin_balance": "0", "exchange_rate": "3000"})
            if path == f"/api/v2/addresses/{B}/tokens":
                item = {
                    "token": {
                        "symbol": "USDC",
                        "name": "USD Coin",
                        "decimals": "6",
                        "exchange_rate": "1.0",
                        "reputation": "ok",
                        "type": "ERC-20",
                        "volume_24h": "1000000000",
                        "icon_url": "https://img.test/usdc.png",
                    },
                    "value": "100000000",
                }
                return httpx.Response(200, json={"items": [item], "next_page_params": None})
        if host == "base.blockscout.com":  # Cloudflare browser challenge seen live
            return httpx.Response(
                403, text="<!DOCTYPE html><title>Just a moment...</title>", headers={"content-type": "text/html"}
            )
        if host == "mainnet.base.org":
            body = json.loads(req.content)
            assert isinstance(body, list) and len(body) <= 10
            out = []
            for c in body:
                res = "0x0"
                if c["method"] == "eth_getBalance" and c["params"][0] == B:
                    res = hex(10**18)
                if (
                    c["method"] == "eth_call"
                    and c["params"][0]["to"].lower() == base_usdc
                    and A[2:] in c["params"][0]["data"]
                ):
                    res = "0x" + format(250 * 10**6, "064x")
                out.append({"jsonrpc": "2.0", "id": c["id"], "result": res})
            return httpx.Response(200, json=out)
        return httpx.Response(404)

    return handler


def test_evm_prepare_validates_and_normalises():
    src = EvmWalletSource(_ctx(lambda r: httpx.Response(404)))
    prep = src.prepare({"addresses": f"{A.upper().replace('0X', '0x')}\n{B}, {A}"}, None)
    assert prep.address == f"{A},{B}" and prep.credentials is None
    assert prep.label.startswith("EVM 0xd8") and prep.label.endswith("+1")
    with pytest.raises(SourceError, match="valid EVM address"):
        src.prepare({"addresses": "0xabc"}, None)
    with pytest.raises(SourceError):
        src.prepare({"addresses": "  "}, None)


def test_evm_blockscout_rpc_fallback_spam_dust_and_merge():
    calls: list[str] = []
    prices = FakePrices({"cg:ethereum": 3000.0, "cg:usd-coin": 1.0})
    src = EvmWalletSource(_ctx(_evm_handler(calls), prices), chains=CHAINS[:2])
    res = run(src.fetch(SourceAccount(address=f"{A},{B}")))
    by = {d.symbol: d for d in res}
    # scam-flagged fake USDC, unpriced token, dead airdrop (WHITE: $300k vs $119/day volume) are hidden and counted
    assert "WHITE" not in by and "NOPRICE" not in by
    assert res.note == "1 spam, 1 unpriced, 1 illiquid hidden"
    # USDC from Ethereum (A: 49.36, B: 100) and Base via RPC (A: 250) merges into one holding
    eth_usdc = next(
        i
        for i in _json("blockscout_eth_tokens.json")["items"]
        if i["token"]["symbol"] == "USDC" and i["token"]["reputation"] == "ok"
    )
    assert by["USDC"].quantity == pytest.approx(int(eth_usdc["value"]) / 1e6 + 100 + 250)
    assert by["USDC"].price_key == "cg:usd-coin"
    # native ETH: 5.806 on Ethereum (Blockscout) + 1.0 on Base (RPC)
    assert by["ETH"].quantity == pytest.approx(5.806026 + 1.0, rel=1e-6)
    assert by["ETH"].price_key == "cg:ethereum" and by["ETH"].asset_class == "crypto"
    # unknown-but-liquid tokens: Blockscout's price at sync, then CoinGecko by contract (live price + history)
    assert by["LIT"].price_key == "cgt:ethereum:0x232ce3bd40fcd6f80f3d55a522d03f25df784ee2"
    assert by["LIT"].logo_url and by["LIT"].price_usd == 2.08
    assert {"ENS", "WETH", "USDT", "DAI", "FOLD", "GALA"} <= set(by)
    # the Blockscout page cursor stops at dust (next fiat_value < $1): one tokens call per address
    assert sum(1 for c in calls if c.endswith(f"{A}/tokens")) == 1
    assert any("mainnet.base.org" in c for c in calls)


def test_evm_all_chains_down_is_a_source_error():
    def handler(req):
        return httpx.Response(403, text="<html>blocked</html>", headers={"content-type": "text/html"})

    src = EvmWalletSource(_ctx(handler), chains=CHAINS[:2])
    with pytest.raises(SourceError, match="Could not reach"):
        run(src.fetch(SourceAccount(address=A)))


def test_evm_spec_catalog_entry():
    d = EvmWalletSource(_ctx(lambda r: httpx.Response(404))).spec.as_dict()
    assert d["key"] == "evm" and d["kind"] == "wallet" and d["free"] is True
    assert d["fields"][0]["name"] == "addresses" and not d["fields"][0]["secret"]


# ---------------------------------------------------------------------------------------------------- Bitcoin
def test_bitcoin_address_validation():
    assert is_bitcoin_address("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")
    assert is_bitcoin_address("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy")
    assert is_bitcoin_address("bc1qgdjqv0av3q56jvd82tkdjpy7gdp9ut8tlqmgrpmv24sq90ecnvqqjwvw97")
    assert is_bitcoin_address("bc1p5d7rjq7g6rdk2yhzks9smlaqtedr4dekq08ge8ztwac72sfr9rusxg3297")  # taproot
    assert not is_bitcoin_address("bc1qgdjqv0av3q56jvd82tkdjpy7gdp9ut8tlqmgrpmv24sq90ecnvqqjwvw98")  # checksum
    assert not is_bitcoin_address("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNb")
    src = BitcoinWalletSource(_ctx(lambda r: httpx.Response(404)))
    with pytest.raises(SourceError, match="PRIVATE"):
        src.prepare({"addresses": "xprv9s21ZrQH143K3QTDL4LXw2F7HEK3wJUD2nW2nRk4stbPy6cq3jPPqjiChkVvvNKmPGJx"}, None)
    with pytest.raises(SourceError, match="Not a valid Bitcoin"):
        src.prepare({"addresses": "bitcoin:1abc"}, None)
    prep = src.prepare({"addresses": "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa\n" + ZPUB}, "Cold storage")
    assert prep.label == "Cold storage" and prep.address.count(",") == 1


def test_bip84_zpub_derivation_matches_spec_vectors():
    d = XPubDeriver(parse_xpub(ZPUB))
    assert d.address(0, 0) == "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
    assert d.address(0, 1) == "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"
    assert d.address(1, 0) == "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"


def test_bitcoin_address_and_xpub_balances():
    first_receive = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
    fixture = _json("mempool_address.json")
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        addr = req.url.path.rsplit("/", 1)[-1]
        seen.append(addr)
        if addr == fixture["address"]:
            return httpx.Response(200, json=fixture)
        stats = {"funded_txo_sum": 0, "spent_txo_sum": 0, "tx_count": 0}
        if addr == first_receive:
            stats = {"funded_txo_sum": 150_000_000, "spent_txo_sum": 50_000_000, "tx_count": 2}
        return httpx.Response(200, json={"address": addr, "chain_stats": stats, "mempool_stats": {}})

    src = BitcoinWalletSource(_ctx(handler))
    res = run(src.fetch(SourceAccount(address=f"{fixture['address']},{ZPUB}")))
    assert len(res) == 1 and res[0].symbol == "BTC" and res[0].price_key == "cg:bitcoin"
    expected = (533475984315303 - 517774975978040) / 1e8 + 1.0
    assert res[0].quantity == pytest.approx(expected)
    # gap limit: index 0 used -> 20 more unused receive addresses, and 20 unused change addresses
    derived = [a for a in seen if a != fixture["address"]]
    assert len(derived) == 60


def test_bitcoin_upstream_error_is_reported():
    src = BitcoinWalletSource(_ctx(lambda r: httpx.Response(400, text="Invalid Bitcoin address")))
    with pytest.raises(SourceError, match="rejected"):
        run(src.fetch(SourceAccount(address="1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")))
    hosts: list[str] = []

    def flaky(req: httpx.Request) -> httpx.Response:  # mempool.space down -> blockstream.info answers
        hosts.append(req.url.host)
        if req.url.host == "mempool.space":
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(200, json=_json("mempool_address.json"))

    res = run(BitcoinWalletSource(_ctx(flaky)).fetch(SourceAccount(address="1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")))
    assert res[0].quantity > 0 and hosts[-1] == "blockstream.info"


# ---------------------------------------------------------------------------------------------------- CCXT
class FakeExchange:
    instances: ClassVar[list[FakeExchange]] = []

    def __init__(self, config, balances=None, error=None, markets=None, tickers=None):
        self.config = config
        self.balances = balances or {}
        self.error = error
        self.markets = markets or {}
        self.tickers = tickers or {}
        self.closed = False
        FakeExchange.instances.append(self)

    async def fetch_balance(self, params=None):
        if self.error:
            raise self.error
        t = (params or {}).get("type", "main")
        if t not in self.balances:
            raise RuntimeError("no such wallet")
        return {"total": self.balances[t]}

    async def fetch_tickers(self, symbols):
        return {s: self.tickers[s] for s in symbols if s in self.tickers}

    async def close(self):
        self.closed = True


def _factory(**kw):
    def make(exchange, config):
        return FakeExchange(config, **kw)

    return make


def test_ccxt_specs_and_prepare():
    ctx = ConnectorContext(settings=None, http=None)
    keys = []
    for ex in EXCHANGE_KEYS:
        src = CcxtExchangeSource(ctx, ex)
        spec = src.spec.as_dict()
        keys.append(spec["key"])
        assert spec["kind"] == "exchange" and spec["free"] and "read" in spec["instructions"].lower()
        assert all(f["secret"] for f in spec["fields"])
    assert keys == list(EXCHANGE_KEYS)
    okx = CcxtExchangeSource(ctx, "okx")
    with pytest.raises(SourceError, match="Passphrase"):
        okx.prepare({"api_key": "k", "secret": "s"}, None)
    prep = okx.prepare({"api_key": "k", "secret": "s", "password": "p"}, None)
    assert (
        prep.label == "OKX"
        and prep.address is None
        and prep.credentials == {"api_key": "k", "secret": "s", "password": "p"}
    )
    cb = CcxtExchangeSource(ctx, "coinbase")
    pem = "-----BEGIN EC PRIVATE KEY-----\\nMHcCAQEE\\n-----END EC PRIVATE KEY-----"
    creds = cb.prepare({"api_key": "organizations/o/apiKeys/k", "secret": pem}, None).credentials
    assert creds["secret"].count("\n") == 2
    with pytest.raises(SourceError, match="BEGIN"):
        cb.prepare({"api_key": "organizations/o/apiKeys/k", "secret": "abc"}, None)


def test_kraken_symbol_normalisation():
    assert normalise_symbol("XXBT", "kraken") == "BTC"
    assert normalise_symbol("XBT.M", "kraken") == "BTC"
    assert normalise_symbol("ETH2.S", "kraken") == "ETH"
    assert normalise_symbol("DOT.S", "kraken") == "DOT"
    assert normalise_symbol("USDC.M", "kraken") == "USDC"
    assert normalise_symbol("ZUSD", "kraken") == "USD"
    assert normalise_symbol("XDG", "kraken") == "DOGE"
    assert normalise_symbol("C98.S", "kraken") == "C98"
    assert normalise_symbol("LDBTC", "binance") == "BTC" and normalise_symbol("LDO", "binance") == "LDO"


def test_ccxt_kraken_balances_priced_and_dust_hidden():
    balances = {
        "main": {
            "XXBT": 0.5,
            "ETH2.S": 2,
            "ETH": 1,
            "DOT.S": 10,
            "ZUSD": 100,
            "USDC.M": 50,
            "ZEUR": 0,
            "SHIB": 3,
            "NEWCOIN": 40,
        }
    }
    markets = {"NEWCOIN/USD": {}}
    tickers = {"NEWCOIN/USD": {"last": 0.5}}
    prices = FakePrices(
        {
            "cg:bitcoin": 100_000.0,
            "cg:ethereum": 3000.0,
            "yahoo:DOT-USD": 5.0,
            "usd:1": 1.0,
            "cg:usd-coin": 1.0,
            "yahoo:SHIB-USD": 0.00001,
        }
    )
    FakeExchange.instances.clear()
    src = CcxtExchangeSource(
        ConnectorContext(settings=None, http=None, prices=prices),
        "kraken",
        factory=_factory(balances=balances, markets=markets, tickers=tickers),
    )
    res = run(src.fetch(SourceAccount(credentials={"api_key": "k", "secret": "s"})))
    by = {d.symbol: d for d in res}
    assert by["BTC"].quantity == 0.5 and by["ETH"].quantity == 3 and by["DOT"].quantity == 10
    assert by["USD"].asset_class == "cash" and by["USDC"].asset_class == "stablecoin"
    assert by["NEWCOIN"].price_usd == 0.5 and by["NEWCOIN"].price_key == "yahoo:NEWCOIN-USD"
    assert "SHIB" not in by and res.note == "1 dust hidden"
    ex = FakeExchange.instances[0]
    assert ex.closed and ex.config["enableRateLimit"] and ex.config["apiKey"] == "k"


def test_ccxt_secondary_wallet_failure_does_not_fail_sync():
    prices = FakePrices({"cg:bitcoin": 100_000.0, "cg:tether": 1.0})
    balances = {"main": {"BTC": 0.1}, "funding": {"BTC": 0.05, "USDT": 20}}
    src = CcxtExchangeSource(
        ConnectorContext(settings=None, http=None, prices=prices), "binance", factory=_factory(balances=balances)
    )
    res = run(src.fetch(SourceAccount(credentials={"api_key": "k", "secret": "s"})))
    assert {d.symbol: d.quantity for d in res} == {"BTC": pytest.approx(0.15), "USDT": 20}
    bybit = CcxtExchangeSource(
        ConnectorContext(settings=None, http=None, prices=prices),
        "bybit",
        factory=_factory(balances={"main": {"BTC": 0.2}}),
    )  # "fund" wallet errors
    res = run(bybit.fetch(SourceAccount(credentials={"api_key": "k", "secret": "s"})))
    assert [d.symbol for d in res] == ["BTC"]


def test_ccxt_errors_are_mapped_without_leaking_request_details():
    import ccxt

    leak = 'binance {"code":-2015} GET https://api.binance.com/api/v3/account?timestamp=1&signature=deadbeef'
    for exc, pattern in (
        (ccxt.AuthenticationError(leak), "rejected the API key"),
        (ccxt.PermissionDenied(leak), "rejected the API key"),
        (ccxt.RateLimitExceeded(leak), "rate limited"),
        (ccxt.ExchangeNotAvailable(leak), "unreachable"),
        (ccxt.ExchangeError(leak), "refused"),
    ):
        FakeExchange.instances.clear()
        src = CcxtExchangeSource(ConnectorContext(settings=None, http=None), "binance", factory=_factory(error=exc))
        with pytest.raises(SourceError, match=pattern) as info:
            run(src.fetch(SourceAccount(credentials={"api_key": "k", "secret": "s"})))
        assert "signature" not in str(info.value) and "deadbeef" not in str(info.value)
        assert FakeExchange.instances[0].closed
    with pytest.raises(SourceError, match="needs an API key"):
        run(CcxtExchangeSource(ConnectorContext(settings=None, http=None), "kraken").fetch(SourceAccount()))
