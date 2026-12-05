from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.deps import Container, get_container, get_session
from app.domain.models import BeliefRequest, BeliefResult

router = APIRouter(prefix="/ask", tags=["ask"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.post("/belief", response_model=BeliefResult)
async def belief(req: BeliefRequest, session: SessionDep, c: ContainerDep) -> BeliefResult:
    if not req.text or not req.text.strip():
        raise HTTPException(status_code=400, detail="text is required")
    if len(req.text) > 1000:
        raise HTTPException(status_code=400, detail="text is too long (max 1000 characters)")
    return await c.belief.analyze(session, req)
