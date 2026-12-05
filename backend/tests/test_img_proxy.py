"""GET /api/img: allowlist, resize to a fixed width bucket, webp output, memory + disk cache."""

from __future__ import annotations

import io

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api import img as img_api

SRC = "https://polymarket-upload.s3.us-east-2.amazonaws.com/fed.png"


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (180, 120, 60)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def client(monkeypatch, tmp_path):
    calls: list[str] = []
    body = _png(1600, 900)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/missing.png"):
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-type": "image/png"})

    mock = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(img_api, "get_client", lambda *a, **k: mock)
    monkeypatch.setattr(img_api, "CACHE_DIR", tmp_path)
    img_api._memory.clear()
    img_api._failed.clear()
    monkeypatch.setattr(img_api, "_memory_bytes", 0)
    app = FastAPI()
    app.include_router(img_api.router, prefix="/api")
    with TestClient(app) as c:
        c.calls = calls  # type: ignore[attr-defined]
        yield c


def test_resizes_to_bucket_as_webp_and_caches(client, tmp_path):
    r = client.get("/api/img", params={"u": SRC, "w": 100})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    assert "immutable" in r.headers["cache-control"]
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.format == "WEBP"
        assert im.size == (128, 72)  # 100 -> 128 bucket, aspect kept
    assert len(list(tmp_path.glob("*.webp"))) == 1

    again = client.get("/api/img", params={"u": SRC, "w": 128})
    assert again.content == r.content
    assert len(client.calls) == 1  # served from memory

    img_api._memory.clear()
    assert client.get("/api/img", params={"u": SRC, "w": 120}).content == r.content
    assert len(client.calls) == 1  # served from disk


def test_never_upscales_and_clamps_width(client):
    r = client.get("/api/img", params={"u": SRC, "w": 4000})
    with Image.open(io.BytesIO(r.content)) as im:
        assert im.width == 800


@pytest.mark.parametrize("url", [
    "https://evil.example.com/x.png",
    "http://polymarket-upload.s3.us-east-2.amazonaws.com/x.png",
    "https://polymarket-upload.s3.us-east-2.amazonaws.com:8443/x.png",
    "https://user@polymarket-upload.s3.us-east-2.amazonaws.com/x.png",
    "https://polymarket-upload.s3.us-east-2.amazonaws.com.evil.com/x.png",
    "file:///etc/passwd",
    "https://127.0.0.1/x.png",
])
def test_rejects_hosts_outside_allowlist(client, url):
    r = client.get("/api/img", params={"u": url, "w": 128})
    assert r.status_code == 400
    assert client.calls == []


def test_upstream_failure_is_502_and_not_retried_at_once(client):
    url = "https://polymarket-upload.s3.us-east-2.amazonaws.com/missing.png"
    assert client.get("/api/img", params={"u": url, "w": 64}).status_code == 502
    assert client.get("/api/img", params={"u": url, "w": 64}).status_code == 502
    assert len(client.calls) == 1
