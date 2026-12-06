"""Solana JSON-RPC relay for the browser: public RPC nodes reject browser origins (403), and the Helius key must stay
server-side. Only the read/send methods the app uses are forwarded."""
from __future__ import annotations

from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings

router = APIRouter(prefix="/rpc", tags=["rpc"])

ALLOWED = frozenset({
    "getAccountInfo", "getBalance", "getBlockHeight", "getFeeForMessage", "getLatestBlockhash",
    "getMinimumBalanceForRentExemption", "getMultipleAccounts", "getParsedAccountInfo", "getRecentPrioritizationFees",
    "getSignatureStatuses", "getSlot", "getTokenAccountBalance", "getTokenAccountsByOwner", "getTransaction",
    "isBlockhashValid", "sendTransaction", "simulateTransaction",
})
MAX_BATCH = 20
_client: httpx.AsyncClient | None = None


def upstream(settings: Settings, cluster: str) -> str:
    key = settings.helius_api_key
    if cluster == "devnet":
        return f"https://devnet.helius-rpc.com/?api-key={key}" if key else "https://api.devnet.solana.com"
    return f"https://mainnet.helius-rpc.com/?api-key={key}" if key else settings.solana_rpc_url


def _error(rid: Any, msg: str, code: int = -32601) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": msg}}


@router.post("")
async def relay(request: Request, settings: Annotated[Settings, Depends(get_settings)],
                cluster: Literal["mainnet-beta", "devnet"] = Query("mainnet-beta")) -> JSONResponse:
    global _client
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse(_error(None, "invalid JSON", -32700), status_code=400)
    calls = body if isinstance(body, list) else [body]
    if not calls or len(calls) > MAX_BATCH or not all(isinstance(c, dict) for c in calls):
        return JSONResponse(_error(None, "invalid request", -32600), status_code=400)
    allowed = ALLOWED | {"requestAirdrop"} if cluster == "devnet" else ALLOWED
    blocked = [c for c in calls if c.get("method") not in allowed]
    if blocked:
        out = [_error(c.get("id"), f"method not allowed: {c.get('method')}") for c in blocked]
        return JSONResponse(out if isinstance(body, list) else out[0], status_code=403)
    _client = _client or httpx.AsyncClient(timeout=20.0)
    try:
        r = await _client.post(upstream(settings, cluster), json=body)
    except httpx.HTTPError:
        return JSONResponse(_error(None, "Solana RPC unreachable", -32000), status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)
