from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.deps import Container, get_container, get_session
from app.domain.models import ForYou, HedgeTx, PortfolioProfile, StakeRequest

router = APIRouter(tags=["foryou"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/profile", response_model=PortfolioProfile)
async def profile(session: SessionDep, c: ContainerDep) -> PortfolioProfile:
    """Size tier, mix, risk style (gamma from portfolio size) and what the app leads with. No settings."""
    return await c.foryou.profile(session)


@router.get("/foryou", response_model=ForYou)
async def foryou(session: SessionDep, c: ContainerDep) -> ForYou:
    """The portfolio's own lens: profile, upside ideas (with small boosts for growth/balanced portfolios), a read on
    prediction positions and idle SOL. Cached 5 minutes per portfolio."""
    return await c.foryou.foryou(session)


@router.post("/foryou/stake", response_model=HedgeTx)
async def stake(req: StakeRequest, session: SessionDep, c: ContainerDep) -> HedgeTx:
    """Unsigned Jupiter swap SOL -> JupSOL (liquid staking) for an idle SOL holding; signed in the user's wallet."""
    return await c.foryou.stake_tx(session, req)
