"""MCP server (streamable HTTP, mounted at /mcp) exposing the same tools as the in-app chat analyst.

Built on the low-level `mcp` 2.x Server so the registry's JSON schemas are served verbatim. Every tool accepts an
optional `session_id`; without it, calls use a shared "demo" session that auto-loads the demo portfolio.
"""

from __future__ import annotations

import contextlib
import copy
import logging
from collections.abc import AsyncIterator
from typing import Any

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.ai.tools import REGISTRY, TOOLS, dumps, run_tool
from app.deps import get_container

log = logging.getLogger(__name__)

DEMO_SESSION = "demo"

INSTRUCTIONS = (
    "Sidereon: a personal portfolio analyst powered by prediction markets. Tools return the user's holdings, the "
    "events (with Polymarket/Kalshi/World odds, venue and volume) that move the portfolio, Monte Carlo what-if simulations, "
    "hedge quotes (Solana) and belief-vs-market analysis. Pass session_id to use a specific Sidereon session; "
    "otherwise a demo portfolio is used. Results are information, not financial advice."
)

_SESSION_PROP = {
    "type": "string",
    "description": "Sidereon session id (X-Sidereon-Session). Omit to use the shared demo portfolio.",
}


def _mcp_schema(schema: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(schema)
    out.setdefault("properties", {})["session_id"] = _SESSION_PROP
    return out


MCP_TOOLS: list[types.Tool] = [
    types.Tool(
        name=t.name,
        title=t.name.replace("_", " ").capitalize(),
        description=t.description,
        input_schema=_mcp_schema(t.input_schema),
        annotations=types.ToolAnnotations(
            read_only_hint=t.read_only, open_world_hint=True
        ),
    )
    for t in TOOLS
]


async def _ensure_demo(container: Any, session: str) -> None:
    if session != DEMO_SESSION:
        return
    try:
        portfolio = await container.portfolio.get_portfolio(session)
        if not portfolio.holdings:
            await container.portfolio.load_demo(session)
    except Exception:
        log.exception("mcp: could not load demo portfolio")


async def call_tool(name: str, arguments: dict[str, Any] | None) -> tuple[Any, bool]:
    args = dict(arguments or {})
    session = str(args.pop("session_id", None) or DEMO_SESSION)[:64]
    if name not in REGISTRY and name not in V3_REGISTRY:
        return {"error": f"unknown tool {name!r}"}, True
    container = get_container()
    await _ensure_demo(container, session)
    if name in V3_REGISTRY:
        return await _run_v3_tool(container, session, name, args)
    return await run_tool(container, session, name, args)


async def _list_tools(
    ctx: Any, params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=MCP_TOOLS + MCP_V3_TOOLS)


async def _call_tool(
    ctx: Any, params: types.CallToolRequestParams
) -> types.CallToolResult:
    result, is_error = await call_tool(params.name, params.arguments)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=dumps(result))],
        structured_content=result if isinstance(result, dict) else None,
        is_error=is_error,
    )


server: Server[Any] = Server(
    "sidereon",
    version="0.1.0",
    title="Sidereon",
    instructions=INSTRUCTIONS,
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
)

_manager: StreamableHTTPSessionManager | None = None


def _new_manager() -> StreamableHTTPSessionManager:
    return StreamableHTTPSessionManager(
        app=server,
        json_response=True,
        stateless=True,
        security_settings=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )


