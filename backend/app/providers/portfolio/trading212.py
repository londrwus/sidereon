"""Trading 212 Public API (free, official; user-generated key + secret, read-only scopes are enough).

Endpoints (docs.trading212.com, OpenAPI at /_spec/api.json):
- GET /api/v0/equity/positions (1 req/s): every open position incl. shares held in pies (`quantityInPies`), with the
  instrument (ticker, ISIN, name, currency) and `walletImpact.currentValue` in the account currency.
- GET /api/v0/equity/account/summary (1 req/5s): `currency` + `cash.{availableToTrade, inPies, reservedForOrders}`.
  Older accounts/APIs: /account/cash (`free`, `pieCash`, `blocked`) + /account/info (`currencyCode`).
- GET /api/v0/equity/metadata/instruments (1 req/50s, large): only fetched when a position lacks instrument details;
  cached in process for a day.
Pies: pie holdings are already inside the positions (the pies endpoints are deprecated); uninvested pie cash comes from
the summary's `cash.inPies`.

Auth: HTTP Basic base64(key:secret); a key without a secret is sent as the legacy raw `Authorization` header.
Live and demo (practice) accounts live on different hosts; `env=auto` tries live then demo and remembers the hit.
Rate limits are per account: 429s back off using `x-ratelimit-reset` (see connectors.request_with_retry).
Tickers map to Yahoo symbols for pricing and logos; when the mapped symbol has no Yahoo quote, the ISIN is searched.
"""

from __future__ import annotations

import base64
import logging
import time
from typing import Any

import httpx

from app.providers.portfolio.base import (
    PositionDraft,
    SourceAccount,
    SourceError,
    merge_drafts,
)
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    request_with_retry,
)
from app.providers.prices.yahoo import YahooPrices

log = logging.getLogger(__name__)

HOSTS = {"live": "https://live.trading212.com", "demo": "https://demo.trading212.com"}
POSITIONS = "/api/v0/equity/positions"
SUMMARY = "/api/v0/equity/account/summary"
LEGACY_CASH = "/api/v0/equity/account/cash"
LEGACY_INFO = "/api/v0/equity/account/info"
INSTRUMENTS = "/api/v0/equity/metadata/instruments"
INSTRUMENTS_TTL_S = 86400
# Trading 212 exchange suffix letter (e.g. VUSAl_EQ) -> Yahoo suffix
_EXCHANGE_SUFFIX = {"l": ".L", "d": ".DE", "p": ".PA", "a": ".AS", "m": ".MI", "e": ".MC", "s": ".SW", "b": ".BR"}
_TYPE_CLASS = {"STOCK": "equity", "ETF": "etf", "CRYPTOCURRENCY": "crypto", "CRYPTO": "crypto"}

SPEC = ConnectorSpec(
    key="trading212",
    kind="broker",
    label="Trading 212",
    logo="https://www.google.com/s2/favicons?domain=trading212.com&sz=128",
    docs_url="https://docs.trading212.com/api",
    fields=(
        FieldSpec("api_key", "API key", "password", secret=True, help="Settings > API (Beta) > Generate API key"),
        FieldSpec(
            "api_secret",
            "API secret",
            "password",
            secret=True,
            required=False,
            help="Shown once next to the key (keys created before 2025 have no secret: leave empty)",
        ),
        FieldSpec(
            "env",
            "Account",
            "select",
            required=False,
            options=("auto", "live", "demo"),
            help="Live (real money) or Practice; auto tries both",
        ),
    ),
    instructions=(
        "In the Trading 212 app or web: Settings > API (Beta) > Generate API key. Enable only the read permissions "
        "'Account data' and 'Portfolio' (no order placement needed), optionally restrict it to an IP address, then "
        "copy the key and the secret (the secret is shown once). Invest and ISA accounts are supported; CFD accounts "
        "have no public API. Free, no usage caps beyond Trading 212's per-endpoint rate limits."
    ),
)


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


