"""CoinGecko market-data layer: tiers and key fallback, on-chain prices, depth, history, exit liquidity and
liquidity-aware trims. No network (httpx.MockTransport + a real NVDAx /onchain/.../tokens response)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core.cache import get_cache
from app.domain.models import Account, Holding
from app.providers.prices.base import Quote
from app.providers.prices.coingecko import (
    PRO_BASE,
    PUBLIC_BASE,
    CoinGeckoApi,
    SolanaTokenPrices,
    TokenDepth,
    _ohlcv_spec,
    exit_pool,
    parse_depth,
    set_coingecko,
)
from app.services import liquidity as liq
from app.services.liquidity import (
    LiquidityService,
    days_to_exit,
    exit_cost_pct,
    quoted_cost,
    level_of,
    max_sale_for_impact,
    row_for,
    solana_mint,
)

FIX = Path(__file__).parent / "fixtures" / "coingecko"
NVDAX = "Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
WSOL = "So11111111111111111111111111111111111111112"
TOKEN = json.loads((FIX / "nvdax_token.json").read_text(encoding="utf-8"))
NVDAX_POOLS = json.loads((FIX / "nvdax_pools.json").read_text(encoding="utf-8"))
SOL_POOLS = json.loads((FIX / "sol_pools.json").read_text(encoding="utf-8"))
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def _pools(mint: str, rows: list[tuple[float, float]], other: str = USDC) -> dict:
    """A /tokens/{mint}/pools payload: (reserve, 24h volume) per pool, each pairing `mint` with `other`."""
    return {"data": [{"id": f"solana_P{i}", "type": "pool", "attributes": {
        "address": f"P{i}", "name": f"T / X {i}", "reserve_in_usd": str(r), "volume_usd": {"h24": str(v)},
        "base_token_price_usd": "1.0"}, "relationships": {
        "base_token": {"data": {"id": f"solana_{mint}"}}, "quote_token": {"data": {"id": f"solana_{other}"}},
        "dex": {"data": {"id": "orca"}}}} for i, (r, v) in enumerate(rows)]}


def _depth_handler(mint: str = NVDAX, pools: dict | None = None):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith(f"/tokens/{mint}/pools"):
            assert req.url.params["sort"] == "h24_volume_usd_desc"
            return httpx.Response(200, json=pools if pools is not None else NVDAX_POOLS)
        if req.url.path.endswith(f"/tokens/{mint}"):
            return httpx.Response(200, json=TOKEN)
        return httpx.Response(404)

    return handler


@pytest.fixture(autouse=True)
def _fresh_cache():
    """Each test sees its own CoinGecko responses (cached depth/prices from another test would leak in)."""
    data = getattr(get_cache(), "_data", None)
    if isinstance(data, dict):
        for k in [k for k in data if k.startswith(("cg:", "trim:"))]:
            data.pop(k, None)
    yield


def _api(handler, key: str | None = "CG-test", tier: str = "pro") -> tuple[CoinGeckoApi, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrap(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return handler(req)

    return CoinGeckoApi(key, tier, http=httpx.AsyncClient(transport=httpx.MockTransport(wrap))), seen


# ---------------------------------------------------------------- tiers
def test_tiers_pick_host_and_header():
    pro, seen = _api(lambda r: httpx.Response(200, json={"bitcoin": {"usd": 1.0}}))
    asyncio.run(pro.simple_price(["bitcoin"]))
    assert str(seen[0].url).startswith(PRO_BASE) and seen[0].headers["x-cg-pro-api-key"] == "CG-test"

    demo, seen = _api(lambda r: httpx.Response(200, json={}), tier="demo")
    asyncio.run(demo.simple_price(["bitcoin"]))
    assert str(seen[0].url).startswith(PUBLIC_BASE) and seen[0].headers["x-cg-demo-api-key"] == "CG-test"

    public, seen = _api(lambda r: httpx.Response(200, json={}), key=None)
    assert public.mode == "public" and not public.keyed
    asyncio.run(public.simple_price(["bitcoin"]))
    assert "x-cg-pro-api-key" not in seen[0].headers and "x-cg-demo-api-key" not in seen[0].headers
    assert asyncio.run(public.token_prices([NVDAX])) == {} and asyncio.run(public.token_depth(NVDAX)) is None


def test_rejected_key_falls_back_to_the_public_api():
    def handler(req: httpx.Request) -> httpx.Response:
        if "x-cg-pro-api-key" in req.headers:
            return httpx.Response(401, json={"status": {"error_code": 401}})
        return httpx.Response(200, json={"solana": {"usd": 61.9, "usd_24h_change": 2.0}})

    api, seen = _api(handler)
    assert asyncio.run(api.simple_price(["solana"]))["solana"]["usd"] == 61.9
    assert api.mode == "public" and str(seen[-1].url).startswith(PUBLIC_BASE)


def test_rate_limit_backs_off_without_raising():
    api, seen = _api(lambda r: httpx.Response(429))
    assert asyncio.run(api.simple_price(["solana"])) == {}
    assert asyncio.run(api.simple_price(["solana"])) == {} and len(seen) == 1  # second call skipped


# ---------------------------------------------------------------- on-chain prices
def test_solana_prices_route_coins_onchain_then_jupiter():
    LONG = "LongTai1111111111111111111111111111111111111"  # a token CoinGecko has no pool price for

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/simple/price"):  # well-known mints: the aggregated coin price
            assert req.url.params["ids"] == "bonk"
            return httpx.Response(200, json={"bonk": {"usd": 1.85e-6, "usd_24h_change": -1.9}})
        assert "/onchain/simple/networks/solana/token_price/" in req.url.path and BONK not in req.url.path
        return httpx.Response(200, json={"data": {"attributes": {
            "token_prices": {NVDAX: "126.64", LONG: None},
            "h24_price_change_percentage": {NVDAX: "-3.95"},
            "h24_volume_usd": {NVDAX: "9073813.2"},
            "total_reserve_in_usd": {NVDAX: "3792364.9"},
        }}})

    api, _ = _api(handler)
    rows = asyncio.run(api.token_prices([NVDAX, LONG]))
    assert rows[NVDAX]["price"] == pytest.approx(126.64) and rows[NVDAX]["liquidity_usd"] == pytest.approx(3792364.9)
    assert LONG not in rows

    class Jup:
        asked: list[str] = []

        async def quotes(self, ids):
            self.asked = list(ids)
            return {i: Quote(price_usd=0.5) for i in ids}

    jup = Jup()
    q = asyncio.run(SolanaTokenPrices(jup, api).quotes([NVDAX, BONK, LONG]))
    assert q[BONK].price_usd == pytest.approx(1.85e-6) and q[BONK].change_24h_pct == pytest.approx(-1.9)
    assert q[NVDAX].price_usd == pytest.approx(126.64) and q[NVDAX].change_24h_pct == pytest.approx(-3.95)
    assert jup.asked == [LONG] and q[LONG].price_usd == 0.5


# ---------------------------------------------------------------- depth and history
def test_parse_depth_counts_only_exit_pools():
    d = parse_depth(TOKEN, NVDAX_POOLS)
    assert d is not None and d.mint == NVDAX and d.symbol == "NVDAx" and d.coin_id == "nvidia-xstock"
    names = [p.name for p in d.pools]
    assert names and all(n.startswith("NVDAx /") for n in names)  # SI / NVDAx, SPCXx / NVDAx: not an exit
    assert d.liquidity_usd == pytest.approx(sum(p.reserve_usd for p in d.pools))
    assert d.volume_24h_usd == pytest.approx(sum(p.volume_24h_usd for p in d.pools))
    assert 2e6 < d.liquidity_usd < float(TOKEN["data"]["attributes"]["total_reserve_in_usd"])
    assert d.pools[0].dex == "raydium-clmm" and d.pools[0].price_usd == pytest.approx(126.12, abs=0.05)
    assert d.pools[0].url.startswith("https://www.geckoterminal.com/solana/pools/")
    assert [p.reserve_usd for p in d.pools] == sorted((p.reserve_usd for p in d.pools), reverse=True)

    # SOL by volume: pump.fun pairs report ~$0 reserves and pair SOL with memecoins: only SOL/USDC pools count
    sol = parse_depth({"data": {"id": f"solana_{WSOL}", "attributes": {"address": WSOL, "symbol": "SOL"}}}, SOL_POOLS)
    assert sol.pools and all(p.name.startswith("SOL / USDC") for p in sol.pools)

    # without a /pools payload: the token's included top pools
    assert len(parse_depth(TOKEN).pools) == 3


def test_exit_pool_rejects_fake_and_foreign_pools():
    assert exit_pool(NVDAX, NVDAX, USDC, 1e6, 1e6)
    assert not exit_pool(NVDAX, NVDAX, BONK, 1e6, 1e6)  # not an exit asset
    assert not exit_pool(NVDAX, NVDAX, USDC, 1.8e9, 6e6)  # reserve no trading backs up
    assert not exit_pool(NVDAX, NVDAX, USDC, 500, 5_000)  # dust pool
    assert not exit_pool(WSOL, WSOL, WSOL, 1e6, 1e6) and not exit_pool(NVDAX, BONK, USDC, 1e6, 1e6)


def test_token_history_falls_back_to_the_deepest_pool():
    pool = parse_depth(TOKEN, NVDAX_POOLS).pools[0].address

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if "/contract/" in p:
            return httpx.Response(404, json={"error": "coin not found"})
        if p.endswith(f"/tokens/{NVDAX}/pools"):
            return httpx.Response(200, json=NVDAX_POOLS)
        if p.endswith(f"/tokens/{NVDAX}"):
            return httpx.Response(200, json=TOKEN)
        if f"/pools/{pool}/ohlcv/day" in p:
            assert req.url.params["limit"] == "365"
            return httpx.Response(200, json={"data": {"attributes": {"ohlcv_list": [
                [1765497600, 180, 182, 178, 181.0, 1e6], [1765411200, 175, 181, 174, 180.0, 1e6]]}}})
        raise AssertionError(p)

    api, _ = _api(handler)
    assert asyncio.run(api.token_history(NVDAX, "365")) == [(1765411200, 180.0), (1765497600, 181.0)]


def test_token_history_prefers_the_coin_chart():
    api, seen = _api(lambda r: httpx.Response(200, json={"prices": [[1765497600000, 180.2], [1765584000000, 0]]}))
    assert asyncio.run(api.token_history(NVDAX, "30")) == [(1765497600, 180.2)]
    assert len(seen) == 1 and f"/coins/solana/contract/{NVDAX}/market_chart" in seen[0].url.path


def test_ohlcv_spec_covers_each_range():
    assert _ohlcv_spec("1") == ("minute", 15, 96)
    assert _ohlcv_spec("7") == ("hour", 1, 168)
    assert _ohlcv_spec("30") == ("hour", 4, 180)
    assert _ohlcv_spec("max") == ("day", 1, 365)


# ---------------------------------------------------------------- exit liquidity
def test_exit_cost_model():
    assert exit_cost_pct(0, 1e6) == 0.0 and exit_cost_pct(100, 0) == 1.0
    assert exit_cost_pct(10_000, 2_000_000) == pytest.approx(10_000 / 1_010_000)
    for impact in (0.001, 0.01, 0.05):  # max_sale_for_impact inverts exit_cost_pct
        assert exit_cost_pct(max_sale_for_impact(3_792_364.9, impact), 3_792_364.9) == pytest.approx(impact)
    assert days_to_exit(50_000, 1_000_000) == pytest.approx(0.5) and days_to_exit(1, 0) is None
    assert [level_of(x) for x in (0.001, 0.01, 0.05, 0.2, None)] == ["deep", "ok", "thin", "illiquid", "unknown"]
    assert solana_mint("NVDAx", f"jup:{NVDAX}") == NVDAX and solana_mint("SOL", "cg:solana") == WSOL
    assert solana_mint("SOL-STAKED", None) == WSOL and solana_mint("NVDA", "yahoo:NVDA") is None


def test_row_reads_depth_and_premium():
    h = SimpleNamespace(id="hx", symbol="NVDAx", name="NVIDIA xStock", value_usd=1900.0)
    d = parse_depth(TOKEN, NVDAX_POOLS)
    r = row_for(h, NVDAX, d, "NVDA", 124.0)
    assert r.level == "deep" and r.exit_cost_source == "coingecko"
    assert r.exit_cost_pct == pytest.approx(1900 / (d.liquidity_usd / 2 + 1900), rel=1e-4)
    assert r.premium_pct == pytest.approx(126.6456 / 124.0 - 1, rel=1e-3) and "above NVDA" in r.note
    assert "Protection sized on the share" in r.note  # 2.1% gap is flagged
    assert len(r.pools) == 3 and r.coingecko_url.endswith("/nvidia-xstock")
    assert r.max_clean_sale_usd == pytest.approx(max_sale_for_impact(d.liquidity_usd), rel=1e-6)
    assert "estimate from CoinGecko pools" in r.note

    # a Jupiter quote for the whole position replaces the estimate
    live = row_for(h, NVDAX, d, "NVDA", 124.0, {"outAmount": "1897150000", "priceImpactPct": "0.0004"})
    assert live.exit_cost_source == "jupiter" and live.exit_cost_pct == pytest.approx(0.0004)
    assert "Jupiter quote" in live.note

    bonk = TokenDepth(mint=BONK, symbol="Bonk", name="Bonk", price_usd=1.8e-6, liquidity_usd=1_000_000,
                      volume_24h_usd=100_000)
    thin = row_for(SimpleNamespace(id="hb", symbol="BONK", name="Bonk", value_usd=40_000.0), BONK, bonk, None, None)
    assert thin.level == "thin" and "4.0 days" in thin.note and thin.premium_pct is None

    missing = row_for(h, NVDAX, None, "NVDA", 124.0)
    assert missing.level == "unknown" and missing.exit_cost_pct is None


def test_quoted_cost_is_impact_vs_a_small_sale():
    full = {"inAmount": "500000000000", "outAmount": "28550000000", "priceImpactPct": "0"}  # 500 SOL -> 28,550
    ref = {"inAmount": "1750000000", "outAmount": "100000000"}  # 1.75 SOL -> 100 (57.142857 per SOL)
    assert quoted_cost(28690, full, ref) == pytest.approx(1 - 57.1 / (100 / 1.75))
    assert quoted_cost(28690, full) == 0.0  # no reference: Jupiter's own figure
    assert quoted_cost(1000, {"priceImpactPct": "0.002"}) == pytest.approx(0.002)
    assert quoted_cost(1000, None) is None and quoted_cost(1000, {"bad": 1}) is None and quoted_cost(0, {}) is None
    better = {"inAmount": "1750000000", "outAmount": "99000000"}  # full size fills better than the reference
    assert quoted_cost(28690, full, better) == 0.0


def test_liquidity_service_reads_only_solana_wallets(monkeypatch):
    api, seen = _api(_depth_handler())
    set_coingecko(api)
    accounts = [Account(id="sol", provider="solana", label="Phantom"),
                Account(id="t212", provider="trading212", label="T212")]
    holdings = [
        Holding(id="hx", account_id="sol", symbol="NVDAx", name="NVIDIA xStock", asset_class="equity", quantity=15,
                price_usd=126.6, value_usd=1899.0, source="solana"),
        Holding(id="hu", account_id="sol", symbol="USDC", name="USD Coin", asset_class="stablecoin", quantity=10,
                price_usd=1, value_usd=10, source="solana"),
        Holding(id="hn", account_id="t212", symbol="NVDA", name="NVIDIA", asset_class="equity", quantity=10,
                price_usd=124, value_usd=1240, source="trading212"),
    ]

    class Prices:
        async def quotes(self, keys):
            assert keys == ["yahoo:NVDA"]
            return {"yahoo:NVDA": Quote(price_usd=124.0)}

    async def get_portfolio(_s):
        return SimpleNamespace(accounts=accounts, holdings=holdings)

    async def price_keys(_s):
        return {"hx": f"jup:{NVDAX}", "hu": "cg:usd-coin", "hn": "yahoo:NVDA"}

    c = SimpleNamespace(portfolio=SimpleNamespace(get_portfolio=get_portfolio, price_keys=price_keys, prices=Prices()))
    asked: list[tuple[str, float]] = []

    async def quoter(mint, qty):
        asked.append((mint, round(qty, 6)))
        return None  # Jupiter down: the CoinGecko estimate stands in

    res = asyncio.run(LiquidityService(c, quoter).for_session("s"))
    assert asked == [(NVDAX, 15.0)] and res.rows[0].exit_cost_source == "coingecko"
    assert res.available and [r.symbol for r in res.rows] == ["NVDAx"]
    assert res.rows[0].reference_symbol == "NVDA" and res.rows[0].premium_pct is not None
    assert res.solana_value_usd == pytest.approx(1899.0) and "You can exit all" in res.headline
    assert res.source == "Data by CoinGecko API"
    assert all("/onchain/" in r.url.path for r in seen)

    set_coingecko(CoinGeckoApi(None))
    res = asyncio.run(LiquidityService(c, quoter).for_session("s"))
    assert not res.available and "COINGECKO_API_KEY" in res.headline and res.rows[0].level == "unknown"
    assert liq.PARTICIPATION == 0.10


# ---------------------------------------------------------------- liquidity-aware trim
def test_auto_trim_is_capped_by_coingecko_depth(monkeypatch):
    from tests.test_xstocks_trim import _fixture, _jupiter

    from app.services import trim as trim_mod

    api, _ = _api(_depth_handler(pools=_pools(NVDAX, [(40_000, 40_000)])))
    set_coingecko(api)
    client, _ = _jupiter()
    monkeypatch.setattr(trim_mod, "get_client", lambda *_a, **_k: client)
    svc, a, ev, market = _fixture()
    q = asyncio.run(svc.quote("s", a, ev, market, None))
    clean = max_sale_for_impact(40_000)  # ~$202: far below the 25% step ($675)
    assert q.trim_usd == pytest.approx(clean, abs=0.01) and "pool liquidity" in q.note
    assert "CoinGecko" in q.note

    q_chosen = asyncio.run(svc.quote("s", a, ev, market, 1.0))  # a coverage the user picked is not capped
    assert q_chosen.trim_usd > clean


def test_tokens_by_contract_price_and_chart_on_their_chain():
    from app.providers.prices.coingecko import CoinGeckoTokenPrices, token_key

    lit = "0x232CE3bd40fCd6f80f3d55A522d03f25Df784Ee2"
    assert token_key("ethereum", lit) == f"cgt:ethereum:{lit.lower()}" and token_key("bitcoin", lit) is None
    assert token_key("solana", NVDAX) == f"cgt:solana:{NVDAX}"  # Solana mints keep their case

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith(f"/onchain/simple/networks/eth/token_price/{lit.lower()}")
        return httpx.Response(200, json={"data": {"attributes": {"token_prices": {lit.lower(): "2.11"}}}})

    api, _ = _api(handler)
    q = asyncio.run(CoinGeckoTokenPrices(api).quotes([f"ethereum:{lit.lower()}", "bitcoin:x"]))
    assert list(q) == [f"ethereum:{lit.lower()}"] and q[f"ethereum:{lit.lower()}"].price_usd == pytest.approx(2.11)
    assert asyncio.run(CoinGeckoTokenPrices(CoinGeckoApi(None)).quotes([f"ethereum:{lit}"])) == {}
