import asyncio
from datetime import UTC, datetime, timedelta
from functools import cached_property

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_intel_support import FakeContainer

from app.core.cache import MemoryCache
from app.core.db import Database
from app.domain.models import (
    AutopilotRuleInput,
    AutopilotRulePatch,
    BadCaseTrigger,
    Materiality,
    OddsLevelTrigger,
    OddsMoveTrigger,
    Portfolio,
    ScheduleTrigger,
)
from app.services.autopilot import AutopilotServiceImpl, last_slot, next_slot
from app.services.plan import PlanServiceImpl


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


class APContainer(FakeContainer):
    def __init__(self, db: Database, **kw) -> None:
        super().__init__(**kw)
        self.db = db

    @cached_property
    def plan(self):
        return PlanServiceImpl(self)

    @cached_property
    def autopilot(self):
        return AutopilotServiceImpl(self)


@pytest.fixture
def c(tmp_path):
    return APContainer(Database(tmp_path / "t.db"))


def odds(mid="polymarket:102", threshold=0.1, kind="odds_above"):
    return OddsLevelTrigger(type=kind, market_id=mid, threshold=threshold)


def test_schedule_slots():
    t = ScheduleTrigger(type="schedule", every="week", weekday=1, hour=8)
    sun = datetime(2026, 12, 6, 12, tzinfo=UTC)  # a Sunday
    assert last_slot(t, sun) == datetime(2026, 11, 30, 8, tzinfo=UTC)
    assert next_slot(t, sun) == datetime(2026, 12, 7, 8, tzinfo=UTC)
    mon = datetime(2026, 12, 7, 8, 0, 1, tzinfo=UTC)
    assert last_slot(t, mon) == datetime(2026, 12, 7, 8, tzinfo=UTC)
    d = ScheduleTrigger(type="schedule", every="day", hour=20)
    assert last_slot(d, sun) == datetime(2026, 12, 5, 20, tzinfo=UTC)


def test_new_session_is_seeded_once(c):
    rules = run(c.autopilot.list_rules("s"))
    # the fake portfolio has no 'watch' event with a watch level: only the weekly check-up
    assert [r.trigger.type for r in rules] == ["schedule"]
    weekly = rules[0]
    assert weekly.source == "auto"
    assert weekly.label == "Every Monday 08:00" and weekly.icon == "calendar-check"
    assert weekly.action_label == "WEEKLY CHECK-UP" and weekly.status.startswith("MON ")
    assert len(run(c.autopilot.list_rules("s"))) == 1
    notes = run(c.autopilot.notifications("s"))
    assert len(notes) == 1 and notes[0].kind == "checkup" and notes[0].action.type == "open_plan"
    run(c.autopilot.delete_rule("s", weekly.id))
    assert run(c.autopilot.list_rules("s")) == []  # deleting does not re-seed


def _mat(tier, level=None, side="yes", share=0.01):
    return Materiality(tier=tier, loss_share=share, worst_share=share * 3, watch_level=level, note="x", bad_side=side)


@pytest.fixture
def mats(monkeypatch):
    """A controllable materiality map; `resync()` stands in for an analysis rebuild."""
    from app.services import monitor

    table: dict = {}
    monkeypatch.setattr(monitor, "materiality_for", lambda a: dict(table))
    return table


def resync(c, session="s"):
    c.autopilot._synced.clear()
    return run(c.autopilot.list_rules(session))


