"""A real small Solana portfolio shows what it is: Jupiter bets imported with cost and P&L, wallet coins under $1
kept, perps at what they are worth to you, duplicate accounts merged, and today's change of a fresh position counted
from its entry."""

from __future__ import annotations

import asyncio
import copy
import json
import time
from pathlib import Path

import httpx
import pytest

from app.core.db import AccountRow, Database, HoldingRow
from app.providers.portfolio.base import SourceAccount
from app.providers.portfolio.jupiter_predictions import (
    JupiterPredictionsSource,
    index_market_id,
    link_wallets,
    position_draft,
)

FIX = Path(__file__).parent / "fixtures" / "jupiter"
WALLET = "8vvB9j4Lja9Y7LSA3EaX4pVWXqS6mfnp2DaxoCXLi8az"


def positions() -> dict:
    return json.loads((FIX / "positions.json").read_text(encoding="utf-8"))


def source(body: dict | None = None, delay: float = 0.0) -> tuple[JupiterPredictionsSource, list]:
    calls: list = []

    async def handler(req: httpx.Request) -> httpx.Response:
        calls.append(dict(req.url.params))
        if delay:
            await asyncio.sleep(delay)
        return httpx.Response(200, json=body if body is not None else positions())

    return JupiterPredictionsSource(http=httpx.AsyncClient(transport=httpx.MockTransport(handler))), calls


# ------------------------------------------------------------------------------------------------ Jupiter bets
def test_jupiter_position_maps_to_a_linked_prediction_holding():
    row = positions()["data"][0]
    d = position_draft(row)
    shares = float(row["contractsDecimal"])
    assert d.symbol == "YES" and d.asset_class == "prediction" and d.quantity == pytest.approx(shares)
    assert d.market_id == "polymarket:691340" and d.price_key == "jpm:POLY-691340:yes"  # live Jupiter sell price
    assert d.price_usd == pytest.approx(int(row["sellPriceUsd"]) / 1e6)  # what the shares sell for now
    cost = (int(row["totalCostUsd"]) + int(row["feesPaidUsd"])) / 1e6
    assert d.entry_price * d.quantity == pytest.approx(cost)  # cost basis includes fees
    assert d.opened_at == pytest.approx(row["openedAt"])
    assert d.name.startswith("AI bubble burst") and "December 31, 2026" in d.name


def test_jupiter_settled_positions_win_their_payout_or_drop():
    row = positions()["data"][0]
    won = {**copy.deepcopy(row), "claimable": True, "sellPriceUsd": "0"}
    d = position_draft(won)
    assert d.price_usd * d.quantity == pytest.approx(int(row["payoutUsd"]) / 1e6) and d.price_key is None  # settled
    lost = {**copy.deepcopy(row), "sellPriceUsd": "0", "markPriceUsd": "0"}
    assert position_draft(lost) is None
    assert index_market_id("KALSHI-KXFED-26DEC") == "kalshi:KXFED-26DEC" and index_market_id("X") is None


def test_jupiter_fetch_and_link_once():
    src, calls = source()
    drafts = asyncio.run(src.fetch(SourceAccount(address=WALLET)))
    assert len(drafts) == 1 and drafts.note == "1 open bet" and calls[0]["ownerPubkey"] == WALLET

    class Accounts:
        def __init__(self):
            self.rows: list[AccountRow] = []

        def list(self, session):
            return [r for r in self.rows if r.session == session]

        def add(self, row):
            self.rows.append(row)
            return row

    class Service:
        def __init__(self):
            self.db = type("Db", (), {"accounts": Accounts()})()

        async def _sync_row(self, acc):
            await asyncio.sleep(0)

    svc = Service()
    slow, _ = source(delay=0.01)

    async def three():
        return await asyncio.gather(*(link_wallets(svc, "s1", [WALLET], slow) for _ in range(3)))

    asyncio.run(three())
    assert [r.provider for r in svc.db.accounts.rows] == ["jupiter"]

    empty, _ = source({"data": [], "pagination": {"hasNext": False}})
    svc2 = Service()
    svc2.db.accounts.rows = []
    assert asyncio.run(link_wallets(svc2, "s1", [WALLET], empty)) == [] and svc2.db.accounts.rows == []


# ------------------------------------------------------------------------------------------------ portfolio view
def _row(i: str, acc: str, **kw) -> HoldingRow:
    base = {"id": i, "account_id": acc, "session": "s", "name": i, "asset_class": "crypto", "quantity": 1.0,
            "price_usd": 1.0, "value_usd": 1.0, "source": "solana", "symbol": i}
    return HoldingRow(**{**base, **kw})


