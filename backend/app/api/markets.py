from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.deps import Container, get_container
from app.domain.models import Market, MarketCategory, PricePoint

router = APIRouter(prefix="/markets", tags=["markets"])
ContainerDep = Annotated[Container, Depends(get_container)]


@router.get("/search", response_model=list[Market])
async def search(
    c: ContainerDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[Market]:
    return await c.market_index.search(q, limit)


@router.get("/trending", response_model=list[Market])
async def trending(
    c: ContainerDep, limit: Annotated[int, Query(ge=1, le=200)] = 20, category: str | None = None
) -> list[Market]:
    return await c.market_index.trending(limit, category)


@router.get("/explore", response_model=list[Market])
async def explore(
    c: ContainerDep,
    response: Response,
    category: str | None = None,
    sort: Annotated[str, Query(pattern="^(trending|movers|ending|new)$")] = "trending",
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    offset: Annotated[int, Query(ge=0, le=5000)] = 0,
) -> list[Market]:
    items, total = await c.market_index.explore(category or None, sort, limit, offset)
    response.headers["X-Total-Count"] = str(total)
    return items


@router.get("/categories", response_model=list[MarketCategory])
async def categories(c: ContainerDep) -> list[MarketCategory]:
    return [MarketCategory(**row) for row in await c.market_index.categories()]


# Declared before /{market_id:path}: ids contain ':' and the path converter would swallow "/history".
@router.get("/{market_id:path}/history", response_model=list[PricePoint])
async def history(
    c: ContainerDep, market_id: str, interval: Annotated[str, Query(pattern="^(1h|6h|1d|1w|1m|max|all)$")] = "1w"
) -> list[PricePoint]:
    if ":" not in market_id:
        raise HTTPException(status_code=404, detail="market not found")
    return await c.market_index.history(market_id, interval)


@router.get("/{market_id:path}", response_model=Market)
async def get_market(c: ContainerDep, market_id: str) -> Market:
    m = await c.market_index.get(market_id)
    if m is None:
        raise HTTPException(status_code=404, detail="market not found")
    return m
