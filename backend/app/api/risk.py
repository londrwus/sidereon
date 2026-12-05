from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query

from app.deps import Container, get_container, get_session
from app.domain.models import (
    AllocationSuggestion,
    EventRisk,
    Simulation,
    SimulationRequest,
)

router = APIRouter(tags=["risk"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/risk/events", response_model=list[EventRisk])
async def risk_events(session: SessionDep, c: ContainerDep, limit: Annotated[int, Query(ge=1, le=30)] = 12):
    return await c.risk.event_risks(session, limit)


@router.get("/holdings/{symbol}/events", response_model=list[EventRisk])
async def holding_events(symbol: str, session: SessionDep, c: ContainerDep):
    return await c.risk.holding_events(session, symbol)


@router.post("/risk/simulate", response_model=Simulation)
async def simulate(session: SessionDep, c: ContainerDep, req: Annotated[SimulationRequest | None, Body()] = None):
    return await c.risk.simulate(session, req or SimulationRequest())


@router.get("/risk/allocation", response_model=list[AllocationSuggestion])
async def allocation(session: SessionDep, c: ContainerDep):
    return await c.risk.allocation(session)
