"""MCP server (streamable HTTP, mounted at /mcp) exposing Sidereon to Claude, Cursor and other MCP clients.

Built on the low-level `mcp` 2.x Server so JSON schemas are served verbatim. Tools = the in-app chat analyst's
registry (app/ai/tools.py) plus MCP-only tools (plan, monitoring, Autopilot, Solana links and receipts); prompts =
ready-made workflows. Every tool accepts an optional `session_id`; without it, calls use a shared "demo" session that
auto-loads the demo portfolio.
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
from pydantic import ValidationError
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.ai.tools import REGISTRY, TOOLS, Tool, _resolve_market, dumps, run_tool, validate_args
from app.deps import get_container
from app.domain.models import AutopilotRuleInput, HedgeQuoteRequest
from app.services.actions import ActionError, ActionsService
from app.services.attest import ChainError
from app.services.monitor import monitor_service

log = logging.getLogger(__name__)

DEMO_SESSION = "demo"
VERSION = "0.2.0"

INSTRUCTIONS = (
    "Sidereon: a personal portfolio analyst powered by prediction markets. Tools return the user's holdings, the "
    "events (with Polymarket/Kalshi/World odds, venue and volume) that move the portfolio, what changed since "
    "yesterday, Monte Carlo what-if simulations, a ranked protection plan, hedge quotes and wallet-signable Solana "
    "protection links (Blinks), belief-vs-market analysis, Autopilot alerts and on-chain receipt verification. "
    "Nothing is ever traded by these tools: the user signs any transaction in their own wallet. Ask before creating "
    "or deleting Autopilot rules. Pass session_id to use a specific Sidereon session; otherwise a demo portfolio is "
    "used. Results are information, not financial advice."
)

EMPTY_HINT = ("This session has no holdings. Connect accounts in the Sidereon app (and pass its session_id), or "
              "omit session_id to use the demo portfolio.")

_SESSION_PROP = {
    "type": "string",
    "description": "Sidereon session id (X-Sidereon-Session). Omit to use the shared demo portfolio.",
}


def _mcp_schema(schema: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(schema)
    out.setdefault("properties", {})["session_id"] = _SESSION_PROP
    return out


# ------------------------------------------------------------------------------------------------ MCP-only tools
# Plan, monitoring, Autopilot, Solana links and receipts (the in-app chat keeps its own TOOLS list).


def _rule_out(r: Any) -> dict[str, Any]:
    return {"id": r.id, "enabled": r.enabled, "label": r.label, "does": r.action_label, "now": r.status,
            "source": r.source, "trigger": r.trigger.model_dump(mode="json")}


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
        "note": ("Nothing trades without the user's signature. For a protection step, get_protection_link returns "
                 "a Blink / Solana Pay link the user signs in their own wallet."),
    }


async def whats_changed(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    out = (await monitor_service(container).changes(session)).model_dump(mode="json")
    out["drivers"] = out.get("drivers", [])[:6]
    return out


async def get_brief(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    b = await container.brief.brief(session)
    return {"headline": b.headline, "bullets": b.bullets}


def _public_base(container: Any) -> str:
    configured = getattr(container.settings, "public_base_url", None)
    return (configured or "http://localhost:8000").rstrip("/")


async def get_protection_link(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    ref = str(args["market_id"]).strip()
    market = await _resolve_market(container, ref)
    if market is None:
        raise ValueError(f"no market matches {ref!r}; use search_markets first")
    side = args.get("side")
    if not side:  # the outcome that pays when the event hurts this portfolio
        side = (await container.hedge.quote(session, HedgeQuoteRequest(market_id=market.id))).side
    svc = ActionsService(container)
    base = _public_base(container)
    try:
        action = await svc.get(base, market.id, side)
        links = svc.share(base, market.id, side, args.get("amount_usd"))
    except ActionError as exc:
        raise ValueError(exc.message) from None
    out: dict[str, Any] = {
        "market_id": market.id, "question": market.question, "side": links.side, "amount_usd": links.amount_usd,
        "title": action.title, "description": action.description, "tradable_on_solana": not action.disabled,
    }
    if action.disabled:
        reason = action.error.message if action.error else "Not tradable on Solana right now."
        out["note"] = reason + " quote_hedge shows the off-chain venue and a Phoenix perp alternative."
        return out
    out.update(blink_url=links.blink_url, action_url=links.action_url, solana_pay_url=links.solana_pay_url,
               shareable=links.public)
    out["note"] = " ".join(filter(None, [
        "The user opens the link and signs in their own wallet (USDC on Jupiter Prediction).", links.note]))
    return out


async def list_autopilot_rules(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    rules = await container.autopilot.list_rules(session)
    return {"rules": [_rule_out(r) for r in rules]}


def _threshold(value: Any) -> float:
    x = float(value)
    x = x / 100.0 if x > 1.0 else x  # accept 40 or 0.4
    if not 0.0 <= x <= 1.0:
        raise ValueError("threshold_pct must be between 0 and 100")
    return x


def _int(args: dict[str, Any], key: str, default: int) -> int:
    v = args.get(key)
    return default if v is None else int(v)


async def create_autopilot_rule(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    kind = args["type"]
    trigger: dict[str, Any] = {"type": kind}
    if kind in ("odds_above", "odds_below", "odds_move"):
        ref = str(args.get("market_id") or "").strip()
        if not ref:
            raise ValueError(f"{kind} needs market_id (use search_markets to find one)")
        market = await _resolve_market(container, ref)
        if market is None:
            raise ValueError(f"no market matches {ref!r}; use search_markets first")
        trigger.update(market_id=market.id, market_title=market.question)
        if kind == "odds_move":
            if args.get("points") is None:
                raise ValueError("odds_move needs points (a move in percentage points, e.g. 10)")
            trigger.update(points=float(args["points"]), window_hours=_int(args, "window_hours", 24))
        else:
            if args.get("threshold_pct") is None:
                raise ValueError(f"{kind} needs threshold_pct (e.g. 40 for 40%)")
            trigger["threshold"] = _threshold(args["threshold_pct"])
    elif kind == "bad_case_below":
        if args.get("bad_case_usd") is None:
            raise ValueError("bad_case_below needs bad_case_usd (e.g. 20000 for a $20k bad-case loss)")
        trigger.update(usd=-abs(float(args["bad_case_usd"])), horizon_days=_int(args, "horizon_days", 90))
    else:  # schedule
        trigger.update(every=args.get("every") or "week", hour=_int(args, "hour", 8))
        if trigger["every"] == "week":
            trigger["weekday"] = _int(args, "weekday", 1)
    actions = ["notify", "prepare_protection"] if args.get("prepare_protection") else ["notify"]
    try:
        req = AutopilotRuleInput.model_validate({"trigger": trigger, "actions": actions})
    except ValidationError as exc:
        first = exc.errors()[0]
        field = str(first["loc"][-1]) if first.get("loc") else "rule"
        raise ValueError(f"invalid rule ({field}): {first['msg']}") from None
    rule = await container.autopilot.create_rule(session, req)
    return {"created": _rule_out(rule),
            "note": "Autopilot only notifies and prepares quotes; it never trades. Remove it with delete_autopilot_rule."}


async def delete_autopilot_rule(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    rule_id = str(args["rule_id"]).strip()
    await container.autopilot.delete_rule(session, rule_id)
    return {"deleted": rule_id}


async def get_notifications(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    limit = max(1, min(int(args.get("limit") or 10), 50))
    unread_only = bool(args.get("unread_only"))
    items = await container.autopilot.notifications(session, 50 if unread_only else limit)
    if unread_only:
        items = [n for n in items if not n.read]
    return {"notifications": [
        {"id": n.id, "kind": n.kind, "title": n.title, "caption": n.caption, "read": n.read,
         "created_at": n.created_at.isoformat(), "rule_id": n.rule_id,
         "market_id": n.action.market_id if n.action else None}
        for n in items[:limit]
    ]}


async def verify_receipt(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    signature = str(args["signature"]).strip()
    cluster = args.get("cluster") or "devnet"
    try:
        v = await container.attest.verify(signature, cluster)
        if v.status == "not_found" and not args.get("cluster"):  # no network given: try the other one once
            alt = await container.attest.verify(signature, "mainnet-beta" if cluster == "devnet" else "devnet")
            v = alt if alt.status != "not_found" else v
    except ChainError as exc:
        raise ValueError(f"Solana RPC failed: {exc}") from None
    return v.model_dump(mode="json", exclude_none=True)


_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


async def get_exit_liquidity(container: Any, session: str, args: dict[str, Any]) -> dict[str, Any]:
    from app.services.liquidity import LiquidityService

    res = await LiquidityService(container).for_session(session)
    return res.model_dump(mode="json", exclude_none=True)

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
        name="whats_changed",
        description=("What changed since yesterday and why: today's vs yesterday's 90-day forecast, the change "
                     "split into odds / price / volatility moves, the top drivers, a one-line headline and a tier "
                     "(act / watch / quiet). A good first call for a daily check-in."),
        input_schema=_NO_ARGS,
        handler=whats_changed,
    ),
    Tool(
        name="get_brief",
        description="A short written brief of the portfolio's event risks today: a headline and a few bullets.",
        input_schema=_NO_ARGS,
        handler=get_brief,
    ),
    Tool(
        name="get_protection_link",
        description=("A wallet-signable Solana link (Blink, Action URL and Solana Pay payload) to buy protection on "
                     "one event through Jupiter Prediction. It only builds a link: the user reviews and signs in their "
                     "own wallet. Without side, it picks the outcome that pays when the event hurts the portfolio. "
                     "tradable_on_solana=false means the market is not open on Jupiter (use quote_hedge instead)."),
        input_schema={
            "type": "object",
            "properties": {
                "market_id": {"type": "string", "description": "Market id (from get_event_risks / search_markets) "
                                                               "or a search phrase."},
                "side": {"type": "string", "enum": ["yes", "no"], "description": "Outcome to buy (default: auto)."},
                "amount_usd": {"type": "number", "description": "Prefilled amount in USD (default 25)."},
            },
            "required": ["market_id"],
            "additionalProperties": False,
        },
        handler=get_protection_link,
    ),
    Tool(
        name="list_autopilot_rules",
        description=("The user's Autopilot rules (e.g. 'Recession odds > 40% -> prepare cover + notify', weekly "
                     "check-up) with their live reading. Autopilot only notifies and prepares quotes; it never trades."),
        input_schema=_NO_ARGS,
        handler=list_autopilot_rules,
    ),
    Tool(
        name="create_autopilot_rule",
        description=("Create an Autopilot alert. Types: odds_above / odds_below (market_id + threshold_pct), "
                     "odds_move (market_id + points, optional window_hours), bad_case_below (bad_case_usd: alert when "
                     "the 1-in-20 loss over horizon_days gets bigger than this), schedule (every day / week at hour "
                     "UTC; weekday 0=Sun). prepare_protection=true also prepares a protection quote when it fires. "
                     "Never trades. Confirm with the user before creating."),
        input_schema={
            "type": "object",
            "properties": {
                "type": {"type": "string",
                         "enum": ["odds_above", "odds_below", "odds_move", "bad_case_below", "schedule"]},
                "market_id": {"type": "string", "description": "odds_*: market id or search phrase."},
                "threshold_pct": {"type": "number", "description": "odds_above / odds_below: level in %, e.g. 40."},
                "points": {"type": "number", "description": "odds_move: move size in percentage points."},
                "window_hours": {"type": "integer", "description": "odds_move: window in hours (1-720, default 24)."},
                "bad_case_usd": {"type": "number", "description": "bad_case_below: loss in USD, e.g. 20000."},
                "horizon_days": {"type": "integer", "description": "bad_case_below: horizon (1-365, default 90)."},
                "every": {"type": "string", "enum": ["day", "week"], "description": "schedule: cadence."},
                "weekday": {"type": "integer", "description": "schedule, weekly: 0=Sun .. 6=Sat (default 1)."},
                "hour": {"type": "integer", "description": "schedule: hour in UTC, 0-23 (default 8)."},
                "prepare_protection": {"type": "boolean", "description": "Also prepare a protection quote."},
            },
            "required": ["type"],
            "additionalProperties": False,
        },
        handler=create_autopilot_rule,
        read_only=False,
    ),
    Tool(
        name="delete_autopilot_rule",
        description="Delete one Autopilot rule by id (from list_autopilot_rules). Confirm with the user first.",
        input_schema={
            "type": "object",
            "properties": {"rule_id": {"type": "string"}},
            "required": ["rule_id"],
            "additionalProperties": False,
        },
        handler=delete_autopilot_rule,
        read_only=False,
    ),
    Tool(
        name="get_notifications",
        description=("Autopilot notifications, newest first (alerts that fired, check-ups, prepared protection). "
                     "Runs the rules first if they have not run in the last 10 minutes."),
        input_schema={
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Max items (1-50, default 10)."},
                "unread_only": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        handler=get_notifications,
    ),
    Tool(
        name="get_exit_liquidity",
        description=("Exit liquidity of every position held in a Solana wallet, from CoinGecko on-chain pool data: "
                     "pool liquidity, 24h volume, the estimated price impact of selling the whole position, days to "
                     "exit at 10% of daily volume, the largest sale under 1% impact, and each xStock's premium or "
                     "discount to its underlying share. Read-only. Data by CoinGecko API."),
        input_schema=_NO_ARGS,
        handler=get_exit_liquidity,
    ),
    Tool(
        name="verify_receipt",
        description=("Verify a Sidereon on-chain receipt: fetch the Solana transaction by signature, read its memo and "
                     "check it against the recorded portfolio snapshot. Returns status (match / mismatch / unknown / "
                     "not_a_receipt / not_found), signer, block time, the checks and an explorer link."),
        input_schema={
            "type": "object",
            "properties": {
                "signature": {"type": "string", "description": "Solana transaction signature."},
                "cluster": {"type": "string", "enum": ["devnet", "mainnet-beta"],
                            "description": "Network (default: devnet, then mainnet-beta)."},
            },
            "required": ["signature"],
            "additionalProperties": False,
        },
        handler=verify_receipt,
    ),
]
V3_REGISTRY = {t.name: t for t in V3_TOOLS}

# tools that only touch Sidereon's own state (no live venue or chain data)
_CLOSED_WORLD = {"list_autopilot_rules", "create_autopilot_rule", "delete_autopilot_rule", "get_notifications"}


def _to_mcp(t: Tool) -> types.Tool:
    deletes = t.name.startswith("delete_")
    return types.Tool(
        name=t.name,
        title=t.name.replace("_", " ").capitalize(),
        description=t.description,
        input_schema=_mcp_schema(t.input_schema),
        annotations=types.ToolAnnotations(
            read_only_hint=t.read_only,
            destructive_hint=None if t.read_only else deletes,
            idempotent_hint=None if t.read_only else deletes,
            open_world_hint=t.name not in _CLOSED_WORLD,
        ),
    )


MCP_TOOLS: list[types.Tool] = [_to_mcp(t) for t in TOOLS] + [_to_mcp(t) for t in V3_TOOLS]


async def _run_v3_tool(container: Any, session: str, name: str, args: dict[str, Any]) -> tuple[Any, bool]:
    tool = V3_REGISTRY[name]
    problem = validate_args(tool, args)
    if problem:
        return {"error": problem}, True
    try:
        return await tool.handler(container, session, args), False
    except (KeyError, ValueError, LookupError) as exc:
        return {"error": str(exc).strip("'\"")}, True
    except Exception as exc:
        log.exception("tool %s failed", name)
        return {"error": f"{name} failed: {type(exc).__name__}"}, True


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
        result, is_error = await _run_v3_tool(container, session, name, args)
    else:
        result, is_error = await run_tool(container, session, name, args)
    if not is_error and isinstance(result, dict) and result.get("empty"):
        result = {**result, "hint": EMPTY_HINT}
    return result, is_error


# ------------------------------------------------------------------------------------------------ prompts
# Ready-made workflows; MCP clients show them as slash commands or in a prompt picker.

PROMPTS: dict[str, tuple[types.Prompt, str]] = {
    "risk_checkup": (
        types.Prompt(name="risk_checkup", title="Portfolio risk check-up",
                     description="What could move my portfolio most, what changed, and what Sidereon would do."),
        ("Use the Sidereon tools to give me a short risk check-up of my portfolio: start with whats_changed, then "
        "get_event_risks for the top 3 events (odds, venue, what each would do to me in dollars), then get_plan. "
        "End with one recommended next step. Plain language, amounts in dollars."),
    ),
    "what_if": (
        types.Prompt(name="what_if", title="What if...",
                     description="Re-run the portfolio simulation with your own odds for an event.",
                     arguments=[types.PromptArgument(name="event", description="e.g. 'US recession in 2027'",
                                                     required=True),
                                types.PromptArgument(name="probability", description="Your odds, e.g. 60%",
                                                     required=True)]),
        ("Use Sidereon: find the market for \"{event}\" with search_markets, then run simulate_portfolio with "
        "prob_overrides setting it to {probability}. Compare the bad case (VaR / CVaR) and the chance of losing 10% "
        "with the baseline, and say which holdings drive the difference."),
    ),
    "test_my_view": (
        types.Prompt(name="test_my_view", title="Test my view",
                     description="Compare what you believe with what the markets price, and what it means for you.",
                     arguments=[types.PromptArgument(name="belief", description="e.g. 'The Fed cuts in March'",
                                                     required=True)]),
        ("Use Sidereon's analyze_belief on: \"{belief}\". Tell me how far my view is from the market odds, which of "
        "my holdings it affects, and whether acting on it is worth it (EV and the capped stake). Say so plainly if "
        "the gap is small or the market is thin."),
    ),
    "protect_me": (
        types.Prompt(name="protect_me", title="Protect me from my biggest risk",
                     description="Find the event that hurts the portfolio most and prepare a signable protection."),
        ("Use Sidereon: call get_event_risks, pick the event whose bad outcome costs me the most, quote_hedge it, "
        "and if it is tradable on Solana call get_protection_link. Show the cost, what it pays, how much of the "
        "swing it covers, and the link. Nothing is executed: I sign it myself."),
    ),
}


def render_prompt(name: str, arguments: dict[str, Any] | None) -> types.GetPromptResult:
    if name not in PROMPTS:
        raise ValueError(f"unknown prompt {name!r}")
    prompt, template = PROMPTS[name]
    declared = prompt.arguments or []
    values = {a.name: str((arguments or {}).get(a.name) or "").strip() for a in declared}
    missing = [a.name for a in declared if a.required and not values[a.name]]
    if missing:
        raise ValueError(f"missing prompt argument(s): {', '.join(missing)}")
    return types.GetPromptResult(
        description=prompt.description,
        messages=[types.PromptMessage(role="user",
                                      content=types.TextContent(type="text", text=template.format(**values)))],
    )


# ------------------------------------------------------------------------------------------------ server


async def _list_tools(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
    return types.ListToolsResult(tools=MCP_TOOLS)


async def _call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    result, is_error = await call_tool(params.name, params.arguments)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=dumps(result))],
        structured_content=result if isinstance(result, dict) else None,
        is_error=is_error,
    )


async def _list_prompts(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListPromptsResult:
    return types.ListPromptsResult(prompts=[p for p, _ in PROMPTS.values()])


async def _get_prompt(ctx: Any, params: types.GetPromptRequestParams) -> types.GetPromptResult:
    return render_prompt(params.name, params.arguments)


server: Server[Any] = Server(
    "sidereon",
    version=VERSION,
    title="Sidereon",
    instructions=INSTRUCTIONS,
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
    on_list_prompts=_list_prompts,
    on_get_prompt=_get_prompt,
)

_manager: StreamableHTTPSessionManager | None = None


def _new_manager() -> StreamableHTTPSessionManager:
    return StreamableHTTPSessionManager(
        app=server,
        json_response=True,
        stateless=True,
        security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


class _MCPApp:
    """ASGI entry point; forwards to whichever session manager the current app lifespan started."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        if _manager is None:
            await JSONResponse({"error": "MCP server not started"}, status_code=503)(scope, receive, send)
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
