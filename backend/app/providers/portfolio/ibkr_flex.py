"""Interactive Brokers via the free Flex Web Service (user-created Flex token + Activity Flex Query id).

Flow: SendRequest(t=token, q=query id) -> ReferenceCode -> GetStatement(t=token, q=reference) polled while IBKR is
still generating the statement (ErrorCode 1019 and friends). The statement XML's OpenPositions become holdings
(stocks/ETFs priced through Yahoo, options/futures summarised per underlying) and CashReport becomes cash per currency.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from urllib.parse import urlparse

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

log = logging.getLogger(__name__)

FLEX_BASE = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
SEND_URL = f"{FLEX_BASE}/SendRequest"
GET_URL = f"{FLEX_BASE}/GetStatement"
USER_AGENT = "Sidereon/1.0 (Python httpx)"
MAX_WAIT_S = 60.0
POLL_DELAYS = (1.0, 2.0, 3.0, 5.0, 5.0, 8.0, 8.0, 10.0, 10.0, 10.0)

# Retryable Flex error codes: statement generation in progress / temporarily unavailable / throttled.
RETRY_CODES = {"1001", "1004", "1005", "1006", "1007", "1008", "1009", "1018", "1019", "1021"}
ERROR_TEXT = {
    "1003": "IBKR says the statement is not available for this period",
    "1010": "IBKR legacy Flex queries are not supported; create an Activity Flex Query",
    "1011": "IBKR says the Flex service account is inactive",
    "1012": "IBKR Flex token has expired; generate a new token in Flex Web Service Configuration",
    "1013": "IBKR rejected the request because of the token's IP restriction",
    "1014": "IBKR Flex query id is invalid; check the query id of your Activity Flex Query",
    "1015": "IBKR Flex token is invalid; check the token in Flex Web Service Configuration",
    "1016": "IBKR says the account is invalid for this query",
    "1017": "IBKR reference code is invalid; try syncing again",
    "1018": "IBKR is rate-limiting Flex requests; try again in a minute",
    "1019": "IBKR is still generating the statement; try syncing again in a minute",
    "1020": "IBKR rejected the Flex request as invalid; check token and query id",
}

# IBKR listingExchange -> Yahoo suffix (US venues need none)
EXCHANGE_SUFFIX = {
    "LSE": ".L",
    "LSEETF": ".L",
    "LSEIOB1": ".L",
    "IBIS": ".DE",
    "IBIS2": ".DE",
    "XETRA": ".DE",
    "FWB": ".F",
    "FWB2": ".F",
    "GETTEX": ".DE",
    "TGATE": ".DE",
    "AEB": ".AS",
    "SBF": ".PA",
    "ENEXT.BE": ".BR",
    "BVME": ".MI",
    "BVME.ETF": ".MI",
    "BM": ".MC",
    "EBS": ".SW",
    "SWX": ".SW",
    "VIRTX": ".SW",
    "TSE": ".TO",
    "VENTURE": ".V",
    "ASX": ".AX",
    "SEHK": ".HK",
    "TSEJ": ".T",
    "SFB": ".ST",
    "KFX": ".CO",
    "OSE": ".OL",
    "HEX": ".HE",
    "VSE": ".VI",
    "ISED": ".IR",
    "BVL": ".LS",
    "WSE": ".WA",
    "SGX": ".SI",
    "NZE": ".NZ",
}
DERIVATIVES = {"OPT", "FOP", "FUT", "WAR", "IOPT", "CFD", "FSFOP"}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9]{8,64}$")
_QUERY_RE = re.compile(r"^\d{1,12}$")


def _f(v: str | None) -> float | None:
    if v is None or str(v).strip() == "":
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def safe_xml(text: str) -> ET.Element:
    """Parse untrusted XML; DOCTYPE/ENTITY declarations are rejected (no entity expansion attacks)."""
    head = text.lstrip("﻿ \r\n\t")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", head, re.IGNORECASE):
        raise SourceError("IBKR returned an unexpected document")
    try:
        return ET.fromstring(head)
    except ET.ParseError as exc:
        raise SourceError("IBKR returned unreadable XML") from exc


def yahoo_symbol(symbol: str, exchange: str | None) -> tuple[str, str]:
    """('BRK B', 'NYSE') -> ('BRK.B', 'BRK-B'); ('VUSA', 'LSEETF') -> ('VUSA', 'VUSA.L')."""
    base = " ".join(symbol.strip().upper().split())
    suffix = EXCHANGE_SUFFIX.get((exchange or "").upper(), "")
    if suffix:
        ysym = base.replace(" ", "-").rstrip(".") + suffix
        return base.replace(" ", "."), ysym
    return base.replace(" ", "."), base.replace(" ", "-").replace(".", "-")


def _underlying(row: dict[str, str]) -> str:
    und = (row.get("underlyingSymbol") or "").strip()
    if und:
        return und.upper()
    sym = (row.get("symbol") or "").strip()
    return (sym.split()[0] if sym else "DERIV").upper()


def _rows_dedup(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """SUMMARY rows win over LOT rows for the same position; LOT-only positions are kept (summed later)."""

    def key(r: dict[str, str]) -> tuple:
        return (r.get("accountId", ""), r.get("conid") or r.get("symbol", ""), r.get("currency", ""))

    has_summary = {key(r) for r in rows if (r.get("levelOfDetail") or "SUMMARY").upper() == "SUMMARY"}
    out = []
    for r in rows:
        lvl = (r.get("levelOfDetail") or "SUMMARY").upper()
        if lvl == "SUMMARY" or (lvl == "LOT" and key(r) not in has_summary):
            out.append(r)
    return out


class IbkrFlexSource(BaseConnector):
    provider = "ibkr"
    spec = ConnectorSpec(
        key="ibkr",
        kind="broker",
        label="Interactive Brokers",
        logo="https://www.google.com/s2/favicons?domain=interactivebrokers.com&sz=128",
        docs_url="https://www.interactivebrokers.com/campus/ibkr-api-page/flex-web-service/",
        fields=(
            FieldSpec(
                "token",
                "Flex Web Service token",
                type="password",
                secret=True,
                help="Settings > Account Settings > Reporting > Flex Web Service Configuration",
            ),
            FieldSpec(
                "query_id",
                "Flex Query ID",
                help="The numeric id of your Activity Flex Query (Performance & Reports > Flex Queries)",
                placeholder="123456",
            ),
        ),
        instructions=(
            "Free, read-only access through IBKR's Flex Web Service (no trading permissions).\n"
            "1. In Client Portal open Performance & Reports > Flex Queries and create an Activity Flex Query.\n"
            "2. Add the sections 'Open Positions' (Options: Summary) and 'Cash Report'; set Format = XML and "
            "Period = Last Business Day. Save it and copy its Query ID.\n"
            "3. Open Settings > Account Settings > Reporting > Flex Web Service Configuration, enable the Flex Web "
            "Service and generate a token (choose a validity of up to 1 year; an IP restriction is optional).\n"
            "4. Paste the token and the Query ID here. The token can only download your reports: it cannot trade "
            "or move money. Positions refresh with each sync (IBKR statements are end-of-day)."
        ),
    )

    def __init__(self, ctx: ConnectorContext, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._http = ctx.http
        self._yahoo = ctx.yahoo
        self._sleep = sleep
        self.max_wait_s = MAX_WAIT_S

    # ------------------------------------------------------------------ form
    def validate(self, values: dict[str, str]) -> dict[str, str]:
        token = values.get("token", "").replace(" ", "")
        query = values.get("query_id", "").replace(" ", "")
        if not _TOKEN_RE.match(token):
            raise SourceError("The IBKR Flex token should be 8-64 letters/digits")
        if not _QUERY_RE.match(query):
            raise SourceError("The IBKR Flex Query ID should be digits only")
        return {"token": token, "query_id": query}

    # ------------------------------------------------------------------ Flex web service
    async def _get(self, url: str, params: dict[str, str]) -> str:
        try:
            r = await request_with_retry(
                self._http, "GET", url, params=params, headers={"User-Agent": USER_AGENT}, sleep=self._sleep
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"IBKR Flex service unreachable ({type(exc).__name__})") from exc
        if r.status_code >= 400:
            raise SourceError(f"IBKR Flex service returned HTTP {r.status_code}")
        return r.text

    @staticmethod
    def _status(root: ET.Element) -> tuple[str, str | None, str | None]:
        return (
            (root.findtext("Status") or "").strip(),
            (root.findtext("ErrorCode") or "").strip() or None,
            (root.findtext("ErrorMessage") or "").strip() or None,
        )

    @staticmethod
    def _error(code: str | None, message: str | None) -> SourceError:
        if code in ERROR_TEXT:
            return SourceError(ERROR_TEXT[code])
        return SourceError(f"IBKR Flex error {code or '?'}: {(message or 'unknown')[:160]}")

    async def _statement(self, token: str, query_id: str) -> ET.Element:
        deadline = time.monotonic() + self.max_wait_s
        attempt = 0
        while True:
            root = safe_xml(await self._get(SEND_URL, {"t": token, "q": query_id, "v": "3"}))
            status, code, msg = self._status(root)
            if status.lower() == "success":
                break
            if code in RETRY_CODES and time.monotonic() < deadline and attempt < len(POLL_DELAYS):
                await self._sleep(POLL_DELAYS[attempt])
                attempt += 1
                continue
            raise self._error(code, msg)
        ref = (root.findtext("ReferenceCode") or "").strip()
        if not ref:
            raise SourceError("IBKR did not return a reference code")
        url = (root.findtext("Url") or "").strip()
        host = urlparse(url).hostname or ""
        get_url = url if url.startswith("https://") and host.endswith("interactivebrokers.com") else GET_URL

        attempt = 0
        while True:
            root = safe_xml(await self._get(get_url, {"t": token, "q": ref, "v": "3"}))
            if root.tag == "FlexQueryResponse":
                return root
            status, code, msg = self._status(root)
            if code in RETRY_CODES and time.monotonic() < deadline and attempt < len(POLL_DELAYS):
                await self._sleep(POLL_DELAYS[attempt])
                attempt += 1
                continue
            raise self._error(code, msg)

    # ------------------------------------------------------------------ mapping
    async def _fx(self, currency: str, fx_to_base: float | None, base: str | None, cache: dict) -> float | None:
        ccy = (currency or "USD").upper()
        if ccy == "USD":
            return 1.0
        if base == "USD" and fx_to_base:
            return fx_to_base
        if ccy not in cache:
            rate = None
            if self._yahoo is not None:
                try:
                    rate = await self._yahoo.fx_to_usd(ccy)
                except Exception:  # noqa: BLE001 - fx is best-effort, fall back below
                    rate = None
            if rate is None and fx_to_base and base and self._yahoo is not None:
                try:
                    base_fx = await self._yahoo.fx_to_usd(base)
                except Exception:  # noqa: BLE001
                    base_fx = None
                rate = base_fx * fx_to_base if base_fx else None
            cache[ccy] = rate
        return cache[ccy]

    async def parse_statement(self, root: ET.Element) -> SyncResult:
        drafts: list[PositionDraft] = []
        derivs: dict[str, float] = {}
        skipped = {"short_derivatives": 0, "unpriced": 0, "negative_cash": 0}
        fx_cache: dict[str, float | None] = {}
        statements = root.findall(".//FlexStatement") or [root]
        for st in statements:
            info = st.find("AccountInformation")
            base = (info.get("currency") if info is not None else None) or None
            base = base.upper() if base else None

            rows = [dict(p.attrib) for p in st.iter("OpenPosition")]
            for r in _rows_dedup(rows):
                cat = (r.get("assetCategory") or "STK").upper()
                qty = _f(r.get("position")) or 0.0
                if qty == 0 or cat == "CASH":
                    continue  # FX positions duplicate the cash report
                fx = await self._fx(r.get("currency") or "USD", _f(r.get("fxRateToBase")), base, fx_cache)
                mark = _f(r.get("markPrice"))
                value = _f(r.get("positionValue"))
                if cat in DERIVATIVES:
                    if value is None and mark is not None:
                        value = mark * qty * (_f(r.get("multiplier")) or 1.0)
                    if value is None or fx is None:
                        skipped["unpriced"] += 1
                        continue
                    label = f"{_underlying(r)} {'FUT' if cat == 'FUT' else 'OPT'}"
                    derivs[label] = derivs.get(label, 0.0) + value * fx
                    continue
                price_usd = None
                if mark is not None and fx is not None:
                    price_usd = mark * fx
                elif value is not None and fx is not None:
                    price_usd = value * fx / qty
                if cat in ("STK", "ETF"):
                    sym, ysym = yahoo_symbol(r.get("symbol") or "", r.get("listingExchange"))
                    if not sym:
                        continue
                    is_etf = cat == "ETF" or (r.get("subCategory") or "").upper() == "ETF"
                    drafts.append(
                        PositionDraft(
                            symbol=sym,
                            quantity=qty,
                            name=(r.get("description") or "").strip() or None,
                            asset_class="etf" if is_etf else None,
                            price_usd=price_usd,
                            price_key=f"yahoo:{ysym}",
                        )
                    )
                else:  # bonds, funds, commodities: value from the statement
                    if price_usd is None:
                        skipped["unpriced"] += 1
                        continue
                    drafts.append(
                        PositionDraft(
                            symbol=(r.get("symbol") or r.get("isin") or cat).strip().upper()[:24],
                            quantity=qty,
                            name=(r.get("description") or "").strip() or None,
                            asset_class="other",
                            price_usd=price_usd,
                        )
                    )

            for c in st.iter("CashReportCurrency"):
                ccy = (c.get("currency") or "").upper()
                if not ccy or ccy == "BASE_SUMMARY" or len(ccy) != 3:
                    continue
                amount = _f(c.get("endingCash"))
                if amount is None:
                    amount = _f(c.get("endingSettledCash"))
                if not amount:
                    continue
                if amount < 0:
                    skipped["negative_cash"] += 1
                    continue
                fx = await self._fx(ccy, _f(c.get("fxRateToBase")), base, fx_cache)
                drafts.append(
                    PositionDraft(
                        symbol=ccy,
                        quantity=amount,
                        name=f"Cash ({ccy})",
                        asset_class="cash",
                        price_usd=fx,
                        price_key="usd:1" if ccy == "USD" else f"yahoo:{ccy}USD=X",
                    )
                )

        for label, value in derivs.items():
            if value <= 0:
                skipped["short_derivatives"] += 1
                continue
            drafts.append(
                PositionDraft(
                    symbol=label,
                    quantity=1.0,
                    name=f"{label.split()[0]} {'futures' if label.endswith('FUT') else 'options'} (summarised)",
                    asset_class="other",
                    price_usd=value,
                )
            )
        return SyncResult(merge_drafts(drafts), note=skip_note(**skipped))

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        token, query = creds.get("token"), creds.get("query_id")
        if not token or not query:
            raise SourceError("Interactive Brokers needs a Flex token and a Flex Query ID")
        root = await self._statement(str(token), str(query))
        if root.find(".//OpenPositions") is None and root.find(".//CashReport") is None:
            raise SourceError("The Flex Query has no 'Open Positions' or 'Cash Report' section; add them and retry")
        return await self.parse_statement(root)
