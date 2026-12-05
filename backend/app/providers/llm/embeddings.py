"""Text embeddings: OpenAI text-embedding-3-small, else Voyage (served via MongoDB AI), else a null embedder.

Vectors are cached per (provider, model, text hash). The first provider that answers is locked in for the
process so an index never mixes vectors of different dimensions.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Protocol

import httpx

from app.core.cache import get_cache
from app.core.config import Settings

log = logging.getLogger(__name__)

CACHE_TTL = 7 * 24 * 3600
MAX_CHARS = 6000


def _key(provider: str, model: str, text: str) -> str:
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    return f"emb:{provider}:{model}:{digest}"


def _clean(text: str) -> str:
    text = (text or "").strip()
    return text[:MAX_CHARS] if text else " "


class _Backend(Protocol):
    name: str
    model: str
    batch_size: int

    async def raw_embed(self, texts: list[str]) -> list[list[float]]: ...


class OpenAIBackend:
    name = "openai"
    batch_size = 512

    def __init__(self, api_key: str, model: str, timeout: float) -> None:
        import openai

        self.model = model
        self._client = openai.AsyncOpenAI(
            api_key=api_key, timeout=timeout, max_retries=1
        )

    async def raw_embed(self, texts: list[str]) -> list[list[float]]:
        resp = await self._client.embeddings.create(model=self.model, input=texts)
        return [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]


class VoyageBackend:
    name = "voyage"
    batch_size = 128

    def __init__(self, api_key: str, base_url: str, model: str, timeout: float) -> None:
        self.model = model
        self._url = base_url.rstrip("/") + "/embeddings"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._timeout = timeout
        self._http: httpx.AsyncClient | None = None

    async def raw_embed(self, texts: list[str]) -> list[list[float]]:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self._timeout)
        r = await self._http.post(
            self._url, headers=self._headers, json={"input": texts, "model": self.model}
        )
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]


class NullEmbedder:
    @property
    def available(self) -> bool:
        return False

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        return None


class CachedEmbedder:
    def __init__(self, backends: list[_Backend]) -> None:
        self._backends = backends
        self._locked: _Backend | None = None
        self._dead: set[str] = set()

    @property
    def available(self) -> bool:
        return any(b.name not in self._dead for b in self._backends)

    @property
    def provider(self) -> str | None:
        return self._locked.name if self._locked else None

    async def _embed_with(
        self, backend: _Backend, texts: list[str]
    ) -> list[list[float]]:
        cache = get_cache()
        keys = [_key(backend.name, backend.model, t) for t in texts]
        hits = await asyncio.gather(*(cache.get(k) for k in keys))
        out: list[list[float] | None] = list(hits)
        missing = [i for i, v in enumerate(out) if v is None]
        for start in range(0, len(missing), backend.batch_size):
            idx = missing[start : start + backend.batch_size]
            vectors = await backend.raw_embed([texts[i] for i in idx])
            if len(vectors) != len(idx):
                raise ValueError(
                    f"{backend.name}: expected {len(idx)} vectors, got {len(vectors)}"
                )
            for i, vec in zip(idx, vectors, strict=True):
                out[i] = vec
            await asyncio.gather(*(cache.set(keys[i], out[i], CACHE_TTL) for i in idx))
        return out  # type: ignore[return-value]

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not texts:
            return []
        cleaned = [_clean(t) for t in texts]
        candidates = (
            [self._locked]
            if self._locked
            else [b for b in self._backends if b.name not in self._dead]
        )
        for backend in candidates:
            try:
                vectors = await self._embed_with(backend, cleaned)
            except Exception as exc:  # noqa: BLE001 - provider failure falls back
                log.warning("embeddings via %s failed: %s", backend.name, exc)
                if self._locked is None:
                    self._dead.add(backend.name)
                continue
            if self._locked is None:
                self._locked = backend
                log.info("embeddings provider: %s (%s)", backend.name, backend.model)
            return vectors
        return None


def build_embedder(settings: Settings) -> CachedEmbedder | NullEmbedder:
    timeout = settings.http_timeout_seconds * 2
    backends: list[_Backend] = []
    if settings.openai_api_key:
        backends.append(
            OpenAIBackend(
                settings.openai_api_key, settings.openai_embedding_model, timeout
            )
        )
    if settings.mongodb_ai_api_key:
        backends.append(
            VoyageBackend(
                settings.mongodb_ai_api_key,
                settings.voyage_base_url,
                settings.voyage_embed_model,
                timeout,
            )
        )
    if not backends:
        return NullEmbedder()
    return CachedEmbedder(backends)
