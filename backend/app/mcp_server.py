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
    "events (with Polymarket/Kalshi odds, venue and volume) that move the portfolio, Monte Carlo what-if simulations, "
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
    if name not in REGISTRY:
        return {"error": f"unknown tool {name!r}"}, True
    container = get_container()
    await _ensure_demo(container, session)
    return await run_tool(container, session, name, args)


async def _list_tools(
    ctx: Any, params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=MCP_TOOLS)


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
