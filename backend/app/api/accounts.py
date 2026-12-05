from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.deps import Container, get_container, get_session
from app.domain.models import Account, ConnectRequest, ManualAccountRequest
from app.providers.portfolio.base import SourceError

router = APIRouter(prefix="/accounts", tags=["accounts"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]
MAX_UPLOAD = 5 * 1024 * 1024


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc) or "not found")
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/providers")
async def providers(c: ContainerDep) -> list[dict]:
    """Connectors gallery: [{key, kind, label, logo, fields[{name,label,type,secret,help,...}], instructions, free}]."""
    return c.portfolio.providers_catalog()


@router.post("/connect", response_model=Account)
async def connect(req: ConnectRequest, session: SessionDep, c: ContainerDep) -> Account:
    try:
        return await c.portfolio.connect(session, req)
    except (SourceError, ValueError) as exc:
        raise _http_error(exc) from exc


@router.post("/import-csv", response_model=Account)
async def import_csv(
    session: SessionDep,
    c: ContainerDep,
    file: Annotated[UploadFile, File()],
    label: Annotated[str | None, Form()] = None,
) -> Account:
    content = await file.read(MAX_UPLOAD + 1)
    try:
        return await c.portfolio.import_csv(session, content, label or (file.filename or None))
    except (SourceError, ValueError) as exc:
        raise _http_error(exc) from exc


@router.post("/manual", response_model=Account)
async def manual(req: ManualAccountRequest, session: SessionDep, c: ContainerDep) -> Account:
    try:
        return await c.portfolio.add_manual(session, req)
    except (SourceError, ValueError) as exc:
        raise _http_error(exc) from exc


@router.delete("/{account_id}")
async def remove(account_id: str, session: SessionDep, c: ContainerDep) -> dict:
    try:
        await c.portfolio.remove(session, account_id)
    except LookupError as exc:
        raise _http_error(exc) from exc
    return {"ok": True}


@router.post("/{account_id}/sync", response_model=Account)
async def sync(account_id: str, session: SessionDep, c: ContainerDep) -> Account:
    try:
        return await c.portfolio.sync(session, account_id)
    except (LookupError, SourceError, ValueError) as exc:
        raise _http_error(exc) from exc
