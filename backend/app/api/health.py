from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.cache import get_cache
from app.deps import Container, get_container

ContainerDep = Annotated[Container, Depends(get_container)]

router = APIRouter(tags=["health"])


def _engine() -> str:
    try:
        import sidereon_engine  # noqa: F401
    except ImportError:
        return "numpy"
    return "rust"


@router.get("/health")
async def health(container: ContainerDep) -> dict:
    try:
        llm = bool(container.llm.available)
    except Exception:  # noqa: BLE001 - LLM layer may not be installed yet
        llm = False
    try:
        indexed = int(getattr(container.market_index, "indexed_count", 0))
    except Exception:  # noqa: BLE001
        indexed = 0
    return {"status": "ok", "engine": _engine(), "cache": get_cache().name, "llm": llm, "markets_indexed": indexed}
