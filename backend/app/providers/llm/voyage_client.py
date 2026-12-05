"""Voyage AI reranker (rerank-2.5 family) using the MongoDB AI key ("al-..."), served at ai.mongodb.com/v1.

Voyage's own endpoint (api.voyageai.com) rejects MongoDB keys with 403, so it is only a secondary attempt.
"""

from __future__ import annotations

import hashlib
import logging
import time

import httpx

from app.core.cache import get_cache
from app.core.config import Settings

log = logging.getLogger(__name__)

VOYAGE_DIRECT = "https://api.voyageai.com/v1"
CACHE_TTL = 3600
COOLDOWN_SECONDS = 60.0
MAX_DOCS = 1000


class NullReranker:
    @property
    def available(self) -> bool:
        return False

    async def rerank(
        self, query: str, documents: list[str], top_k: int = 10
    ) -> list[tuple[int, float]] | None:
        return None


class VoyageReranker:
    def __init__(self, settings: Settings) -> None:
        self._key = settings.mongodb_ai_api_key
        self.model = settings.voyage_rerank_model
        bases = [settings.voyage_base_url.rstrip("/"), VOYAGE_DIRECT]
        self._bases = list(dict.fromkeys(bases))
        self._timeout = settings.http_timeout_seconds
        self._http: httpx.AsyncClient | None = None
        self._down_until = 0.0

    @property
    def available(self) -> bool:
        return bool(self._key)

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self._timeout)
        return self._http

    async def _call(
        self, base: str, query: str, documents: list[str], top_k: int
    ) -> list[tuple[int, float]]:
        r = await self._client().post(
            f"{base}/rerank",
            headers={"Authorization": f"Bearer {self._key}"},
            json={
                "query": query,
                "documents": documents,
                "model": self.model,
                "top_k": top_k,
                "truncation": True,
            },
        )
        r.raise_for_status()
        data = r.json()["data"]
        return sorted(
            ((int(d["index"]), float(d["relevance_score"])) for d in data),
            key=lambda x: -x[1],
        )

    async def rerank(
        self, query: str, documents: list[str], top_k: int = 10
    ) -> list[tuple[int, float]] | None:
        if not self._key or time.monotonic() < self._down_until:
            return None
        if not query.strip() or not documents:
            return []
        documents = [d if d and d.strip() else " " for d in documents[:MAX_DOCS]]
        top_k = max(1, min(top_k, len(documents)))
        digest = hashlib.sha1(
            "\x1f".join([self.model, query, str(top_k), *documents]).encode("utf-8")
        ).hexdigest()
        cache_key = f"rerank:{digest}"
        cache = get_cache()
        hit = await cache.get(cache_key)
        if hit is not None:
            return [(int(i), float(s)) for i, s in hit]
        for base in list(self._bases):
            try:
                result = await self._call(base, query, documents, top_k)
            except httpx.HTTPStatusError as exc:
                log.warning(
                    "rerank via %s failed: HTTP %s", base, exc.response.status_code
                )
                if exc.response.status_code in (401, 403, 404) and len(self._bases) > 1:
                    self._bases.remove(base)
                continue
            except Exception as exc:  # noqa: BLE001 - provider failure falls back
                log.warning("rerank via %s failed: %s", base, exc)
                continue
            if base != self._bases[0]:
                self._bases.remove(base)
                self._bases.insert(0, base)
            await cache.set(cache_key, result, CACHE_TTL)
            return result
        self._down_until = time.monotonic() + COOLDOWN_SECONDS
        return None
