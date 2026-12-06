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

import asyncio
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
_LINK_LOCKS: dict[str, asyncio.Lock] = {}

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
    """Exposure per market plus one cash leg; both sum to the account equity.

    A position alone in its isolated subaccount carries that subaccount's equity as its own collateral leg
    (`cash_usd` = subaccount equity - exposure), so it shows as what it is worth to you; the cash leg then only shows
    collateral no position holds. Entry, auto-close price and opening time travel along for P&L and the forecast."""
    by_sym: dict[str, list] = {}
    for p in trader.positions:
        by_sym.setdefault(p.symbol, []).append(p)
    drafts: list[PositionDraft] = []
    exposure = held = 0.0
    for sym, ps in by_sym.items():
        qty = sum(p.qty for p in ps)
        if abs(qty) < 1e-12:
            continue
        m = markets.get(sym)
        mark = ps[-1].mark
        value = qty * mark
        exposure += value
        one = ps[0] if len(ps) == 1 else None
        cash = one.sub_equity - value if one and one.isolated else None
        held += cash or 0.0
        drafts.append(PositionDraft(
            symbol=sym, quantity=qty, name=f"{m.name if m else sym} perp · {'short' if qty < 0 else 'long'}",
            asset_class=_asset_class(m, sym), price_usd=mark, logo_url=m.logo if m else None, price_key=f"phx:{sym}",
            entry_price=sum(p.entry * p.qty for p in ps) / qty if qty else None,
            exit_price=one.exit_price if one else None, cash_usd=cash, opened_at=one.opened_at if one else None,
        ))
    cash_leg = trader.equity_usd - exposure
    if abs(cash_leg) >= MIN_CASH_USD:
        drafts.append(PositionDraft(symbol="USDC", quantity=cash_leg, name="Phoenix cash", asset_class="stablecoin",
                                    price_usd=1.0, price_key="usd:1", cash_usd=-held if held else None))
    return drafts


class PhoenixPositionsSource(BaseConnector):
    provider = PROVIDER
    spec = SPEC

    def __init__(self, ctx: ConnectorContext | None = None, client: PhoenixClient | None = None) -> None:
        self.client = client or PhoenixClient(http=ctx.http if ctx else None)
        self._ctx = ctx

    async def _date_positions(self, trader: TraderAccount) -> None:
        """Opening time of isolated positions = block time of their subaccount's deposit (best-effort)."""
        if self._ctx is None or self._ctx.settings is None:
            return
        from app.providers.portfolio.solana_wallet import rpc_url

        times: dict[int, float | None] = {}
        for p in trader.positions:
            if p.deposit_slot and p.deposit_slot not in times:
                try:
                    r = await self._ctx.http.post(rpc_url(self._ctx.settings), json={
                        "jsonrpc": "2.0", "id": 1, "method": "getBlockTime", "params": [p.deposit_slot]}, timeout=6.0)
                    t = r.json().get("result")
                    times[p.deposit_slot] = float(t) if t else None
                except Exception:  # noqa: BLE001 - the date only refines the day's P&L
                    times[p.deposit_slot] = None
            if p.deposit_slot:
                p.opened_at = times.get(p.deposit_slot)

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
        await self._date_positions(trader)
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
    # one link pass per session at a time: overlapping wallet syncs would each see the wallet as unlinked and add it
    async with _LINK_LOCKS.setdefault(session, asyncio.Lock()):
        return await _link_wallets(service, session, addresses, client, explicit)


async def _link_wallets(service: Any, session: str, addresses: list[str], client: PhoenixClient | None,
                        explicit: bool) -> list[str]:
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