def test_build_shows_equity_weights_and_pnl_of_a_fresh_short():
    from app.services.portfolio import PortfolioServiceImpl

    service = PortfolioServiceImpl.__new__(PortfolioServiceImpl)
    now = time.time()
    rows = [
        # an isolated NVDA short opened an hour ago at 139.32; NVDA rose 6.4% over the day but only ~0.7% since
        _row("NVDA", "p", source="phoenix", asset_class="equity", quantity=-0.025, price_usd=140.31,
             value_usd=-0.025 * 140.31, change_24h_pct=6.4, entry_price=139.32, exit_price=189.1,
             cash_usd=1.69 + 0.025 * 140.31, opened_at=now - 3600),
        _row("USDC", "p", source="phoenix", asset_class="stablecoin", quantity=5.254, value_usd=5.254,
             cash_usd=-(1.69 + 0.025 * 140.31)),
        _row("YES", "j", source="jupiter", asset_class="prediction", quantity=18.19, price_usd=0.175,
             value_usd=18.19 * 0.175, entry_price=0.3034, opened_at=now - 3 * 86400, market_id="polymarket:691340"),
        _row("SOL", "w", quantity=0.0119, price_usd=62.0, value_usd=0.0119 * 62.0, change_24h_pct=0.0),
    ]
    accs = [AccountRow(id=a, session="s", provider=p, label=p) for a, p in
            (("p", "phoenix"), ("j", "jupiter"), ("w", "solana"))]
    port = service._build(accs, rows)
    h = {x.symbol: x for x in port.holdings}
    assert h["NVDA"].equity_usd == pytest.approx(1.69) and h["USDC"].equity_usd == pytest.approx(0.06, abs=0.01)
    assert h["NVDA"].value_usd == pytest.approx(-3.51, abs=0.01)  # the exposure the risk engine reads
    assert sum(x.weight for x in port.holdings) == pytest.approx(1.0, abs=1e-4)
    assert all(0 <= x.weight <= 1 for x in port.holdings)
    assert h["NVDA"].pnl_usd == pytest.approx(-0.025 * (140.31 - 139.32), abs=1e-4)
    assert h["YES"].pnl_usd == pytest.approx(18.19 * (0.175 - 0.3034), abs=1e-4)
    assert h["NVDA"].exit_price_usd == 189.1 and h["NVDA"].opened_at is not None
    # opened an hour ago: today's change is its move since entry (-$0.02), not the 24h move of NVDA (-$0.21)
    assert port.change_24h_usd == pytest.approx(-0.02, abs=0.006)
    assert port.total_value_usd == pytest.approx(1.69 + 0.06 + 3.18 + 0.74, abs=0.02)
    acc = {a.id: a for a in port.accounts}
    assert acc["p"].value_usd == pytest.approx(1.75, abs=0.01)


def test_duplicate_accounts_from_older_builds_are_merged_on_open(tmp_path):
    path = tmp_path / "t.db"
    db = Database(path)
    for i in range(3):
        db.accounts.add(AccountRow(id=f"acc_w{i}", session="s", provider="solana", label="Phantom", address=WALLET))
    db.accounts.add(AccountRow(id="acc_o", session="other", provider="solana", label="Phantom", address=WALLET))
    db.accounts.add(AccountRow(id="acc_csv1", session="s", provider="csv", label="a"))
    db.accounts.add(AccountRow(id="acc_csv2", session="s", provider="csv", label="b"))
    db.holdings.replace("acc_w1", [_row("SOL", "acc_w1")])
    db._conn.close()
    db = Database(path)
    ids = sorted(a.id for a in db.accounts.list("s"))
    assert ids == ["acc_csv1", "acc_csv2", "acc_w0"]  # first wallet kept; address-less imports untouched
    assert [a.id for a in db.accounts.list("other")] == ["acc_o"]
    assert db.holdings.list("s") == []  # the duplicate's holdings went with it


