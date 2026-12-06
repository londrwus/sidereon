"""GET /overview, GET /risk/model (browser what-if model) and the precompute-on-change hook."""
import asyncio
import json
import math
import shutil
import subprocess
import time
from functools import cached_property
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer, FakePortfolio

from app.api import overview, portfolio, risk
from app.deps import get_container
from app.domain.models import PortfolioPoint, SimulationRequest
from app.domain.risk_model import Overview, RiskModel
from app.main import PrecomputeMiddleware
from app.services.risk import SIM_EVENTS

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "frontend" / "src" / "wasm" / "sidereon_engine"
RUNNER = ROOT / "engine" / "tests" / "wasm_run.mjs"
HAS_WASM = shutil.which("node") is not None and (PKG / "sidereon_engine_bg.wasm").exists()


def run(coro):
    return asyncio.run(coro)


class _Portfolio(FakePortfolio):
    async def load_demo(self, session: str, persona: str = "maya"):
        return self.p


class _History:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def history(self, session: str, range_: str = "1M") -> list[PortfolioPoint]:
        self.calls.append((session, range_))
        return [PortfolioPoint(t=1, value_usd=99_000.0), PortfolioPoint(t=2, value_usd=100_000.0)]


class Container(FakeContainer):
    def __init__(self) -> None:
        super().__init__()
        self.portfolio = _Portfolio(self.portfolio.p)
        self.portfolio_history = _History()

    @cached_property
    def precompute(self):
        from app.services.precompute import Precomputer

        return Precomputer(self)


def _build_from_model(m: dict, horizon: int, overrides: dict[str, float]) -> dict:
    """Python reference of engine/src/whatif.rs (what the browser does with the model)."""
    t = max(horizon, 1) / 365.0
    n = len(m["values"])
    mu = np.array(m["mu"], dtype=float)
    ev_var = np.zeros(n)
    probs, rows, scales = [], [], []
    for e in m["events"]:
        q = min(max(overrides.get(e["market_id"], e["prob"]), 0.0), 1.0)
        frac = min(1.0, t / max(e["years_to_resolution"], 1e-6))
        c = e.get("info_c", 1.0)  # Tier B information arrival: F = 1 - (1 - T/tau)^c
        scales.append(math.sqrt(frac if c == 1.0 else 1.0 - (1.0 - frac) ** c))
        d = np.array(e["deltas"]) * scales[-1]
        mu += (q - e["prob_market"]) * d / t
        ev_var += q * (1 - q) * d**2
        if e["flip"]:
            q, d = 1.0 - q, -d
        probs.append(q)
        rows.append(d)
    vol = np.array(m["vol"])
    vol = np.sqrt(np.maximum(vol**2 - ev_var / t, 0.5 * vol**2))
    cov = np.array(m["corr"]) * np.outer(vol, vol)
    cov = (1 - m["shrink"]) * cov + m["shrink"] * np.diag(np.diag(cov))
    # held bets: zero-vol columns after the values, paying `shares` or 0 on their event
    values, mu, rows = list(m["values"]), mu.tolist(), [r.tolist() for r in rows]
    for b in m.get("bets", []):
        k, e = b["event"], m["events"][b["event"]]
        q = min(max(probs[k], 1e-3), 1 - 1e-3)
        if (b["side"] == "yes") != e["flip"]:
            side, dk = q, scales[k] / q
        else:
            side, dk = 1 - q, -scales[k] / (1 - q)
        p0 = min(max(b["value_usd"] / b["shares"], 1e-6), 1.0)
        values.append(b["value_usd"])
        mu.append(math.log((p0 + (side - p0) * scales[k]) / p0) / t)
        for j, row in enumerate(rows):
            row.append(dk if j == k else 0.0)
    n_all = len(values)
    full = np.zeros((n_all, n_all))
    full[:n, :n] = cov
    out = {"values": values, "mu": mu, "cov": full.tolist(), "event_probs": probs, "event_deltas": rows}
    if m.get("exit_ratio"):
        out["exit_ratio"] = list(m["exit_ratio"]) + [0.0] * (n_all - n)
    return out


def _assert_inputs_close(got: dict, want: dict) -> None:
    """rtol 1e-6: years_to_resolution is read at model-build time, the server's own inputs a moment later."""
    for key in ("values", "mu", "event_probs"):
        np.testing.assert_allclose(got[key], want[key], rtol=1e-6, atol=1e-12, err_msg=key)
    for key in ("cov", "event_deltas"):
        np.testing.assert_allclose(np.array(got[key]).reshape(-1), np.array(want[key]).reshape(-1), rtol=1e-6,
                                   atol=1e-12, err_msg=key)
    assert ("exit_ratio" in got) == ("exit_ratio" in want)
    if "exit_ratio" in want:
        np.testing.assert_allclose(got["exit_ratio"], want["exit_ratio"], rtol=1e-12, err_msg="exit_ratio")


