"""Solana Actions / Blinks + Solana Pay transaction requests (app/services/actions.py).

`router` is mounted under /api; `root_router` serves /actions.json at the site root; `install` adds the open CORS the
Actions spec requires on these paths only (the app's own CORS stays restricted).
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.deps import Container, get_container
from app.services.actions import (
    ACTION_VERSION,
    MAINNET_CAIP2,
    ActionError,
    ActionGetResponse,
    ActionPostResponse,
    ActionsService,
    ShareLinks,
)

router = APIRouter(prefix="/actions", tags=["actions"])
root_router = APIRouter(tags=["actions"])
ContainerDep = Annotated[Container, Depends(get_container)]

ACTION_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
    "Access-Control-Allow-Headers": ("Content-Type, Authorization, Content-Encoding, Accept-Encoding, "
                                     "X-Accept-Action-Version, X-Accept-Blockchain-Ids"),
    "Access-Control-Expose-Headers": "X-Action-Version, X-Blockchain-Ids",
    "X-Action-Version": ACTION_VERSION,
    "X-Blockchain-Ids": MAINNET_CAIP2,
}
ACTION_PATHS = ("/actions.json", "/api/actions/")


def base_url(request: Request, c: Container) -> str:
    configured = getattr(c.settings, "public_base_url", None)
    if configured:
        return configured.rstrip("/")
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def _error(exc: ActionError) -> JSONResponse:
    return JSONResponse({"message": exc.message}, status_code=exc.status)


@root_router.get("/actions.json", include_in_schema=False)
async def actions_json() -> dict:
    return {"rules": [{"pathPattern": "/protect/*", "apiPath": "/api/actions/protect/*"},
                      {"pathPattern": "/api/actions/**", "apiPath": "/api/actions/**"}]}


@router.get("/protect/{market_id}", response_model=ActionGetResponse, response_model_exclude_none=True)
async def protect_get(market_id: str, request: Request, c: ContainerDep, side: str | None = None):
    try:
        return await ActionsService(c).get(base_url(request, c), market_id, side)
    except ActionError as exc:
        return _error(exc)


@router.post("/protect/{market_id}", response_model=ActionPostResponse)
async def protect_post(market_id: str, request: Request, c: ContainerDep, side: str | None = None,
                       amount: str | None = None):
    try:
        body: Any = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    account = body.get("account") if isinstance(body, dict) else None
    try:
        return await ActionsService(c).post(market_id, side, amount, account)
    except ActionError as exc:
        return _error(exc)


@router.get("/share/{market_id}", response_model=ShareLinks)
async def share(market_id: str, request: Request, c: ContainerDep, side: str | None = None,
                amount: str | None = None):
    try:
        return ActionsService(c).share(base_url(request, c), market_id, side, amount)
    except ActionError as exc:
        return _error(exc)


class ActionsCors:
    """Answers preflights and stamps the Actions headers on /actions.json and /api/actions/* before the app's
    restricted CORS middleware sees them."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not path.startswith(ACTION_PATHS) or path.startswith("/api/actions/share/"):
            await self.app(scope, receive, send)
            return
        if scope["method"] == "OPTIONS":
            await Response(status_code=204, headers=ACTION_HEADERS)(scope, receive, send)
            return

        async def stamped(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if not k.lower().startswith(b"access-control-")]
                headers += [(k.lower().encode(), v.encode()) for k, v in ACTION_HEADERS.items()]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, stamped)


def install(app: Any) -> None:
    app.include_router(root_router)
    app.add_middleware(ActionsCors)
