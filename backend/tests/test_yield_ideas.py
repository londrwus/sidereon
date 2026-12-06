import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.core.cache import MemoryCache
from app.domain.models import Account, Holding, Market, Portfolio, SolanaMarketInfo
from app.services import quant
from app.services import yield_ideas as Y
from app.services.venues.phoenix import PhoenixClient, parse_markets

FX = Path(__file__).parent / "fixtures"


def load(*parts: str):
    return json.loads(FX.joinpath(*parts).read_text(encoding="utf-8"))


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


@pytest.fixture
def no_pack(monkeypatch):
    monkeypatch.setattr(quant, "calibrate", lambda *a, **k: None)


def H(symbol: str, cls: str, value: float, acc: str = "w1", qty: float | None = None, source: str = "solana") -> Holding:
    q = qty if qty is not None else 1.0
    return Holding(id=f"{acc}:{symbol}", account_id=acc, symbol=symbol, name=symbol, asset_class=cls,  # type: ignore[arg-type]
                   quantity=q, price_usd=value / q, value_usd=value, source=source)  # type: ignore[arg-type]


ACCOUNTS = [Account(id="w1", provider="solana", label="Wallet"), Account(id="b1", provider="manual", label="Broker")]


def book(*holdings: Holding) -> Portfolio:
    return Portfolio(accounts=ACCOUNTS, holdings=list(holdings), total_value_usd=sum(h.value_usd for h in holdings))


def hourly(rates_pct: list[float], mark: float = 100.0, scale: float = 100.0) -> list[dict]:
    """Phoenix-style points: fundingRate in `scale` units of the hourly share, amount = share x mark."""
    t0 = 1_796_000_000
    return [{"timestamp": t0 + 3600 * i, "markPrice": str(mark), "fundingRate": str(r / 100 * scale),
             "fundingAmountPerUnit": str(r / 100 * mark)} for i, r in enumerate(rates_pct)]


MARKETS = parse_markets(load("phoenix", "markets.json"))


# ------------------------------------------------------------------------------------------------ funding
def test_rate_scale_reads_percent_on_stocks_and_bps_squared_on_crypto():
    nvda = load("phoenix", "funding_overview_NVDA.json")["points"]
    assert Y.rate_scale(nvda) == 100.0
    btc = [{"fundingAmountPerUnit": "0.56", "markPrice": "44994", "fundingRate": "0.124461039250"}] * 5
    assert Y.rate_scale(btc) == 10_000.0
    assert Y.rate_scale([]) == 100.0  # nothing to infer: the documented percent


def test_funding_stats_on_the_nvda_fixture():
    pts = load("phoenix", "funding_overview_NVDA.json")["points"]
    s = Y.funding_stats("NVDA", pts)
    rates = [float(p["fundingRate"]) / 100 for p in pts]
    assert s is not None and s.hours == 48
    assert s.funding_apy == pytest.approx(sum(rates) / len(rates) * 8760, rel=1e-4)
    assert 0 < s.forward_apy <= s.funding_apy
    assert s.flip_risk != "low"  # two days of history can never be "low"