def test_auto_rules_follow_materiality_and_never_touch_user_rules(c, mats):
    mats.update({"polymarket:102": _mat("watch", 0.4, "yes", 0.03), "polymarket:104": _mat("watch", 0.5, "no"),
                 "polymarket:105": _mat("quiet")})
    rules = run(c.autopilot.list_rules("s"))
    auto = {r.trigger.market_id: r for r in rules if r.trigger.type != "schedule"}
    assert set(auto) == {"polymarket:102", "polymarket:104"} and all(r.source == "auto" for r in rules)
    assert auto["polymarket:102"].trigger.type == "odds_above" and auto["polymarket:102"].trigger.threshold == 0.4
    assert auto["polymarket:104"].trigger.type == "odds_below" and auto["polymarket:104"].trigger.threshold == 0.5
    assert auto["polymarket:102"].actions == ["prepare_protection", "notify"]
    user = run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds(mid="polymarket:104", threshold=0.7))))
    assert user.source == "user"

    # the analysis rebuilds: 102 moves its level, 104 turns quiet, 101 becomes a watch event
    mats.update({"polymarket:102": _mat("watch", 0.45, "yes", 0.03), "polymarket:104": _mat("quiet"),
                 "polymarket:101": _mat("watch", 0.35, "yes")})
    rules = resync(c)
    by_id = {r.id: r for r in rules}
    auto2 = {r.trigger.market_id: r for r in rules if r.source == "auto" and r.trigger.type != "schedule"}
    assert set(auto2) == {"polymarket:102", "polymarket:101"}
    assert auto2["polymarket:102"].id == auto["polymarket:102"].id  # moved, not replaced
    assert auto2["polymarket:102"].trigger.threshold == 0.45
    assert auto["polymarket:104"].id not in by_id
    assert by_id[user.id].trigger.threshold == pytest.approx(0.7) and by_id[user.id].source == "user"
    # the first sync was silent; a new watch event afterwards is one calm note
    notes = run(c.autopilot.notifications("s"))
    watching = [n for n in notes if n.kind == "info"]
    assert len(watching) == 1 and watching[0].title.startswith("Now watching") and "35%" in watching[0].caption

    # crossing its level keeps the rule (tier 'act'); deleting an auto rule is final for that event
    mats["polymarket:102"] = _mat("act", 0.45, "yes", 0.03)
    assert auto["polymarket:102"].id in {r.id for r in resync(c)}
    run(c.autopilot.delete_rule("s", auto2["polymarket:101"].id))
    assert "polymarket:101" not in {r.trigger.market_id for r in resync(c) if r.trigger.type != "schedule"}
    # re-targeting an auto rule makes it the user's: later syncs leave it alone
    rid = auto["polymarket:102"].id
    run(c.autopilot.update_rule("s", rid, AutopilotRulePatch(trigger=odds(threshold=0.6))))
    mats["polymarket:102"] = _mat("quiet")
    after = {r.id: r for r in resync(c)}
    assert after[rid].source == "user" and after[rid].trigger.threshold == pytest.approx(0.6)


def test_auto_rules_degrade_without_materiality(c, mats):
    assert [r.trigger.type for r in run(c.autopilot.list_rules("s"))] == ["schedule"]  # empty map: nothing to sync


def test_auto_rule_notifies_on_tier_changes_with_hysteresis(c, mats, monkeypatch):
    mats["polymarket:102"] = _mat("watch", 0.4, "yes", 0.03)
    rule = next(r for r in run(c.autopilot.list_rules("s")) if r.trigger.type == "odds_above")
    m = next(x for x in c.market_index.markets if x.id == "polymarket:102")

    def at(p):
        monkeypatch.setattr(m, "prob_yes", p)
        return [n for n in run(c.autopilot.run("s")).fired if n.rule_id == rule.id]

    assert at(0.30) == []  # below its level
    fired = at(0.41)
    assert len(fired) == 1 and fired[0].kind == "prepared"  # watch -> act: cover prepared, never traded
    assert at(0.41) == []  # still act
    assert at(0.39) == [] and at(0.42) == []  # a < 3-point wiggle does not re-arm
    assert at(0.36) == []  # 5 points back: armed again (watch)
    assert at(0.43) == []  # but the same tier is not notified twice within 24 h
    tiers = c.autopilot._tiers("s")
    tiers["polymarket:102"]["n_at"] = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    c.autopilot._save_tiers("s", tiers)
    assert at(0.36) == []
    assert len(at(0.44)) == 1


def test_observe_escalates_through_tiers():
    tiers: dict = {}
    now = datetime.now(UTC)
    assert AutopilotServiceImpl._observe(tiers, "m", "watch", 0.30, now)
    assert not AutopilotServiceImpl._observe(tiers, "m", "watch", 0.31, now)
    assert AutopilotServiceImpl._observe(tiers, "m", "act", 0.36, now)  # a higher tier fires at once
    assert not AutopilotServiceImpl._observe(tiers, "m", "quiet", 0.35, now)  # 1-point wiggle: stays act
    assert tiers["m"]["tier"] == "act"


def test_no_seed_without_holdings(tmp_path):
    c = APContainer(Database(tmp_path / "t.db"), portfolio=Portfolio(accounts=[], holdings=[], total_value_usd=0))
    assert run(c.autopilot.list_rules("s")) == []
    assert run(c.autopilot.notifications("s")) == []