def _f(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


class Trading212Source(BaseConnector):
    provider = "trading212"
    spec = SPEC

    def __init__(self, http: httpx.AsyncClient, yahoo: YahooPrices, sleep=None) -> None:
        self._http = http
        self._yahoo = yahoo
        self._retry_kw: dict[str, Any] = {"sleep": sleep} if sleep else {}
        self._instruments: dict[str, dict] = {}
        self._instruments_at = 0.0

    # ------------------------------------------------------------------ connect form
    def validate(self, values: dict[str, str]) -> dict[str, str]:
        key = values.get("api_key", "")
        if len(key) < 3 or any(c.isspace() for c in key):
            raise SourceError("That does not look like a Trading 212 API key")
        if values.get("env") == "auto":
            values.pop("env")
        return values

    # ------------------------------------------------------------------ HTTP
    async def _get(self, creds: dict, env: str, path: str) -> httpx.Response:
        header = auth_header(creds["api_key"], creds.get("api_secret"))
        try:
            return await request_with_retry(
                self._http, "GET", HOSTS[env] + path, headers={"Authorization": header}, **self._retry_kw
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"Trading 212 unreachable ({type(exc).__name__})") from exc

    @staticmethod
    def _raise_for(r: httpx.Response) -> None:
        if r.status_code == 429:
            raise SourceError("Trading 212 rate limit hit, try again in a few seconds")
        if r.status_code in (401, 403):
            raise SourceError("Trading 212 rejected the API key; check key, secret and the 'Portfolio' permission")
        if r.status_code >= 400:
            raise SourceError(f"Trading 212 returned HTTP {r.status_code}")

    async def _positions(self, creds: dict) -> tuple[str, list[dict]]:
        envs = [creds["env"]] if creds.get("env") in HOSTS else ["live", "demo"]
        last_status = None
        for env in envs:
            r = await self._get(creds, env, POSITIONS)
            if r.status_code in (401, 403):
                last_status = r.status_code
                continue
            self._raise_for(r)
            creds["env"] = env  # remembered (re-encrypted by the service) so later syncs skip the probe
            data = r.json()
            return env, data if isinstance(data, list) else data.get("items") or []
        raise SourceError(
            f"Trading 212 rejected the API key (HTTP {last_status}); check key, secret and the 'Portfolio' permission"
        )

    async def _cash(self, creds: dict, env: str) -> dict[str, float]:
        """Account cash per currency (best effort: a failing cash call never fails the positions sync)."""
        try:
            r = await self._get(creds, env, SUMMARY)
            if r.status_code == 200:
                s = r.json()
                cash = s.get("cash") or {}
                total = sum(_f(cash.get(k)) or 0.0 for k in ("availableToTrade", "inPies", "reservedForOrders"))
                return {str(s.get("currency") or "USD").upper(): total}
            if r.status_code not in (404, 405):
                return {}
            r = await self._get(creds, env, LEGACY_CASH)
            if r.status_code != 200:
                return {}
            c = r.json()
            total = sum(_f(c.get(k)) or 0.0 for k in ("free", "pieCash", "blocked"))
            info = await self._get(creds, env, LEGACY_INFO)
            ccy = (info.json().get("currencyCode") if info.status_code == 200 else None) or "USD"
            return {str(ccy).upper(): total}
        except (SourceError, ValueError):
            log.info("trading212 cash lookup failed", exc_info=True)
            return {}

    async def _instrument_meta(self, creds: dict, env: str) -> dict[str, dict]:
        if self._instruments and time.monotonic() - self._instruments_at < INSTRUMENTS_TTL_S:
            return self._instruments
        try:
            r = await self._get(creds, env, INSTRUMENTS)
            if r.status_code != 200:
                return self._instruments
            rows = r.json()
        except (SourceError, ValueError):
            return self._instruments
        self._instruments = {
            row["ticker"]: {k: row.get(k) for k in ("isin", "name", "currencyCode", "type", "shortName")}
            for row in rows
            if isinstance(row, dict) and row.get("ticker")
        }
        self._instruments_at = time.monotonic()
        return self._instruments

    async def _yahoo_symbols(self, pairs: list[tuple[str, str | None]]) -> dict[str, str]:
        """(mapped yahoo symbol, isin) -> working yahoo symbol: mapped one if it quotes, else an ISIN search hit."""
        syms = sorted({y for y, _ in pairs})
        try:
            quoted = await self._yahoo.quotes(syms)
        except Exception:  # noqa: BLE001 - pricing is best-effort here; the service reprices anyway
            return {y: y for y in syms}
        out: dict[str, str] = {}
        for ysym, isin in pairs:
            if ysym in quoted or not isin:
                out[ysym] = ysym
                continue
            try:
                hit = await self._yahoo.search(isin)
            except Exception:  # noqa: BLE001 - ISIN search is best-effort
                hit = None
            key = getattr(hit, "price_key", None) or ""
            out[ysym] = key.split(":", 1)[1] if key.startswith("yahoo:") else ysym
        return out

    # ------------------------------------------------------------------ fetch
    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        if not creds.get("api_key"):
            raise SourceError("Trading 212 needs an API key")
        env, rows = await self._positions(creds)
        cash = await self._cash(creds, env)
        meta: dict[str, dict] = {}
        if any(not (row.get("instrument") or {}).get("isin") for row in rows):
            meta = await self._instrument_meta(creds, env)

        parsed: list[tuple[dict, dict, str, str, float]] = []
        for row in rows:
            inst = dict(row.get("instrument") or {})
            ticker = inst.get("ticker") or row.get("ticker")
            qty = _f(row.get("quantity")) or 0.0
            if not ticker or qty <= 0:
                continue
            m = meta.get(ticker) or {}
            inst.setdefault("isin", m.get("isin"))
            inst.setdefault("name", m.get("name"))
            inst.setdefault("currency", m.get("currencyCode"))
            inst["type"] = m.get("type")
            symbol, ysym = t212_to_yahoo(ticker)
            parsed.append((row, inst, symbol, ysym, qty))
        working = await self._yahoo_symbols([(y, inst.get("isin")) for _, inst, _, y, _ in parsed]) if parsed else {}

        drafts: list[PositionDraft] = []
        for row, inst, symbol, ysym, qty in parsed:
            wallet = row.get("walletImpact") or {}
            value, cur = _f(wallet.get("currentValue")), wallet.get("currency")
            price_usd = None
            if value is not None and cur:
                fx = await self._yahoo.fx_to_usd(cur)
                if fx:
                    price_usd = value * fx / qty
            elif row.get("currentPrice") is not None:
                fx = await self._yahoo.fx_to_usd(inst.get("currency") or "USD")
                if fx:
                    price_usd = float(row["currentPrice"]) * fx
            drafts.append(
                PositionDraft(
                    symbol=symbol,
                    quantity=qty,
                    name=inst.get("name"),
                    asset_class=_TYPE_CLASS.get(str(inst.get("type") or "").upper()),
                    price_usd=price_usd,
                    price_key=f"yahoo:{working.get(ysym, ysym)}",
                )
            )
        for ccy, amount in cash.items():
            if amount > 0.005:
                drafts.append(PositionDraft(symbol=ccy, quantity=amount, name=f"Cash ({ccy})", asset_class="cash"))
        return SyncResult(merge_drafts(drafts))
