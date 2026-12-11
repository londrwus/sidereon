"""The forecast on a real small portfolio: a perp's stop-loss bounds its loss (engine exit_ratio) and held
prediction-market shares are part of the start value and the simulation (worth `shares` on their side, else 0)."""
import asyncio
import json
import math
import subprocess

import numpy as np
import pytest
from test_intel_support import MARKETS, FakeContainer, make_market
from test_overview_model import HAS_WASM, PKG, RUNNER, _assert_inputs_close, _build_from_model

from app.domain.models import Holding, Portfolio, SimulationRequest
from app.domain.risk_model import RiskModel
from app.services.simulation import NumpySimulator, SimulationEngine

BET_MARKET = "polymarket:691340"
PRICE, EXIT, QTY = 140.31, 189.10, -0.025
SHARES, SHARE_PRICE = 18.19, 0.175


def run(coro):
    return asyncio.run(coro)


def _h(**kw) -> Holding:
    kw.setdefault("account_id", "a")
    kw.setdefault("name", kw["symbol"])
    return Holding(**kw)


def _portfolio(exit_price: float | None = EXIT, bet: bool = True, side: str = "YES") -> Portfolio:
    hs = [
        _h(id="phx:USDC", symbol="USDC", asset_class="stablecoin", quantity=5.25, price_usd=1.0, value_usd=5.25,
           source="phoenix"),
        _h(id="phx:NVDA", symbol="NVDA", name="NVDA-PERP", asset_class="equity", quantity=QTY, price_usd=PRICE,
           value_usd=QTY * PRICE, source="phoenix", exit_price_usd=exit_price),
        _h(id="sol:SOL", symbol="SOL", name="Solana", asset_class="crypto", quantity=0.007, price_usd=143.0,
           value_usd=1.0, source="solana"),
        _h(id="sol:USDC", symbol="USDC", asset_class="stablecoin", quantity=0.35, price_usd=1.0, value_usd=0.35,
           source="solana"),
    ]
    if bet:
        price = SHARE_PRICE if side == "YES" else 1.0 - SHARE_PRICE
        hs.append(_h(id="jup:691340", symbol=side, name="AI bubble burst by...? / December 31, 2026",
                     asset_class="prediction", quantity=SHARES, price_usd=price, value_usd=SHARES * price,
                     source="jupiter", market_id=BET_MARKET))
    return Portfolio(accounts=[], holdings=hs, total_value_usd=sum(h.value_usd for h in hs))


def _container(p: Portfolio, markets=None) -> FakeContainer:
    bet = make_market(BET_MARKET, "AI bubble burst by...? / December 31, 2026", SHARE_PRICE, days=25)
    return FakeContainer(markets=(MARKETS + [bet]) if markets is None else markets, portfolio=p)


def test_held_bet_is_in_the_start_value_and_the_simulation():
    p = _portfolio()
    c = _container(p)
    a = run(c.risk.analysis("s"))
    assert [b.id for b in a.bets] == ["jup:691340"]
    assert all(h.asset_class != "prediction" for h in a.holdings)  # still outside the factor model
    assert a.total == pytest.approx(p.total_value_usd)
    inp = c.risk.sim_inputs(a, 365)
    events = inp.pop("events")
    k = [e.market.id for e in events].index(BET_MARKET)
    assert len(inp["values"]) == len(a.holdings) + 1
    assert inp["values"][-1] == pytest.approx(SHARES * SHARE_PRICE)
    assert all(x == 0.0 for x in inp["cov"][-1])
    # the event resolves inside the year: the column ends at `shares` on its side, 0 (before the 1% floor) otherwise
    q, dk, flip = inp["event_probs"][k], inp["event_deltas"][k][-1], events[k].dollar_delta > 0
    grown = inp["values"][-1] * math.exp(inp["mu"][-1] * 1.0)
    win, lose = (1 - q, -q) if not flip else (-q, 1 - q)
    assert grown * (1 + win * dk) == pytest.approx(SHARES, rel=1e-12)
    assert 1 + lose * dk == pytest.approx(0.0, abs=1e-12)
    assert all(row[-1] == 0.0 for j, row in enumerate(inp["event_deltas"]) if j != k)
    sim = run(c.risk.simulate("s", SimulationRequest(horizon_days=365)))
    assert sim.start_value_usd == pytest.approx(p.total_value_usd, abs=0.01)
    assert BET_MARKET in {e.market_id for e in sim.event_contributions}


