"""Materiality tiers (services/materiality.py): proportionate, monotone in the bad side's odds, confidence-aware."""
import asyncio
from types import SimpleNamespace

import pytest
from test_intel_support import FakeContainer, make_market

from app.domain.models import Exposure
from app.services import materiality as mat
from app.services.materiality import TIER_RANK, assess, assess_event, cover_value, step_bar

W = 100_000.0


def event(p: float, swing: float, spread: float = 0.02, conf: float = 0.8, mid: str = "polymarket:1"):
    """Synthetic event with the impact identity of risk.py: YES moves the portfolio by (1-p) D, NO by -p D
    (D = swing, negative = YES is the bad side)."""
    m = make_market(mid, "Will something happen?", p, spread=spread)
    yes, no = (1 - p) * swing, -p * swing
    exp = Exposure(symbol="X", holding_id="h", relevance=1.0, delta=swing / W, impact_yes_pct=yes / W,
                   impact_no_pct=no / W, impact_yes_usd=yes, impact_no_usd=no, confidence=conf, rationale="")
    return SimpleNamespace(market=m, exposures=[exp], impact_yes_usd=yes, impact_no_usd=no)


def test_tiny_impact_is_quiet():
    m = assess_event(event(0.3, -400), W)
    assert m.tier == "quiet" and m.note == "Small for you" and m.watch_level is None
    assert m.worst_share == pytest.approx(0.7 * 400 / W) and m.loss_share == pytest.approx(0.3 * m.worst_share)


def test_big_cheap_to_cover_is_act():
    m = assess_event(event(0.3, -15_000, spread=0.01), W)
    assert m.tier == "act" and m.bad_side == "yes" and len(m.note.split()) <= 8
    assert m.watch_level is not None and m.watch_level <= 0.3  # it became 'act' at or below today's odds


def test_moderate_event_is_watch_with_a_sensible_level():
    # |D| = 5% of wealth, 1c markup: covering is worth the step bar only once the odds pass ~25%
    ev = event(0.10, -5_000, spread=0.02)
    m = assess_event(ev, W)
    assert m.tier == "watch" and m.watch_level is not None
    assert 0.2 < m.watch_level < 0.3 and m.note == f"Matters if odds pass {round(m.watch_level * 100)}%"
    assert assess_event(event(m.watch_level + 0.01, -5_000, spread=0.02), W).tier == "act"
    assert assess_event(event(m.watch_level - 0.01, -5_000, spread=0.02), W).tier == "watch"
    # the NO side is the bad one: the level is crossed from above
    m_no = assess_event(event(0.90, 5_000, spread=0.02), W)
    assert m_no.bad_side == "no" and m_no.tier == "watch" and 0.7 < m_no.watch_level < 0.8
    assert m_no.note.startswith("Matters if odds fall below")


def test_act_matches_the_hedge_value_at_the_step_bar():
    theta, gain = cover_value(W, 0.01, 0.3, 15_000)
    assert 0 < theta <= 1 and gain >= step_bar(W)
    theta, gain = cover_value(W, 0.05, 0.3, 2_000)
    assert theta == 0 and gain == 0


@pytest.mark.parametrize("swing", [-600, -1_500, -3_000, -5_000, -9_000, -20_000, 2_500, 7_000])
@pytest.mark.parametrize("spread", [0.0, 0.02, 0.06])
def test_higher_bad_odds_never_lower_the_tier(swing, spread):
    ranks = []
    for k in range(1, 20):
        q_bad = k * 0.05
        p = q_bad if swing < 0 else 1 - q_bad
        ranks.append(TIER_RANK[assess_event(event(p, swing, spread=spread), W).tier])
    assert ranks == sorted(ranks), ranks


def test_low_confidence_never_reaches_act_alone():
    big = event(0.3, -15_000, spread=0.01, conf=0.2)
    m = assess_event(big, W)
    assert m.tier == "watch" and m.watch_level is None and m.note == "Large, but the estimate is uncertain"
    assert assess_event(event(0.3, -15_000, spread=0.01, conf=0.9), W).tier == "act"


def test_assess_covers_every_event_and_rides_on_event_risks(monkeypatch):
    from app.core import cache
    from app.core.cache import MemoryCache

    monkeypatch.setattr(cache, "_cache", MemoryCache())
    c = FakeContainer()
    a = asyncio.run(c.risk.analysis("s"))
    out = assess(a, a.total)
    assert set(out) == {e.market.id for e in a.events}
    assert {m.tier for m in out.values()} <= {"act", "watch", "quiet"}
    risks = asyncio.run(c.risk.event_risks("s"))
    assert risks and all(r.materiality is not None for r in risks)
    for r in risks:
        assert r.materiality == out[r.market.id]
        assert r.model_dump()["materiality"]["tier"] in ("act", "watch", "quiet")


