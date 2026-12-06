import asyncio

import pytest
from test_intel_support import FakeContainer

from app.core.cache import MemoryCache
from app.services.coverage import (
    CoverageServiceImpl,
    ProtectionPosition,
    index_market_ids,
    parse_jupiter_positions,
    parse_phoenix_positions,
)
from app.services.plan import bad_side, worst_loss

WALLET = "HCWQHyqTh7tSLFo9Keyw23iYsNRN2FTHTmdTput1AsoE"

# trimmed from live responses (2026-12-06)
JUP_ROW = {
    "pubkey": "71wFpTePbRMVtMhyosNvTiCpmNq2h3Dzu42YevdDMcVE", "owner": "Aviv8GboDaosPfCCfkdp2wJakMaZUijeuPjTvfmmZcy3",
    "marketId": "POLY-7623782-1", "isYes": True, "contracts": "221", "contractsMicro": "221740000",
    "contractsDecimal": "221.74", "totalCostUsd": "93130800", "claimed": False, "valueUsd": "97565600",
    "avgPriceUsd": "420000", "markPriceUsd": "440000", "pnlUsd": "4434800", "payoutUsd": "221740000",
    "eventMetadata": {"title": "Dota 2: PlayTime vs Team Nemesis (BO3) - DreamLeague Group Stage",
                      "imageUrl": "https://polymarket-upload.s3.us-east-2.amazonaws.com/dota2-7ffacddb21.jpg"},
    "marketMetadata": {"marketId": "POLY-7623782-1", "title": "Team Nemesis", "status": "open"},
}
PHX_ROW = {
    "positionId": "1-478077472-91-6", "userPubkey": WALLET, "traderPdaIndex": 0, "subaccountIndex": 1,
    "marketSymbol": "SOL", "side": "short", "status": "open", "entrySize": "202.09",
    "avgEntryPrice": "58.725442624573205", "exitSize": "46.42", "fees": "4.610002",
}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


def test_parse_live_jupiter_position():
    [p] = parse_jupiter_positions("Aviv", {"data": [JUP_ROW, {**JUP_ROW, "claimed": True}]})
    assert p.venue == "jupiter" and p.side == "yes" and p.size == pytest.approx(221.74)
    assert p.value_usd == pytest.approx(97.57) and p.cost_usd == pytest.approx(93.13) and p.pays_usd == pytest.approx(221.74)
    assert "Team Nemesis" in p.label and p.market_id is None  # per-outcome team market: no YES/NO in our index
    assert index_market_ids("POLY-123") == ["polymarket:123"] and index_market_ids("BISON-X") == ["jupiter:BISON-X"]


def test_parse_live_phoenix_position_nets_subaccounts():
    [p] = parse_phoenix_positions(WALLET, {"data": [PHX_ROW, {**PHX_ROW, "side": "long", "entrySize": "5",
                                                              "exitSize": "0"}]}, {"SOL": 60.0})
    qty = 202.09 - 46.42 - 5
    assert p.side == "short" and p.size == pytest.approx(qty) and p.value_usd == pytest.approx(qty * 60.0, abs=0.01)
    assert p.label == "Short SOL-PERP"


class FakeReader:
    def __init__(self, jup, phx):
        self.jup, self.phx = jup, phx

    async def jupiter(self, owner, fresh=False):
        return self.jup

    async def phoenix(self, owner, fresh=False):
        return self.phx


def test_no_wallet_is_a_calm_empty_state():
    c = FakeContainer()
    out = run(CoverageServiceImpl(c, reader=FakeReader([], [])).coverage("s"))
    assert out.state == "no_wallet" and out.headline.startswith("Connect a wallet")


def test_nothing_held_shows_open_top_risks():
    c = FakeContainer()
    out = run(CoverageServiceImpl(c, reader=FakeReader([], [])).coverage("s", WALLET))
    assert out.state == "ok" and out.wallets == [WALLET]
    assert out.top_count >= 1 and out.protected_count == 0 and out.covered_usd == 0
    assert all(r.status == "open" for r in out.risks) and out.headline == "Nothing protected on-chain yet."
    assert out.bad_case_before_usd is None


def test_onchain_positions_cover_risks_and_improve_the_bad_case():
    c = FakeContainer()
    a = run(c.risk.analysis("s"))
    ev = max((e for e in a.events if not e.mechanical and worst_loss(e) > 0), key=worst_loss)
    side = bad_side(ev)
    loss = worst_loss(ev)
    price = ev.market.prob_yes if side == "yes" else 1 - ev.market.prob_yes
    token = ProtectionPosition(venue="jupiter", wallet=WALLET, label="x", venue_market_id="POLY-1",
                               market_id=ev.market.id, side=side, size=loss, value_usd=loss * price,
                               cost_usd=loss * price)
    wrong = token.model_copy(update={"side": "no" if side == "yes" else "yes", "size": 50.0}, deep=True)
    unrelated = ProtectionPosition(venue="jupiter", wallet=WALLET, label="Dota", venue_market_id="POLY-9-1",
                                   side="yes", size=10, value_usd=5)
    out = run(CoverageServiceImpl(c, reader=FakeReader([token, wrong, unrelated], [])).coverage("s", WALLET))
    risk = next(r for r in out.risks if r.market_id == ev.market.id)
    assert risk.covered_usd == pytest.approx(loss, abs=0.01) and risk.status == "protected" and risk.venues == ["jupiter"]
    assert out.protected_count >= 1 and out.headline == f"{out.protected_count} of {out.top_count} top risks protected"
    assert out.other_positions == 2 and token.market_id in out.positions[0].covers
    assert out.bad_case_before_usd is not None and out.bad_case_after_usd > out.bad_case_before_usd
    sim = run(c.risk.simulate("s", __import__("app.domain.models", fromlist=["SimulationRequest"]).SimulationRequest()))
    assert out.bad_case_before_usd == pytest.approx(sim.percentiles["p5"] - sim.start_value_usd, abs=0.01)


def test_short_perp_counts_against_events_that_hit_its_underlying():
    c = FakeContainer()
    perp = ProtectionPosition(venue="phoenix", wallet=WALLET, label="Short NVDA-PERP", venue_market_id="NVDA",
                              side="short", size=100, value_usd=15_000)
    out = run(CoverageServiceImpl(c, reader=FakeReader([], [perp])).coverage("s", WALLET))
    covered = [r for r in out.risks if "phoenix" in r.venues]
    assert covered, "a short NVDA perp offsets an event that hits NVDA"
    assert all(r.covered_usd > 0 for r in covered)
    assert out.bad_case_after_usd is not None and out.bad_case_after_usd != out.bad_case_before_usd
