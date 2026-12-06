"""Phoenix perp positions of a Solana wallet -> holdings (keyless `GET /v1/trader/state/{authority}`).

A perp is modelled as its exposure plus cash, so the risk engine sees the right sign and size:
  - each open position = `quantity` (signed base units, < 0 for a short) of the underlying at the mark price, valued
    quantity x mark (negative for a short) and repriced live from "phx:<SYMBOL>";
  - one "Phoenix cash" holding = equity - sum(quantity x mark) = collateral - sum(quantity x entry), which does not
    move with prices.
Both add up to the account's equity, and a short NVDA perp offsets an NVDA share in every event and in the
simulation. Holdings of this source are the only ones allowed below zero (services/portfolio.py, services/risk.py).
"""

from __future__ import annotations

import logging
from typing import Any

from app.providers.portfolio.base import PositionDraft, SourceAccount
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    short,
)
from app.providers.portfolio.solana_wallet import validate_address
from app.services.venues.phoenix import PerpMarket, PhoenixClient, TraderAccount

log = logging.getLogger(__name__)

PROVIDER = "phoenix"
MIN_CASH_USD = 0.01
LINK_MIN_EQUITY_USD = 1.0

SPEC = ConnectorSpec(
    key=PROVIDER,
    kind="wallet",
    label="Phoenix perps",
    logo="https://www.google.com/s2/favicons?domain=phoenix.trade&sz=128",
    docs_url="https://docs.phoenix.trade",
    address_field="address",
    fields=(
        FieldSpec("address", "Solana wallet address", help="The wallet you trade with on phoenix.trade",
                  placeholder="7xKX...q9Fz"),
    ),
    instructions=(
        "Paste the Solana wallet you trade with on Phoenix. Open perp positions join your portfolio: a short counts "
        "against what you own, so the forecast sees your protection. Read-only, from Phoenix's public API."
    ),
)


def _asset_class(market: PerpMarket | None, symbol: str) -> str:
    from app.services.matching import get_factor_graph

    row = get_factor_graph().tickers.get(symbol.upper())
    if row and row.get("class"):
        return str(row["class"])
    cls = market.asset_class if market else None
    return {"crypto": "crypto", "equities": "equity"}.get(cls or "", "other")


def position_drafts(trader: TraderAccount, markets: dict[str, PerpMarket]) -> list[PositionDraft]:
    by_sym: dict[str, float] = {}
    marks: dict[str, float] = {}
    for p in trader.positions:
        by_sym[p.symbol] = by_sym.get(p.symbol, 0.0) + p.qty
        marks[p.symbol] = p.mark
    drafts: list[PositionDraft] = []
    exposure = 0.0
    for sym, qty in by_sym.items():
        if abs(qty) < 1e-12:
            continue
        m = markets.get(sym)
        mark = marks[sym]
        exposure += qty * mark
        drafts.append(PositionDraft(
            symbol=sym, quantity=qty, name=f"{m.name if m else sym} perp · {'short' if qty < 0 else 'long'}",
            asset_class=_asset_class(m, sym), price_usd=mark, logo_url=m.logo if m else None, price_key=f"phx:{sym}",
        ))
    cash = trader.equity_usd - exposure
    if abs(cash) >= MIN_CASH_USD:
        drafts.append(PositionDraft(symbol="USDC", quantity=cash, name="Phoenix cash", asset_class="stablecoin",
                                    price_usd=1.0, price_key="usd:1"))
    return drafts


class PhoenixPositionsSource(BaseConnector):
    provider = PROVIDER
    spec = SPEC

    def __init__(self, ctx: ConnectorContext | None = None, client: PhoenixClient | None = None) -> None:
        self.client = client or PhoenixClient(http=ctx.http if ctx else None)

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        values["address"] = validate_address(values.get("address"))
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return f"Phoenix {short(values.get('address') or '')}"

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        from app.providers.portfolio.base import SourceError

        wallet = validate_address(account.address)
        try:
            trader = await self.client.trader(wallet, fresh=True)
            markets = await self.client.markets()
        except Exception as exc:
            raise SourceError("Phoenix is unreachable; try again shortly") from exc
        if not trader.registered:
            return SyncResult([], note="No Phoenix account for this wallet yet")
        drafts = position_drafts(trader, markets)
        n = len(trader.positions)
        note = f"{n} open perp{'s' if n != 1 else ''}" if n else "no open perps"
        if trader.risk_tier != "safe":
            note += f"; margin {trader.risk_tier}"
        return SyncResult(drafts, note=note)


async def link_wallets(service: Any, session: str, addresses: list[str], client: PhoenixClient | None = None,
                       explicit: bool = False) -> list[str]:
    """Add a Phoenix account for every wallet that trades on Phoenix (positions or equity) and is not linked yet;
    `explicit` (the user asked, e.g. right after protecting) links any registered wallet and resyncs linked ones.
    A Phoenix outage never fails the wallet sync that called it. Returns the new or resynced account ids."""
    from app.core.db import AccountRow, new_id

    client = client or PhoenixClient()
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
            trader = await client.trader(addr, fresh=explicit)
        except Exception:
            log.info("phoenix lookup for %s failed", addr[:6], exc_info=True)
            continue
        if not trader.registered:
            continue
        if not explicit and not trader.positions and trader.equity_usd < LINK_MIN_EQUITY_USD:
            continue
        acc = AccountRow(id=new_id("acc"), session=session, provider=PROVIDER, label=f"Phoenix {short(addr)}",
                         address=addr, status="syncing")
        service.db.accounts.add(acc)
        await service._sync_row(acc)
        linked[addr] = acc
        out.append(acc.id)
    return out
