import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer

from app.core.cache import MemoryCache
from app.domain.models import EventRisk, Materiality
from app.services import monitor
from app.services.brief import rules_brief
from app.services.monitor import MonitorServiceImpl, match_articles, monitor_service, news_query


@pytest.fixture(autouse=True)
def _no_finnhub(monkeypatch):
    """Tests never depend on the developer's .env: no Finnhub key unless a test sets one."""
    from types import SimpleNamespace

    monkeypatch.setattr(monitor, "get_settings", lambda: SimpleNamespace(finnhub_api_key=None))


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


def market(c, mid):
    return next(m for m in c.market_index.markets if m.id == mid)


def moved(c, monkeypatch, odds=None, prices=None):
    for mid, pts in (odds or {}).items():
        monkeypatch.setattr(market(c, mid), "change_24h", pts)
    for h in c.portfolio.p.holdings:
        h.change_24h_pct = (prices or {}).get(h.symbol)


def test_attribution_sums_to_the_total_change(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 6.0, "polymarket:105": -2.0, "polymarket:101": 1.0,
                           "polymarket:104": -1.5}, {"NVDA": -3.0, "BTC": 2.0, "SPY": 0.5})
    out = run(monitor_service(c).changes("s"))
    total_bad = out.forecast.bad_case_usd - out.yesterday.bad_case_usd
    total_exp = out.forecast.expected_usd - out.yesterday.expected_usd
    # sequential substitution with common random numbers telescopes: only rounding is left
    assert sum(d.effect_usd for d in out.drivers) == pytest.approx(total_bad, abs=0.05 * len(out.drivers) + 0.05)
    assert sum(d.effect_expected_usd for d in out.drivers) == pytest.approx(total_exp, abs=0.05 * len(out.drivers) + 0.05)
    kinds = [d.kind for d in out.drivers]
    assert kinds.count("price") == 3 and kinds.count("odds") >= 3
    named_odds = [d for d in out.drivers if d.kind == "odds" and d.market_id]
    assert len(named_odds) == 3 and any(d.label == "Other odds moves" for d in out.drivers)
    assert all(len(d.label.split()) <= 8 for d in out.drivers)
    nvda = next(d for d in out.drivers if d.symbol == "NVDA")
    assert nvda.label == "NVDA down 3.0%" and nvda.effect_expected_usd < 0
    # yesterday's value is today's undone by the 24 h moves
    assert out.yesterday.value_usd == pytest.approx(30_000 / 0.97 + 25_000 / 1.02 + 35_000 / 1.005 + 10_000, abs=0.05)
    assert out.forecast.value_usd == pytest.approx(100_000)
    assert len(out.headline) <= 90 and out.tier in ("act", "watch", "quiet")
    assert out.horizon_days == 90 and 0 <= out.forecast.prob_recover <= 1


def test_no_change_is_a_quiet_day(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch)
    out = run(monitor_service(c).changes("s"))
    assert out.drivers == []
    assert out.forecast == out.yesterday
    assert out.headline == "Quiet day. Your 90-day outlook barely moved." and out.tier == "quiet"


def test_small_moves_stay_quiet_and_price_days_are_watch(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, prices={"SPY": 0.1})
    out = run(monitor_service(c).changes("s"))
    assert out.tier == "quiet" and out.headline.startswith("Quiet day")
    c2 = FakeContainer()
    moved(c2, monkeypatch, prices={"NVDA": -6.0})
    out2 = run(monitor_service(c2).changes("s2"))
    assert out2.tier == "watch" and out2.headline.startswith("Your 90-day bad case slipped")
    assert "NVDA down 6.0%" in out2.headline and len(out2.headline) <= 90


