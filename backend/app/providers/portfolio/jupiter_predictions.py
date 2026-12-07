"""Jupiter prediction-market positions of a Solana wallet -> prediction holdings (keyless
`GET api.jup.ag/prediction/v1/positions?ownerPubkey=`).

Jupiter lists Polymarket and Kalshi markets ("POLY-691340", "KALSHI-<ticker>"); each position links to the same
market our index holds ("polymarket:691340", "kalshi:<ticker>") so it joins the event model and the forecast.
A position is its shares at the price they sell for now; the cost basis (fees included) gives its P&L. A settled
winning position is worth its payout until claimed. Like Phoenix, a Solana wallet that holds bets brings them along as
a linked account (`link_wallets`).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    short,
)
from app.providers.portfolio.solana_wallet import validate_address

log = logging.getLogger(__name__)

PROVIDER = "jupiter"
API = "https://api.jup.ag/prediction/v1"
PAGE = 50
MAX_PAGES = 10
MIN_VALUE_USD = 0.01
_LINK_LOCKS: dict[str, asyncio.Lock] = {}

SPEC = ConnectorSpec(
    key=PROVIDER,
    kind="wallet",
    label="Jupiter prediction bets",
    logo="https://www.google.com/s2/favicons?domain=jup.ag&sz=128",
    docs_url="https://jup.ag/prediction",
    address_field="address",
    fields=(
        FieldSpec("address", "Solana wallet address", help="The wallet you bet with on jup.ag",
                  placeholder="7xKX...q9Fz"),
    ),
    instructions=(
        "Paste the Solana wallet you place prediction bets with on Jupiter. Open bets join your portfolio at what they "
        "sell for now, with their cost and payout. Read-only, from Jupiter's public API."
    ),
)


def _usd(micro: Any) -> float | None:
    try:
        return float(micro) / 1e6
    except (TypeError, ValueError):
        return None


def index_market_id(jup_market_id: str) -> str | None:
    """Jupiter market id -> our market index id: POLY-691340 -> polymarket:691340, KALSHI-X -> kalshi:X."""
    prefix, _, rest = (jup_market_id or "").partition("-")
    if not rest:
        return None
    return {"POLY": f"polymarket:{rest}", "KALSHI": f"kalshi:{rest}"}.get(prefix.upper())


def position_draft(row: dict) -> PositionDraft | None:
    try:
        shares = float(row.get("contractsDecimal") or (float(row.get("contractsMicro") or 0) / 1e6))
    except (TypeError, ValueError):
        return None
    if shares <= 0:
        return None
    yes = bool(row.get("isYes"))
    if row.get("claimable"):
        price = (_usd(row.get("payoutUsd")) or 0.0) / shares  # settled and won: worth its payout until claimed
    else:
        price = _usd(row.get("sellPriceUsd")) or _usd(row.get("markPriceUsd")) or 0.0
    if price * shares < MIN_VALUE_USD:
        return None  # settled and lost, or nothing anyone would pay
    cost = (_usd(row.get("totalCostUsd")) or 0.0) + (_usd(row.get("feesPaidUsd")) or 0.0)
    ev = row.get("eventMetadata") or {}
    mk = row.get("marketMetadata") or {}
    title = str(ev.get("title") or mk.get("title") or "Prediction bet").strip()
    sub = str(mk.get("title") or "").strip()
    name = f"{title} · {sub}" if sub and sub.lower() not in title.lower() else title
    market_id = index_market_id(str(row.get("marketId") or ""))
    opened = row.get("openedAt")
    return PositionDraft(
        symbol="YES" if yes else "NO",
        quantity=shares,
        name=name,
        asset_class="prediction",
        price_usd=price,
        logo_url=ev.get("imageUrl") or None,
        # live: what the shares sell for on Jupiter now (its bid; odds mids overstate a holding) via JupiterBetPrices
        price_key=f"jpm:{row['marketId']}:{'yes' if yes else 'no'}" if row.get("marketId") and not row.get("claimable") else None,
        market_id=market_id,
        entry_price=cost / shares if cost > 0 else None,
        opened_at=float(opened) if isinstance(opened, int | float) and opened > 0 else None,
    )


class JupiterPredictionsSource(BaseConnector):
    provider = PROVIDER
    spec = SPEC

    def __init__(self, ctx: ConnectorContext | None = None, http: httpx.AsyncClient | None = None) -> None:
        self._http = http or (ctx.http if ctx else None) or httpx.AsyncClient(timeout=10.0)

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        values["address"] = validate_address(values.get("address"))
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return f"Jupiter bets {short(values.get('address') or '')}"

    async def positions(self, wallet: str) -> list[dict]:
        rows: list[dict] = []
        for page in range(MAX_PAGES):
            r = await self._http.get(f"{API}/positions", params={
                "ownerPubkey": wallet, "start": page * PAGE, "end": (page + 1) * PAGE}, timeout=10.0)
            r.raise_for_status()
            body = r.json()
            rows.extend(x for x in body.get("data") or [] if isinstance(x, dict))
            if not (body.get("pagination") or {}).get("hasNext"):
                break
        return rows

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        wallet = validate_address(account.address)
        try:
            rows = await self.positions(wallet)
        except httpx.HTTPStatusError as exc:
            raise SourceError(f"Jupiter rejected the request ({exc.response.status_code})") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceError("Jupiter is unreachable; try again shortly") from exc
        drafts = [d for r in rows if (d := position_draft(r))]
        drafts.sort(key=lambda d: -(d.price_usd or 0.0) * d.quantity)
        n = len(drafts)
        return SyncResult(drafts, note=f"{n} open bet{'s' if n != 1 else ''}" if n else "no open bets")


async def link_wallets(service: Any, session: str, addresses: list[str], source: JupiterPredictionsSource | None = None,
                       explicit: bool = False) -> list[str]:
    """Add a Jupiter bets account for every wallet that holds open bets and is not linked yet (`explicit`: resync the
    linked ones too). One pass per session at a time, so overlapping wallet syncs cannot add it twice."""
    async with _LINK_LOCKS.setdefault(session, asyncio.Lock()):
        return await _link_wallets(service, session, addresses, source, explicit)


async def _link_wallets(service: Any, session: str, addresses: list[str], source: JupiterPredictionsSource | None,
                        explicit: bool) -> list[str]:
    from app.core.db import AccountRow, new_id

    source = source or service.connectors.get(PROVIDER) or JupiterPredictionsSource()
    linked = {a.address: a for a in service.db.accounts.list(session) if a.provider == PROVIDER}
    out: list[str] = []
    for addr in addresses:
        if not addr:
            continue
        if addr in linked:
            if explicit:
                await service._sync_row(linked[addr])
                out.append(linked[addr].id)
            continue
        try:
            rows = await source.positions(addr)
        except Exception:
            log.info("jupiter positions lookup for %s failed", addr[:6], exc_info=True)
            continue
        if not any(position_draft(r) for r in rows):
            continue
        acc = AccountRow(id=new_id("acc"), session=session, provider=PROVIDER, label=f"Jupiter bets {short(addr)}",
                         address=addr, status="syncing")
        service.db.accounts.add(acc)
        await service._sync_row(acc)
        linked[addr] = acc
        out.append(acc.id)
    return out


class JupiterBetPrices:
    """Price provider for "jpm:<Jupiter market id>:<yes|no>" keys: the price one share sells for on Jupiter now
    (`pricing.sellYesPriceUsd` / `sellNoPriceUsd`, micro-USD). Shares the process-wide Jupiter throttle; cached 20 s."""

    scheme = "jpm"
    TTL_S = 20

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._http = http

    async def _pricing(self, market_id: str) -> dict:
        from app.core.cache import cached
        from app.providers.markets.polymarket import jupiter_throttle

        async def fetch() -> dict:
            http = self._http or httpx.AsyncClient(timeout=10.0)
            async with jupiter_throttle:
                r = await http.get(f"{API}/markets/{market_id}", timeout=10.0)
            r.raise_for_status()
            return (r.json() or {}).get("pricing") or {}

        return await cached(f"jpm:pricing:{market_id}", self.TTL_S, fetch)

    async def quotes(self, ids: list[str]) -> dict:
        from app.providers.prices.base import Quote

        out: dict = {}
        by_market: dict[str, list[str]] = {}
        for ident in ids:
            market_id, _, side = ident.rpartition(":")
            if market_id and side in ("yes", "no"):
                by_market.setdefault(market_id, []).append(ident)
        results = await asyncio.gather(*(self._pricing(m) for m in by_market), return_exceptions=True)
        for (market_id, idents), pricing in zip(by_market.items(), results):
            if isinstance(pricing, BaseException):
                log.info("jupiter pricing for %s failed: %s", market_id, pricing)
                continue
            for ident in idents:
                px = _usd(pricing.get("sellYesPriceUsd" if ident.endswith(":yes") else "sellNoPriceUsd"))
                if px is not None and 0 < px <= 1:
                    out[ident] = Quote(price_usd=px)
        return out