def test_step_bar_is_shared_with_the_plan():
    from app.services import plan

    assert plan.MIN_CE_SHARE == mat.STEP_CE_SHARE == 0.0005 and plan.MIN_CE_USD == mat.STEP_CE_USD == 10.0
    assert step_bar(W) == 50.0 and step_bar(1_000) == 10.0


def test_a_calibration_edge_is_not_a_reason_to_act():
    # small swing, the calibrated odds say the cover is underpriced: still not worth acting on
    ev = event(0.15, -2_500, spread=0.01)
    ev.market = ev.market.model_copy(update={"prob_adj": 0.25})
    assert assess_event(ev, W).tier != "act"


def test_price_level_markets_stop_at_watch():
    ev = event(0.3, -15_000, spread=0.01)
    ev.mechanical = True
    m = assess_event(ev, W)
    assert m.tier == "watch" and m.watch_level is None


def test_middling_confidence_shrinks_the_swing():
    # counts confidence / FULL_CONF of the swing: a borderline event is 'act' when trusted, 'watch' when not
    assert assess_event(event(0.3, -4_500, spread=0.0, conf=0.9), W).tier == "act"
    assert assess_event(event(0.3, -4_500, spread=0.0, conf=0.35), W).tier == "watch"


def test_events_after_the_horizon_count_only_their_share_of_the_jump():
    from datetime import UTC, datetime, timedelta

    near = event(0.3, -4_500, spread=0.0)
    far = event(0.3, -4_500, spread=0.0)
    far.market = far.market.model_copy(update={"end_date": datetime.now(UTC) + timedelta(days=360)})
    assert mat.horizon_scale(near.market) == 1.0 and mat.horizon_scale(far.market) == pytest.approx(0.5, abs=0.01)
    assert assess_event(near, W).tier == "act" and assess_event(far, W).tier != "act"
    assert assess_event(far, W, horizon_days=360).tier == "act"
    # a 3% swing a year off is half that over 90 days: below the watch line
    small = event(0.3, -3_000, spread=0.05)
    small.market = small.market.model_copy(update={"end_date": datetime.now(UTC) + timedelta(days=360)})
    assert assess_event(small, W).tier == "quiet"


def test_watch_needs_a_cover_sized_swing_or_a_level_within_15_points():
    # watch line: a free cover at coin-flip odds would clear the step bar, |D| >= sqrt(8 * 0.0005 / gamma) W = 3.16%
    assert assess_event(event(0.3, -3_000, spread=0.04), W).tier == "quiet"
    assert assess_event(event(0.3, -3_300, spread=0.04), W).tier == "watch"
    # every event with a watch level is above that line (a level needs a cover worth the bar at some odds)
    for k in range(5, 50, 5):
        m = assess_event(event(k / 100, -3_400, spread=0.02), W)
        assert m.tier in ("watch", "act") and (m.watch_level is None or m.watch_level > 0)


def test_settle_gives_the_plan_the_last_word():
    m = assess_event(event(0.3, -15_000, spread=0.01), W)
    assert mat.settle(m, covered=True) == m
    w = mat.settle(m, covered=False)
    assert w.tier == "watch" and w.note == "A cover costs more than it saves" and w.watch_level == m.watch_level
    q = assess_event(event(0.3, -400), W)
    assert mat.settle(q, covered=False) == q
    evs = [event(0.3, -15_000, spread=0.01, mid="polymarket:a"), event(0.3, -15_000, spread=0.01, mid="polymarket:b")]
    out = assess(evs, W, covered={"polymarket:a"})
    assert out["polymarket:a"].tier == "act" and out["polymarket:b"].tier == "watch"


def test_event_risks_use_the_plans_rule(monkeypatch):
    from functools import cached_property

    from app.core import cache
    from app.core.cache import MemoryCache
    from app.services.plan import PlanServiceImpl

    monkeypatch.setattr(cache, "_cache", MemoryCache())

    class C(FakeContainer):
        @cached_property
        def plan(self):
            return PlanServiceImpl(self)

    c = C()
    before = {r.market.id: r.materiality.tier for r in asyncio.run(c.risk.event_risks("s"))}  # no plan cached yet
    p = asyncio.run(c.plan.plan("s"))
    covered = {s.market_id for s in p.steps if s.kind == "protect"}
    after = {r.market.id: r.materiality for r in asyncio.run(c.risk.event_risks("s"))}
    for mid, m in after.items():
        if m.tier == "act":
            assert mid in covered  # 'act' <=> a plan step
        if before[mid] == "act" and mid not in covered:
            assert m.tier == "watch"
    for s in p.steps:
        if s.kind == "protect":
            assert s.materiality.tier == "act" or s.materiality.tier == "watch"
