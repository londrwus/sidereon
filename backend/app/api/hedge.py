from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.deps import Container, get_container, get_session
from app.domain.models import HedgeQuote, HedgeQuoteRequest, HedgeTx, HedgeTxRequest

router = APIRouter(prefix="/hedge", tags=["hedge"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.post("/quote", response_model=HedgeQuote)
async def quote(req: HedgeQuoteRequest, session: SessionDep, c: ContainerDep) -> HedgeQuote:
    try:
        return await c.hedge.quote(session, req)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc) or "not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/transaction", response_model=HedgeTx)
async def transaction(req: HedgeTxRequest, session: SessionDep, c: ContainerDep) -> HedgeTx:
    try:
        return await c.hedge.build_transaction(session, req)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc) or "not found") from exc