def test_odds_rule_prepares_cover_once_a_day(c):
    run(c.autopilot.list_rules("s"))
    rule = run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds(), actions=["prepare_protection", "notify"])))
    assert rule.label.endswith("> 10%") and rule.status == "NOW 30%"
    res = run(c.autopilot.run("s"))
    mine = [n for n in res.fired if n.rule_id == rule.id]
    assert len(mine) == 1
    n = mine[0]
    assert n.kind == "prepared" and n.title.endswith("cover is ready") and len(n.title.split()) <= 7
    assert n.caption.startswith("PAY $") and "→ GET $" in n.caption
    assert n.action.type == "open_step" and n.action.step_id == "protect:polymarket:102"
    assert n.action.market_id == "polymarket:102"
    again = run(c.autopilot.run("s"))
    assert not [x for x in again.fired if x.rule_id == rule.id]  # 24 h cool-down
    updated = run(c.autopilot.list_rules("s"))
    assert next(r for r in updated if r.id == rule.id).last_fired_at is not None


def test_notify_only_and_unmet_conditions(c):
    run(c.autopilot.list_rules("s"))
    hit = run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds(threshold=0.5, kind="odds_below"))))
    miss = run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds(threshold=0.9))))
    fired = {n.rule_id: n for n in run(c.autopilot.run("s")).fired}
    assert miss.id not in fired
    n = fired[hit.id]
    assert n.kind == "trigger" and n.caption == "PASSED YOUR 50% LINE" and n.action.type == "open_market"
    assert n.title.endswith("at 30%")


def test_odds_move_uses_the_24h_change(c, monkeypatch):
    run(c.autopilot.list_rules("s"))
    m = next(x for x in c.market_index.markets if x.id == "polymarket:101")
    monkeypatch.setattr(m, "change_24h", -6.0)
    big = run(c.autopilot.create_rule("s", AutopilotRuleInput(
        trigger=OddsMoveTrigger(type="odds_move", market_id=m.id, points=5, window_hours=24))))
    small = run(c.autopilot.create_rule("s", AutopilotRuleInput(
        trigger=OddsMoveTrigger(type="odds_move", market_id=m.id, points=8, window_hours=24))))
    assert big.icon == "trend-down" and big.label.endswith("moves 5 pts")
    fired = {n.rule_id: n for n in run(c.autopilot.run("s")).fired}
    assert fired[big.id].caption == "MOVED -6 PTS IN 24H" and small.id not in fired


def test_bad_case_rule_fires_and_prepare_is_dropped(c):
    run(c.autopilot.list_rules("s"))
    rule = run(c.autopilot.create_rule("s", AutopilotRuleInput(
        trigger=BadCaseTrigger(type="bad_case_below", usd=-1000, horizon_days=90),
        actions=["prepare_protection", "notify"])))
    assert rule.actions == ["notify"]
    n = next(x for x in run(c.autopilot.run("s")).fired if x.rule_id == rule.id)
    assert n.title.startswith("Bad case now −$") and n.action.type == "open_plan"


def test_schedule_fires_once_per_slot(c):
    rule = run(c.autopilot.create_rule("s", AutopilotRuleInput(
        trigger=ScheduleTrigger(type="schedule", every="day", hour=0))))
    assert not [n for n in run(c.autopilot.run("s")).fired if n.rule_id == rule.id]  # created after today's slot
    c.db.execute("UPDATE autopilot_rules SET created_at=? WHERE id=?",
                 ((datetime.now(UTC) - timedelta(days=2)).isoformat(), rule.id))
    fired = [n for n in run(c.autopilot.run("s")).fired if n.rule_id == rule.id]
    assert len(fired) == 1 and fired[0].kind == "checkup" and fired[0].title == "Daily check-up is ready"
    assert fired[0].caption.startswith("BAD CASE −$")
    assert not [n for n in run(c.autopilot.run("s")).fired if n.rule_id == rule.id]


