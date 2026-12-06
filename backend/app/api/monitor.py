from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.deps import Container, get_container, get_session
from app.domain.models import MonitorChanges
from app.services.monitor import monitor_service

router = APIRouter(tags=["monitor"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/monitor/changes", response_model=MonitorChanges)
async def changes(session: SessionDep, c: ContainerDep) -> MonitorChanges:
    """What changed since yesterday, and why: today's and yesterday's 90-day forecast, the change attributed to odds,
    price and vol moves (common random numbers), one calm headline and a tier (act / watch / quiet). Cached 10 min."""
    return await monitor_service(c).changes(session)
