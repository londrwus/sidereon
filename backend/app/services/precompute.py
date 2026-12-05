"""Precompute a session's first screen in the background whenever its portfolio changes.

Triggered after every successful demo load / connect / import / manual add / delete / sync (PrecomputeMiddleware in
app/main.py) and on a cold GET /overview: the risk analysis (rules first; LLM views are fetched in the background
and the analysis is rebuilt when they land), the event list, simulations for 30/90/365 days, the browser risk model
and the portfolio history, so the screens after connecting are served from cache. When a rebuilt analysis lands
(LLM views arrived), the simulations and model are recomputed for it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.domain.models import SimulationRequest

log = logging.getLogger(__name__)

HORIZONS = (30, 90, 365)
FIRST_RANGE = "1M"
OTHER_RANGES = ("1W", "1D", "1Y")
FRESH_S = 60.0  # a session precomputed this recently is not redone by GET /overview


class Precomputer:
    def __init__(self, container: Any) -> None:
        self.c = container
        self._tasks: dict[str, asyncio.Task] = {}
        self._again: dict[str, bool] = {}
        self._done_at: dict[str, float] = {}
        self._hooked = False

    def _hook(self) -> None:
        """Recompute simulations when the risk service rebuilds an analysis (e.g. once LLM views land)."""
        if self._hooked:
            return
        self._hooked = True
        listeners = getattr(self.c.risk, "rebuild_listeners", None)
        if listeners is not None:
            listeners.append(lambda session: self.schedule(session, history=False))

    def schedule(self, session: str, history: bool = True) -> asyncio.Task | None:
        """Start (or queue one more run of) the session's precompute. Never raises, never blocks."""
        try:
            self._hook()
            task = self._tasks.get(session)
            if task is not None and not task.done():
                self._again[session] = self._again.get(session, False) or history
                return task
            task = asyncio.get_running_loop().create_task(self._run(session, history))
        except Exception:
            log.warning("precompute for a session not started", exc_info=True)
            return None
        self._tasks[session] = task
        task.add_done_callback(lambda t, s=session: self._tasks.pop(s, None) if self._tasks.get(s) is t else None)
        if len(self._done_at) > 2000:
            self._done_at.clear()
        return task

    def fresh(self, session: str) -> bool:
        running = session in self._tasks and not self._tasks[session].done()
        return running or time.monotonic() - self._done_at.get(session, -1e9) < FRESH_S

    async def _run(self, session: str, history: bool) -> None:
        while True:
            self._again.pop(session, None)
            t0 = time.monotonic()
            try:
                await self._once(session, history)
                log.info("precompute %s: done in %.0f ms", session[:12], (time.monotonic() - t0) * 1e3)
            except Exception:
                log.warning("precompute %s failed", session[:12], exc_info=True)
            self._done_at[session] = time.monotonic()
            if session not in self._again:
                return
            history = self._again[session]

    async def _once(self, session: str, history: bool) -> None:
        risk = self.c.risk
        jobs = []
        if history:
            jobs.append(self.c.portfolio_history.history(session, FIRST_RANGE))
        await risk.event_risks(session, fast=True)  # the analysis everything else reads
        jobs += [risk.simulate(session, SimulationRequest(horizon_days=h), fast=True) for h in HORIZONS]
        jobs.append(risk.model(session, 90, fast=True))
        for res in await asyncio.gather(*jobs, return_exceptions=True):
            if isinstance(res, Exception):
                log.info("precompute part failed: %s", res)
        if history:
            for r in OTHER_RANGES:
                try:
                    await self.c.portfolio_history.history(session, r)
                except Exception as exc:  # noqa: BLE001
                    log.info("precompute history %s failed: %s", r, exc)
