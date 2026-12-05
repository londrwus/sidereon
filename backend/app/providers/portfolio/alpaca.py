"""Alpaca Trading API (free keys, live or paper): GET /v2/positions + /v2/account (cash)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable

import httpx

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError, merge_drafts
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    request_with_retry,
    skip_note,
)
from app.providers.prices.catalog import known

HOSTS = {"live": "https://api.alpaca.markets", "paper": "https://paper-api.alpaca.markets"}
_KEY_RE = re.compile(r"^[A-Za-z0-9]{8,64}$")
_SECRET_RE = re.compile(r"^[A-Za-z0-9/+=_-]{8,128}$")
_OCC_RE = re.compile(r"^([A-Z.]{1,6})\d{6}[CP]\d{8}$")
_QUOTE_SUFFIXES = ("/USD", "/USDT", "/USDC", "/BTC", "USDT", "USDC", "USD")


def _f(v) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def crypto_base(symbol: str) -> str:
    """'BTC/USD' -> 'BTC', 'ETHUSD' -> 'ETH', 'SOLUSDT' -> 'SOL'."""
    s = symbol.upper().strip()
    for suf in _QUOTE_SUFFIXES:
        if s.endswith(suf) and len(s) > len(suf):
            return s[: -len(suf)].rstrip("/")
    return s


def crypto_price_key(sym: str) -> str:
    info = known(sym)
    return info.price_key if info and info.price_key else f"yahoo:{sym}-USD"


def option_underlying(symbol: str) -> str:
    m = _OCC_RE.match(symbol.replace(" ", "").upper())
    return m.group(1) if m else symbol.split()[0].upper()


class AlpacaSource(BaseConnector):
    provider = "alpaca"
    spec = ConnectorSpec(
        key="alpaca",
        kind="broker",
        label="Alpaca",
        logo="https://www.google.com/s2/favicons?domain=alpaca.markets&sz=128",
        docs_url="https://docs.alpaca.markets/reference/getallopenpositions",
        fields=(
            FieldSpec("api_key_id", "API Key ID", help="Starts with AK (live) or PK (paper)"),
            FieldSpec("api_secret_key", "API Secret Key", type="password", secret=True),
            FieldSpec(
                "env",
                "Environment",
                type="select",
                options=("live", "paper"),
                default="live",
                help="'paper' for a paper-trading account",
            ),
        ),
        instructions=(
            "Free with any Alpaca account (live or paper).\n"
            "1. Sign in at app.alpaca.markets and pick the live or paper account.\n"
            "2. On the dashboard's 'API Keys' panel click 'Generate New Keys' (regenerating invalidates old keys).\n"
            "3. Paste the Key ID and Secret here and choose the matching environment.\n"
            "Sidereon only reads positions and cash. Alpaca keys can also place orders, so keep them private and "
            "regenerate them if you stop using Sidereon."
        ),
    )

    def __init__(self, ctx: ConnectorContext, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._http = ctx.http
        self._sleep = sleep

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        if not _KEY_RE.match(values.get("api_key_id", "")):
            raise SourceError("The Alpaca API Key ID should be 8-64 letters/digits")
        if not _SECRET_RE.match(values.get("api_secret_key", "")):
            raise SourceError("The Alpaca API Secret Key looks malformed")
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return "Alpaca (paper)" if values.get("env") == "paper" else "Alpaca"

    async def _get(self, base: str, path: str, headers: dict[str, str]):
        try:
            r = await request_with_retry(self._http, "GET", base + path, headers=headers, sleep=self._sleep)
        except httpx.HTTPError as exc:
            raise SourceError(f"Alpaca unreachable ({type(exc).__name__})") from exc
        if r.status_code in (401, 403):
            raise SourceError(f"Alpaca rejected the API keys (HTTP {r.status_code}); check key, secret and environment")
        if r.status_code == 429:
            raise SourceError("Alpaca rate limit hit, try again in a minute")
        if r.status_code >= 400:
            raise SourceError(f"Alpaca returned HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as exc:
            raise SourceError("Alpaca returned an unreadable response") from exc

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        if not creds.get("api_key_id") or not creds.get("api_secret_key"):
            raise SourceError("Alpaca needs an API Key ID and Secret Key")
        base = HOSTS.get(creds.get("env") or "live", HOSTS["live"])
        headers = {"APCA-API-KEY-ID": creds["api_key_id"], "APCA-API-SECRET-KEY": creds["api_secret_key"]}
        positions = await self._get(base, "/v2/positions", headers)
        acct = await self._get(base, "/v2/account", headers)

        drafts: list[PositionDraft] = []
        options: dict[str, float] = {}
        skipped = {"short_positions": 0}
        for p in positions if isinstance(positions, list) else []:
            sym = str(p.get("symbol") or "").upper()
            qty = _f(p.get("qty")) or 0.0
            if not sym or qty == 0:
                continue
            if qty < 0 or str(p.get("side") or "long").lower() == "short":
                skipped["short_positions"] += 1
                continue
            cls = str(p.get("asset_class") or "us_equity").lower()
            price = _f(p.get("current_price"))
            chg = _f(p.get("change_today"))
            chg_pct = chg * 100 if chg is not None else None
            if cls == "us_option":
                mv = _f(p.get("market_value"))
                if mv is not None:
                    und = option_underlying(sym)
                    options[und] = options.get(und, 0.0) + mv
                continue
            if cls == "crypto":
                base_sym = crypto_base(sym)
                info = known(base_sym)
                drafts.append(
                    PositionDraft(
                        symbol=base_sym,
                        quantity=qty,
                        name=info.name if info else None,
                        asset_class=info.asset_class if info else "crypto",
                        price_usd=price,
                        change_24h_pct=chg_pct,
                        price_key=crypto_price_key(base_sym),
                    )
                )
                continue
            drafts.append(
                PositionDraft(
                    symbol=sym,
                    quantity=qty,
                    price_usd=price,
                    change_24h_pct=chg_pct,
                    price_key=f"yahoo:{sym.replace('.', '-').replace('/', '-')}",
                )
            )
        for und, value in options.items():
            if value <= 0:
                skipped["short_positions"] += 1
                continue
            drafts.append(
                PositionDraft(
                    symbol=f"{und} OPT",
                    quantity=1.0,
                    name=f"{und} options (summarised)",
                    asset_class="other",
                    price_usd=value,
                )
            )
        cash = _f((acct or {}).get("cash")) if isinstance(acct, dict) else None
        if cash and cash > 0:
            ccy = str(acct.get("currency") or "USD").upper()
            drafts.append(
                PositionDraft(
                    symbol=ccy,
                    quantity=cash,
                    name=f"Cash ({ccy})",
                    asset_class="cash",
                    price_usd=1.0 if ccy == "USD" else None,
                    price_key="usd:1" if ccy == "USD" else f"yahoo:{ccy}USD=X",
                )
            )
        return SyncResult(merge_drafts(drafts), note=skip_note(**skipped))
