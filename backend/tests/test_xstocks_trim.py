"""xStocks (tokenized shares on Solana) and the Trim protection (sell part of a wallet position via Jupiter Swap)."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.domain.models import Account, Exposure, HedgeTxRequest, Holding
from app.providers.portfolio.base import SourceAccount
from app.providers.portfolio.solana_wallet import TOKEN_2022_PROGRAM, WSOL_MINT, SolanaWalletSource
from app.providers.prices.base import Quote
from app.providers.prices.jupiter import TokenMeta
from app.providers.prices.xstocks import XSTOCK_ISSUER, xstock_from_meta, xstock_symbol, xstock_underlying
from app.services import trim as trim_mod
from app.services.matching import get_factor_graph
from app.services.trim import TRIM_AUTO_SHARE, TRIM_MAX_SHARE, TrimService, trim_fraction

NVDAX = "Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh"
NEWX = "XsNewListingMint11111111111111111111111111"
FAKE = "8bBqGgz3pNPg7KhWfMRYM14EA8vdDcx4P6racZnAja1o"  # copycat "TSLAx" from another deployer
OWNER = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
OTHER = "DRpbCBMxVnDK7maPM5tGv6MvB3v1sRMC86PZ8okm21hy"


def test_xstock_registry_and_issuer_rule():
    assert xstock_from_meta(NVDAX, None, None, None) == ("NVDAx", "NVDA", "equity")
    assert xstock_from_meta(NEWX, "WYNNx", "Wynn Resorts xStock", XSTOCK_ISSUER) == ("WYNNx", "WYNN", "equity")
    assert xstock_from_meta(NEWX, "EWZx", "iShares MSCI Brazil ETF xStock", XSTOCK_ISSUER)[2] == "etf"
    assert xstock_from_meta(FAKE, "TSLAx", "Tesla xStock", "SomeoneElse111") is None
    assert xstock_underlying("NVDAx") == "NVDA" and xstock_underlying("NVDAX") == "NVDA"
    assert xstock_symbol("SPYX") == "SPYx" and xstock_symbol("SOL") is None


def test_xstock_profile_matches_like_the_underlying():
    g = get_factor_graph()
    h = Holding(id="h1", account_id="a", symbol="NVDAx", name="NVIDIA xStock", asset_class="equity", quantity=1,
                price_usd=135, value_usd=135, source="solana")
    prof = g.profile(h)
    base = g.profile_for_symbol("NVDA")
    assert prof.symbol == "NVDA" and prof.known and prof.sector == base.sector and prof.beta == base.beta


def _rpc(req: httpx.Request) -> httpx.Response:
    body = json.loads(req.content)
    method, params = body["method"], body["params"]
    if method == "getMultipleAccounts":
        return httpx.Response(200, json={"result": {"value": [None]}})
    if method == "getTokenAccountsByOwner":
        vals = []
        if params[1]["programId"] == TOKEN_2022_PROGRAM:
            vals = [{"account": {"data": {"parsed": {"info": {"mint": m, "tokenAmount": {"uiAmountString": str(q),
                                                                                           "decimals": 8}}}}}}
                    for m, q in ((NVDAX, 3.5), (NEWX, 10.0), (FAKE, 1e6))]
        return httpx.Response(200, json={"result": {"value": vals}})
    if method == "getProgramAccounts":
        return httpx.Response(200, json={"result": []})
    return httpx.Response(200, json={"error": {"code": -1, "message": "no"}})


class _Jup:
    async def quotes(self, mints):
        table = {NVDAX: 135.0, NEWX: 20.0, FAKE: 0.000003}
        return {m: Quote(table[m], 0.4) for m in mints if m in table}

    async def token_meta(self, mints):
        meta = {
            NVDAX: TokenMeta(NVDAX, "NVDAx", "NVIDIA xStock", 8, "https://icon/nvdax.webp", verified=True,
                             dev=XSTOCK_ISSUER),
            NEWX: TokenMeta(NEWX, "WYNNx", "Wynn Resorts xStock", 8, None, verified=True, dev=XSTOCK_ISSUER),
            FAKE: TokenMeta(FAKE, "TSLAx", "Tesla xStock", 6, None, verified=False, dev="SomeoneElse111"),
        }
        return {m: meta[m] for m in mints if m in meta}


def test_wallet_sync_yields_xstocks_as_equity():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(_rpc)) as h:
            src = SolanaWalletSource(Settings(), h, _Jup(), sleep=lambda *_: asyncio.sleep(0))
            return await src.fetch(SourceAccount(address=OWNER))

    by = {d.symbol: d for d in asyncio.run(run())}
    assert set(by) == {"NVDAx", "WYNNx"}  # the copycat TSLAx is dust-priced and unverified: hidden
    assert by["NVDAx"].asset_class == "equity" and by["NVDAx"].price_key == f"jup:{NVDAX}"
    assert by["NVDAx"].quantity == pytest.approx(3.5) and by["NVDAx"].price_usd == 135.0
    assert by["NVDAx"].logo_url == "https://icon/nvdax.webp"


# ------------------------------------------------------------------ Trim
def _exp(hid: str, sym: str, yes: float, no: float) -> Exposure:
    return Exposure(symbol=sym, holding_id=hid, relevance=1, delta=-0.2, impact_yes_pct=0, impact_no_pct=0,
                    impact_yes_usd=yes, impact_no_usd=no, confidence=0.8, rationale="")


def _fixture(address: str | None = OWNER):
    accounts = [
        Account(id="sol", provider="solana", label="Phantom", address=address),
        Account(id="t212", provider="trading212", label="T212"),
    ]
    holdings = [
        Holding(id="hx", account_id="sol", symbol="NVDAx", name="NVIDIA xStock", asset_class="equity", quantity=20,
                price_usd=135, value_usd=2700, source="solana"),
        Holding(id="hn", account_id="t212", symbol="NVDA", name="NVIDIA", asset_class="equity", quantity=100,
                price_usd=150, value_usd=15000, source="trading212"),
        Holding(id="hg", account_id="sol", symbol="SOL", name="Solana", asset_class="crypto", quantity=10,
                price_usd=100, value_usd=1000, source="solana"),
    ]
    # YES is bad: NVDA (not on Solana) loses most, NVDAx loses 800 of swing, SOL gains in YES (never trimmed)
    exposures = [_exp("hn", "NVDA", -3000, 1000), _exp("hx", "NVDAx", -600, 200), _exp("hg", "SOL", 100, -50)]
    yes, no = sum(e.impact_yes_usd for e in exposures), sum(e.impact_no_usd for e in exposures)
    ev = SimpleNamespace(exposures=exposures, dollar_delta=yes - no, impact_yes_usd=yes, impact_no_usd=no)
    a = SimpleNamespace(portfolio=SimpleNamespace(accounts=accounts), holdings=holdings)

    async def price_keys(_session):
        return {"hx": f"jup:{NVDAX}", "hn": "yahoo:NVDA", "hg": f"jup:{WSOL_MINT}"}

    c = SimpleNamespace(portfolio=SimpleNamespace(price_keys=price_keys), settings=Settings())
    market = SimpleNamespace(id="polymarket:1", question="Chip export limits by June?")
    return TrimService(c), a, ev, market


def _jupiter(swap_ok: bool = True, held: float = 20.0):
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path.endswith("/quote"):
            amount = int(req.url.params["amount"])
            return httpx.Response(200, json={"inAmount": str(amount), "outAmount": str(int(amount / 1e8 * 134.5e6)),
                                             "priceImpactPct": "0.001"})
        if req.url.path.endswith("/swap"):
            body = json.loads(req.content)
            assert body["userPublicKey"] == OWNER and body["quoteResponse"]["outAmount"]
            return httpx.Response(200, json={"swapTransaction": "AQID"} if swap_ok else {"error": "route failed"})
        body = json.loads(req.content)  # Solana RPC
        assert body["method"] == "getTokenAccountsByOwner" and body["params"][1] == {"mint": NVDAX}
        return httpx.Response(200, json={"result": {"value": [{"account": {"data": {"parsed": {"info": {
            "tokenAmount": {"uiAmount": held}}}}}}]}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client, calls


def test_trim_fraction_auto_is_a_small_step():
    e = _exp("hx", "NVDAx", -600, 200)
    assert trim_fraction(-3200, e, None) == (TRIM_AUTO_SHARE, TRIM_AUTO_SHARE)
    assert trim_fraction(-3200, e, 1.0) == (TRIM_MAX_SHARE, TRIM_MAX_SHARE)
    assert trim_fraction(-800, e, 0.1)[0] == pytest.approx(0.1)


def test_trim_quote_sells_the_solana_position(monkeypatch):
    svc, a, ev, market = _fixture()
    client, _ = _jupiter()
    monkeypatch.setattr(trim_mod, "get_client", lambda *_a, **_k: client)
    q = asyncio.run(svc.quote("s", a, ev, market, None))
    f = TRIM_AUTO_SHARE
    assert q.instrument == "trim" and q.trim_symbol == "NVDAx" and q.venue == "jupiter" and q.side == "yes"
    assert q.shares == pytest.approx(20 * f) and q.trim_usd == pytest.approx(2700 * f)
    assert q.payout_usd == pytest.approx(800 * f)
    # 5 NVDAx sold at 135 but 134.5 received: $2.50 swap cost + network fee, paid in both outcomes
    assert q.cost_usd == pytest.approx(2.5 + trim_mod.NETWORK_FEE_USD, abs=0.01)
    assert q.hedged.yes_usd == pytest.approx(ev.impact_yes_usd + 600 * f - q.cost_usd, abs=0.01)
    assert q.hedged.no_usd == pytest.approx(ev.impact_no_usd - 200 * f - q.cost_usd, abs=0.01)
    assert q.executable_on_solana and "US persons" in q.note


def test_trim_quote_needs_a_solana_position(monkeypatch):
    svc, a, ev, market = _fixture()
    ev.exposures = [e for e in ev.exposures if e.holding_id != "hx"]
    with pytest.raises(LookupError):
        asyncio.run(svc.quote("s", a, ev, market, None))


def test_trim_transaction_only_for_the_holding_wallet(monkeypatch):
    client, calls = _jupiter(held=3.0)
    monkeypatch.setattr(trim_mod, "get_client", lambda *_a, **_k: client)
    svc, a, ev, _ = _fixture()
    req = HedgeTxRequest(instrument="trim", market_id="polymarket:1", side="yes", shares=5.0, wallet=OTHER)
    tx = asyncio.run(svc.transaction("s", a, ev, req))
    assert tx.transaction_b64 is None and "another wallet" in tx.note and not calls

    tx = asyncio.run(svc.transaction("s", a, ev, req.model_copy(update={"wallet": OWNER})))
    assert tx.transaction_b64 == "AQID" and tx.venue == "jupiter"
    assert "Sized to the 3 NVDAx" in tx.note  # on-chain balance below the quoted 5

    demo_svc, demo_a, demo_ev, _ = _fixture(address=None)
    tx = asyncio.run(demo_svc.transaction("s", demo_a, demo_ev, req.model_copy(update={"wallet": OWNER})))
    assert tx.transaction_b64 is None and "demo wallet" in tx.note
