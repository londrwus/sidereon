from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.deps import Container, get_container, get_session
from app.services.liquidity import LiquidityResponse, LiquidityService

router = APIRouter(prefix="/liquidity", tags=["liquidity"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("", response_model=LiquidityResponse)
async def liquidity(session: SessionDep, c: ContainerDep) -> LiquidityResponse:
    """Exit liquidity of every Solana-held position from CoinGecko on-chain pools: price impact of selling it all,
    days to exit at 10% of daily volume, and each xStock's premium to its share."""
    return await LiquidityService(c).for_session(session)
