from __future__ import annotations

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query

from app.deps import Container, get_container, get_session
from app.services.notify_solflare import (
    SolflareOptIn,
    SolflareStatus,
    SolflareTestResult,
    solflare_notifier,
    valid_key,
)

router = APIRouter(tags=["solflare"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]
KeyQuery = Annotated[str, Query(min_length=32, max_length=44)]


def _key(public_key: str) -> str:
    pk = public_key.strip()
    if not valid_key(pk):
        raise HTTPException(status_code=400, detail="not a Solana public key")
    return pk


@router.get("/solflare/status", response_model=SolflareStatus)
async def status(public_key: KeyQuery, session: SessionDep, c: ContainerDep) -> SolflareStatus:
    """Whether this wallet is subscribed to Sidereon in Solflare (Solflare's check endpoint, cached 2 min), whether this
    session sends its act-tier alerts to it, and the message to sign to opt in."""
    return await solflare_notifier(c).status(session, _key(public_key))


@router.post("/solflare/alerts", response_model=SolflareStatus)
async def opt_in(req: SolflareOptIn, session: SessionDep, c: ContainerDep) -> SolflareStatus:
    """Opt a wallet in with a signed message (proves the session owns the key)."""
    n = solflare_notifier(c)
    try:
        n.opt_in(session, req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await n.status(session, req.public_key.strip())


@router.delete("/solflare/alerts", response_model=SolflareStatus)
async def opt_out(public_key: KeyQuery, session: SessionDep, c: ContainerDep) -> SolflareStatus:
    n = solflare_notifier(c)
    pk = _key(public_key)
    n.opt_out(session, pk)
    return await n.status(session, pk)


@router.post("/solflare/test", response_model=SolflareTestResult)
async def test_alert(public_key: KeyQuery, session: SessionDep, c: ContainerDep) -> SolflareTestResult:
    """One sample alert to an opted-in wallet (counts toward its rate limit)."""
    return await solflare_notifier(c).test(session, _key(public_key))


def install(app: FastAPI) -> None:
    """Start the alert watcher with the app (wraps the existing lifespan; nothing runs without SOLFLARE_NOTIFY_KEY)."""
    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(a):
        async with inner(a) as state:
            task = None
            with contextlib.suppress(Exception):
                task = solflare_notifier(get_container()).ensure_watcher()
            try:
                yield state
            finally:
                if task is not None:
                    task.cancel()

    app.router.lifespan_context = lifespan
