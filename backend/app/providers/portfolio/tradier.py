"""Tradier Brokerage API (free access token): user profile -> accounts -> positions + balances, quotes for prices."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable

import httpx

from app.providers.portfolio.alpaca import option_underlying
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

HOSTS = {"live": "https://api.tradier.com", "sandbox": "https://sandbox.tradier.com"}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
_OCC_RE = re.compile(r"^[A-Z.]{1,6}\d{6}[CP]\d{8}$")
QUOTE_BATCH = 100


def _f(v) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def as_list(v) -> list:
    """Tradier returns a dict for one item, a list for many and the string 'null' (or null) for none."""
    if v is None or v == "null" or v == "":
        return []
    return v if isinstance(v, list) else [v]


class TradierSource(BaseConnector):
    provider = "tradier"
    spec = ConnectorSpec(
        key="tradier",
        kind="broker",
        label="Tradier",
        logo="https://www.google.com/s2/favicons?domain=tradier.com&sz=128",
        docs_url="https://docs.tradier.com/reference/brokerage-api-accounts-get-account-positions",
        fields=(
            FieldSpec("access_token", "Access token", type="password", secret=True),
            FieldSpec(
                "env",
                "Environment",
                type="select",
                options=("live", "sandbox"),
                default="live",
                help="'sandbox' for a Tradier developer sandbox token",
            ),
        ),
        instructions=(
            "Free with a Tradier brokerage account.\n"
            "1. Sign in at dash.tradier.com and open Settings > API Access.\n"
            "2. Copy your Brokerage access token (or the sandbox token for a paper account).\n"
            "3. Paste it here and pick the matching environment.\n"
            "Sidereon only reads balances and positions. Tradier tokens can also trade, so keep the token private "
            "and rotate it if you stop using Sidereon."
        ),
    )

    def __init__(self, ctx: ConnectorContext, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._http = ctx.http
        self._sleep = sleep

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        if not _TOKEN_RE.match(values.get("access_token", "")):
            raise SourceError("The Tradier access token looks malformed")
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return "Tradier (sandbox)" if values.get("env") == "sandbox" else "Tradier"

    async def _get(self, base: str, path: str, token: str, params: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        try:
            r = await request_with_retry(
                self._http, "GET", base + path, headers=headers, params=params, sleep=self._sleep
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"Tradier unreachable ({type(exc).__name__})") from exc
        if r.status_code in (401, 403):
            raise SourceError(f"Tradier rejected the access token (HTTP {r.status_code}); check token and environment")
        if r.status_code == 429:
            raise SourceError("Tradier rate limit hit, try again in a minute")
        if r.status_code >= 400:
            raise SourceError(f"Tradier returned HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as exc:
            raise SourceError("Tradier returned an unreadable response") from exc
        return data if isinstance(data, dict) else {}

    async def _quotes(self, base: str, token: str, symbols: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for i in range(0, len(symbols), QUOTE_BATCH):
            chunk = symbols[i : i + QUOTE_BATCH]
            try:
                data = await self._get(base, "/v1/markets/quotes", token, {"symbols": ",".join(chunk)})
            except SourceError:
                continue  # quotes are a best-effort enrichment; positions still sync
            for q in as_list((data.get("quotes") or {}).get("quote") if isinstance(data.get("quotes"), dict) else None):
                if isinstance(q, dict) and q.get("symbol"):
                    out[str(q["symbol"]).upper()] = q
        return out

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        token = creds.get("access_token")
        if not token:
            raise SourceError("Tradier needs an access token")
        base = HOSTS.get(creds.get("env") or "live", HOSTS["live"])
        profile = (await self._get(base, "/v1/user/profile", token)).get("profile") or {}
        accounts = [a for a in as_list(profile.get("account")) if isinstance(a, dict) and a.get("account_number")]
        if not accounts:
            raise SourceError("Tradier returned no accounts for this token")

        rows: list[dict] = []
        cash = 0.0
        for acc in accounts:
            num = str(acc["account_number"])
            pos = await self._get(base, f"/v1/accounts/{num}/positions", token)
            container = pos.get("positions")
            rows += [
                p
                for p in as_list(container.get("position") if isinstance(container, dict) else None)
                if isinstance(p, dict)
            ]
            bal = (await self._get(base, f"/v1/accounts/{num}/balances", token)).get("balances") or {}
            cash += _f(bal.get("total_cash")) or 0.0

        symbols = sorted({str(p.get("symbol") or "").upper() for p in rows if p.get("symbol")})
        quotes = await self._quotes(base, token, symbols) if symbols else {}

        drafts: list[PositionDraft] = []
        options: dict[str, float] = {}
        skipped = {"short_positions": 0, "unpriced_options": 0}
        for p in rows:
            sym = str(p.get("symbol") or "").upper()
            qty = _f(p.get("quantity")) or 0.0
            if not sym or qty == 0:
                continue
            q = quotes.get(sym) or {}
            last = _f(q.get("last")) or _f(q.get("close")) or _f(q.get("prevclose"))
            if _OCC_RE.match(sym):
                mult = _f(q.get("contract_size")) or 100.0
                value = last * qty * mult if last is not None else None
                if value is None:
                    skipped["unpriced_options"] += 1
                    continue
                und = str(q.get("underlying") or option_underlying(sym)).upper()
                options[und] = options.get(und, 0.0) + value
                continue
            if qty < 0:
                skipped["short_positions"] += 1
                continue
            chg = _f(q.get("change_percentage"))
            drafts.append(
                PositionDraft(
                    symbol=sym,
                    quantity=qty,
                    name=q.get("description") or None,
                    asset_class="etf" if str(q.get("type") or "").lower() == "etf" else None,
                    price_usd=last if last is not None else ((_f(p.get("cost_basis")) or 0.0) / qty or None),
                    change_24h_pct=chg,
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
        if cash > 0:
            drafts.append(
                PositionDraft(
                    symbol="USD",
                    quantity=cash,
                    name="Cash (USD)",
                    asset_class="cash",
                    price_usd=1.0,
                    price_key="usd:1",
                )
            )
        return SyncResult(merge_drafts(drafts), note=skip_note(**skipped))