# ------------------------------------------------------------------------------------------------ small wallet
def test_small_wallet_keeps_known_coins_under_a_dollar():
    from app.core.config import Settings
    from app.providers.portfolio.solana_wallet import TOKEN_PROGRAM, WSOL_MINT, SolanaWalletSource
    from app.providers.prices.base import Quote

    usdc, jupusd = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "JuprjznTrTSp2UFa3ZBUFgwdAmtZCq4MQCwysN55USD"
    junk = "JunkTokenMint111111111111111111111111111111"

    def tok(mint, ui):
        return {"account": {"data": {"parsed": {"info": {"mint": mint, "tokenAmount": {
            "uiAmountString": str(ui), "decimals": 6}}}}}}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        if body["method"] == "getMultipleAccounts":
            return httpx.Response(200, json={"result": {"value": [{"lamports": 11_886_285}]}})
        if body["method"] == "getTokenAccountsByOwner":
            vals = [tok(usdc, 0.604506), tok(jupusd, 0.020735), tok(junk, 3.0)] \
                if body["params"][1]["programId"] == TOKEN_PROGRAM else []
            return httpx.Response(200, json={"result": {"value": vals}})
        return httpx.Response(200, json={"result": []})

    class Jup:
        async def quotes(self, mints):
            table = {WSOL_MINT: 62.0, usdc: 1.0, jupusd: 1.0, junk: 0.1}
            return {m: Quote(table[m], 0.0) for m in mints if m in table}

        async def token_meta(self, mints):
            return {}

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as h:
            return await SolanaWalletSource(Settings(), h, Jup()).fetch(SourceAccount(address=WALLET))

    drafts = asyncio.run(run())
    by = {d.symbol: d for d in drafts}
    assert set(by) == {"SOL", "USDC", "JUPUSD"}  # $0.74, $0.60 and $0.02 of real coins; the $0.30 junk token stays out
    assert by["JUPUSD"].asset_class == "stablecoin" and by["SOL"].quantity == pytest.approx(0.011886285)
    assert drafts.note == "1 dust hidden"


# ------------------------------------------------------------------------------------------------ live prices
def test_jupiter_bets_reprice_live_at_the_sell_price(monkeypatch):
    from app.providers.markets import polymarket
    from app.providers.portfolio.jupiter_predictions import JupiterBetPrices

    class NoWait:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(polymarket, "jupiter_throttle", NoWait())
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        return httpx.Response(200, json={"pricing": {"sellYesPriceUsd": 171000, "sellNoPriceUsd": 811000}})

    prices = JupiterBetPrices(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    got = asyncio.run(prices.quotes(["POLY-691340:yes", "POLY-691340:no", "bad"]))
    assert got["POLY-691340:yes"].price_usd == pytest.approx(0.171)
    assert got["POLY-691340:no"].price_usd == pytest.approx(0.811)
    assert "bad" not in got and calls == ["/prediction/v1/markets/POLY-691340"]  # one call per market
    assert position_draft(positions()["data"][0]).price_key == "jpm:POLY-691340:yes"


def test_prediction_shares_prefer_the_live_venue_quote():
    from app.providers.prices.markets import MarketSharePrices

    def market(p):
        from datetime import UTC, datetime

        from app.domain.models import Market, Outcome

        return Market(id="polymarket:1", venue="polymarket", question="q", url="u", category="tech", prob_yes=p,
                      prob_adj=p, confidence=0.5, outcomes=[Outcome(name="Yes", price=p), Outcome(name="No", price=1 - p)],
                      updated_at=datetime.now(UTC))

    async def live(market_id):
        return market(0.40) if market_id == "polymarket:1" else None

    book = MarketSharePrices(lambda mid: market(0.30) if mid == "polymarket:1" else None, live)
    q = asyncio.run(book.quotes(["polymarket:1:0", "polymarket:1:1", "polymarket:2:0"]))
    assert q["polymarket:1:0"].price_usd == pytest.approx(0.40) and q["polymarket:1:1"].price_usd == pytest.approx(0.60)
    assert "polymarket:2:0" not in q
    offline = MarketSharePrices(lambda mid: market(0.30))  # no live lookup: the index price
    assert asyncio.run(offline.quotes(["polymarket:1:0"]))["polymarket:1:0"].price_usd == pytest.approx(0.30)


def test_stale_live_accounts_resync_in_the_background():
    from datetime import UTC, datetime, timedelta

    from app.services.portfolio import PortfolioServiceImpl

    svc = PortfolioServiceImpl.__new__(PortfolioServiceImpl)
    svc._auto_syncing, svc._logo_tasks = set(), set()
    synced: list[str] = []

    async def sync_row(acc):
        synced.append(acc.id)

    async def link(acc):
        return None

    svc._sync_row, svc._link_phoenix = sync_row, link
    old = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    fresh = datetime.now(UTC).isoformat()
    accs = [AccountRow(id="w_old", session="s", provider="solana", label="w", address=WALLET, last_synced=old),
            AccountRow(id="w_new", session="s", provider="solana", label="w", address=WALLET, last_synced=fresh),
            AccountRow(id="csv", session="s", provider="csv", label="c", last_synced=old),
            AccountRow(id="demo", session="s", provider="solana", label="d", is_demo=True, last_synced=old)]

    async def run():
        svc._auto_sync(accs)
        svc._auto_sync(accs)  # a second read while the first resync runs does not start another
        await asyncio.gather(*list(svc._logo_tasks))

    asyncio.run(run())
    assert synced == ["w_old"] and not svc._auto_syncing
