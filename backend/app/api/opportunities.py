from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.deps import Container, get_container, get_session
from app.domain.yield_models import YieldIdeas
from app.services.opportunities import Opportunities, OpportunitiesService
from app.services.yield_ideas import YieldIdeasService

router = APIRouter(tags=["opportunities"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/opportunities", response_model=Opportunities)
async def opportunities(session: SessionDep, c: ContainerDep) -> Opportunities:
    """The gain side in one ranked list: mispriced price-threshold markets, locked baskets, funding carry, idle yield
    and near-certain markets, sized to the portfolio. Informational; the user signs every trade. Cached 5 minutes."""
    return await OpportunitiesService(c).opportunities(session)


@router.get("/yield", response_model=YieldIdeas)
async def yield_ideas(session: SessionDep, c: ContainerDep) -> YieldIdeas:
    """Funding carry, idle-money yield and near-certain markets for the session's holdings. Cached 5 minutes."""
    return await YieldIdeasService(c).ideas(session)
