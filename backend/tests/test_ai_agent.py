from __future__ import annotations

import asyncio
import json

import pytest
from test_ai_fakes import FakeContainer

from app.ai.agent import ChatAgent
from app.domain.models import ChatMessage
from app.services.brief import BriefServiceImpl


def collect(container, text: str, session: str = "test") -> list[dict]:
    async def go():
        return [
            ev
            async for ev in ChatAgent(container).stream(
                session, [ChatMessage(role="user", content=text)]
            )
        ]

    return asyncio.run(go())


def text_of(events: list[dict]) -> str:
    return "".join(e["delta"] for e in events if e["type"] == "text")


def test_fallback_biggest_risk():
    events = collect(
        FakeContainer(), "What's the biggest risk to my portfolio this month?"
    )
    assert events[-1] == {"type": "done"}
    tools = [e["name"] for e in events if e["type"] == "tool"]
    assert tools == ["get_event_risks"]
    answer = text_of(events)
    assert "Fed cut rates in March" in answer
    assert "38% on Kalshi" in answer and "$4,200,000 traded" in answer
    assert "not advice" in answer


def test_fallback_what_if():
    events = collect(FakeContainer(), "What if the Fed cuts rates in March?")
    tools = [e["name"] for e in events if e["type"] == "tool"]
    assert tools == ["search_markets", "simulate_portfolio"]
    answer = text_of(events)
    assert "Will the Fed cut rates in March?" in answer
    assert "expected value" in answer


def test_fallback_what_if_with_percentage():
    c = FakeContainer()
    collect(c, "what if the fed rate cut odds go to 80%?")
    assert any(r.prob_overrides for r in c.risk.sim_requests)
    assert list(c.risk.sim_requests[-1].prob_overrides.values()) == [0.8]


@pytest.mark.parametrize(
    "text,tool",
    [
        ("Should I hedge?", "quote_hedge"),
        ("How should I rebalance?", "get_allocation_suggestions"),
        ("What is my portfolio worth?", "get_portfolio"),
        ("bitcoin", "search_markets"),
    ],
)
def test_fallback_intents(text, tool):
    events = collect(FakeContainer(), text)
    assert tool in [e["name"] for e in events if e["type"] == "tool"]
    assert text_of(events)
    assert events[-1]["type"] == "done"


def test_events_are_json_serialisable():
    for ev in collect(FakeContainer(), "biggest risk?"):
        json.dumps(ev)


def test_empty_history_errors_cleanly():
    async def go():
        return [ev async for ev in ChatAgent(FakeContainer()).stream("test", [])]

    events = asyncio.run(go())
    assert events[0]["type"] == "error" and events[-1]["type"] == "done"


def test_brief_rules_fallback():
    brief = asyncio.run(BriefServiceImpl(FakeContainer()).brief("test"))
    assert brief.generated_by == "rules"
    # proportion first: an 'act' event leads, otherwise the headline says nothing is urgent
    assert brief.headline.startswith(("Worth a look today: ", "Nothing urgent today"))
    assert any("Fed" in b and "Kalshi" in b for b in brief.bullets)


def test_brief_empty_portfolio():
    brief = asyncio.run(BriefServiceImpl(FakeContainer()).brief("brand-new"))
    assert brief.generated_by == "rules" and "Connect" in brief.headline


def test_mcp_call_tool_default_demo_session(monkeypatch):
    from app import mcp_server

    c = FakeContainer()
    monkeypatch.setattr(mcp_server, "get_container", lambda: c)
    result, is_error = asyncio.run(mcp_server.call_tool("get_portfolio", {}))
    assert not is_error and not result["empty"]
    assert "demo" in c.portfolio.loaded
    result, is_error = asyncio.run(
        mcp_server.call_tool("get_event_risks", {"session_id": "test", "limit": 1})
    )
    assert not is_error and result["count"] == 1


def test_mcp_http_list_and_call(monkeypatch):
    from contextlib import asynccontextmanager

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import mcp_server

    monkeypatch.setattr(mcp_server, "get_container", lambda: FakeContainer())

    @asynccontextmanager
    async def lifespan(_):
        async with mcp_server.lifespan():
            yield

    app = FastAPI(lifespan=lifespan)
    app.mount("/mcp", mcp_server.build_asgi())
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    }
    with TestClient(app) as client:
        r = client.post("/mcp/", json=init, headers=headers)
        assert r.status_code == 200, r.text
        r = client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers=headers,
        )
        assert r.status_code == 200, r.text
        names = {t["name"] for t in r.json()["result"]["tools"]}
        assert "get_event_risks" in names
        call = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "get_event_risks", "arguments": {"limit": 1}},
        }
        r = client.post("/mcp/", json=call, headers=headers)
        assert r.status_code == 200, r.text
        res = r.json()["result"]
        assert not res.get("isError")
        assert json.loads(res["content"][0]["text"])["count"] == 1
