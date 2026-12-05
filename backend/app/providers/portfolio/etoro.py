"""eToro Public API (official, keys self-generated in eToro Settings > Trading > API Key Management).

GET /trading/info/portfolio (or /trading/info/demo/portfolio) -> clientPortfolio.positions (+ copy-trading mirrors);
instrument ids resolve to symbols/logos via /market-data/instruments and to USD prices via
/market-data/instruments/rates. Long, unleveraged positions become holdings; shorts and leveraged CFDs are skipped
(they are not ownership of the asset) and counted in the sync note.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Awaitable, Callable

import httpx

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError, merge_drafts
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    gather_limited,
    request_with_retry,
    skip_note,
)
from app.providers.prices.catalog import known

API = "https://public-api.etoro.com/api/v1"
PORTFOLIO = {"real": "/trading/info/portfolio", "demo": "/trading/info/demo/portfolio"}
INSTRUMENTS = "/market-data/instruments"
RATES = "/market-data/instruments/rates"
ID_BATCH = 50
SINGLE_RATE_CAP = 25
TYPE_CLASS = {5: "equity", 6: "etf", 10: "crypto"}
_KEY_RE = re.compile(r"^[A-Za-z0-9._~+/=-]{8,512}$")
_EXCHANGE_SUFFIXES = {
    "L",
    "DE",
    "PA",
    "AS",
    "MI",
    "MC",
    "SW",
    "BR",
    "HK",
    "TO",
    "T",
    "AX",
    "CO",
    "ST",
    "OL",
    "HE",
    "LS",
    "VI",
    "IR",
    "F",
    "WA",
    "SI",
    "NZ",
    "ZU",
    "NV",
    "LSE",
}


def _f(v) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def _i(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def etoro_yahoo(symbol: str) -> str:
    """'BRK.B' -> 'BRK-B' (share class); exchange suffixes ('BARC.L', 'SAP.DE') are kept."""
    s = symbol.upper().strip()
    head, dot, tail = s.rpartition(".")
    if dot and tail not in _EXCHANGE_SUFFIXES and len(tail) <= 2:
        return f"{head}-{tail}"
    return s


def _logo(images: list | None) -> str | None:
    imgs = [i for i in images or [] if isinstance(i, dict) and i.get("uri")]
    return max(imgs, key=lambda i: i.get("width") or 0)["uri"] if imgs else None


class EToroSource(BaseConnector):
    provider = "etoro"
    spec = ConnectorSpec(
        key="etoro",
        kind="broker",
        label="eToro",
        logo="https://www.google.com/s2/favicons?domain=etoro.com&sz=128",
        docs_url="https://api-portal.etoro.com/",
        fields=(
            FieldSpec("public_api_key", "Public API key", type="password", secret=True, help="x-api-key"),
            FieldSpec("user_key", "User key", type="password", secret=True, help="x-user-key (shown only once)"),
            FieldSpec("env", "Environment", type="select", options=("real", "demo"), default="real"),
        ),
        instructions=(
            "Uses eToro's official Public API; keys are free to create in your own eToro account.\n"
            "1. On etoro.com open Settings > Trading > API Key Management and click 'Create New Key'.\n"
            "2. Name it, choose the environment (Real or Demo) and select Read permission only (no Write).\n"
            "3. Confirm with the SMS code, then copy the Public API Key and the User Key (the User Key is shown only "
            "once).\n"
            "4. Paste both here and pick the same environment. Long, unleveraged positions (stocks, ETFs, crypto) "
            "are imported; short or leveraged CFD positions are skipped and counted in the sync note."
        ),
    )

    def __init__(self, ctx: ConnectorContext, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._http = ctx.http
        self._sleep = sleep

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        for name in ("public_api_key", "user_key"):
            if not _KEY_RE.match(values.get(name, "")):
                raise SourceError("The eToro keys look malformed; paste the Public API key and User key as shown")
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return "eToro (demo)" if values.get("env") == "demo" else "eToro"

    async def _get(self, creds: dict, path: str, params: dict | None = None, *, quiet_400: bool = False):
        headers = {
            "x-api-key": creds["public_api_key"],
            "x-user-key": creds["user_key"],
            "x-request-id": str(uuid.uuid4()),
        }
        try:
            r = await request_with_retry(
                self._http, "GET", API + path, headers=headers, params=params, sleep=self._sleep
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"eToro unreachable ({type(exc).__name__})") from exc
        if r.status_code in (401, 403):
            raise SourceError(
                f"eToro rejected the keys (HTTP {r.status_code}); check both keys, Read permission and environment"
            )
        if r.status_code == 429:
            raise SourceError("eToro rate limit hit, try again in a minute")
        if r.status_code == 400 and quiet_400:
            return None
        if r.status_code >= 400:
            raise SourceError(f"eToro returned HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as exc:
            raise SourceError("eToro returned an unreadable response") from exc

    async def _instruments(self, creds: dict, ids: list[int]) -> dict[int, dict]:
        out: dict[int, dict] = {}
        for i in range(0, len(ids), ID_BATCH):
            chunk = ids[i : i + ID_BATCH]
            data = await self._get(creds, INSTRUMENTS, {"instrumentIds": ",".join(map(str, chunk))})
            for row in (data or {}).get("instrumentDisplayDatas") or []:
                iid = _i(row.get("instrumentID"))
                if iid is not None:
                    out[iid] = row
        return out

    async def _rates(self, creds: dict, ids: list[int]) -> dict[int, dict]:
        out: dict[int, dict] = {}

        def take(data) -> None:
            for row in (data or {}).get("rates") or []:
                iid = _i(row.get("instrumentID"))
                if iid is not None:
                    out[iid] = row

        for i in range(0, len(ids), ID_BATCH):
            chunk = ids[i : i + ID_BATCH]
            data = await self._get(creds, RATES, {"instrumentIds": ",".join(map(str, chunk))}, quiet_400=True)
            if data is not None:
                take(data)
                continue
            # some deployments reject comma lists: one call per instrument (bounded, 60 req/min budget)
            singles = chunk[: max(0, SINGLE_RATE_CAP - len(out))]
            results = await gather_limited(
                3, [self._get(creds, RATES, {"instrumentIds": str(iid)}, quiet_400=True) for iid in singles]
            )
            for res in results:
                if not isinstance(res, BaseException):
                    take(res)
        return out

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        if not creds.get("public_api_key") or not creds.get("user_key"):
            raise SourceError("eToro needs the Public API key and the User key")
        env = creds.get("env") if creds.get("env") in PORTFOLIO else "real"
        data = await self._get(creds, PORTFOLIO[env])
        pf = (data or {}).get("clientPortfolio") or {}

        positions = list(pf.get("positions") or [])
        cash = _f(pf.get("credit")) or 0.0
        for m in pf.get("mirrors") or []:
            positions += list(m.get("positions") or [])
            cash += _f(m.get("availableAmount")) or 0.0

        skipped = {"short_or_leveraged": 0, "unidentified": 0}
        units: dict[int, float] = {}
        usd_value: dict[int, float] = {}
        for p in positions:
            iid = _i(p.get("instrumentID"))
            qty = _f(p.get("units")) or 0.0
            if iid is None or qty <= 0:
                continue
            if p.get("isBuy") is False or (_f(p.get("leverage")) or 1.0) > 1.0:
                skipped["short_or_leveraged"] += 1
                continue
            units[iid] = units.get(iid, 0.0) + qty
            v = _f(p.get("unitsBaseValueDollars"))
            if v:
                usd_value[iid] = usd_value.get(iid, 0.0) + v

        ids = sorted(units)
        meta = await self._instruments(creds, ids) if ids else {}
        rates = await self._rates(creds, ids) if ids else {}

        drafts: list[PositionDraft] = []
        for iid in ids:
            m = meta.get(iid)
            sym = str((m or {}).get("symbolFull") or "").upper().strip()
            if not sym:
                skipped["unidentified"] += 1
                continue
            qty = units[iid]
            r = rates.get(iid) or {}
            last = _f(r.get("lastExecution")) or _f(r.get("bid"))
            conv = _f(r.get("conversionRateBid")) or _f(r.get("conversionRateAsk"))
            price = last * conv if last and conv else (usd_value[iid] / qty if iid in usd_value else None)
            type_id = _i(m.get("instrumentTypeID"))
            cls = TYPE_CLASS.get(type_id or 0, "other")
            name = m.get("instrumentDisplayName") or None
            logo = _logo(m.get("images"))
            if cls == "crypto":
                base = sym.removesuffix("USD") if sym.endswith("USD") and len(sym) > 5 else sym
                info = known(base)
                key = info.price_key if info and info.price_key else f"yahoo:{base}-USD"
                drafts.append(
                    PositionDraft(
                        symbol=base,
                        quantity=qty,
                        name=name,
                        asset_class=info.asset_class if info else "crypto",
                        price_usd=price,
                        logo_url=logo,
                        price_key=key,
                    )
                )
            elif cls in ("equity", "etf"):
                drafts.append(
                    PositionDraft(
                        symbol=sym,
                        quantity=qty,
                        name=name,
                        asset_class=cls,
                        price_usd=price,
                        logo_url=logo,
                        price_key=f"yahoo:{etoro_yahoo(sym)}",
                    )
                )
            else:  # commodities, indices, currencies held as CFDs: priced from eToro's own rate
                if price is None:
                    skipped["unidentified"] += 1
                    continue
                drafts.append(
                    PositionDraft(
                        symbol=sym, quantity=qty, name=name, asset_class="other", price_usd=price, logo_url=logo
                    )
                )
        if cash > 0:
            drafts.append(
                PositionDraft(
                    symbol="USD", quantity=cash, name="Cash (USD)", asset_class="cash", price_usd=1.0, price_key="usd:1"
                )
            )
        return SyncResult(merge_drafts(drafts), note=skip_note(**skipped))