def test_risk_model_matches_server_inputs():
    c = Container()
    m = run(c.risk.model("s", 90))
    RiskModel.model_validate(m)
    a = run(c.risk.analysis("s"))
    inp = c.risk.sim_inputs(a, 90)
    events = inp.pop("events")
    assert 0 < len(m["events"]) <= SIM_EVENTS
    assert [e["market_id"] for e in m["events"]] == [e.market.id for e in events] == m["inputs"]["market_ids"]
    _assert_inputs_close(m["inputs"], inp)
    assert len(m["values"]) == len(m["assets"]) == len(m["vol"]) == len(m["corr"])
    # the model's parts rebuild the server's inputs for other horizons and overrides
    mid = m["events"][0]["market_id"]
    for horizon, overrides in ((90, {}), (30, {mid: 0.9}), (365, {mid: 0.05})):
        want = c.risk.sim_inputs(a, horizon, overrides)
        want.pop("events")
        _assert_inputs_close(_build_from_model(m, horizon, overrides), want)
    assert json.loads(json.dumps(m)) == m  # plain JSON (cacheable, no numpy scalars)


@pytest.mark.skipif(not HAS_WASM, reason="needs node and the built wasm package (engine/build_wasm.sh)")
def test_wasm_what_if_matches_server(tmp_path):
    c = Container()
    m = run(c.risk.model("s", 90))
    a = run(c.risk.analysis("s"))
    mid = m["events"][0]["market_id"]
    cases = [{"model": m, "what_if": None}, {"model": m, "what_if": {"horizon_days": 30, "prob_overrides": {mid: 0.9}}}]
    f = tmp_path / "cases.json"
    f.write_text(json.dumps(cases))
    res = subprocess.run(["node", str(RUNNER), str(f), str(PKG)], capture_output=True, text=True, timeout=120, check=False)
    assert res.returncode == 0, res.stderr
    base, what_if = json.loads(res.stdout)
    _assert_inputs_close(base["inputs"], m["inputs"])
    want = c.risk.sim_inputs(a, 30, {mid: 0.9})
    want.pop("events")
    _assert_inputs_close(what_if["inputs"], want)
    assert what_if["inputs"].get("event_corr_vec") == want.get("event_corr_vec")
    assert what_if["inputs"]["horizon_days"] == 30
    server = run(c.risk.simulate("s", SimulationRequest()))
    sim = base["sim"]
    assert set(sim) == set(type(server).model_fields) and sim["engine"] == "wasm"
    if server.engine != "rust":
        pytest.skip("native engine not installed: the NumPy fallback uses other random streams")
    for k, v in server.percentiles.items():
        assert sim["percentiles"][k] == pytest.approx(v, rel=1e-6, abs=0.011)
    for key in ("expected_usd", "var95_usd", "cvar95_usd", "start_value_usd"):
        assert sim[key] == pytest.approx(getattr(server, key), rel=1e-6, abs=0.011), key
    assert sim["prob_gain"] == pytest.approx(server.prob_gain, abs=2e-4)
    for b, sb in zip(sim["histogram"], server.histogram, strict=True):
        assert abs(b["count"] - sb.count) <= 2
    by_id = {x.market_id: x.cvar_share for x in server.event_contributions}
    for x in sim["event_contributions"]:
        assert x["cvar_share"] == pytest.approx(by_id[x["market_id"]], abs=2e-4)


