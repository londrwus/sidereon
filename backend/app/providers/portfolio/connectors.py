"""Connector contract: a portfolio source that also describes itself for the connectors gallery.

A connector is a `PortfolioSource` (fetch -> PositionDraft list) plus a `ConnectorSpec` (catalog entry: kind, label,
logo, form fields, instructions) and `prepare()` (validates the user's form values into what is persisted: a public
address and/or a credentials dict that the PortfolioService encrypts). All connectors are free: official public APIs or
open-source libraries with the user's own read-only keys, no paid aggregators.

Connector classes take one `ConnectorContext` so the registry can build them uniformly.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError

log = logging.getLogger(__name__)

Kind = Literal["broker", "wallet", "exchange"]
FieldType = Literal["text", "password", "textarea", "select"]
MAX_FIELD_LEN = 4096
MAX_ADDRESSES = 25


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    type: FieldType = "text"
    secret: bool = False
    help: str = ""
    required: bool = True
    options: tuple[str, ...] | None = None
    placeholder: str | None = None
    default: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "label": self.label,
            "type": self.type,
            "secret": self.secret,
            "help": self.help,
            "required": self.required,
        }
        if self.options:
            out["options"] = list(self.options)
        if self.placeholder:
            out["placeholder"] = self.placeholder
        if self.default is not None:
            out["default"] = self.default
        return out


@dataclass(frozen=True)
class ConnectorSpec:
    key: str
    kind: Kind
    label: str
    fields: tuple[FieldSpec, ...]
    instructions: str
    logo: str | None = None
    docs_url: str | None = None
    free: bool = True
    # name of the (non-secret) field persisted as the account's public `address` (wallets); None for key-based ones
    address_field: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "label": self.label,
            "logo": self.logo,
            "fields": [f.as_dict() for f in self.fields],
            "instructions": self.instructions,
            "docs_url": self.docs_url,
            "free": self.free,
        }


@dataclass
class PreparedAccount:
    """Validated connect form: what gets persisted (credentials are encrypted at rest by the service)."""

    label: str
    address: str | None = None
    credentials: dict[str, Any] | None = None


class SyncResult(list):
    """list[PositionDraft] plus a user-facing note about what was skipped ("3 dust, 120 spam tokens hidden")."""

    def __init__(self, items=(), note: str | None = None) -> None:
        super().__init__(items)
        self.note = note


@dataclass
class ConnectorContext:
    """Shared collaborators handed to every connector (built once by the PortfolioService)."""

    settings: Any
    http: httpx.AsyncClient
    yahoo: Any = None  # YahooPrices: fx_to_usd(), quotes()
    coingecko: Any = None  # CoinGeckoPrices
    jupiter: Any = None  # JupiterPrices: quotes(), token_meta()
    prices: Any = None  # PriceBook: quotes(["yahoo:AAPL", "cg:bitcoin", ...])
    extra: dict[str, Any] = field(default_factory=dict)


class Connector(Protocol):
    provider: str
    spec: ConnectorSpec

    def prepare(self, values: dict[str, Any], label: str | None) -> PreparedAccount: ...

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]: ...


# ---------------------------------------------------------------------------------------------- form helpers
def clean_values(spec: ConnectorSpec, values: dict[str, Any]) -> dict[str, str]:
    """Strip, bound and check required fields; unknown keys are dropped. Raises SourceError naming the field."""
    out: dict[str, str] = {}
    for f in spec.fields:
        raw = values.get(f.name)
        val = "" if raw is None else str(raw).strip()
        if len(val) > MAX_FIELD_LEN:
            raise SourceError(f"{f.label} is too long")
        if not val and f.default is not None:
            val = f.default
        if f.options and val and val not in f.options:
            raise SourceError(f"{f.label} must be one of: {', '.join(f.options)}")
        if not val:
            if f.required:
                raise SourceError(f"{spec.label} needs {f.label}")
            continue
        out[f.name] = val
    return out


def split_addresses(raw: str | None) -> list[str]:
    """'a, b\\nc' -> ['a', 'b', 'c'] (order kept, duplicates dropped)."""
    parts = [p.strip() for p in re.split(r"[\s,;]+", raw or "") if p.strip()]
    seen: dict[str, None] = {}
    for p in parts:
        seen.setdefault(p, None)
    out = list(seen)
    if len(out) > MAX_ADDRESSES:
        raise SourceError(f"At most {MAX_ADDRESSES} addresses per account")
    return out


def short(addr: str) -> str:
    return f"{addr[:4]}…{addr[-4:]}" if len(addr) > 10 else addr


class BaseConnector:
    """Default `prepare`: required/option checks; the address field (if any) becomes the account address, every
    other field goes to the encrypted credentials. Override `validate` for provider-specific checks."""

    provider: str = ""
    spec: ConnectorSpec

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return self.spec.label

    def prepare(self, values: dict[str, Any], label: str | None) -> PreparedAccount:
        vals = self.validate(clean_values(self.spec, values))
        address = vals.pop(self.spec.address_field, None) if self.spec.address_field else None
        creds = vals or None
        lbl = (label or "").strip()[:80] or self.default_label({**vals, **({"address": address} if address else {})})
        return PreparedAccount(label=lbl, address=address, credentials=creds)


# ---------------------------------------------------------------------------------------------- HTTP helpers
RETRY_STATUS = {429, 500, 502, 503, 504}


async def request_with_retry(
    http: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    attempts: int = 4,
    base_delay: float = 0.6,
    max_delay: float = 8.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    **kwargs: Any,
) -> httpx.Response:
    """HTTP call with exponential backoff (+ jitter) on 429/5xx and transport errors; honours Retry-After and
    x-ratelimit-reset (unix seconds). Returns the last response (callers map status codes), raises
    httpx.HTTPError only when every attempt failed at the transport level."""
    last_exc: Exception | None = None
    resp: httpx.Response | None = None
    for i in range(attempts):
        try:
            resp = await http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:  # timeouts, connection resets
            last_exc = exc
            resp = None
        else:
            if resp.status_code not in RETRY_STATUS:
                return resp
        if i == attempts - 1:
            break
        delay = min(max_delay, base_delay * (2**i)) * (0.75 + random.random() * 0.5)
        if resp is not None:
            delay = max(delay, min(max_delay, _retry_after(resp)))
        await sleep(delay)
    if resp is not None:
        return resp
    assert last_exc is not None
    raise last_exc


def _retry_after(resp: httpx.Response) -> float:
    import time

    ra = resp.headers.get("retry-after")
    if ra:
        try:
            return max(0.0, float(ra))
        except ValueError:
            pass
    reset = resp.headers.get("x-ratelimit-reset")
    if reset:
        try:
            r = float(reset)
            return max(0.0, r - time.time()) if r > 1e9 else max(0.0, r)
        except ValueError:
            pass
    return 0.0


async def gather_limited[T](n: int, coros: list[Awaitable[T]]) -> list[T | BaseException]:
    """asyncio.gather with at most n in flight; exceptions are returned, not raised."""
    sem = asyncio.Semaphore(n)

    async def run(c: Awaitable[T]) -> T:
        async with sem:
            return await c

    return await asyncio.gather(*(run(c) for c in coros), return_exceptions=True)


def skip_note(**counts: int) -> str | None:
    """skip_note(dust=3, spam=12) -> '3 dust, 12 spam hidden' (zero counts omitted)."""
    parts = [f"{v} {k.replace('_', ' ')}" for k, v in counts.items() if v]
    return (", ".join(parts) + " hidden") if parts else None
