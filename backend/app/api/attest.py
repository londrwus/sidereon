from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel

from app.deps import Container, get_container, get_session
from app.domain.models import Attestation

router = APIRouter(tags=["attest"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


class AttestRequest(BaseModel):
    wallet: str | None = None


@router.post("/attest", response_model=Attestation)
async def attest(session: SessionDep, c: ContainerDep, req: Annotated[AttestRequest | None, Body()] = None):
    return await c.attest.attest(session, (req or AttestRequest()).wallet)
