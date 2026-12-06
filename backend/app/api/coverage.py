from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.deps import Container, get_container, get_session
from app.services.coverage import CoverageResponse, CoverageServiceImpl

router = APIRouter(prefix="/coverage", tags=["coverage"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("", response_model=CoverageResponse)
async def coverage(session: SessionDep, c: ContainerDep, wallet: str | None = Query(None, max_length=64),
                   fresh: bool = False) -> CoverageResponse:
    """What the user's on-chain positions (Jupiter Prediction tokens, Phoenix perps) protect against."""
    return await CoverageServiceImpl(c).coverage(session, wallet, fresh)
