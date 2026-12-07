import asyncio
import json

from test_intel_support import FakeContainer

from app.services import whatif as W
from app.services.whatif import WhatIfReader


def run(coro):
    return asyncio.run(coro)


class FastLLM:
    """complete_json_fast only: a query rewrite and a judge driven by a per-question table."""

    available = True

    def __init__(self, queries: list[str], verdicts: dict[str, tuple[str, float]], delay: float = 0.0) -> None:
        self.queries, self.verdicts, self.delay, self.calls = queries, verdicts, delay, []

    async def complete_json_fast(self, system: str, user: str, max_tokens: int = 400):
        self.calls.append(system)
        if self.delay:
            await asyncio.sleep(self.delay)
        if system is W._QUERY_SYSTEM:
            return {"claim": "restated " + user, "queries": self.queries}
        rows = json.loads(user)["markets"]
        items = []
        for row in rows:
            means, r = next(((m, r) for k, (m, r) in self.verdicts.items() if k in row["q"]), ("unrelated", 0.0))
            items.append({"i": row["i"], "yes_means": means, "r": r})
        return {"items": items}


def test_offline_finds_the_market_and_side_from_the_words():
    r = run(WhatIfReader(FakeContainer()).read("I think China invades Taiwan"))
    assert r.markets and r.markets[0].market.id == "polymarket:105"
    assert r.markets[0].side == "yes" and r.close


def test_offline_negated_belief_takes_the_no_side():
    r = run(WhatIfReader(FakeContainer()).read("there will be no US recession in 2027"))
    top = next(m for m in r.markets if m.market.id == "polymarket:102")
    assert top.side == "no"


def test_vague_belief_reaches_markets_through_the_rewritten_queries():
    c = FakeContainer()
    c.llm = FastLLM(["China invade Taiwan"], {"Taiwan": ("true", 0.8)})
    r = run(WhatIfReader(c).read("war in Asia breaks out soon"))
    assert r.close and r.markets[0].market.id == "polymarket:105" and r.markets[0].side == "yes"
    assert r.claim.startswith("restated")


def test_judge_sets_the_side_and_drops_unrelated_markets():
    c = FakeContainer()
    c.llm = FastLLM(["Fed January decrease"], {"Fed decision": ("false", 0.9)})
    r = run(WhatIfReader(c).read("the Fed holds in January for sure"))
    assert r.close and r.markets[0].market.id == "polymarket:104" and r.markets[0].side == "no"
    assert all(m.market.id != "polymarket:106" for m in r.markets)


def test_nothing_direct_still_returns_the_closest_markets_flagged():
    c = FakeContainer()
    c.llm = FastLLM(["Bitcoin price"], {})  # every candidate judged unrelated
    r = run(WhatIfReader(c).read("Bitcoin becomes the world reserve currency"))
    assert r.markets and not r.close and len(r.markets) <= 3


def test_slow_llm_falls_back_to_rules_within_the_budget(monkeypatch):
    monkeypatch.setattr(W, "QUERY_WAIT", 0.05)
    monkeypatch.setattr(W, "JUDGE_WAIT", 0.05)
    c = FakeContainer()
    c.llm = FastLLM(["x"], {}, delay=1.0)
    r = run(WhatIfReader(c).read("will China invade Taiwan in 2027"))
    assert r.markets and r.markets[0].market.id == "polymarket:105" and r.markets[0].side == "yes"


def test_event_risk_for_any_market():
    c = FakeContainer()
    shortlisted = run(c.risk.event_risk("s", "polymarket:101"))  # chip exports: hits NVDA
    assert shortlisted is not None and shortlisted.market.id == "polymarket:101"
    assert any(x.symbol == "NVDA" for x in shortlisted.exposures) and shortlisted.materiality is not None
    assert run(c.risk.event_risk("s", "polymarket:106")) is None  # an album release moves no holding
    assert run(c.risk.event_risk("s", "polymarket:nope")) is None
