from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query

from app.deps import Container, get_container, get_session
from app.domain.models import (
    AllocationSuggestion,
    BestMix,
    EventRisk,
    Simulation,
    SimulationRequest,
)
from app.domain.risk_model import RiskModel

router = APIRouter(tags=["risk"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/risk/events", response_model=list[EventRisk])
async def risk_events(session: SessionDep, c: ContainerDep, limit: Annotated[int, Query(ge=1, le=30)] = 12):
    return await c.risk.event_risks(session, limit)


@router.get("/risk/event", response_model=EventRisk | None)
async def risk_event(session: SessionDep, c: ContainerDep, market_id: Annotated[str, Query(min_length=3, max_length=200)]):
    """What any market (shortlisted or not) does to this portfolio: Protect's "find any market". null when it moves
    none of the holdings."""
    return await c.risk.event_risk(session, market_id)


@router.get("/holdings/{symbol}/events", response_model=list[EventRisk])
async def holding_events(symbol: str, session: SessionDep, c: ContainerDep):
    return await c.risk.holding_events(session, symbol)


@router.post("/risk/simulate", response_model=Simulation)
async def simulate(session: SessionDep, c: ContainerDep, req: Annotated[SimulationRequest | None, Body()] = None):
    return await c.risk.simulate(session, req or SimulationRequest())


@router.get("/risk/allocation", response_model=list[AllocationSuggestion])
async def allocation(session: SessionDep, c: ContainerDep):
    return await c.risk.allocation(session)


@router.get("/risk/best-mix", response_model=BestMix)
async def best_mix(session: SessionDep, c: ContainerDep):
    """The weights of the ordinary long holdings that give this investor's size the best risk-adjusted year (CRRA
    certainty equivalent at quant.risk_gamma), as a short list of trades with before/after at one year. Perps,
    prediction shares and dust stay fixed. Informational: nothing trades."""
    from app.services.best_mix import best_mix as compute

    return await compute(c.risk, session)


@router.get("/risk/model", response_model=RiskModel)
async def risk_model(session: SessionDep, c: ContainerDep,
                     horizon_days: Annotated[int, Query(ge=1, le=1825)] = 90,
                     market_ids: Annotated[str | None, Query(max_length=2000)] = None) -> dict:
    """Simulation inputs for the in-browser WebAssembly engine (frontend/src/wasm/sidereon_engine): `inputs` runs
    as-is (`simulate(model.inputs)` = POST /risk/simulate for this horizon, no overrides or hedges);
    `simulateModel(model, {horizon_days, prob_overrides})` re-derives the inputs for what-ifs locally. Never waits
    for the LLM (rules-first on a cold analysis). `market_ids` (comma separated, up to 6): markets outside the top
    simulated events to model as extra events, so what-ifs on them move the distribution (a market page's slider)."""
    ids = [m.strip() for m in (market_ids or "").split(",") if m.strip()]
    return await c.risk.model(session, horizon_days, fast=True, market_ids=ids)