def test_validation_and_limits(c):
    with pytest.raises(LookupError):
        run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds(mid="polymarket:999"))))
    for _ in range(20 - len(run(c.autopilot.list_rules("s")))):
        run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds())))
    with pytest.raises(ValueError):
        run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds())))
    with pytest.raises(LookupError):
        run(c.autopilot.update_rule("s", "rule_missing", AutopilotRulePatch(enabled=False)))
    with pytest.raises(LookupError):
        run(c.autopilot.delete_rule("s", "rule_missing"))
    assert run(c.autopilot.list_rules("other")) != []  # sessions are separate


def test_disabled_rules_are_skipped_and_patch_changes_the_trigger(c):
    run(c.autopilot.list_rules("s"))
    rule = run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds())))
    off = run(c.autopilot.update_rule("s", rule.id, AutopilotRulePatch(enabled=False)))
    assert off.enabled is False and off.trigger.threshold == pytest.approx(0.1)
    assert not [n for n in run(c.autopilot.run("s")).fired if n.rule_id == rule.id]
    on = run(c.autopilot.update_rule("s", rule.id, AutopilotRulePatch(enabled=True, trigger=odds(threshold=0.25))))
    assert on.enabled and on.label.endswith("> 25%")


def test_notifications_run_lazily_and_mark_read(c):
    run(c.autopilot.list_rules("s"))
    run(c.autopilot.create_rule("s", AutopilotRuleInput(trigger=odds(threshold=0.5, kind="odds_below"))))
    assert len(run(c.autopilot.notifications("s"))) == 1  # last run was the seeding, < 10 min ago
    c.db.set_meta("autopilot:last_run:s", (datetime.now(UTC) - timedelta(minutes=11)).isoformat().encode())
    notes = run(c.autopilot.notifications("s"))
    assert len(notes) >= 2 and notes[0].kind == "trigger"
    assert notes == sorted(notes, key=lambda n: n.created_at, reverse=True)
    run(c.autopilot.mark_read("s", [notes[0].id]))
    after = run(c.autopilot.notifications("s"))
    assert after[0].read and not after[-1].read
    run(c.autopilot.mark_read("s", None))
    assert all(n.read for n in run(c.autopilot.notifications("s")))
    assert len(run(c.autopilot.notifications("s", limit=1))) == 1


def test_autopilot_routes(c):
    from app.api import autopilot as api
    from app.deps import get_container

    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    app.dependency_overrides[get_container] = lambda: c
    client = TestClient(app)
    h = {"X-Sidereon-Session": "web"}
    rules = client.get("/api/autopilot/rules", headers=h).json()
    assert len(rules) == 1 and {"label", "action_label", "status", "icon", "image", "source"} <= rules[0].keys()
    body = {"trigger": {"type": "odds_above", "market_id": "polymarket:102", "threshold": 0.1},
            "actions": ["prepare_protection", "notify"]}
    r = client.post("/api/autopilot/rules", json=body, headers=h)
    assert r.status_code == 201
    rid = r.json()["id"]
    bad = {"trigger": {"type": "odds_above", "market_id": "polymarket:999", "threshold": 0.1}, "actions": ["notify"]}
    assert client.post("/api/autopilot/rules", json=bad, headers=h).status_code == 404
    wrong = {"trigger": {"type": "odds_above", "market_id": "polymarket:102", "threshold": 1.5}}
    assert client.post("/api/autopilot/rules", json=wrong, headers=h).status_code == 422
    assert client.patch(f"/api/autopilot/rules/{rid}", json={"enabled": False}, headers=h).json()["enabled"] is False
    assert client.patch(f"/api/autopilot/rules/{rid}", json={"enabled": True}, headers=h).status_code == 200
    out = client.post("/api/autopilot/run", headers=h).json()
    assert out["checked"] == 2 and any(n["rule_id"] == rid and n["kind"] == "prepared" for n in out["fired"])
    notes = client.get("/api/notifications", params={"limit": 30}, headers=h).json()
    assert notes and notes[0]["action"]["label"]
    assert client.post("/api/notifications/read", json={"ids": None}, headers=h).json() == {"ok": True}
    assert all(n["read"] for n in client.get("/api/notifications", headers=h).json())
    assert client.post("/api/notifications/read", headers=h).json() == {"ok": True}
    assert client.delete(f"/api/autopilot/rules/{rid}", headers=h).json() == {"ok": True}
    assert client.delete(f"/api/autopilot/rules/{rid}", headers=h).status_code == 404
    assert client.patch("/api/autopilot/rules/nope", json={"enabled": True}, headers=h).status_code == 404