def test_bet_alone_pays_shares_with_the_market_chance():
    """Cash plus a YES bet, nothing else: the end value is cash + shares with P = 0.175, else ~cash."""
    p = Portfolio(accounts=[], holdings=[
        _h(id="c", symbol="USDC", asset_class="stablecoin", quantity=1.0, price_usd=1.0, value_usd=1.0, source="manual"),
        _portfolio().holdings[-1]], total_value_usd=1.0 + SHARES * SHARE_PRICE)
    c = _container(p)
    a = run(c.risk.analysis("s"))
    inp = c.risk.sim_inputs(a, 365)
    inp.pop("events")
    for engine in (SimulationEngine(), SimulationEngine(prefer_rust=False)):
        out = engine.run(**inp, paths=40_000, seed=3, student_t_df=5.0)
        # the stablecoin carries its small yield drift; the bet is all or (1% floor) nothing
        assert out["percentiles"]["p99"] == pytest.approx(1.0 + SHARES, rel=0.01)
        assert 1.0 < out["percentiles"]["p50"] < 1.0 + 0.1
        assert out["prob_gain"] == pytest.approx(SHARE_PRICE, abs=0.01)
        assert out["expected"] == pytest.approx(1.0 + SHARES * SHARE_PRICE, rel=0.04)
    # the NO side pays on the other outcome
    no = _portfolio(side="NO").holdings[-1]
    p_no = Portfolio(accounts=[], holdings=[p.holdings[0], no], total_value_usd=1.0 + no.value_usd)
    c_no = _container(p_no)
    inp = c_no.risk.sim_inputs(run(c_no.risk.analysis("s")), 365)
    inp.pop("events")
    out = SimulationEngine().run(**inp, paths=40_000, seed=3, student_t_df=5.0)
    assert out["percentiles"]["p50"] == pytest.approx(1.0 + SHARES, rel=0.01)
    assert out["percentiles"]["p5"] < 1.0 + 0.02 * SHARES  # lost: cash + the 1% jump floor of the token
    assert out["expected"] == pytest.approx(1.0 + no.value_usd, rel=0.03)


def test_unindexed_bet_market_uses_its_own_price():
    p = _portfolio()
    c = _container(p, markets=MARKETS)  # the bet's market is not in the index
    a = run(c.risk.analysis("unindexed"))
    assert [b.id for b in a.bets] == ["jup:691340"]
    assert a.bet_events[BET_MARKET].market.prob_yes == pytest.approx(SHARE_PRICE)
    inp = c.risk.sim_inputs(a, 365)
    assert BET_MARKET in [e.market.id for e in inp.pop("events")] and len(inp["values"]) == len(a.holdings) + 1


def test_bet_on_an_unrelated_market_is_independent():
    """A bet on a market no holding moves with is a flat event with copula loading 0."""
    base = _portfolio(bet=False)
    swift = _h(id="pm:106", symbol="YES", name="Will Taylor Swift release a new album?", asset_class="prediction",
               quantity=100.0, price_usd=0.4, value_usd=40.0, source="polymarket", market_id="polymarket:106")
    p = Portfolio(accounts=[], holdings=[*base.holdings, swift], total_value_usd=base.total_value_usd + 40.0)
    c = _container(p)
    a = run(c.risk.analysis("s"))
    assert not a.bet_events["polymarket:106"].deltas
    inp = c.risk.sim_inputs(a, 365)
    events = inp.pop("events")
    k = [e.market.id for e in events].index("polymarket:106")
    assert inp["event_corr_vec"][k] == 0.0
    assert sum(1 for x in inp["event_corr_vec"] if x == 0.0) == sum(1 for e in events if not e.deltas)


def test_stop_loss_bounds_the_short_and_the_bad_case():
    """The short closes at the stop: its loss is at most |q| x (stop - price), whatever NVDA does."""
    worst_short = QTY * EXIT  # value of the short at the stop (negative)
    floor = 5.25 + 0.35 + worst_short  # cash legs + capped short; SOL >= 0 and the bet >= 0
    bounded = _container(_portfolio(bet=False))
    open_ = _container(_portfolio(exit_price=None, bet=False))
    a = run(bounded.risk.analysis("stop"))
    inp = bounded.risk.sim_inputs(a, 365)
    i = [h.id for h in a.holdings].index("phx:NVDA")
    assert inp["exit_ratio"][i] == pytest.approx(EXIT / PRICE)
    assert sum(1 for r in inp["exit_ratio"] if r) == 1
    assert "exit_ratio" not in open_.risk.sim_inputs(run(open_.risk.analysis("open")), 365)
    # distinct sessions: the simulation cache is keyed by the risk key (positions, not stop prices)
    s_b = run(bounded.risk.simulate("stop", SimulationRequest(horizon_days=365, paths=50_000)))
    s_o = run(open_.risk.simulate("open", SimulationRequest(horizon_days=365, paths=50_000)))
    assert s_b.percentiles["p1"] >= floor - 0.01
    assert s_o.percentiles["p1"] < floor - 0.5  # without the stop the short can lose more than the stop allows
    assert s_b.expected_usd > s_o.expected_usd


