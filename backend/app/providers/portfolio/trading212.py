"""Trading 212 Public API (beta). User-supplied key (+secret) -> GET /api/v0/equity/positions.

Auth: HTTP Basic base64(key:secret); a key without secret is sent as the legacy raw `Authorization` header.
Keys are only ever held server-side (obfuscated in SQLite, see app/core/db.py).
"""

from __future__ import annotations

import base64
import logging

import httpx

from app.providers.portfolio.base import (
    PositionDraft,
    SourceAccount,
    SourceError,
    merge_drafts,
)
from app.providers.prices.yahoo import YahooPrices

log = logging.getLogger(__name__)

HOSTS = {"live": "https://live.trading212.com", "demo": "https://demo.trading212.com"}
POSITIONS = "/api/v0/equity/positions"
# Trading 212 exchange suffix letter (e.g. VUSAl_EQ) -> Yahoo suffix
_EXCHANGE_SUFFIX = {"l": ".L", "d": ".DE", "p": ".PA", "a": ".AS", "m": ".MI", "e": ".MC", "s": ".SW", "b": ".BR"}


def t212_to_yahoo(ticker: str) -> tuple[str, str]:
    """('AAPL_US_EQ' -> 'AAPL','AAPL'), ('VUSAl_EQ' -> 'VUSA','VUSA.L'), ('BRK_B_US_EQ' -> 'BRK.B','BRK-B')."""
    t = ticker.strip()
    if t.endswith("_US_EQ"):
        base = t[: -len("_US_EQ")]
        return base.replace("_", "."), base.replace("_", "-")
    if t.endswith("_EQ"):
        core = t[: -len("_EQ")]
        if core and core[-1].islower():
            base, suffix = core[:-1], _EXCHANGE_SUFFIX.get(core[-1], "")
            return base.upper(), base.upper() + suffix
        return core.upper(), core.upper()
    return t.upper(), t.upper()


def auth_header(api_key: str, api_secret: str | None) -> str:
    if api_secret:
        return "Basic " + base64.b64encode(f"{api_key}:{api_secret}".encode()).decode()
    return api_key


class Trading212Source:
    provider = "trading212"

    def __init__(self, http: httpx.AsyncClient, yahoo: YahooPrices) -> None:
        self._http = http
        self._yahoo = yahoo

    async def _positions(self, creds: dict) -> list[dict]:
        header = auth_header(creds["api_key"], creds.get("api_secret"))
        envs = [creds["env"]] if creds.get("env") in HOSTS else ["live", "demo"]
        last_status = None
        for env in envs:
            try:
                r = await self._http.get(HOSTS[env] + POSITIONS, headers={"Authorization": header})
            except httpx.HTTPError as exc:
                raise SourceError(f"Trading 212 unreachable ({type(exc).__name__})") from exc
            if r.status_code in (401, 403):
                last_status = r.status_code
                continue
            if r.status_code == 429:
                raise SourceError("Trading 212 rate limit hit, try again in a few seconds")
            if r.status_code >= 400:
                raise SourceError(f"Trading 212 returned HTTP {r.status_code}")
            creds["env"] = env
            data = r.json()
            return data if isinstance(data, list) else data.get("items") or []
        raise SourceError(
            f"Trading 212 rejected the API key (HTTP {last_status}); check key, secret and 'portfolio' scope"
        )

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        if not creds.get("api_key"):
            raise SourceError("Trading 212 needs an API key")
        rows = await self._positions(creds)
        drafts: list[PositionDraft] = []
        for row in rows:
            inst = row.get("instrument") or {}
            ticker = inst.get("ticker") or row.get("ticker")
            qty = float(row.get("quantity") or 0)
            if not ticker or qty <= 0:
                continue
            symbol, ysym = t212_to_yahoo(ticker)
            wallet = row.get("walletImpact") or {}
            value, cur = wallet.get("currentValue"), wallet.get("currency")
            price_usd = None
            if value is not None and cur:
                fx = await self._yahoo.fx_to_usd(cur)
                if fx:
                    price_usd = float(value) * fx / qty
            elif row.get("currentPrice") is not None:
                fx = await self._yahoo.fx_to_usd(inst.get("currency") or "USD")
                if fx:
                    price_usd = float(row["currentPrice"]) * fx
            drafts.append(
                PositionDraft(
                    symbol=symbol,
                    quantity=qty,
                    name=inst.get("name"),
                    price_usd=price_usd,
                    price_key=f"yahoo:{ysym}",
                )
            )
        return merge_drafts(drafts)
