from __future__ import annotations

import contextlib
import json
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Response

from app.deps import Container, get_container, get_session
from app.services.notify_chat import Channel, ChatStatus, ChatTestResult, LinkCode, chat_notifier

log = logging.getLogger(__name__)
router = APIRouter(tags=["notify"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]
ChannelQuery = Annotated[Channel, Query()]


@router.get("/notify/status", response_model=ChatStatus)
async def status(session: SessionDep, c: ContainerDep) -> ChatStatus:
    """Which chat apps this session's autopilot alerts go to (Telegram / WhatsApp), and whether the server has each."""
    return chat_notifier(c).status(session)


@router.post("/notify/link", response_model=LinkCode)
async def link(channel: ChannelQuery, session: SessionDep, c: ContainerDep) -> LinkCode:
    """A one-time code (15 min) and the deep link that opens the chat with it; sending it links the chat."""
    n = chat_notifier(c)
    if not n.configured(channel):
        raise HTTPException(status_code=503, detail=f"{channel.title()} alerts are not set up on this server yet.")
    return n.link_code(session, channel)


@router.delete("/notify/link", response_model=ChatStatus)
async def unlink(channel: ChannelQuery, session: SessionDep, c: ContainerDep) -> ChatStatus:
    n = chat_notifier(c)
    n.unlink(session, channel)
    return n.status(session)


@router.post("/notify/test", response_model=ChatTestResult)
async def test(channel: ChannelQuery, session: SessionDep, c: ContainerDep) -> ChatTestResult:
    """One sample message to the linked chat (counts toward its daily limit)."""
    return await chat_notifier(c).test(session, channel)


@router.post("/notify/telegram/webhook", include_in_schema=False)
async def telegram_webhook(request: Request, tasks: BackgroundTasks, c: ContainerDep,
                           secret: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
                           ) -> dict:
    n = chat_notifier(c)
    if not n.configured("telegram") or secret != n.tg_secret:
        raise HTTPException(status_code=403)
    with contextlib.suppress(ValueError):
        tasks.add_task(n.telegram_update, await request.json())
    return {"ok": True}


@router.get("/notify/whatsapp/webhook", include_in_schema=False)
async def whatsapp_verify(c: ContainerDep, mode: Annotated[str | None, Query(alias="hub.mode")] = None,
                          token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
                          challenge: Annotated[str | None, Query(alias="hub.challenge")] = None) -> Response:
    """Meta's webhook verification handshake."""
    want = chat_notifier(c)._setting("whatsapp_verify_token")
    if mode == "subscribe" and want and token == want:
        return Response(content=challenge or "", media_type="text/plain")
    raise HTTPException(status_code=403)


@router.post("/notify/whatsapp/webhook", include_in_schema=False)
async def whatsapp_webhook(request: Request, tasks: BackgroundTasks, c: ContainerDep,
                           signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None) -> dict:
    n = chat_notifier(c)
    body = await request.body()
    if not n.configured("whatsapp") or not n.wa_signature_ok(body, signature):
        raise HTTPException(status_code=403)
    try:
        payload = json.loads(body)
    except ValueError:
        return {"ok": True}
    tasks.add_task(n.whatsapp_payload, payload)
    return {"ok": True}


def install(app: FastAPI) -> None:
    """Start Telegram polling / webhook setup and the chat watcher with the app (nothing runs without credentials)."""
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a):
        async with inner(a) as state:
            n = None
            try:
                n = chat_notifier(get_container())
                n.start()
            except Exception:
                log.warning("chat alerts not started", exc_info=True)
            try:
                yield state
            finally:
                if n is not None:
                    n.stop()

    app.router.lifespan_context = lifespan