def test_numpy_twin_applies_exits_like_the_engine():
    kw = {"values": [-3.5, 5.25], "mu": [0.0, 0.0], "cov": [[0.36, 0.0], [0.0, 0.0]], "event_probs": [0.3],
              "event_deltas": [[0.4, 0.0]], "event_corr": 0.25, "horizon_days": 365, "paths": 100_000, "seed": 11, "student_t_df": 4.0}
    ratio = EXIT / PRICE
    rust = SimulationEngine().run(**kw, exit_ratio=[ratio, 0.0])
    twin = NumpySimulator().simulate(*kw.values(), exit_ratio=[ratio, 0.0])
    floor = 5.25 - 3.5 * ratio
    for out in (rust, twin):
        assert out["percentiles"]["p1"] >= floor - 1e-9
    for name in ("p5", "p50", "p95"):
        assert rust["percentiles"][name] == pytest.approx(twin["percentiles"][name], rel=0.02, abs=0.02)
    assert rust["expected"] == pytest.approx(twin["expected"], rel=0.01)
    # scenarios (per-asset gross returns): the short's return capped at the stop ratio, cash untouched
    r = NumpySimulator().scenarios(*kw.values(), exit_ratio=[ratio, 0.0])
    assert r[:, 0].max() <= ratio + 1e-12 and r[:, 0].max() == pytest.approx(ratio)
    np.testing.assert_allclose(r[:, 1], 1.0)
    # zero / missing ratios: bit-identical to no exits
    plain = SimulationEngine().run(**kw)
    zero = SimulationEngine().run(**kw, exit_ratio=[0.0, 0.0])
    assert plain["percentiles"] == zero["percentiles"] and plain["expected"] == zero["expected"]


def test_browser_model_carries_bets_and_exits():
    p = _portfolio()
    c = _container(p)
    m = run(c.risk.model("s", 90))
    RiskModel.model_validate(m)
    a = run(c.risk.analysis("s"))
    assert m["start_value_usd"] == pytest.approx(p.total_value_usd, abs=0.01)
    assert [b["market_id"] for b in m["bets"]] == [BET_MARKET] and m["bets"][0]["side"] == "yes"
    assert m["events"][m["bets"][0]["event"]]["market_id"] == BET_MARKET
    assert len(m["exit_ratio"]) == len(m["values"]) == len(a.holdings)
    inp = c.risk.sim_inputs(a, 90)
    inp.pop("events")
    _assert_inputs_close(m["inputs"], inp)
    _assert_inputs_close(_build_from_model(m, 90, {}), inp)
    for horizon, overrides in ((30, {BET_MARKET: 0.6}), (365, {}), (365, {BET_MARKET: 0.02})):
        want = c.risk.sim_inputs(a, horizon, overrides)
        want.pop("events")
        _assert_inputs_close(_build_from_model(m, horizon, overrides), want)
    assert json.loads(json.dumps(m)) == m


@pytest.mark.skipif(not HAS_WASM, reason="needs node and the built wasm package (engine/build_wasm.sh)")
def test_browser_cone_matches_server_with_bets_and_exits(tmp_path):
    p = _portfolio()
    c = _container(p)
    m = run(c.risk.model("s", 365))
    a = run(c.risk.analysis("s"))
    cases = [{"model": m, "what_if": None},
             {"model": m, "what_if": {"horizon_days": 30, "prob_overrides": {BET_MARKET: 0.6}}}]
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(cases))
    res = subprocess.run(["node", str(RUNNER), str(f), str(PKG)], capture_output=True, text=True, timeout=120,
                         check=False)
    assert res.returncode == 0, res.stderr
    base, what_if = json.loads(res.stdout)
    _assert_inputs_close(base["inputs"], m["inputs"])
    want = c.risk.sim_inputs(a, 30, {BET_MARKET: 0.6})
    want.pop("events")
    _assert_inputs_close(what_if["inputs"], want)
    server = run(c.risk.simulate("s", SimulationRequest(horizon_days=365)))
    if server.engine != "rust":
        pytest.skip("native engine not installed: the NumPy fallback uses other random streams")
    sim = base["sim"]
    for key in ("start_value_usd", "expected_usd", "var95_usd"):
        assert sim[key] == pytest.approx(getattr(server, key), rel=1e-6, abs=0.011), key
    for k, v in server.percentiles.items():
        assert sim["percentiles"][k] == pytest.approx(v, rel=1e-6, abs=0.011), k


@pytest.mark.parametrize("side", ["YES", "NO"])
def test_held_bet_is_an_event_with_its_own_payout(side):
    """A bets-only portfolio lists each held market as an event: the position wins `shares - value` on its side and
    loses its value otherwise (Future's belief chips and "In that world" read these numbers)."""
    bet = _portfolio(side=side).holdings[-1]
    p = Portfolio(accounts=[], holdings=[
        _h(id="c", symbol="USDC", asset_class="stablecoin", quantity=1.0, price_usd=1.0, value_usd=1.0, source="manual"),
        bet], total_value_usd=1.0 + bet.value_usd)
    c = _container(p)
    risks = run(c.risk.event_risks("s"))
    r = next(x for x in risks if x.market.id == BET_MARKET)
    win, lose = SHARES - bet.value_usd, -bet.value_usd
    yes, no = (win, lose) if side == "YES" else (lose, win)
    assert r.portfolio_impact_yes_usd == pytest.approx(yes, abs=0.02)
    assert r.portfolio_impact_no_usd == pytest.approx(no, abs=0.02)
    assert [x.holding_id for x in r.exposures] == [bet.id]
    assert r.materiality is not None and r.materiality.tier != "act"  # never "cover" a position with its opposite
    one = run(c.risk.event_risk("s", BET_MARKET))
    assert one is not None and one.portfolio_impact_yes_usd == pytest.approx(yes, abs=0.02)
