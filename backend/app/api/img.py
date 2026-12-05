"""Resized market art: GET /api/img?u=<https url>&w=<px> -> webp at one of a few fixed widths.

Polymarket/Kalshi art is uploaded at up to 3840x2160 but shown at 18-480 px. This fetches the original once, scales it
down with Pillow, and serves a small webp with a one-year Cache-Control. Only image CDN hosts of the venues are
fetched (allowlist, https, no redirects), so the endpoint is not an open proxy. Results are cached in memory (LRU,
byte-capped) and on disk (backend/.img_cache, gitignored); concurrent requests for the same image share one fetch.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Response

from app.core.http import get_client

log = logging.getLogger(__name__)

router = APIRouter(tags=["img"])

ALLOWED_HOSTS = frozenset({
    "polymarket-upload.s3.us-east-2.amazonaws.com",
    "polymarket-upload.s3.amazonaws.com",
    "kalshi-public-docs.s3.amazonaws.com",
    "kalshi-fallback-images.s3.amazonaws.com",
})
WIDTHS = (64, 128, 256, 480, 800)
MAX_SOURCE_BYTES = 15 * 1024 * 1024
MAX_SOURCE_PIXELS = 40_000_000
MEMORY_BUDGET = 48 * 1024 * 1024
FAIL_TTL_S = 300.0
CACHE_DIR = Path(__file__).resolve().parents[2] / ".img_cache"
OK_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}
ERR_HEADERS = {"Cache-Control": "no-store"}

_memory: OrderedDict[str, bytes] = OrderedDict()
_memory_bytes = 0
_inflight: dict[str, asyncio.Future[bytes]] = {}
_failed: dict[str, float] = {}


def bucket(w: int) -> int:
    """Smallest allowed width >= w (the largest one for anything bigger)."""
    return next((b for b in WIDTHS if b >= w), WIDTHS[-1])


def allowed(url: str) -> bool:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS and port in (None, 443)
            and not parts.username and not parts.password)


def resize_webp(data: bytes, width: int) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > MAX_SOURCE_PIXELS:
            raise ValueError("source image too large")
        im.draft("RGB", (width, max(1, im.height * width // max(1, im.width))))  # JPEG: decode at a reduced scale
        has_alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
        out = im.convert("RGBA" if has_alpha else "RGB")
    if out.width > width:
        out = out.resize((width, max(1, round(out.height * width / out.width))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "WEBP", quality=80, method=4)
    return buf.getvalue()


def _remember(key: str, body: bytes) -> None:
    global _memory_bytes
    if key in _memory:
        _memory.move_to_end(key)
        return
    _memory[key] = body
    _memory_bytes += len(body)
    while _memory_bytes > MEMORY_BUDGET and _memory:
        _, old = _memory.popitem(last=False)
        _memory_bytes -= len(old)


async def _fetch(url: str) -> bytes:
    client = get_client("img", timeout=10.0, follow_redirects=False)
    async with client.stream("GET", url) as r:
        if r.status_code != 200:
            raise ValueError(f"upstream {r.status_code}")
        ctype = r.headers.get("content-type", "")
        if ctype and not ctype.startswith(("image/", "binary/octet-stream", "application/octet-stream")):
            raise ValueError(f"not an image: {ctype}")
        chunks: list[bytes] = []
        size = 0
        async for chunk in r.aiter_bytes():
            size += len(chunk)
            if size > MAX_SOURCE_BYTES:
                raise ValueError("source too large")
            chunks.append(chunk)
    return b"".join(chunks)


async def _produce(key: str, url: str, width: int) -> bytes:
    path = CACHE_DIR / f"{key}.webp"
    try:
        return await asyncio.to_thread(path.read_bytes)
    except OSError:
        pass
    body = await asyncio.to_thread(resize_webp, await _fetch(url), width)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        await asyncio.to_thread(tmp.write_bytes, body)
        tmp.replace(path)
    except OSError as exc:
        log.debug("img cache write failed: %s", exc)
    return body


async def resized(url: str, width: int) -> bytes:
    """The webp for (url, width): memory, then disk, then fetch + resize (one in flight per key)."""
    key = hashlib.sha256(f"{width}|{url}".encode()).hexdigest()[:40]
    hit = _memory.get(key)
    if hit is not None:
        _memory.move_to_end(key)
        return hit
    if time.monotonic() - _failed.get(key, -FAIL_TTL_S) < FAIL_TTL_S:
        raise ValueError("recently failed")
    pending = _inflight.get(key)
    if pending is None:
        pending = asyncio.ensure_future(_produce(key, url, width))
        _inflight[key] = pending
        pending.add_done_callback(lambda _: _inflight.pop(key, None))
    try:
        body = await asyncio.shield(pending)
    except Exception:
        _failed[key] = time.monotonic()
        if len(_failed) > 4096:
            _failed.clear()
        raise
    _remember(key, body)
    return body


@router.get("/img")
async def img(u: str = Query(..., max_length=2048), w: int = Query(256, ge=1, le=4096)) -> Response:
    if not allowed(u):
        raise HTTPException(status_code=400, detail="host not allowed", headers=ERR_HEADERS)
    try:
        body = await resized(u, bucket(w))
    except Exception as exc:  # noqa: BLE001 - bad upstream, undecodable or oversized image: the client falls back
        log.info("img %s failed: %s", u[:120], exc)
        raise HTTPException(status_code=502, detail="image unavailable", headers=ERR_HEADERS) from exc
    return Response(content=body, media_type="image/webp", headers=OK_HEADERS)
