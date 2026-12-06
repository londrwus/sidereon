from __future__ import annotations

import asyncio
import json

import pytest
from test_ai_fakes import FED, FakeContainer

from app.ai.tools import (
    REGISTRY,
    TOOLS,
    anthropic_tools,
    preview,
    run_tool,
    validate_args,
)
from app.providers.llm.anthropic_client import extract_json

EXPECTED = {
    "get_portfolio",
    "get_event_risks",
    "search_markets",
    "get_market",
    "simulate_portfolio",
    "get_allocation_suggestions",
    "quote_hedge",
    "analyze_belief",
    "get_holding_events",
    "get_for_you",
}


def run(coro):
    return asyncio.run(coro)


def test_registry_has_all_tools():
    assert set(REGISTRY) == EXPECTED
    assert len(TOOLS) == len(REGISTRY)


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.name)
def test_schema_shape(tool):
    s = tool.input_schema
    assert s["type"] == "object"
    assert isinstance(s.get("properties"), dict)
    for req in s.get("required", []):
        assert req in s["properties"]
    for spec in s["properties"].values():
        assert spec.get("type") in {
            "string",
            "integer",
            "number",
            "boolean",
            "object",
            "array",
        }
    assert tool.description and len(tool.description) > 30
    json.dumps(tool.to_anthropic())


def test_anthropic_tool_defs():
    defs = anthropic_tools()
    assert [d["name"] for d in defs] == [t.name for t in TOOLS]
    assert all(set(d) == {"name", "description", "input_schema"} for d in defs)


def test_mcp_tools_mirror_registry():
    from app.mcp_server import MCP_TOOLS, V3_TOOLS

    assert [t.name for t in MCP_TOOLS] == [t.name for t in TOOLS] + [t.name for t in V3_TOOLS]
    assert len({t.name for t in MCP_TOOLS}) == len(MCP_TOOLS)
    for t in MCP_TOOLS:
        assert "session_id" in t.input_schema["properties"]
        assert "session_id" not in t.input_schema.get("required", [])


def test_validate_args():
    t = REGISTRY["search_markets"]
    assert validate_args(t, {"query": "fed"}) is None
    assert "missing" in validate_args(t, {})
    assert "unknown" in validate_args(t, {"query": "x", "bogus": 1})
    assert "integer" in validate_args(t, {"query": "x", "limit": "5"})
    assert "one of" in validate_args(REGISTRY["get_market"], {"market_id": "x", "interval": "1y"})
    assert validate_args(t, "nope") is not None


@pytest.mark.parametrize(
    "name,args",
    [
        ("get_portfolio", {}),
        ("get_event_risks", {"limit": 2}),
        ("get_holding_events", {"symbol": "nvda"}),
        ("search_markets", {"query": "fed rates"}),
        ("get_market", {"market_id": FED.id}),
        ("simulate_portfolio", {}),
        ("get_allocation_suggestions", {}),
        ("get_for_you", {}),
        ("quote_hedge", {"market_id": FED.id}),
        ("analyze_belief", {"text": "The Fed won't cut in March", "conviction": 0.8}),
    ],
)
def test_every_tool_runs(name, args):
    result, is_error = run(run_tool(FakeContainer(), "test", name, args))
    assert not is_error, result
    json.dumps(result, default=str)
    assert len(json.dumps(result, default=str)) < 6000


def test_simulate_what_if_resolves_phrase_and_compares():
    c = FakeContainer()
    result, is_error = run(
        run_tool(
            c,
            "test",
            "simulate_portfolio",
            {"prob_overrides": {"fed cut rates march": 80}},
        )
    )
    assert not is_error, result
    assert result["overrides"][0]["market_id"] == FED.id
    assert result["overrides"][0]["to_pct"] == 80.0
    assert result["change"]["expected_end_usd"] < 0
    assert {tuple(r.prob_overrides.items()) for r in c.risk.sim_requests} == {
        (),
        ((FED.id, 0.8),),
    }


def test_tool_errors_are_returned_not_raised():
    result, is_error = run(run_tool(FakeContainer(), "test", "get_market", {"market_id": "nope"}))
    assert is_error and "unknown market_id" in result["error"]
    result, is_error = run(run_tool(FakeContainer(), "test", "does_not_exist", {}))
    assert is_error


def test_preview_truncates():
    assert len(preview({"x": "y" * 1000}, limit=100)) == 100


def test_extract_json():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]}
    assert extract_json('Here you go: {"headline": "x", "bullets": []} hope it helps') == {
        "headline": "x",
        "bullets": [],
    }
    assert extract_json("[1, 2]") == [1, 2]
    assert extract_json("no json here") is None
    assert extract_json(None) is None


@pytest.mark.parametrize(
    "text",
    [
        '[{"a": 1}, {"b": 2}]',
        '```json\n[{"a": 1}, {"b": 2}]\n```',
        'Here are the items:\n[{"a": 1}, {"b": 2}]\nLet me know if you need more.',
        'Result: [{"a": 1}, {"b": 2}] (note: {"x": 0} is ignored)',
        '```\n[\n  {"a": 1},\n  {"b": 2}\n]\n```',
    ],
)
def test_extract_json_keeps_top_level_array(text):
    assert extract_json(text) == [{"a": 1}, {"b": 2}]


def test_extract_json_salvages_truncated_array():
    # e.g. the model hit max_tokens mid-array: keep the complete leading elements, still as a list
    assert extract_json('[{"a": 1}, {"b": 2}, {"c": ') == [{"a": 1}, {"b": 2}]
    assert extract_json('[{"a": 1}, {"b": 2},]') == [{"a": 1}, {"b": 2}]


def test_extract_json_object_with_trailing_prose():
    assert extract_json('{"headline": "x", "bullets": ["a"]} Hope this helps! {"y": 1}') == {
        "headline": "x",
        "bullets": ["a"],
    }
