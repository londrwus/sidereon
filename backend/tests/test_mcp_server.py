import asyncio

import pytest
from test_autopilot import APContainer

from app import mcp_server
from app.core.cache import MemoryCache
from app.core.db import Database


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _memory_cache(monkeypatch):
    from app.core import cache

    monkeypatch.setattr(cache, "_cache", MemoryCache())


@pytest.fixture
def c(tmp_path, monkeypatch):
    container = APContainer(Database(tmp_path / "t.db"))
    monkeypatch.setattr(mcp_server, "get_container", lambda: container)
    return container


def call(name, **args):
    return run(mcp_server.call_tool(name, args))


def test_annotations_mark_write_tools():
    tools = {t.name: t for t in mcp_server.MCP_TOOLS}
    assert tools["get_event_risks"].annotations.read_only_hint is True
    create, delete = tools["create_autopilot_rule"].annotations, tools["delete_autopilot_rule"].annotations
    assert create.read_only_hint is False and create.destructive_hint is False
    assert delete.read_only_hint is False and delete.destructive_hint is True and delete.idempotent_hint is True
    assert tools["list_autopilot_rules"].annotations.open_world_hint is False


def test_create_list_delete_rule(c):
    out, err = call("create_autopilot_rule", session_id="s", type="odds_above", market_id="polymarket:102",
                    threshold_pct=40, prepare_protection=True)
    assert not err, out
    rule = out["created"]
    assert rule["trigger"]["threshold"] == pytest.approx(0.4)
    assert rule["trigger"]["market_id"] == "polymarket:102"
    listed, _ = call("list_autopilot_rules", session_id="s")
    assert rule["id"] in {r["id"] for r in listed["rules"]}
    out, err = call("delete_autopilot_rule", session_id="s", rule_id=rule["id"])
    assert not err and out == {"deleted": rule["id"]}
    out, err = call("delete_autopilot_rule", session_id="s", rule_id=rule["id"])
    assert err and "unknown rule" in out["error"]


def test_create_rule_validation(c):
    out, err = call("create_autopilot_rule", session_id="s", type="odds_above", market_id="polymarket:102")
    assert err and "threshold_pct" in out["error"]
    out, err = call("create_autopilot_rule", session_id="s", type="odds_move")
    assert err and "market_id" in out["error"]
    out, err = call("create_autopilot_rule", session_id="s", type="schedule", every="week", weekday=9)
    assert err and "weekday" in out["error"]
    out, err = call("create_autopilot_rule", session_id="s", type="sometimes")
    assert err and "must be one of" in out["error"]


def test_create_schedule_and_bad_case_rules(c):
    out, err = call("create_autopilot_rule", session_id="s", type="schedule", every="day", hour=7)
    assert not err and out["created"]["trigger"] == {"type": "schedule", "every": "day", "weekday": None, "hour": 7}
    out, err = call("create_autopilot_rule", session_id="s", type="bad_case_below", bad_case_usd=20000)
    assert not err and out["created"]["trigger"]["usd"] == -20000


def test_empty_session_gets_hint(monkeypatch):
    from test_ai_fakes import FakeContainer as SessionFakes

    monkeypatch.setattr(mcp_server, "get_container", lambda: SessionFakes())
    out, err = call("get_portfolio", session_id="nobody-here")
    assert not err and out["empty"] and "demo" in out["hint"]
    out, err = call("get_portfolio")
    assert not err and not out["empty"] and "hint" not in out


def test_prompts_render_and_require_args():
    names = [p.name for p, _ in mcp_server.PROMPTS.values()]
    assert names == ["risk_checkup", "what_if", "test_my_view", "protect_me"]
    res = mcp_server.render_prompt("what_if", {"event": "US recession", "probability": "60%"})
    text = res.messages[0].content.text
    assert '"US recession"' in text and "60%" in text and "simulate_portfolio" in text
    with pytest.raises(ValueError, match="probability"):
        mcp_server.render_prompt("what_if", {"event": "x"})
    with pytest.raises(ValueError, match="unknown prompt"):
        mcp_server.render_prompt("nope", None)
