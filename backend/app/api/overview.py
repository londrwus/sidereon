from __future__ import annotations

import asyncio
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.deps import Container, get_container, get_session
from app.domain.models import SimulationRequest
from app.domain.risk_model import Overview

router = APIRouter(tags=["overview"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]

HISTORY_WAIT_S = 1.0  # from the request start; uncached price series: answer without the chart (keeps loading)


@router.get("/overview", response_model=Overview)
async def overview(
    session: SessionDep,
    c: ContainerDep,
    events: Annotated[int, Query(ge=1, le=30)] = 8,
    horizon_days: Annotated[int, Query(ge=1, le=1825)] = 90,
    range_: Annotated[str, Query(alias="range", pattern="^(1D|1W|1M|1Y)$")] = "1M",
) -> Overview:
    """First paint in one round trip: portfolio, top events, the simulation and the history chart. Never waits for
    the LLM (rules-first analysis, refined in the background); each part is served from cache when precomputed."""
    t0 = time.perf_counter()
    portfolio = await c.portfolio.get_portfolio(session)
    pre = getattr(c, "precompute", None)
    if pre is not None and not pre.fresh(session):
        pre.schedule(session)  # the other horizons and ranges, for the next screens
    history_task = asyncio.ensure_future(c.portfolio_history.history(session, range_))
    if not portfolio.holdings:
        risks, sim = [], None
    else:
        risks, sim = await asyncio.gather(
            c.risk.event_risks(session, events, fast=True),
            c.risk.simulate(session, SimulationRequest(horizon_days=horizon_days), fast=True),
        )
    try:
        left = max(HISTORY_WAIT_S - (time.perf_counter() - t0), 0.01)
        history = await asyncio.wait_for(asyncio.shield(history_task), left)
    except Exception:  # noqa: BLE001 - slow or failed price series: the chart is optional on first paint
        history_task.add_done_callback(lambda t: t.cancelled() or t.exception())
        history = []
    return Overview(portfolio=portfolio, events=risks, simulation=sim, history=history,
                    elapsed_ms=round((time.perf_counter() - t0) * 1e3, 2))

