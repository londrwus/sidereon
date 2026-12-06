from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.deps import Container, get_container

router = APIRouter(prefix="/world", tags=["world"])
ContainerDep = Annotated[Container, Depends(get_container)]


class WorldSendRequest(BaseModel):
    transaction: str  # base64 wire transaction, partially signed by the user's wallet


class WorldSendResult(BaseModel):
    signature: str


@router.get("/status")
async def status(c: ContainerDep) -> dict[str, Any]:
    return c.hedge.world.status()


@router.post("/send", response_model=WorldSendResult)
async def send(req: WorldSendRequest, c: ContainerDep) -> WorldSendResult:
    try:
        return WorldSendResult(signature=await c.hedge.world.send(req.transaction))
    except PermissionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
