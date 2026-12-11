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
from app.core.http import aclose_all, preconnect, ssl_context
from app.deps import get_container, get_session

log = logging.getLogger("sidereon")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

ROUTERS = ["health", "overview", "portfolio", "accounts", "markets", "risk", "hedge", "ask", "chat", "attest", "img",
           "plan", "autopilot", "monitor", "actions", "coverage", "solflare", "notify", "world", "phoenix", "rpc",
           "foryou", "opportunities", "liquidity"]
KEEP_WARM_S = 60.0  # re-touch LLM/embedding hosts so their pooled TLS connections stay open (keep-alive 90 s)
PRECOMPUTE_PATHS = ("/api/accounts", "/api/portfolio/demo")


WARM_EVERY_S = 5.5 * 3600  # just inside the 6 h LLM view TTL


async def _market_refresher(interval: int) -> None:
    container = get_container()
    warmed_at = None
    warm_start = getattr(container.market_index, "warm_start", None)
    if warm_start is not None:
        with contextlib.suppress(Exception):
            await warm_start()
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


async def _warm_clients() -> None:
    """Build the SDK clients and services before the first request, then keep the LLM / embedding / rerank
    connections warm so a new search or belief does not pay a TLS handshake."""
    c = get_container()
    for name in ("llm", "embedder", "reranker", "portfolio", "portfolio_history", "belief", "whatif", "precompute"):
        try:
            getattr(c, name)
        except Exception:
            log.warning("could not pre-build %s", name, exc_info=True)
    s = c.settings
    hosts = {name: url for name, url, key in (
        ("sdk:anthropic", "https://api.anthropic.com/", s.anthropic_api_key),
        ("sdk:openai", "https://api.openai.com/v1/", s.openai_api_key),
        ("voyage", s.voyage_base_url, s.mongodb_ai_api_key),
    ) if key}
    while hosts:
        await asyncio.gather(*(preconnect(name, url) for name, url in hosts.items()))
        await asyncio.sleep(KEEP_WARM_S)


class PrecomputeMiddleware:
    """After a successful portfolio change (demo, connect, import, manual, delete, sync) start the session's
    background precompute (app/services/precompute.py). Runs after the response is sent; pure ASGI (no buffering)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if (scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS")
                or not scope["path"].startswith(PRECOMPUTE_PATHS)):
            await self.app(scope, receive, send)
            return
        status = 0

        async def send_status(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        await self.app(scope, receive, send_status)
        if 200 <= status < 300:
            raw = dict(scope.get("headers") or []).get(b"x-sidereon-session")
            with contextlib.suppress(Exception):
                app = scope.get("app")
                factory = app.dependency_overrides.get(get_container, get_container) if app else get_container
                factory().precompute.schedule(get_session(raw.decode("latin-1") if raw else None))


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
    await asyncio.to_thread(ssl_context)  # the one CA-bundle load (~0.5 s), off the event loop
    task = asyncio.create_task(_market_refresher(settings.market_refresh_seconds))
    warm = asyncio.create_task(_warm_clients())
    _start_history_warmup()
    mcp_mod = _load_mcp()
    async with contextlib.AsyncExitStack() as stack:
        if mcp_mod and hasattr(mcp_mod, "lifespan"):
            await stack.enter_async_context(mcp_mod.lifespan())
        try:
            yield
        finally:
            task.cancel()
            warm.cancel()
            await aclose_all()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Sidereon API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(PrecomputeMiddleware)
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
        if hasattr(module, "install"):
            module.install(app)
    mcp_mod = _load_mcp()
    if mcp_mod and hasattr(mcp_mod, "build_asgi"):
        mcp_app = mcp_mod.build_asgi()
        app.add_route("/mcp", mcp_app, include_in_schema=False)  # exact path; Mount alone 307s /mcp -> /mcp/
        app.mount("/mcp", mcp_app)
    return app


app = create_app()
