from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.deps import Container, get_container, get_session
from app.domain.models import PlanResponse

router = APIRouter(tags=["plan"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/plan", response_model=PlanResponse)
async def plan(session: SessionDep, c: ContainerDep,
               horizon_days: Annotated[int, Query(ge=1, le=365)] = 90,
               coverage: Annotated[float | None, Query(ge=0.05, le=1.0)] = None) -> PlanResponse:
    """Sidereon's plan: up to 2 protection steps + 1 rebalance, ranked by certainty-equivalent gain, each with bad
    case now -> after on the same simulated paths, and all steps together; an empty plan means nothing is worth doing.
    Hedge sizes are automatic and cost-aware; `coverage` (optional, kept for older clients) fixes them instead.
    Templated copy, no LLM; cached 5 minutes per portfolio + horizon + coverage."""
    return await c.plan.plan(session, horizon_days, coverage)
