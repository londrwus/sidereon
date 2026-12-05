"""Polymarket positions of a wallet / proxy address (keyless Data API) -> prediction holdings.

The Data API v1 (`/positions`, camelCase) was retired in favour of `/v2/positions` (snake_case, cursor paging); the
mapping reads either shape. Positions carry the CTF condition id, which Gamma turns into the market id our index
uses, so each holding links to its market ("polymarket:<gamma id>") and reprices from the index between syncs.
"""

from __future__ import annotations

import logging
import re

import httpx

from app.providers.markets.base import fnum
from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.prices.markets import market_key

log = logging.getLogger(__name__)

DATA_API = "https://data-api.polymarket.com"
GAMMA = "https://gamma-api.polymarket.com"
PAGE = 500
MAX_PAGES = 4
GAMMA_BATCH = 40
MIN_VALUE_USD = 0.01
_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")


def validate_evm_address(address: str | None) -> str:
    addr = (address or "").strip()
    if not _ADDRESS.match(addr):
        raise SourceError("Enter the Polymarket wallet or proxy address (0x followed by 40 hex characters)")
    return addr.lower()


def _get(row: dict, *keys: str):
    for k in keys:
        if row.get(k) is not None:
            return row[k]
    return None


def outcome_symbol(outcome: str | None) -> str:
    """Short ticker-like label of the outcome held: "Yes" -> "YES", "Kansas City Chiefs" -> "KANSAS CITY"."""
    words = " ".join(str(outcome or "").split()).upper() or "YES"
    if len(words) <= 12:
        return words
    out = ""
    for w in words.split(" "):
        if len(out) + len(w) + (1 if out else 0) > 12:
            break
        out = f"{out} {w}" if out else w
    return out or words[:12]


def position_draft(row: dict, market_ids: dict[str, str]) -> PositionDraft | None:
    """One Data API position (v2 snake_case or v1 camelCase) -> a prediction PositionDraft; None for empty ones."""
    size = fnum(_get(row, "current_size", "size"), 0.0) or 0.0
    value = fnum(_get(row, "current_value", "currentValue"), 0.0) or 0.0
    if size <= 0 or value < MIN_VALUE_USD:
        return None  # closed out, or a lost position worth nothing
    price = fnum(_get(row, "current_price", "curPrice"), None)
    if price is None or price <= 0:
        price = value / size
    condition = str(_get(row, "condition_id", "conditionId") or "")
    gamma_id = market_ids.get(condition.lower())
    market_id = f"polymarket:{gamma_id}" if gamma_id else None
    try:
        index = int(_get(row, "outcome_index", "outcomeIndex") or 0)
    except (TypeError, ValueError):
        index = 0
    title = str(_get(row, "title") or _get(row, "event_title", "eventTitle") or "Polymarket position")
    return PositionDraft(
        symbol=outcome_symbol(_get(row, "outcome")),
        quantity=size,
        name=title,
        asset_class="prediction",
        price_usd=price,
        logo_url=_get(row, "icon") or None,
        price_key=market_key(market_id, index) if market_id else f"mkt:condition:{condition}:{index}",
        market_id=market_id,
    )


class PolymarketPositionsSource:
    provider = "polymarket"

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def _positions(self, address: str) -> list[dict]:
        rows: list[dict] = []
        cursor = None
        for _ in range(MAX_PAGES):
            params: dict = {"user": address, "limit": PAGE}
            if cursor:
                params["cursor"] = cursor
            r = await self._http.get(f"{DATA_API}/v2/positions", params=params)
            r.raise_for_status()
            body = r.json()
            page = body.get("data") if isinstance(body, dict) else body
            rows.extend(x for x in page or [] if isinstance(x, dict))
            pag = (body.get("pagination") or {}) if isinstance(body, dict) else {}
            cursor = pag.get("next_cursor")
            if not pag.get("has_more") or not cursor:
                break
        return rows

    async def _market_ids(self, conditions: list[str]) -> dict[str, str]:
        """condition id (lower-case) -> Gamma market id. Best-effort: unknown ids just stay unlinked."""
        out: dict[str, str] = {}
        uniq = sorted({c.lower() for c in conditions if c})
        for i in range(0, len(uniq), GAMMA_BATCH):
            batch = uniq[i : i + GAMMA_BATCH]
            try:
                r = await self._http.get(
                    f"{GAMMA}/markets", params=[("condition_ids", c) for c in batch] + [("limit", len(batch))]
                )
                r.raise_for_status()
                data = r.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.info("gamma condition lookup failed: %s", exc)
                continue
            for m in data if isinstance(data, list) else []:
                if m.get("conditionId") and m.get("id") is not None:
                    out[str(m["conditionId"]).lower()] = str(m["id"])
        return out

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        address = validate_evm_address(account.address)
        try:
            rows = await self._positions(address)
        except httpx.HTTPStatusError as exc:
            raise SourceError(f"Polymarket rejected the request ({exc.response.status_code})") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceError("Polymarket Data API is unreachable; try again shortly") from exc
        live = [r for r in rows if (fnum(_get(r, "current_value", "currentValue"), 0.0) or 0.0) >= MIN_VALUE_USD]
        ids = await self._market_ids([str(_get(r, "condition_id", "conditionId") or "") for r in live])
        drafts = [d for r in live if (d := position_draft(r, ids))]
        drafts.sort(key=lambda d: -(d.price_usd or 0.0) * d.quantity)
        return drafts
