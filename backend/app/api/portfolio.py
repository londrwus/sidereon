from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.deps import Container, get_container, get_session
from app.domain.models import Portfolio, PortfolioPoint

router = APIRouter(tags=["portfolio"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/portfolio", response_model=Portfolio)
async def get_portfolio(session: SessionDep, c: ContainerDep) -> Portfolio:
    return await c.portfolio.get_portfolio(session)


@router.get("/portfolio/history", response_model=list[PortfolioPoint])
async def portfolio_history(
    session: SessionDep,
    c: ContainerDep,
    range_: Annotated[str, Query(alias="range", pattern="^(1D|1W|1M|1Y)$")] = "1M",
) -> list[PortfolioPoint]:
    return await c.portfolio_history.history(session, range_)


@router.post("/portfolio/demo", response_model=Portfolio)
async def load_demo(session: SessionDep, c: ContainerDep,
                    persona: Annotated[str, Query(pattern="^(maya|starter|stocks|predictions)$")] = "maya") -> Portfolio:
    """Demo personas: maya (~$128k mixed), starter (~$1.2k), stocks (~$100k, no crypto), predictions (Polymarket book)."""
    return await c.portfolio.load_demo(session, persona)


@router.delete("/portfolio/demo", response_model=Portfolio)
async def clear_demo(session: SessionDep, c: ContainerDep) -> Portfolio:
    """Leaves the demo: removes this session's demo accounts and returns what is left (the user's own accounts)."""
    return await c.portfolio.clear_demo(session)
