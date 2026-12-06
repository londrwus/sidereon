"""World (world.xyz) outcome tokens held by Solana wallets -> prediction holdings.

With WORLD_API_KEY: `GET /api/v1/positions?wallet=` per address gives size, mark price and the market ticker, so each
holding links to "world:<ticker>" and reprices from the index between syncs.
Without a key the positions API is closed, so detection is on-chain only: World outcome mints are Token-2022 mints
whose metadata URI points at https://m.world.xyz/<mint>, confirmed against that public metadata endpoint (it 404s
for anything World did not issue). Their value is unknown without World's prices, so they are reported in the sync
note instead of being shown at a made-up price.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.providers.markets.base import fnum
from app.providers.markets.world import DECIMALS, WorldApi
from app.providers.portfolio.base import PositionDraft
from app.providers.prices.markets import market_key

log = logging.getLogger(__name__)

METADATA_HOST = "https://m.world.xyz/"
MAX_CANDIDATES = 100  # one getMultipleAccounts call
MAX_CONFIRM = 20
MIN_VALUE_USD = 0.01

Rpc = Callable[[str, list], Awaitable[Any]]


@dataclass
class WorldScan:
    drafts: list[PositionDraft] = field(default_factory=list)
    mints: set[str] = field(default_factory=set)  # outcome mints accounted for: kept out of the generic token pass
    note: str | None = None


def position_draft(row: dict) -> PositionDraft | None:
    """One /positions row -> a prediction draft; None for empty or unpriced (settling) positions."""
    size = (fnum(row.get("size"), 0.0) or 0.0) / DECIMALS
    if size <= 0:
        return None
    price = fnum(row.get("markPrice"), None)
    value = fnum(row.get("marketValueUsd"), None)
    if price is None and value is not None:
        price = value / DECIMALS / size
    if price is None or price * size < MIN_VALUE_USD:
        return None
    ticker = str(row.get("marketTicker") or "")
    outcome = str(row.get("outcome") or "yes").lower()
    market_id = f"world:{ticker}" if ticker else None
    index = 1 if outcome == "no" else 0
    return PositionDraft(
        symbol="NO" if index else "YES",
        quantity=size,
        name=str(row.get("marketTitle") or row.get("shortTitle") or "World position"),
        asset_class="prediction",
        price_usd=price,
        logo_url=row.get("imageUrl") or None,
        price_key=market_key(market_id, index) if market_id else None,
        market_id=market_id,
    )


async def _keyed(api: WorldApi, owners: list[str]) -> WorldScan:
    scan = WorldScan()
    for owner in owners:
        try:
            body = await api.get("/api/v1/positions", {"wallet": owner})
        except (httpx.HTTPError, ValueError) as exc:
            log.info("world positions for %s failed: %s", owner[:6], exc)
            continue
        for row in (body or {}).get("positions") or []:
            if row.get("outcomeMint"):
                scan.mints.add(row["outcomeMint"])
            if d := position_draft(row):
                scan.drafts.append(d)
    return scan


def world_metadata_mints(accounts: list[dict | None], mints: list[str]) -> list[str]:
    """Mints whose Token-2022 metadata extension points at World's metadata host."""
    out = []
    for mint, acc in zip(mints, accounts):
        info = ((((acc or {}).get("data") or {}).get("parsed") or {}).get("info")) or {}
        for ext in info.get("extensions") or []:
            uri = str(((ext or {}).get("state") or {}).get("uri") or "")
            if ext.get("extension") == "tokenMetadata" and uri.startswith(METADATA_HOST):
                out.append(mint)
                break
    return out


async def _keyless(http: httpx.AsyncClient, rpc: Rpc, candidates: list[str]) -> WorldScan:
    if not candidates:
        return WorldScan()
    batch = candidates[:MAX_CANDIDATES]
    res = await rpc("getMultipleAccounts", [batch, {"encoding": "jsonParsed"}])
    found = world_metadata_mints((res or {}).get("value") or [], batch)[:MAX_CONFIRM]

    async def confirm(mint: str) -> dict | None:
        try:
            r = await http.get(METADATA_HOST + mint, timeout=6.0)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    metas = await asyncio.gather(*(confirm(m) for m in found))
    live = [(m, meta) for m, meta in zip(found, metas) if isinstance(meta, dict) and meta.get("name")]
    scan = WorldScan(mints=set(found))
    if live:
        n = len(live)
        names = ", ".join(str(meta["name"]) for _, meta in live[:3]) + (" +more" if n > 3 else "")
        scan.note = f"{n} World position{'s' if n != 1 else ''} ({names}): values show once World is connected"
    return scan


async def scan_wallet(http: httpx.AsyncClient, api_key: str | None, owners: list[str], candidates: list[str],
                      rpc: Rpc) -> WorldScan:
    """World positions of `owners`. `candidates` = held mints not otherwise recognised (keyless detection input).
    Never raises: a World failure must not fail the wallet sync."""
    try:
        api = WorldApi(http, api_key)
        if api.enabled:
            return await _keyed(api, owners)
        return await _keyless(http, rpc, candidates)
    except Exception:
        log.info("world position scan failed", exc_info=True)
        return WorldScan()
