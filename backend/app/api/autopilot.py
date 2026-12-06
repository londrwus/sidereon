from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app.deps import Container, get_container, get_session
from app.domain.models import (
    AppNotification,
    AutopilotRule,
    AutopilotRuleInput,
    AutopilotRulePatch,
    AutopilotRunResult,
    NotificationsReadRequest,
)

router = APIRouter(tags=["autopilot"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc) or "not found")
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/autopilot/rules", response_model=list[AutopilotRule])
async def list_rules(session: SessionDep, c: ContainerDep) -> list[AutopilotRule]:
    """The session's rules, decorated for the UI (label, action_label, status, icon, image). A session with holdings
    gets 3 starter rules on first use."""
    return await c.autopilot.list_rules(session)


@router.post("/autopilot/rules", response_model=AutopilotRule, status_code=201)
async def create_rule(req: AutopilotRuleInput, session: SessionDep, c: ContainerDep) -> AutopilotRule:
    try:
        return await c.autopilot.create_rule(session, req)
    except (LookupError, ValueError) as exc:
        raise _http_error(exc) from exc


@router.patch("/autopilot/rules/{rule_id}", response_model=AutopilotRule)
async def update_rule(rule_id: str, patch: AutopilotRulePatch, session: SessionDep, c: ContainerDep) -> AutopilotRule:
    try:
        return await c.autopilot.update_rule(session, rule_id, patch)
    except (LookupError, ValueError) as exc:
        raise _http_error(exc) from exc


@router.delete("/autopilot/rules/{rule_id}")
async def delete_rule(rule_id: str, session: SessionDep, c: ContainerDep) -> dict:
    try:
        await c.autopilot.delete_rule(session, rule_id)
    except LookupError as exc:
        raise _http_error(exc) from exc
    return {"ok": True}


@router.post("/autopilot/run", response_model=AutopilotRunResult)
async def run(session: SessionDep, c: ContainerDep) -> AutopilotRunResult:
    """Evaluate every enabled rule now. Produces notifications and prepared quotes; never trades."""
    return await c.autopilot.run(session)


@router.get("/notifications", response_model=list[AppNotification])
async def notifications(session: SessionDep, c: ContainerDep,
                        limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[AppNotification]:
    """Newest first. Runs the rules first when the session's last run is older than 10 minutes."""
    return await c.autopilot.notifications(session, limit)


@router.post("/notifications/read")
async def mark_read(session: SessionDep, c: ContainerDep,
                    req: Annotated[NotificationsReadRequest | None, Body()] = None) -> dict:
    await c.autopilot.mark_read(session, req.ids if req else None)
    return {"ok": True}
