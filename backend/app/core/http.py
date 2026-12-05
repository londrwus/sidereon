"""Process-wide pooled HTTP clients.

Every outbound call goes through a long-lived `httpx.AsyncClient` from this module instead of creating one per call:
building a client loads the CA bundle into a fresh SSL context (~0.5 s on Windows) and throws away the TLS
connection, so a per-call client costs a handshake plus that load on every request.

    from app.core.http import get_client
    http = get_client("yahoo")                      # one client per provider / host, created on first use
    r = await http.get(url, timeout=5.0)            # per-request timeouts override the client default

All clients share one SSL context, keep connections alive for 90 s, use HTTP/1.1 and are closed by `aclose_all()`
in the FastAPI lifespan. SDK clients (Anthropic, OpenAI) get theirs from `sdk_http_client()`: those SDKs ship their own
fork of httpx (`httpx2`) and reject `httpx` clients, so it builds the SDK's `DefaultAsyncHttpxClient` (SDK defaults:
TCP keep-alive probes, its timeouts) with a 90 s pool keep-alive instead of the SDK's 5 s.
"""
from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Callable
from functools import lru_cache
from typing import Any

import httpx

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 12.0
CONNECT_TIMEOUT = 5.0
KEEPALIVE_S = 90.0
DEFAULT_LIMITS = httpx.Limits(max_connections=64, max_keepalive_connections=32, keepalive_expiry=KEEPALIVE_S)

# (name, event loop) -> client. One loop in production; keyed by loop so a client's pooled connections are never
# reused from another loop (tests run one asyncio.run() per test).
_clients: dict[tuple[str, int], tuple[Any, asyncio.AbstractEventLoop | None]] = {}


@lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    """The one verified SSL context (certifi bundle) every client shares."""
    return httpx.create_ssl_context()


def _timeout(timeout: float | httpx.Timeout | None) -> httpx.Timeout:
    if isinstance(timeout, httpx.Timeout):
        return timeout
    total = DEFAULT_TIMEOUT if timeout is None else float(timeout)
    return httpx.Timeout(total, connect=min(CONNECT_TIMEOUT, total))


def get_client(name: str = "default", *, timeout: float | httpx.Timeout | None = None,
               follow_redirects: bool = True, limits: httpx.Limits | None = None) -> httpx.AsyncClient:
    """Long-lived pooled client for `name` (a provider or host). The first call's options win for that name."""
    return _pooled(name, lambda: httpx.AsyncClient(
        verify=ssl_context(), timeout=_timeout(timeout), limits=limits or DEFAULT_LIMITS,
        follow_redirects=follow_redirects, http2=False))


def _pooled(name: str, make: Callable[[], Any]) -> Any:
    try:
        loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    key = (name, id(loop) if loop is not None else 0)
    hit = _clients.get(key)
    if hit is not None and not hit[0].is_closed and not (hit[1] is not None and hit[1].is_closed()):
        return hit[0]
    for k, (_, lp) in list(_clients.items()):  # drop clients of finished loops (they cannot be closed any more)
        if lp is not None and lp.is_closed():
            del _clients[k]
    client = make()
    _clients[key] = (client, loop)
    return client


def sdk_http_client(name: str, factory: Callable[..., Any]) -> Any:
    """Pooled client for an SDK: `anthropic.AsyncAnthropic(http_client=sdk_http_client("anthropic",
    anthropic.DefaultAsyncHttpxClient))`. `factory` is the SDK's DefaultAsyncHttpxClient (an httpx2 client)."""

    def make() -> Any:
        try:
            import httpx2

            limits = httpx2.Limits(max_connections=64, max_keepalive_connections=16, keepalive_expiry=KEEPALIVE_S)
        except ImportError:
            limits = DEFAULT_LIMITS
        return factory(limits=limits)

    return _pooled(f"sdk:{name}", make)


async def preconnect(name: str, url: str) -> None:
    """Open (and keep alive) a TLS connection to `url`'s host so the first real call skips the handshake."""
    try:
        await get_client(name).head(url, timeout=5.0)
    except Exception as exc:  # noqa: BLE001 - best effort
        log.debug("preconnect %s failed: %s", url, exc)


async def aclose_all() -> None:
    loop = asyncio.get_running_loop()
    mine = [k for k, (_, lp) in _clients.items() if lp is None or lp is loop]
    clients = [_clients.pop(k)[0] for k in mine]
    await asyncio.gather(*(c.aclose() for c in clients if not c.is_closed), return_exceptions=True)