def test_funding_stats_steady_vs_flipping():
    steady = Y.funding_stats("X", hourly([0.0012 + 0.0002 * ((i % 5) - 2) for i in range(168)]))
    assert steady.flip_risk == "low" and steady.same_sign_share == 1.0
    assert steady.forward_apy == pytest.approx(steady.funding_apy, rel=0.01)  # a clean history keeps its mean
    flipping = Y.funding_stats("Y", hourly([0.003 if (i // 24) % 2 else -0.0025 for i in range(168)]))
    assert flipping.flip_risk == "high"
    assert abs(flipping.forward_apy) < abs(flipping.funding_apy)  # noisy mean: shrunk toward 0
    assert Y.funding_stats("Z", hourly([0.001] * 10)) is None  # under a day of history


def test_crypto_scale_gives_the_same_apy_as_percent():
    a = Y.funding_stats("A", hourly([0.00125] * 72, scale=100.0))
    b = Y.funding_stats("B", hourly([0.00125] * 72, mark=45_000.0, scale=10_000.0))
    assert a.funding_apy == pytest.approx(b.funding_apy) == pytest.approx(0.0000125 * 8760, rel=1e-6)


def test_perp_symbol_mapping():
    listed = {"NVDA", "BTC", "SOL", "SPY"}
    assert Y.perp_symbol_for(H("NVDAx", "equity", 100), listed) == "NVDA"
    assert Y.perp_symbol_for(H("WBTC", "crypto", 100), listed) == "BTC"
    assert Y.perp_symbol_for(H("JitoSOL", "crypto", 100), listed) == "SOL"
    assert Y.perp_symbol_for(H("USDC", "stablecoin", 100), listed) is None
    assert Y.perp_symbol_for(H("NVDA", "equity", 100, source="phoenix"), listed) is None  # already a perp
    assert Y.perp_symbol_for(H("AAPL", "equity", 100), listed) is None  # no proxies


# ------------------------------------------------------------------------------------------------ carry
def steady(apy: float, flip: str = "low") -> Y.FundingStats:
    return Y.FundingStats(symbol="NVDA", hours=168, funding_apy=apy, forward_apy=apy, daily_vol_apy=0.01,
                          same_sign_share=0.95, worst_day_apy=apy / 2, t_stat=20.0, flip_risk=flip)


def test_short_carry_formula():
    m = MARKETS["NVDA"]
    h = H("NVDA", "equity", 20_000, acc="b1", qty=100, source="manual")
    gamma = 4.0
    c = Y.carry_idea(h, m, steady(0.12), gamma=gamma, stable_apy=0.04)
    share = Y.hedge_share(gamma)
    notional = 20_000 * share
    lev = m.leverage_for(notional / 200)
    fees = 2 * m.taker_fee * 365 / Y.HOLD_DAYS
    margin_cost = 0.04 / lev
    assert c.side == "short" and c.perp_symbol == "NVDA"
    assert c.notional_usd == pytest.approx(notional, abs=0.01)
    assert c.net_apy == pytest.approx(0.12 - fees - margin_cost, abs=1e-5)
    assert c.yearly_usd == pytest.approx(c.net_apy * notional, rel=1e-3)
    assert c.line.startswith("One option")
    assert any("cancelled" in r for r in c.risks)  # the hedge removes upside too: said plainly
    assert any("shorts still earned 6.0%/yr" in r for r in c.risks)  # worst day, from the short's side


def test_carry_is_proportionate_and_capped_by_open_interest():
    m, h = MARKETS["NVDA"], H("NVDA", "equity", 50_000, acc="b1", qty=250, source="manual")
    small = Y.carry_idea(h, m, steady(0.12), gamma=2.0, stable_apy=0.04)
    large = Y.carry_idea(h, m, steady(0.12), gamma=5.0, stable_apy=0.04)
    assert small.hedge_share == 0.25 and large.hedge_share == 1.0
    capped = Y.carry_idea(h, m, steady(0.12), gamma=5.0, stable_apy=0.04, open_interest_usd=30_000)
    assert capped.capped_by_liquidity and capped.notional_usd == pytest.approx(3_000)


def test_negative_funding_suggests_the_long_and_skips_staking_tokens():
    m = MARKETS["SOL"]
    long = Y.carry_idea(H("SOL", "crypto", 10_000, qty=50), m, steady(-0.30), gamma=4.0, stable_apy=0.04,
                        staking_apy=0.07)
    assert long.side == "long" and long.margin_usd == long.notional_usd  # 1x, fully backed
    fees = (2 * m.taker_fee + Y.SPOT_ROUND_TRIP) * 365 / Y.HOLD_DAYS
    assert long.net_apy == pytest.approx(0.30 - fees - 0.07, abs=1e-5)  # gives up the staking it could earn
    assert Y.carry_idea(H("JitoSOL", "crypto", 10_000), m, steady(-0.30), gamma=4.0, stable_apy=0.04) is None


def test_carry_skips_high_flip_risk_and_thin_edges():
    m, h = MARKETS["NVDA"], H("NVDA", "equity", 20_000, acc="b1", source="manual")
    assert Y.carry_idea(h, m, steady(0.30, flip="high"), gamma=4.0, stable_apy=0.04) is None
    assert Y.carry_idea(h, m, steady(0.03), gamma=4.0, stable_apy=0.04) is None  # eaten by fees + margin cost
    assert Y.carry_idea(H("NVDA", "equity", 50, acc="b1", source="manual"), m, steady(0.3), 4.0, 0.04) is None  # tiny


# ------------------------------------------------------------------------------------------------ idle money
def lending() -> list[Y.YieldOption]:
    return Y.parse_jupiter_lend(load("yield", "jupiter_lend_tokens.json")) + Y.parse_kamino(
        load("yield", "kamino_main_reserves.json"))


def test_parse_jupiter_lend_rates_are_basis_points():
    opts = {o.asset: o for o in Y.parse_jupiter_lend(load("yield", "jupiter_lend_tokens.json"))}
    usdc = opts["USDC"]
    assert usdc.protocol == "jupiter_lend"
    assert usdc.base_apy == pytest.approx(0.0304) and usdc.reward_apy == pytest.approx(0.0027)
    assert usdc.apy == pytest.approx(0.0331)
    assert usdc.planning_apy == pytest.approx(0.0304 + 0.0027 / 2)  # rewards count half
    assert usdc.tvl_usd > 100e6 and usdc.risk == "low"
    assert "SOL" in opts  # WSOL is SOL


def test_parse_kamino_main_reserves():
    opts = {o.asset: o for o in Y.parse_kamino(load("yield", "kamino_main_reserves.json"))}
    rows = load("yield", "kamino_main_reserves.json")
    raw = max((r for r in rows if r["liquidityToken"] == "USDC"), key=lambda r: float(r["totalSupplyUsd"]))
    usdc = opts["USDC"]
    assert usdc.base_apy == pytest.approx(float(raw["supplyApy"]), abs=1e-5)
    assert usdc.utilization == pytest.approx(float(raw["totalBorrowUsd"]) / float(raw["totalSupplyUsd"]), abs=1e-4)
    assert "JITOSOL" not in opts  # ~0% supply rate (collateral-only): nothing to offer


def test_risk_labels():
    assert Y._risk(500_000, 0.5, "USDC")[0] == "high"
    assert Y._risk(50e6, 0.97, "USDC")[0] == "medium"  # nearly fully lent: withdrawals can wait
    assert Y._risk(50e6, 0.6, "USDC")[0] == "low"
    assert Y._risk(50e6, 0.6, "USDG")[0] == "medium"  # newer stablecoin


def test_benchmark_is_the_best_low_risk_usdc_rate():
    bench, label = Y.benchmark(lending())
    usdc = [o for o in lending() if o.asset == "USDC" and o.risk == "low"]
    assert bench == max(o.planning_apy for o in usdc) and "USDC" in label
    assert Y.benchmark([])[0] == Y.BENCHMARK_FALLBACK


def test_idle_ideas_pick_the_best_risk_labelled_option():
    p = book(H("SOL", "crypto", 6_000, qty=100), H("SOL", "crypto", 3_000, acc="b1", qty=50, source="manual"),
             H("USDC", "stablecoin", 12_000), H("USD", "cash", 5_000, acc="b1", source="manual"),
             H("USDT", "stablecoin", 5))
    ideas = {i.holding_id: i for i in Y.idle_yield_ideas(p, lending(), staking_apy=0.068)}
    sol = ideas["w1:SOL"]
    assert sol.best.protocol == "liquid_staking" and sol.value_usd == pytest.approx((100 - Y.SOL_RESERVE) * 60)
    assert "b1:SOL" not in ideas  # SOL on an exchange account is not "idle in a wallet"
    usdc = ideas["w1:USDC"]
    assert usdc.best.asset == "USDC" and usdc.best.risk == "low"
    assert usdc.yearly_usd == pytest.approx(12_000 * usdc.best.planning_apy, abs=0.01)
    switches = [a for a in usdc.alternatives if a.asset != "USDC"]
    assert switches and all(a.risk != "low" and "swap" in a.risk_note for a in switches)
    assert ideas["b1:USD"].needs_move and "broker" in ideas["b1:USD"].line
    assert "w1:USDT" not in ideas  # dust


# ------------------------------------------------------------------------------------------------ near-certain
def market(mid: str, p: float, days: float, adj: float, spread: float = 0.01, conf: float = 1.0,
           event: str | None = None, tradable: bool = True) -> Market:
    return Market(id=mid, venue="polymarket", question=f"Question {mid}?", url="https://example.test", prob_yes=p,
                  prob_adj=adj, confidence=conf, volume_usd=1e6, volume_24h_usd=5e4, liquidity_usd=200_000,
                  spread=spread, end_date=datetime.now(UTC) + timedelta(days=days), event_id=event,
                  solana=SolanaMarketInfo(tradable=tradable))


def test_near_certain_formula(no_pack):
    m = market("polymarket:1", 0.92, 10, adj=0.96)
    [idea] = Y.near_certain_ideas([m], benchmark_apy=0.04, gamma=3.0, wealth=10_000)
    ask = 0.925
    shares = (1 - Y.EXEC_COST) / ask
    exp = 0.96 * shares - 1
    days = idea.days
    assert idea.side == "yes" and idea.ask == pytest.approx(ask)
    assert idea.expected_return == pytest.approx(exp, abs=1e-5)
    assert idea.expected_apy == pytest.approx(exp * 365 / days, abs=1e-3)
    assert days == pytest.approx(10 + Y.SETTLE_DAYS, abs=0.1)
    kelly, cap = quant.kelly_scale(3.0)
    raw = min(10_000 * exp / (shares - 1) * kelly, 10_000 * cap, 0.02 * 200_000, Y.NC_MAX_USD)
    assert idea.stake_usd == pytest.approx((raw // 5) * 5)
    assert idea.worst_case_usd == -idea.stake_usd and "lost" in idea.tail_note


def test_near_certain_filters(no_pack):
    assert Y.near_certain_ideas([market("polymarket:2", 0.92, 10, adj=0.92)], 0.04, 3.0, 10_000) == []  # no edge
    assert Y.near_certain_ideas([market("polymarket:3", 0.92, 60, adj=0.96)], 0.04, 3.0, 10_000) == []  # too far
    assert Y.near_certain_ideas([market("polymarket:4", 0.60, 10, adj=0.70)], 0.04, 3.0, 10_000) == []  # not near-certain
    assert Y.near_certain_ideas([market("polymarket:5", 0.92, 10, adj=0.96, conf=0.0)], 0.04, 3.0, 10_000) == []
    [no] = Y.near_certain_ideas([market("polymarket:6", 0.06, 10, adj=0.03)], 0.04, 3.0, 10_000)
    assert no.side == "no" and no.ask == pytest.approx(0.945)
    capped = Y.near_certain_ideas([market("polymarket:7", 0.97, 10, adj=0.9999)], 0.04, 3.0, 10_000)
    assert capped[0].fair_chance == pytest.approx(1 - Y.TAIL_FLOOR)  # never safer than the dispute floor


def test_near_certain_one_per_event_and_solana_first(no_pack):
    a = market("polymarket:8", 0.92, 10, adj=0.97, event="e1", tradable=False)
    b = market("polymarket:9", 0.92, 10, adj=0.96, event="e1", tradable=False)
    c = market("polymarket:10", 0.92, 10, adj=0.95, event="e2", tradable=True)
    ideas = Y.near_certain_ideas([a, b, c], 0.04, 3.0, 10_000)
    assert [i.market_id for i in ideas] == ["polymarket:10", "polymarket:8"]


def test_fair_uses_the_unclamped_calibration(monkeypatch):
    m = market("polymarket:11", 0.92, 10, adj=0.925)  # prob_adj is clamped inside [bid, ask]: no edge on its own
    monkeypatch.setattr(quant, "calibrate", lambda p, cat, days, *a, **k: 0.97)
    assert Y.fair_yes(m, 10) == 0.97
    monkeypatch.setattr(quant, "calibrate", lambda *a, **k: None)
    assert Y.fair_yes(m, 10) == 0.925


# ------------------------------------------------------------------------------------------------ assembly + fetch
def test_build_yield_ideas_offline(no_pack):
    p = book(H("NVDAx", "equity", 20_000, qty=100), H("USDC", "stablecoin", 12_000), H("SOL", "crypto", 6_000, qty=100))
    funding = {"NVDA": steady(0.12), "SOL": steady(0.10)}
    res = Y.build_yield_ideas(p, lending=lending(), staking_apy=0.068, perp_markets=MARKETS, funding=funding,
                              markets=[market("polymarket:12", 0.92, 10, adj=0.96)])
    assert res.gamma == quant.risk_gamma(38_000) and res.style == quant.risk_style(res.gamma)
    assert {c.perp_symbol for c in res.carry} == {"NVDA", "SOL"}
    assert {i.symbol for i in res.idle} == {"USDC", "SOL"}
    assert len(res.near_certain) == 1
    assert res.headline.startswith("Idle money and funding carry could add")
    empty = Y.build_yield_ideas(book(), lending=[], staking_apy=None, perp_markets={}, funding={})
    assert empty.headline == "Nothing worth moving today" and empty.benchmark_apy == Y.BENCHMARK_FALLBACK


def phoenix_transport(calls: dict) -> httpx.MockTransport:
    nvda = load("phoenix", "funding_overview_NVDA.json")

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        calls[path] = calls.get(path, 0) + 1
        if path == "/v1/view/exchange/markets":
            return httpx.Response(200, json=load("phoenix", "markets.json"))
        if path == "/v1/markets/stats/latest":
            return httpx.Response(200, json={"markets": [{"symbol": "NVDA", "mark_price": 135.0,
                                                          "open_interest": 10_000}]})
        if path == "/v1/funding/overview/NVDA":
            if calls[path] == 1:
                return httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "slow down"})
            return httpx.Response(200, json=nvda)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


def test_funding_history_retries_after_429(monkeypatch):
    async def no_sleep(_):
        return None

    monkeypatch.setattr(Y.asyncio, "sleep", no_sleep)
    calls: dict = {}

    async def go():
        async with httpx.AsyncClient(transport=phoenix_transport(calls)) as http:
            return await Y.funding_for(PhoenixClient(http=http, cache=False), "NVDA")

    s = run(go())
    assert s is not None and s.hours == 48 and calls["/v1/funding/overview/NVDA"] == 2


class FakeIndex:
    def __init__(self, markets):
        self.markets = markets

    async def explore(self, category=None, sort="trending", limit=24, offset=0):
        rows = sorted(self.markets, key=lambda m: m.end_date)
        return rows[offset: offset + limit], len(rows)


class FakeContainer:
    def __init__(self, portfolio, markets):
        self.market_index = FakeIndex(markets)

        class P:
            async def get_portfolio(self, session):
                return portfolio

        self.portfolio = P()


def test_service_offline(monkeypatch, no_pack):
    async def no_sleep(_):
        return None

    monkeypatch.setattr(Y.asyncio, "sleep", no_sleep)

    async def fake_get_json(url, name="yield", timeout=10.0):
        return load("yield", "jupiter_lend_tokens.json") if url == Y.JUP_LEND_URL else load(
            "yield", "kamino_main_reserves.json")

    monkeypatch.setattr(Y, "_get_json", fake_get_json)
    p = book(H("NVDAx", "equity", 20_000, qty=100), H("USDC", "stablecoin", 12_000))
    near = [market("polymarket:13", 0.92, 10, adj=0.96), market("polymarket:14", 0.92, 90, adj=0.96)]

    async def go():
        async with httpx.AsyncClient(transport=phoenix_transport({})) as http:
            svc = Y.YieldIdeasService(FakeContainer(p, near), phoenix=PhoenixClient(http=http, cache=False))

            async def staking():
                return 0.068

            svc.staking_apy = staking
            return await svc.ideas("s1")

    res = run(go())
    assert res.sources == {"jupiter_lend": True, "kamino": True, "phoenix": True, "staking": True, "markets": True}
    assert [i.symbol for i in res.idle] == ["USDC"]
    assert [i.market_id for i in res.near_certain] == ["polymarket:13"]
    # NVDA fixture: 2 days of history, so "medium" at best; shown only if it clears fees and margin cost
    for c in res.carry:
        assert c.perp_symbol == "NVDA" and c.flip_risk == "medium" and c.notional_usd <= 0.1 * 135 * 10_000 + 0.01
