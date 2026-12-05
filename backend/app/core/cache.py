"""Cache abstraction: Redis when REDIS_URL is set and reachable, else an in-process TTL dict."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import orjson

log = logging.getLogger(__name__)


class Cache(Protocol):
    name: str

    async def get(self, key: str) -> Any | None: ...
    async def set(self, key: str, value: Any, ttl: int = 60) -> None: ...
    async def delete(self, key: str) -> None: ...


class MemoryCache:
    name = "memory"

    def __init__(self, max_items: int = 5000) -> None:
        self._data: dict[str, tuple[float, bytes]] = {}
        self._max = max_items

    async def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if not item:
            return None
        exp, raw = item
        if exp < time.monotonic():
            self._data.pop(key, None)
            return None
        return orjson.loads(raw)

    async def set(self, key: str, value: Any, ttl: int = 60) -> None:
        if len(self._data) >= self._max:
            for k in list(self._data)[: self._max // 10]:
                self._data.pop(k, None)
        self._data[key] = (time.monotonic() + ttl, orjson.dumps(value, default=str))

    async def delete(self, key: str) -> None:
        self._data.pop(key, None)


class RedisCache:
    name = "redis"

    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self._r = redis.from_url(url)

    async def ping(self) -> bool:
        try:
            return bool(await self._r.ping())
        except Exception:  # noqa: BLE001 - any failure means "no redis"
            return False

    async def get(self, key: str) -> Any | None:
        raw = await self._r.get(key)
        return orjson.loads(raw) if raw else None

    async def set(self, key: str, value: Any, ttl: int = 60) -> None:
        await self._r.set(key, orjson.dumps(value, default=str), ex=ttl)

    async def delete(self, key: str) -> None:
        await self._r.delete(key)


_cache: Cache | None = None
_locks: dict[str, asyncio.Lock] = {}


async def init_cache(redis_url: str | None) -> Cache:
    global _cache
    if redis_url:
        rc = RedisCache(redis_url)
        if await rc.ping():
            _cache = rc
            log.info("cache: redis")
            return rc
        log.warning("cache: redis unreachable, falling back to memory")
    _cache = MemoryCache()
    return _cache


def get_cache() -> Cache:
    global _cache
    if _cache is None:
        _cache = MemoryCache()
    return _cache


async def cached(key: str, ttl: int, factory: Callable[[], Awaitable[Any]]) -> Any:
    """Get-or-compute with a per-key lock so concurrent misses compute once. Value must be JSON-serialisable."""
    cache = get_cache()
    hit = await cache.get(key)
    if hit is not None:
        return hit
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        hit = await cache.get(key)
        if hit is not None:
            return hit
        value = await factory()
        if value is not None:
            await cache.set(key, value, ttl)
        return value