class _MCPApp:
    """ASGI entry point; forwards to whichever session manager the current app lifespan started."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        if _manager is None:
            await JSONResponse({"error": "MCP server not started"}, status_code=503)(
                scope, receive, send
            )
            return
        await _manager.asgi_app(scope, receive, send)


def build_asgi() -> _MCPApp:
    return _MCPApp()


@contextlib.asynccontextmanager
async def lifespan() -> AsyncIterator[None]:
    """Run a fresh session manager for the lifetime of the FastAPI app (a manager can only run once)."""
    global _manager
    manager = _new_manager()
    async with manager.run():
        _manager = manager
        try:
            yield
        finally:
            _manager = None


# ------------------------------------------------------------------------------------------------ platform v3
# MCP-only tools for Sidereon's plan and Autopilot (the in-app chat keeps its own TOOLS list).
from app.ai.tools import Tool, validate_args


async def get_plan(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    horizon = int(args.get("horizon_days") or 90)
    coverage = float(args.get("coverage") or 0.5)
    if not 1 <= horizon <= 365 or not 0.05 <= coverage <= 1.0:
        raise ValueError("horizon_days must be 1..365 and coverage 0.05..1")
    p = await container.plan.plan(session, horizon, coverage)
    return {
        "horizon_days": p.horizon_days,
        "start_value_usd": round(p.start_value_usd, 2),
        "bad_case_usd": {"now": round(p.baseline.bad_case_usd), "with_plan": round(p.with_plan.bad_case_usd)},
        "chance_of_losing_10pct": {"now": round(p.baseline.prob_loss_10pct, 3),
                                   "with_plan": round(p.with_plan.prob_loss_10pct, 3)},
        "better_bad_case_usd": round(p.gain_usd),
        "cost_usd": round(p.cost_usd, 2),
        "pays_back_usd": round(p.payout_usd, 2),
        "upside_kept": round(p.upside_kept, 3),
        "steps": [
            {
                "rank": s.rank, "kind": s.kind, "title": s.title, "caption": s.caption, "market_id": s.market_id,
                "symbols": s.symbols, "better_bad_case_usd": round(s.gain_usd), "cost_usd": round(s.cost_usd, 2),
                "pays_usd": None if s.payout_usd is None else round(s.payout_usd, 2),
                "side": s.quote.side if s.quote else None, "venue": s.venue,
                "trade": s.trade.model_dump() if s.trade else None,
            }
            for s in p.steps
        ],
        "note": "Nothing trades without the user's signature; review a step in Sidereon to get an unsigned transaction.",
    }


async def list_autopilot_rules(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    rules = await container.autopilot.list_rules(session)
    return {"rules": [{"id": r.id, "enabled": r.enabled, "label": r.label, "does": r.action_label,
                       "now": r.status, "trigger": r.trigger.model_dump()} for r in rules]}


V3_TOOLS = [
    Tool(
        name="get_plan",
        description=("Sidereon's plan for the portfolio: up to 3 ranked steps (protection via prediction-market "
                     "outcome tokens, or a trim into USDC) with how much each improves the bad case (1-in-20 "
                     "outcome over the horizon), what it costs and what it pays back. Read-only."),
        input_schema={
            "type": "object",
            "properties": {
                "horizon_days": {"type": "integer", "description": "Horizon in days (1-365, default 90)."},
                "coverage": {"type": "number", "description": "Share of each event's swing to cover (0.05-1, "
                                                              "default 0.5)."},
            },
            "additionalProperties": False,
        },
        handler=get_plan,
    ),
    Tool(
        name="list_autopilot_rules",
        description=("The user's Autopilot rules (e.g. 'Recession odds > 40% -> prepare cover + notify', weekly "
                     "check-up) with their live reading. Autopilot only notifies and prepares quotes; it never trades."),
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=list_autopilot_rules,
    ),
]
V3_REGISTRY = {t.name: t for t in V3_TOOLS}
MCP_V3_TOOLS: list[types.Tool] = [
    types.Tool(
        name=t.name,
        title=t.name.replace("_", " ").capitalize(),
        description=t.description,
        input_schema=_mcp_schema(t.input_schema),
        annotations=types.ToolAnnotations(read_only_hint=t.read_only, open_world_hint=True),
    )
    for t in V3_TOOLS
]


async def _run_v3_tool(container: Any, session: str, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    tool = V3_REGISTRY[name]
    problem = validate_args(tool, args)
    if problem:
        return {"error": problem}, True
    try:
        return await tool.handler(container, session, args), False
    except (KeyError, ValueError, LookupError) as exc:
        return {"error": str(exc)}, True
    except Exception as exc:
        log.exception("tool %s failed", name)
        return {"error": f"{name} failed: {type(exc).__name__}"}, True