def _app(c: Container) -> FastAPI:
    app = FastAPI()
    app.add_middleware(PrecomputeMiddleware)
    for mod in (overview, risk, portfolio):
        app.include_router(mod.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    return app


def test_overview_and_model_endpoints():
    c = Container()
    h = {"X-Sidereon-Session": "ov"}
    with TestClient(_app(c)) as client:
        r = client.get("/api/overview?events=5", headers=h)
        assert r.status_code == 200
        ov = Overview.model_validate(r.json())
        assert ov.portfolio.total_value_usd == pytest.approx(100_000)
        assert 0 < len(ov.events) <= 5 and ov.simulation is not None and ov.simulation.horizon_days == 90
        assert len(ov.history) == 2 and ov.elapsed_ms >= 0
        r = client.get("/api/risk/model?horizon_days=30", headers=h)
        assert r.status_code == 200
        m = RiskModel.model_validate(r.json())
        assert m.inputs.horizon_days == 30 and m.inputs.seed == 7 and m.inputs.paths == 20000
        # the overview's simulation is the one POST /risk/simulate serves
        sim = client.post("/api/risk/simulate", headers=h, json={"horizon_days": 90}).json()
        assert sim["percentiles"] == ov.simulation.percentiles


def test_portfolio_change_triggers_precompute():
    c = Container()
    with TestClient(_app(c)) as client:
        assert client.post("/api/portfolio/demo", headers={"X-Sidereon-Session": "pc"}).status_code == 200
        deadline = time.monotonic() + 10
        while "pc" not in c.precompute._done_at and time.monotonic() < deadline:
            time.sleep(0.02)
    assert "pc" in c.precompute._done_at
    assert ("pc", "1M") in c.portfolio_history.calls and ("pc", "1Y") in c.portfolio_history.calls
    a = run(c.risk.analysis("pc"))  # new loop: only checks the analysis exists for that session key
    assert a.key.startswith("pc:")


def test_get_requests_do_not_trigger_precompute():
    c = Container()
    with TestClient(_app(c)) as client:
        client.get("/api/portfolio", headers={"X-Sidereon-Session": "g"})
        time.sleep(0.1)
    assert "g" not in c.precompute._done_at and "g" not in c.precompute._tasks


def test_pooled_clients_are_shared_per_loop_and_closed():
    from app.core import http

    async def main():
        a = http.get_client("t-pool")
        assert http.get_client("t-pool") is a and not a.is_closed
        sdk = http.sdk_http_client("t", lambda **kw: http.httpx.AsyncClient(**kw))
        assert http.sdk_http_client("t", None) is sdk
        await http.aclose_all()
        assert a.is_closed and http.get_client("t-pool") is not a
        await http.aclose_all()
        return a

    first = run(main())
    second = run(main())  # a new event loop never reuses another loop's client
    assert first is not second


def test_search_answers_without_a_slow_query_vector(monkeypatch):
    from app.services import market_index as mi

    class SlowEmbedder:
        available = True

        def __init__(self) -> None:
            self.calls = 0

        async def embed(self, texts):
            self.calls += 1
            await asyncio.sleep(0.6)
            return [[1.0, 0.0] for _ in texts]

    emb = SlowEmbedder()
    idx = mi.MarketIndexImpl.__new__(mi.MarketIndexImpl)
    idx.container = type("C", (), {"embedder": emb})()
    idx._emb = np.zeros((1, 2), dtype=np.float32)
    idx._qvecs, idx._qvec_tasks, idx._bg = mi.OrderedDict(), {}, set()
    idx._qvecs_saved_at = time.monotonic()  # no persistence in this test
    monkeypatch.setattr(mi, "SEARCH_EMBED_BUDGET_S", 0.05)

    async def main():
        t0 = time.perf_counter()
        assert await idx._query_vec("fed cut", budget=mi.SEARCH_EMBED_BUDGET_S) is None
        assert time.perf_counter() - t0 < 0.3
        await asyncio.sleep(0.8)  # the call finished in the background
        v = await idx._query_vec("Fed cut", budget=0.0)
        assert v is not None and emb.calls == 1
        assert list(idx._qvecs) == ["fed cut"]

    run(main())


def test_risk_model_extra_markets_match_server_override():
    """GET /risk/model?market_ids=: a market outside the simulated events is appended as an extra event, so the
    browser's what-if on it equals POST /risk/simulate with that override (which models it the same way)."""
    c = Container()
    base = run(c.risk.model("x", 90))
    a = run(c.risk.analysis("x"))
    simulated = {e["market_id"] for e in base["events"]}
    extra_ev = None
    for m in c.market_index.markets:
        if m.id in simulated:
            continue
        _, ev = run(c.risk.event_for_market("x", m.id))
        if ev is not None and any(abs(v) > 0 for v in ev.deltas.values()):
            extra_ev = ev
            break
    if extra_ev is None:
        pytest.skip("fixture has no market outside the simulated events")
    mid = extra_ev.market.id
    m = run(c.risk.model("x", 90, market_ids=[mid, mid, ""]))
    RiskModel.model_validate(m)
    assert [e["market_id"] for e in m["events"]] == [e["market_id"] for e in base["events"]] + [mid]
    assert m["inputs"]["market_ids"][-1] == mid
    want = c.risk.sim_inputs(a, 30, {mid: 0.8}, extra_events=[extra_ev])
    want.pop("events")
    _assert_inputs_close(_build_from_model(m, 30, {mid: 0.8}), want)
    with TestClient(_app(c)) as client:
        r = client.get(f"/api/risk/model?market_ids={mid}", headers={"X-Sidereon-Session": "x"})
        assert r.status_code == 200 and r.json()["events"][-1]["market_id"] == mid
