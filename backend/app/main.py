from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.core.cache import init_cache
from app.core.config import get_settings
from app.deps import get_container

log = logging.getLogger("sidereon")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

ROUTERS = ["health", "portfolio", "accounts", "markets", "risk", "hedge", "ask", "chat", "attest"]


WARM_EVERY_S = 5.5 * 3600  # just inside the 6 h LLM view TTL


async def _market_refresher(interval: int) -> None:
    container = get_container()
    warmed_at = None
    while True:
        try:
            n = await container.market_index.refresh()
            log.info("market index refreshed: %s markets", n)
            now = asyncio.get_running_loop().time()
            if n and (warmed_at is None or now - warmed_at > WARM_EVERY_S):
                warmed_at = now
                warm = getattr(container.risk, "start_warmup", None)
                if warm is not None:
                    warm()  # background: demo analysis + LLM impact views, so the first demo load is final
        except Exception:
            log.exception("market refresh failed")
        await asyncio.sleep(interval)


def _start_history_warmup() -> None:
    """Keep the demo's price series warm so /portfolio/history answers from cache."""
    try:
        from app.services.risk import WARM_SESSION

        get_container().portfolio_history.start_warmup(WARM_SESSION)
    except Exception:
        log.exception("portfolio history warm-up not started")


def _load_mcp():
    try:
        mod = importlib.import_module("app.mcp_server")
    except ModuleNotFoundError:
        return None
    return mod


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    await init_cache(settings.redis_url)
    db = importlib.import_module("app.core.db")
    db.init_db(settings.database_path)
    task = asyncio.create_task(_market_refresher(settings.market_refresh_seconds))
    _start_history_warmup()
    mcp_mod = _load_mcp()
    async with contextlib.AsyncExitStack() as stack:
        if mcp_mod and hasattr(mcp_mod, "lifespan"):
            await stack.enter_async_context(mcp_mod.lifespan())
        try:
            yield
        finally:
            task.cancel()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Sidereon API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Total-Count"],
    )
    for name in ROUTERS:
        try:
            module = importlib.import_module(f"app.api.{name}")
        except ModuleNotFoundError as exc:
            log.warning("router %s not available yet: %s", name, exc)
            continue
        app.include_router(module.router, prefix="/api")
    mcp_mod = _load_mcp()
    if mcp_mod and hasattr(mcp_mod, "build_asgi"):
        mcp_app = mcp_mod.build_asgi()
        app.add_route("/mcp", mcp_app, include_in_schema=False)  # exact path; Mount alone 307s /mcp -> /mcp/
        app.mount("/mcp", mcp_app)
    return app


app = create_app()