def test_a_held_bet_moving_is_a_price_move(monkeypatch):
    """A held prediction share that fell 50% today moves yesterday's value and is named as the bet, not "YES"."""
    from app.domain.models import Holding, Portfolio
    from test_intel_support import demo_portfolio

    base = demo_portfolio()
    bet = Holding(id="pm:106", account_id="acc1", symbol="YES", name="Will Taylor Swift release a new album?",
                  asset_class="prediction", quantity=1000.0, price_usd=0.4, value_usd=400.0, weight=0.0,
                  source="polymarket", market_id="polymarket:106", change_24h_pct=-50.0)
    c = FakeContainer(portfolio=Portfolio(accounts=[], holdings=[*base.holdings, bet],
                                          total_value_usd=base.total_value_usd + 400.0))
    moved(c, monkeypatch, {"polymarket:106": -40.0})
    bet.change_24h_pct = -50.0
    out = run(monitor_service(c).changes("s"))
    assert out.yesterday.value_usd == pytest.approx(100_800, abs=0.05)
    assert out.forecast.value_usd == pytest.approx(100_400, abs=0.05)
    d = next(d for d in out.drivers if d.kind == "price")
    assert d.label == "Taylor Swift release Yes bet down 50.0%" and d.effect_expected_usd < 0
    assert d.market_id == "polymarket:106" and d.symbol == "YES"
    assert out.yesterday.expected_usd > out.forecast.expected_usd


def test_crossing_a_watch_level_is_act(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 6.0})  # 24% -> 30%
    mats = {"polymarket:102": Materiality(tier="watch", loss_share=0.02, worst_share=0.1, watch_level=0.28,
                                          note="Matters if odds pass 28%", bad_side="yes")}
    monkeypatch.setattr(monitor, "materiality_for", lambda a: mats)
    out = run(monitor_service(c).changes("s"))
    assert out.tier == "act" and out.headline.startswith("Worth a look: US recession")
    mats["polymarket:102"] = Materiality(tier="watch", loss_share=0.02, worst_share=0.1, watch_level=0.4,
                                         note="x", bad_side="yes")
    out2 = run(MonitorServiceImpl(c)._compute("s", run(c.risk.analysis("s", fast=True))))
    assert out2.tier != "act"


def test_results_are_cached_per_portfolio(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, prices={"NVDA": -3.0})
    svc = monitor_service(c)
    assert monitor_service(c) is svc
    first = run(svc.changes("s"))
    for h in c.portfolio.p.holdings:
        h.change_24h_pct = None
    assert run(svc.changes("s")) == first  # 10 min cache


def test_news_query():
    assert news_query("Will China invade Taiwan in 2027?") == "China invade Taiwan"
    assert news_query("Will it?") is None


class FakeLLM:
    def __init__(self, reply=None, error=False):
        self.reply, self.error = reply, error

    available = True

    async def complete_json(self, system, user, max_tokens=1200):
        if self.error:
            raise RuntimeError("llm down")
        return self.reply


def gdelt(monkeypatch, handler):
    monkeypatch.setattr(monitor, "_news_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


ARTICLES = {"articles": [
    {"url": "https://news.test/a", "title": "Jobs report misses forecasts, recession fears rise", "domain": "news.test"},
    {"url": "https://wire.test/b", "title": "Economists raise recession odds", "domain": "wire.test"},
]}


@pytest.mark.parametrize("handler", [
    lambda req: (_ for _ in ()).throw(httpx.ConnectTimeout("slow")),
    lambda req: httpx.Response(500, text="boom"),
    lambda req: httpx.Response(200, text="Your search contained a keyword that was too short"),
    lambda req: httpx.Response(200, json={}),
])
def test_news_failures_degrade_silently(monkeypatch, handler):
    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 6.0})
    gdelt(monkeypatch, handler)
    svc = monitor_service(c)
    res = run(svc.fill_news(market(c, "polymarket:102")))
    assert res == {"why": None, "sources": []}
    out = run(svc.changes("s"))
    assert all(d.why is None and d.sources == [] for d in out.drivers)


