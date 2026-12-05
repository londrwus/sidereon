from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

import orjson
from fastapi import APIRouter, Depends
from sse_starlette import EventSourceResponse

from app.ai.agent import ChatAgent
from app.deps import get_container, get_session
from app.domain.models import Brief, ChatRequest

log = logging.getLogger(__name__)

router = APIRouter(tags=["ai"])


@router.post("/chat")
async def chat(
    req: ChatRequest, session: str = Depends(get_session)
) -> EventSourceResponse:
    agent = ChatAgent(get_container())

    async def events() -> AsyncIterator[dict[str, Any]]:
        try:
            async for ev in agent.stream(session, req.messages):
                yield {"data": orjson.dumps(ev, default=str).decode()}
        except Exception:
            log.exception("chat stream failed")
            yield {
                "data": orjson.dumps(
                    {"type": "error", "message": "Chat failed."}
                ).decode()
            }
            yield {"data": orjson.dumps({"type": "done"}).decode()}

    return EventSourceResponse(
        events(),
        ping=15,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/brief", response_model=Brief)
async def brief(session: str = Depends(get_session)) -> Brief:
    return await get_container().brief.brief(session)
