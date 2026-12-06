"""Phoenix perps: trader state parsing, positions as holdings (sign + notional), protection terms, onboarding,
deposit instructions and order building. Fixtures are recorded from perp-api.phoenix.trade (2026-12-06); no network."""

from __future__ import annotations

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.core.cache import init_cache
from app.domain.models import HedgeQuote, Holding, Market, ScenarioPnl
from app.providers.portfolio.base import SourceAccount
from app.providers.portfolio.connectors import ConnectorContext
from app.providers.portfolio.phoenix_positions import PhoenixPositionsSource, link_wallets, position_drafts
from app.services import venues
from app.services.impact import DeltaEstimate
from app.services.matching import get_factor_graph
from app.services.risk import EventRiskBuilder, counts
from app.services.venues import phoenix as P

FIX = Path(__file__).parent / "fixtures" / "phoenix"
TRADER = "8vvB9j4Lja9Y7LSA3EaX4pVWXqS6mfnp2DaxoCXLi8az"
NEW = "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9"
BLOCKHASH = "4sGjMW1sUnHzSxGspuhpqLDx6wiyjNtZAMdL4VZHirAn"
assert venues  # package import


def fx(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def run(coro):
    return asyncio.run(coro)


def nvda_state(qty_lots: int = -3000, entry: float = 140.0, mark: float = 135.0, collateral: float = 400.0,
               free: float = 50.0) -> dict:
    """A cross account with `free` USDC and an isolated NVDA position (base lots: 3 decimals)."""
    qty = qty_lots / 1000
    value = qty * mark
    upnl = qty * (mark - entry)
    return {"authority": TRADER, "snapshot": {"capabilities": {"state": "cold"}, "subaccounts": [
        {"subaccountIndex": 0, "collateral": str(int(free * 1e6)), "margin": {
            "portfolioValue": {"ui": f"{free}"}, "withdrawableQuoteCollateral": {"ui": f"{free}"},
            "riskTier": "safe", "positions": {}}, "positions": []},
        {"subaccountIndex": 1, "collateral": str(int(collateral * 1e6)), "margin": {
            "portfolioValue": {"ui": f"{collateral + upnl}"}, "withdrawableQuoteCollateral": {"ui": "0"},
            "riskTier": "safe", "positions": {"NVDA": {"positionValue": {"ui": f"{value}"},
                                                       "initialMargin": {"ui": "202.5"},
                                                       "liquidationPrice": {"ui": "198.0"}}}},
         "positions": [{"symbol": "NVDA", "basePositionLots": str(qty_lots), "entryPriceUsd": str(entry),
                        "stopLossTriggers": [{"triggerPriceUsd": "187.1"}], "takeProfitTriggers": []}]},
    ]}}


class Routes:
    """httpx MockTransport answering Phoenix paths from fixtures; records request bodies."""

    def __init__(self, table: dict[str, tuple[int, object]]):
        self.table = table
        self.bodies: dict[str, dict] = {}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if req.method == "POST":
            self.bodies[path] = json.loads(req.content or b"{}")
        for prefix, (status, body) in self.table.items():
            if path == prefix or path.startswith(prefix):
                return httpx.Response(status, json=body)
        return httpx.Response(404, json={"error": f"no route {path}"})


def client(table) -> tuple[P.PhoenixClient, Routes]:
    routes = Routes(table)
    return P.PhoenixClient(http=httpx.AsyncClient(transport=httpx.MockTransport(routes)), cache=False), routes


def base_table(state: dict | None = None) -> dict:
    return {
        "/v1/view/exchange/markets": (200, fx("markets.json")),
        f"/v1/trader/state/{TRADER}": (200, state or fx("trader_state_with_position.json")),
        f"/v1/trader/state/{NEW}": (200, fx("trader_state_uninitialized.json")),
        "/v1/funding/overview/NVDA": (200, fx("funding_overview_NVDA.json")),
        "/v1/market/NVDA/next-market-calendar-transition": (200, fx("calendar_NVDA.json")),
        "/v1/view/exchange/keys": (200, fx("exchange_keys.json")),
        "/v1/exchange/build-register-ixs": (200, fx("build_register_ixs.json")),
        "/v1/ix/place-isolated-market-order-enhanced": (200, fx("order_enhanced.json")),
        "/v1/markets/stats/latest": (200, {"markets": [{"symbol": "NVDA", "mark_price": 135.0,
                                                        "prev_day_mark_price": 132.0}]}),
    }


def venue(table) -> tuple[P.PhoenixVenue, Routes]:
    c, routes = client(table)
    v = P.PhoenixVenue(client=c)

    async def bh():
        return BLOCKHASH

    v.blockhash = bh  # type: ignore[method-assign]
    return v, routes


# ------------------------------------------------------------------------------------------------ parsing
def test_markets_parse_lots_fees_and_closed_sessions():
    mk = P.parse_markets(fx("markets.json"))
    nvda, btc = mk["NVDA"], mk["BTC"]
    assert nvda.base_decimals == 3 and btc.base_decimals == 4
    assert nvda.asset_class == "equities" and not nvda.open and nvda.band  # recorded on a Sunday
    assert btc.open and btc.session is None
    assert 0 < nvda.maintenance_share < 0.05 and nvda.leverage_for(0.05) == P.LEVERAGE


def test_trader_state_with_position():
    t = P.parse_trader(TRADER, fx("trader_state_with_position.json"), P.parse_markets(fx("markets.json")))
    assert t.registered and t.state == "cold"
    (p,) = t.positions
    assert p.symbol == "BTC" and p.side == "short" and p.qty == pytest.approx(-0.006)
    assert p.entry == 46697 and p.mark > 0 and p.liquidation_price and p.subaccount == 1
    assert p.upnl == pytest.approx(p.qty * (p.mark - p.entry))
    assert t.equity_usd == pytest.approx(4.479696)


def test_uninitialized_trader_is_not_registered():
    t = P.parse_trader(NEW, fx("trader_state_uninitialized.json"), {})
    assert not t.registered and t.positions == []


def test_triggers_and_free_collateral():
    t = P.parse_trader(TRADER, nvda_state(), P.parse_markets(fx("markets.json")))
    assert t.free_usd == 50.0 and t.positions[0].stop_price == 187.1 and t.positions[0].take_profit_price is None


# ------------------------------------------------------------------------------------------------ holdings
def test_positions_become_exposure_plus_cash_that_sum_to_equity():
    mk = P.parse_markets(fx("markets.json"))
    t = P.parse_trader(TRADER, nvda_state(), mk)
    drafts = {d.symbol: d for d in position_drafts(t, mk)}
    nvda, cash = drafts["NVDA"], drafts["USDC"]
    assert nvda.quantity == pytest.approx(-3.0) and nvda.price_usd == pytest.approx(135.0)
    assert nvda.price_key == "phx:NVDA" and nvda.asset_class == "equity" and "short" in nvda.name
    assert cash.asset_class == "stablecoin" and cash.price_key == "usd:1"
    total = sum(d.quantity * d.price_usd for d in drafts.values())
    assert total == pytest.approx(t.equity_usd)
    # the cash leg does not move with NVDA: collateral - qty x entry
    assert cash.quantity == pytest.approx(450.0 + 3.0 * 140.0)
    # what you own: the isolated short is its subaccount's equity, the cash leg only the free cross collateral
    own = {k: d.quantity * d.price_usd + (d.cash_usd or 0.0) for k, d in drafts.items()}
    assert own["NVDA"] == pytest.approx(400.0 + 15.0) and own["USDC"] == pytest.approx(50.0)
    assert sum(own.values()) == pytest.approx(t.equity_usd)
    # entry and the auto-close level travel along: a short closes at the lower of stop (187.1) and liquidation (198)
    assert nvda.entry_price == pytest.approx(140.0) and nvda.exit_price == pytest.approx(187.1)


def test_connector_fetch_and_unregistered_wallet():
    c, _ = client(base_table(nvda_state()))
    src = PhoenixPositionsSource(client=c)
    drafts = run(src.fetch(SourceAccount(address=TRADER)))
    assert {d.symbol for d in drafts} == {"NVDA", "USDC"} and "1 open perp" in drafts.note
    empty = run(src.fetch(SourceAccount(address=NEW)))
    assert list(empty) == [] and "No Phoenix account" in empty.note
    assert src.prepare({"address": TRADER}, None).label.startswith("Phoenix ")


def test_connector_builds_from_registry_context():
    src = PhoenixPositionsSource(ConnectorContext(settings=None, http=httpx.AsyncClient()))
    assert src.spec.key == "phoenix" and src.spec.kind == "wallet"


def _market(p: float = 0.3) -> Market:
    return Market(id="polymarket:1", venue="polymarket", question="Will the US ban Nvidia chip exports?",
                  url="https://example.test", tags=[], prob_yes=p, prob_adj=p, confidence=0.8, volume_usd=1e6,
                  liquidity_usd=1e5, end_date=datetime.now(UTC) + timedelta(days=60))


def _holding(hid: str, value: float, source: str, symbol: str = "NVDA", cls: str = "equity") -> Holding:
    return Holding(id=hid, account_id=source, symbol=symbol, name=symbol, asset_class=cls, quantity=value / 135,
                   price_usd=135, value_usd=value, source=source)


def test_short_perp_offsets_the_stock_in_event_impacts():
    stock, short = _holding("h1", 1000.0, "trading212"), _holding("h2", -400.0, "phoenix")
    assert counts(short) and not counts(_holding("h3", -5.0, "csv"))
    graph = get_factor_graph()
    profiles = {h.id: graph.profile(h) for h in (stock, short)}
    est = DeltaEstimate(delta=-0.12, confidence=0.8, factor="semis", rationale="", source="factor")
    ev = EventRiskBuilder(None).build_event(_market(), [stock, short], profiles, {"h1": est, "h2": est},
                                            {"h1": 1.0, "h2": 1.0})
    assert ev is not None
    by = {e.holding_id: e for e in ev.exposures}
    assert by["h1"].impact_yes_usd < 0 < by["h2"].impact_yes_usd  # the short gains when NVDA falls
    assert ev.dollar_delta == pytest.approx(-0.12 * (1000 - 400), rel=1e-3)


def test_portfolio_total_counts_perp_shorts_and_nothing_else_negative():
    from app.core.db import AccountRow, HoldingRow
    from app.services.portfolio import PortfolioServiceImpl

    svc = object.__new__(PortfolioServiceImpl)
    rows = [HoldingRow(id="a", account_id="x", session="s", symbol="NVDA", name="n", asset_class="equity", quantity=1,
                       price_usd=1000, value_usd=1000, source="trading212"),
            HoldingRow(id="b", account_id="y", session="s", symbol="NVDA", name="n", asset_class="equity", quantity=-3,
                       price_usd=135, value_usd=-405, source="phoenix"),
            HoldingRow(id="c", account_id="y", session="s", symbol="USDC", name="n", asset_class="stablecoin",
                       quantity=870, price_usd=1, value_usd=870, source="phoenix"),
            HoldingRow(id="d", account_id="z", session="s", symbol="X", name="n", asset_class="other", quantity=-1,
                       price_usd=10, value_usd=-10, source="csv")]
    accs = [AccountRow(id=i, session="s", provider=p, label=p) for i, p in (("x", "trading212"), ("y", "phoenix"),
                                                                              ("z", "csv"))]
    port = svc._build(accs, rows)
    assert port.total_value_usd == pytest.approx(1000 - 405 + 870)


def test_link_wallets_adds_a_phoenix_account_once():
    from app.core.db import AccountRow

    class Accounts:
        def __init__(self):
            self.rows: list[AccountRow] = []

        def list(self, session):
            return [r for r in self.rows if r.session == session]

        def add(self, row):
            self.rows.append(row)
            return row

    class Db:
        accounts = Accounts()

    class Service:
        def __init__(self):
            self.db = Db()
            self.synced: list[str] = []

        async def _sync_row(self, acc):
            self.synced.append(acc.id)

    svc = Service()
    c, _ = client(base_table(nvda_state()))
    ids = run(link_wallets(svc, "s1", [TRADER, NEW], c))
    assert len(ids) == 1 and svc.db.accounts.rows[0].provider == "phoenix" and svc.synced == ids
    assert run(link_wallets(svc, "s1", [TRADER], c)) == []  # already linked
    assert run(link_wallets(svc, "s1", [TRADER], c, explicit=True)) == ids  # resync on request


def test_overlapping_link_passes_add_the_phoenix_account_once():
    from app.core.db import AccountRow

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

    class SlowClient:  # a network round trip: the other passes run while this one waits on Phoenix
        def __init__(self, inner):
            self.inner = inner

        async def trader(self, addr, fresh=False):
            await asyncio.sleep(0.01)
            return await self.inner.trader(addr, fresh)

    svc = Service()
    inner, _ = client(base_table(nvda_state()))
    c = SlowClient(inner)

    async def three_syncs():  # e.g. the same wallet connected three times in quick succession
        return await asyncio.gather(*(link_wallets(svc, "s1", [TRADER], c) for _ in range(3)))

    run(three_syncs())
    assert [r.provider for r in svc.db.accounts.rows] == ["phoenix"]


# ------------------------------------------------------------------------------------------------ terms
def test_terms_funding_sign_margin_and_auto_close():
    mk = P.parse_markets(fx("markets.json"))["NVDA"]
    t = P.build_terms(mk, 135.0, 1000.0, short=True, rate_pct_hour=0.002, move=0.08, reopens="reopens in 12 h")
    assert t.funding_usd_per_day == pytest.approx(-1000 * 0.00002 * 24)  # positive rate: shorts earn
    assert t.funding_usd == pytest.approx(t.funding_usd_per_day * 90, abs=0.01)
    assert t.margin_usd == 500.0 and t.leverage == 2.0
    assert 135 < t.stop_price < t.liquidation_price and t.take_profit_price == pytest.approx(124.2)
    assert not t.market_open and "reopens in 12 h" in t.market_note and "earns about" in t.summary.lower()
    long = P.build_terms(mk, 135.0, 1000.0, short=False, rate_pct_hour=0.002, move=0.08)
    assert long.funding_usd_per_day > 0 and long.liquidation_price < long.stop_price < 135 < long.take_profit_price


def test_apply_terms_adds_only_funding_that_costs():
    q = HedgeQuote(instrument="perp", market_id="polymarket:1", question="q", side="yes", venue="phoenix", shares=7,
                   price=135, cost_usd=1.0, payout_usd=100, protected_loss_usd=99, coverage=0.5,
                   unhedged=ScenarioPnl(yes_usd=-200, no_usd=50), hedged=ScenarioPnl(yes_usd=-101, no_usd=0),
                   executable_on_solana=True, perp_symbol="NVDA", perp_notional_usd=1000, note="Short.")
    mk = P.parse_markets(fx("markets.json"))["NVDA"]
    earns = P.apply_terms(q, P.build_terms(mk, 135, 1000, True, 0.002, 0.08))
    assert earns.cost_usd == 1.0 and earns.phoenix and earns.note.startswith("Short. ")
    pays = P.apply_terms(q, P.build_terms(mk, 135, 1000, False, 0.002, 0.08))
    assert pays.cost_usd == pytest.approx(1.0 + 0.48 * 90) and pays.hedged.yes_usd == pytest.approx(-101 - 43.2)


def test_venue_terms_use_recorded_funding_and_calendar():
    v, _ = venue(base_table())
    t = run(v.terms("NVDA", 1000.0, True, 135.0, move=0.1))
    assert t is not None and t.symbol == "NVDA" and t.market_note and t.take_profit_price == pytest.approx(121.5)
    assert run(v.terms("NOPE", 1000.0, True, 1.0)) is None


def test_funding_rate_normalises_crypto_units_to_percent():
    # crypto perps quote fundingRate as 10^4 x the hourly share (BTC 0.1245 = 0.001245 %/h), stocks as percent
    btc = [{"fundingAmountPerUnit": "0.56", "markPrice": "44994", "fundingRate": "0.1245"}] * 5
    c, _ = client({"/v1/funding/overview/BTC": (200, {"points": btc})})
    assert run(c.funding_rate("BTC")) == pytest.approx(0.001245)


def test_prices_provider_reads_marks():
    c, _ = client(base_table())
    q = run(P.PhoenixPrices(c).quotes(["NVDA", "NOPE"]))
    assert q["NVDA"].price_usd == 135.0 and q["NVDA"].change_24h_pct == pytest.approx((135 / 132 - 1) * 100)
    assert "NOPE" not in q


# ------------------------------------------------------------------------------------------------ instructions
def test_pdas_match_phoenix_and_sdk():
    assert P.trader_pda("gP5hBKHfbDxsz4ZqdZx57DQ4kPjMZMT1aPMAeGmmScs") == "DFjp6Z89hcvXbcJweXw2hFpsFng93G6qrF8DvnT2xFUn"
    assert P.ember_state() == "6ur7v6AXNpnHeEb6xuk7PyezvZ1i5GrgYyWZkNCpzbRz"
    reg = fx("build_register_ixs.json")
    assert reg["traderPda"] == P.trader_pda(NEW)


def test_deposit_instructions_layout():
    keys = fx("exchange_keys.json")
    create, ember, dep = P.deposit_instructions(TRADER, 2_500_000, keys)
    assert str(create.program_id) == P.ATA_PROGRAM and bytes(create.data) == b"\x01"
    assert str(ember.program_id) == P.EMBER_PROGRAM
    assert bytes(ember.data) == P.disc("deposit") + (2_500_000).to_bytes(8, "little")
    assert bytes(dep.data)[:8] == P.disc("deposit_funds") and len(dep.accounts) == 8 + 2
    assert str(dep.accounts[5].pubkey) == P.trader_pda(TRADER) and dep.accounts[3].is_signer
    assert str(dep.accounts[4].pubkey) == str(ember.accounts[5].pubkey) == P.ata(TRADER, keys["canonicalMint"])
    with pytest.raises(ValueError):
        P.deposit_instructions(TRADER, 0, keys)


def test_tp_sl_body_directions():
    assert P.tp_sl_body(187.0, 124.0, short=True) == {
        "stopLossTriggerPrice": 187.0, "stopLossExecutionPrice": 205.7,
        "takeProfitTriggerPrice": 124.0, "takeProfitExecutionPrice": 124.31}
    assert P.tp_sl_body(None, None, True) is None


def test_builder_code_is_off_by_default(monkeypatch):
    monkeypatch.delenv("PHOENIX_BUILDER_AUTHORITY", raising=False)
    assert P.builder_fields() == {}
    monkeypatch.setenv("PHOENIX_BUILDER_AUTHORITY", "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM")
    assert P.builder_fields() == {"flightBuilderAuthority": "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"}


# ------------------------------------------------------------------------------------------------ flows
def test_order_needs_an_account_first():
    v, _ = venue(base_table())
    res = run(v.order_tx(NEW, "NVDA", True, 0.05, 135.0))
    assert res.step == "register" and res.transaction_b64 is None


def test_order_asks_for_a_deposit_when_margin_is_short():
    v, _ = venue(base_table(nvda_state(free=5.0)))
    res = run(v.order_tx(TRADER, "NVDA", True, 1.0, 135.0))
    fee = P.parse_markets(fx("markets.json"))["NVDA"].taker_fee
    assert res.step == "deposit" and res.deposit_usd == pytest.approx(135 / 2 * 1.02 + 2 * fee * 135 - 5, abs=0.02)


def test_order_with_auto_close_and_builder(monkeypatch):
    monkeypatch.setenv("PHOENIX_BUILDER_AUTHORITY", "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM")
    v, routes = venue(base_table(nvda_state(free=50.0)))
    terms = run(v.terms("NVDA", 0.05 * 135, True, 135.0, move=0.08))
    res = run(v.order_tx(TRADER, "NVDA", True, 0.05, 135.0, terms))
    assert res.transaction_b64 and res.step is None and "Closes itself" in res.note and "Liquidation near" in res.note
    body = routes.bodies["/v1/ix/place-isolated-market-order-enhanced"]
    assert body["side"] == "ask" and body["targetLeverage"] == 2.0 and body["transferAmount"] == round(
        0.05 * 135 / 2 * 1.02 * 1e6)
    assert body["tpSl"]["stopLossTriggerPrice"] == terms.stop_price
    assert body["tpSl"]["takeProfitTriggerPrice"] == terms.take_profit_price
    assert body["flightBuilderAuthority"] == "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
    from solders.transaction import Transaction

    tx = Transaction.from_bytes(base64.b64decode(res.transaction_b64))
    assert str(tx.message.account_keys[0]) == TRADER and len(tx.message.instructions) == 2 + len(
        fx("order_enhanced.json")["instructions"])


def test_order_maps_phoenix_errors():
    table = base_table(nvda_state(free=500.0))
    table["/v1/ix/place-isolated-market-order-enhanced"] = (400, fx("order_insufficient.json"))
    v, _ = venue(table)
    assert run(v.order_tx(TRADER, "NVDA", True, 0.05, 135.0)).step == "deposit"
    table["/v1/ix/place-isolated-market-order-enhanced"] = (404, fx("order_not_registered.json"))
    v, _ = venue(table)
    assert run(v.order_tx(TRADER, "NVDA", True, 0.05, 135.0)).step == "register"


def test_register_flow_only_forwards_transactions_it_built():
    run(init_cache(None))
    table = base_table()
    table["/v1/exchange/send-register-ixs"] = (200, {"signature": "sig123", "traderPda": "pda"})
    v, routes = venue(table)

    async def flow():
        built = await v.register_tx(NEW)
        from solders.transaction import Transaction

        tx = Transaction.from_bytes(base64.b64decode(built["transaction_b64"]))
        assert tx.message.header.num_required_signatures == 2 and str(tx.message.account_keys[0]) == NEW
        assert built["rent_sol"] == P.REGISTER_RENT_SOL
        done = await v.submit_register(NEW, built["transaction_b64"])
        assert done["signature"] == "sig123"
        assert routes.bodies["/v1/exchange/send-register-ixs"]["txFeePayer"] == NEW
        with pytest.raises(PermissionError):
            await v.submit_register(NEW, base64.b64encode(b"\x01" + bytes(64) + b"forged message").decode())

    run(flow())


def test_deposit_tx_requires_account_and_builds():
    v, _ = venue(base_table(nvda_state()))
    out = run(v.deposit_tx(TRADER, 25.0))
    assert out["amount_usd"] == 25.0 and out["transaction_b64"]
    with pytest.raises(LookupError):
        run(v.deposit_tx(NEW, 25.0))
    with pytest.raises(ValueError):
        run(v.deposit_tx(TRADER, 0.001))


def test_coverage_counts_portfolio_perps_once():
    from app.services.coverage import without_held_perps
    from app.services.risk import EventModel, PortfolioAnalysis

    stock, short = _holding("h1", 1000.0, "trading212"), _holding("h2", -400.0, "phoenix")
    graph = get_factor_graph()
    profiles = {h.id: graph.profile(h) for h in (stock, short)}
    est = DeltaEstimate(delta=-0.12, confidence=0.8, factor="semis", rationale="", source="factor")
    ev = EventRiskBuilder(None).build_event(_market(), [stock, short], profiles, {"h1": est, "h2": est},
                                            {"h1": 1.0, "h2": 1.0})
    assert isinstance(ev, EventModel)
    from app.domain.models import Portfolio

    a = PortfolioAnalysis("k", Portfolio(accounts=[], holdings=[stock, short], total_value_usd=600), [stock, short],
                          profiles, [ev])
    g = without_held_perps(a)
    assert [h.id for h in g.holdings] == ["h1"] and g.total == 1000.0
    assert g.events[0].impact_yes_usd == pytest.approx(ev.exposures[0].impact_yes_usd if ev.exposures[0].holding_id
                                                       == "h1" else ev.exposures[1].impact_yes_usd)
    assert abs(g.events[0].dollar_delta) > abs(ev.dollar_delta)


def test_triggers_in_ticks_as_the_api_returns_them():
    """Live shape (2026-12-06): `trigger.triggerPriceTicks`, priced via the position's entry ticks -> USD ratio."""
    trig = lambda tid, ticks, status="active": {tid: "x", "trigger": {"triggerPriceTicks": ticks,
                                                                       "executionPriceTicks": "1", "side": "bid"},
                                                "status": status}
    rows = {"symbol": "NVDA", "basePositionLots": -25, "entryPriceTicks": "13932", "entryPriceUsd": "139.32",
            "stopLossTriggers": [trig("stopLossId", "18910")],
            "takeProfitTriggers": [trig("takeProfitId", "9000", "cancelled"), trig("takeProfitId", "8496")]}
    body = {"snapshot": {"capabilities": {"state": "active"}, "subaccounts": [
        {"subaccountIndex": 1, "margin": {"positions": {}}, "positions": [rows]}]}}
    (p,) = P.parse_trader(TRADER, body, P.parse_markets(fx("markets.json"))).positions
    assert p.stop_price == pytest.approx(189.10) and p.take_profit_price == pytest.approx(84.96)