def test_news_why_line_from_llm_or_top_headline(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 6.0})
    seen = {}

    def handler(req):
        seen.update(req.url.params)
        seen["ua"] = req.headers.get("user-agent")
        return httpx.Response(200, json=ARTICLES)

    gdelt(monkeypatch, handler)
    m = market(c, "polymarket:102")
    c.llm = FakeLLM({"why": "A weak jobs report made traders more worried about a downturn this quarter, analysts say"})
    res = run(monitor_service(c).fill_news(m))
    assert len(res["why"].split()) <= 12 and res["sources"][0]["domain"] == "news.test"
    assert seen["mode"] == "artlist" and seen["timespan"] == "24h" and seen["maxrecords"] == "5"
    assert "recession" in seen["query"].lower() and "sidereon" not in (seen["ua"] or "").lower()
    out = run(monitor_service(c).changes("s"))
    d = next(x for x in out.drivers if x.market_id == m.id)
    assert d.why == res["why"] and d.sources[0].url == "https://news.test/a"

    c2 = FakeContainer()
    c2.llm = FakeLLM(error=True)
    res2 = run(monitor_service(c2).fill_news(m))
    assert res2["why"] == ARTICLES["articles"][0]["title"]  # no LLM: the top headline


def test_news_only_for_big_odds_moves(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 2.0})
    calls = []
    gdelt(monkeypatch, lambda req: calls.append(1) or httpx.Response(200, json=ARTICLES))
    svc = monitor_service(c)
    run(svc.changes("s"))
    assert calls == [] and not svc._news_inflight


def test_monitor_route(monkeypatch):
    from app.api import monitor as api
    from app.deps import get_container

    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 6.0}, {"NVDA": -3.0})
    gdelt(monkeypatch, lambda req: httpx.Response(500))
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    body = TestClient(app).get("/api/monitor/changes", headers={"X-Sidereon-Session": "web"}).json()
    assert {"as_of", "horizon_days", "forecast", "yesterday", "drivers", "headline", "tier"} <= body.keys()
    assert {"expected_usd", "bad_case_usd", "prob_dip_20", "prob_recover"} <= body["forecast"].keys()
    assert {"kind", "label", "market_id", "symbol", "effect_usd"} <= body["drivers"][0].keys()


# ------------------------------------------------------------------ brief proportion


def _risk(mid, q, p, yes, no):
    from test_intel_support import make_market

    return EventRisk(market=make_market(mid, q, p), exposures=[], portfolio_impact_yes_usd=yes,
                     portfolio_impact_no_usd=no, swing_usd=abs(yes - no), severity="moderate", headline="h")


def test_brief_leads_with_proportion():
    from test_intel_support import demo_portfolio

    p = demo_portfolio()
    risks = [_risk("polymarket:1", "US recession in 2027?", 0.3, -4000, 1000),
             _risk("polymarket:2", "Fed cut in March?", 0.5, -800, 600),
             _risk("polymarket:3", "Album of the year?", 0.4, -50, 20),
             _risk("polymarket:4", "Snow in Paris?", 0.2, -40, 10)]
    w = lambda lvl: Materiality(tier="watch", loss_share=0.01, worst_share=0.04, watch_level=lvl, note="x")
    q = Materiality(tier="quiet", loss_share=0.0, worst_share=0.0, note="Small for you")
    mats = {"polymarket:1": w(0.45), "polymarket:2": w(None), "polymarket:3": q, "polymarket:4": q}
    b = rules_brief(p, risks, mats)
    assert b.headline.startswith("Watching 2 events") and "best deals" in b.headline
    assert b.bullets[0].startswith("Watching: US recession") and "above 45%" in b.bullets[0]
    assert sum("Small for you" in x for x in b.bullets) == 1  # never more than one quiet bullet
    mats["polymarket:1"] = Materiality(tier="act", loss_share=0.03, worst_share=0.04, note="Worth a small cover")
    b2 = rules_brief(p, risks, mats)
    assert b2.headline.startswith("Worth a look today: US recession") and b2.bullets[0].startswith("US recession")


def test_the_act_event_is_always_named():
    from types import SimpleNamespace as NS

    def ev(mid, p):
        return NS(market=NS(id=mid, question=f"Will {mid} happen?", prob_yes=p))

    steps = [("odds", ev("a", 0.5), 900.0, 0.0), ("odds", ev("b", 0.5), 800.0, 0.0), ("odds", ev("c", 0.5), 700.0, 0.0),
             ("odds", ev("d", 0.5), 600.0, 0.0), ("odds", ev("tiny", 0.5), 950.0, 0.0)]
    prev = {"a": (0.4, 0.4), "b": (0.4, 0.4), "c": (0.4, 0.4), "d": (0.48, 0.48), "tiny": (0.4995, 0.4995)}
    svc = MonitorServiceImpl(None)
    plain = svc._drivers(steps, {}, prev)
    assert [d.market_id for d in plain] == ["a", "b", "c", None]  # sub-point move: grouped, not named
    assert plain[-1].effect_usd == pytest.approx(1550.0)
    forced = svc._drivers(steps, {}, prev, must="d")
    assert {d.market_id for d in forced if d.market_id} == {"d", "a", "b"}
    assert sum(d.effect_usd for d in forced) == pytest.approx(3950.0)


def test_good_news_on_an_act_event_is_not_act(monkeypatch):
    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": -6.0})  # recession odds fell 36% -> 30%
    mats = {"polymarket:102": Materiality(tier="act", loss_share=0.03, worst_share=0.1, note="x", bad_side="yes")}
    monkeypatch.setattr(monitor, "materiality_for", lambda a: mats)
    assert run(monitor_service(c).changes("s")).tier != "act"
    c2 = FakeContainer()
    moved(c2, monkeypatch, {"polymarket:102": 6.0})
    assert run(monitor_service(c2).changes("s2")).tier == "act"


NOW = 1_800_000_000


def fh(headline, summary="", age_h=1.0, source="Reuters", url="https://fh.test/x"):
    return {"headline": headline, "summary": summary, "datetime": int(NOW - age_h * 3600), "source": source,
            "url": url}


def test_match_articles_needs_two_words_or_the_only_name():
    arts = [
        fh("Israel's Eisenkot faces deadline in bid to end Netanyahu era"),
        fh("Truck fire in China kills 26 in Fujian highway tunnel"),
        fh("Trump appoints new White House press secretary"),
        fh("US slaps fresh tariffs on Chinese steel", "The Trump administration said China ..."),
        fh("Old Netanyahu story", age_h=60),
    ]
    q = lambda question: [a["headline"] for a in match_articles(news_query(question), arts, NOW)]
    assert q("Will Netanyahu remain Prime Minister through 2026?") == [arts[0]["headline"]]
    assert q("Will China invade Taiwan in 2027?") == []  # one of two names is not enough
    assert q("Will Trump impose new tariffs on China?") == ["US slaps fresh tariffs on Chinese steel"]


def test_finnhub_first_then_gdelt(monkeypatch):
    from types import SimpleNamespace

    c = FakeContainer()
    moved(c, monkeypatch, {"polymarket:102": 6.0})
    m = market(c, "polymarket:102")
    monkeypatch.setattr(monitor, "get_settings", lambda: SimpleNamespace(finnhub_api_key="k"))
    now = __import__("time").time()
    feed = [{"headline": "Recession fears rise as jobs report misses forecasts", "summary": "", "source": "Reuters",
             "datetime": int(now - 600), "url": "https://fh.test/r"}]
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        if req.url.host == "finnhub.io":
            assert req.url.params["token"] == "k"
            return httpx.Response(200, json=feed if req.url.params.get("category") == "general" else [])
        return httpx.Response(200, json=ARTICLES)

    gdelt(monkeypatch, handler)
    res = run(monitor_service(c).fill_news(m))
    assert res["sources"] == [{"title": feed[0]["headline"], "url": "https://fh.test/r", "domain": "Reuters"}]
    assert "api.gdeltproject.org" not in hosts

    feed.clear()  # nothing on Finnhub (feeds cached 10 min, so a fresh cache): GDELT answers
    from app.core import cache
    monkeypatch.setattr(cache, "_cache", MemoryCache())
    res = run(MonitorServiceImpl(c).fill_news(m))
    assert res["sources"][0]["domain"] == "news.test" and "api.gdeltproject.org" in hosts
