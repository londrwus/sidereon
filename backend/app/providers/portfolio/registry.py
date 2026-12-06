"""Connector registry: builds every connector from one ConnectorContext and serves the catalog
(GET /api/accounts/providers). Adding a connector = a class with `provider`, `spec`, `prepare`, `fetch` + one line in
`_FACTORIES`. Optional modules that fail to import are skipped (logged), so one broken connector never takes the
others down.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from typing import Any

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.portfolio.connectors import (
    BaseConnector,
    Connector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    short,
)

log = logging.getLogger(__name__)

POLYMARKET_SPEC = ConnectorSpec(
    key="polymarket",
    kind="wallet",
    label="Polymarket",
    logo="https://www.google.com/s2/favicons?domain=polymarket.com&sz=128",
    docs_url="https://docs.polymarket.com",
    address_field="address",
    fields=(
        FieldSpec(
            "address",
            "Wallet or proxy address",
            help="Your Polymarket deposit/proxy address (Profile > copy address), 0x followed by 40 hex characters",
            placeholder="0x...",
        ),
    ),
    instructions=(
        "Paste the public address shown on your Polymarket profile. Open prediction-market positions are imported "
        "from Polymarket's free public Data API and repriced from live odds. No keys needed."
    ),
)


class PolymarketConnector(BaseConnector):
    """Catalog/validation wrapper around the existing PolymarketPositionsSource."""

    provider = "polymarket"
    spec = POLYMARKET_SPEC

    def __init__(self, ctx: ConnectorContext) -> None:
        from app.providers.portfolio.polymarket_positions import PolymarketPositionsSource

        self._source = PolymarketPositionsSource(ctx.http)

    def validate(self, values: dict[str, str]) -> dict[str, str]:
        from app.providers.portfolio.polymarket_positions import validate_evm_address

        values["address"] = validate_evm_address(values.get("address"))
        return values

    def default_label(self, values: dict[str, str]) -> str:
        return f"Polymarket {short(values.get('address') or '')}"

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        return await self._source.fetch(account)


def _solana(ctx: ConnectorContext) -> Connector:
    from app.providers.portfolio.solana_wallet import SolanaWalletSource

    return SolanaWalletSource(ctx.settings, ctx.http, ctx.jupiter)


def _trading212(ctx: ConnectorContext) -> Connector:
    from app.providers.portfolio.trading212 import Trading212Source

    return Trading212Source(ctx.http, ctx.yahoo)


def _by_path(path: str, *args: Any) -> Callable[[ConnectorContext], Connector]:
    module, cls = path.split(":")

    def build(ctx: ConnectorContext) -> Connector:
        return getattr(importlib.import_module(module), cls)(ctx, *args)

    return build


# catalog order = gallery order
_FACTORIES: list[tuple[str, Callable[[ConnectorContext], Connector]]] = [
    ("trading212", _trading212),
    ("ibkr", _by_path("app.providers.portfolio.ibkr_flex:IbkrFlexSource")),
    ("alpaca", _by_path("app.providers.portfolio.alpaca:AlpacaSource")),
    ("tradier", _by_path("app.providers.portfolio.tradier:TradierSource")),
    ("etoro", _by_path("app.providers.portfolio.etoro:EToroSource")),
    ("solana", _solana),
    ("evm", _by_path("app.providers.portfolio.evm_wallet:EvmWalletSource")),
    ("bitcoin", _by_path("app.providers.portfolio.bitcoin_wallet:BitcoinWalletSource")),
    ("polymarket", PolymarketConnector),
    ("phoenix", _by_path("app.providers.portfolio.phoenix_positions:PhoenixPositionsSource")),
    ("jupiter", _by_path("app.providers.portfolio.jupiter_predictions:JupiterPredictionsSource")),
    ("binance", _by_path("app.providers.portfolio.exchanges:CcxtExchangeSource", "binance")),
    ("coinbase", _by_path("app.providers.portfolio.exchanges:CcxtExchangeSource", "coinbase")),
    ("kraken", _by_path("app.providers.portfolio.exchanges:CcxtExchangeSource", "kraken")),
    ("okx", _by_path("app.providers.portfolio.exchanges:CcxtExchangeSource", "okx")),
    ("bybit", _by_path("app.providers.portfolio.exchanges:CcxtExchangeSource", "bybit")),
]


def build_connectors(ctx: ConnectorContext) -> dict[str, Connector]:
    out: dict[str, Connector] = {}
    for key, factory in _FACTORIES:
        try:
            conn = factory(ctx)
        except Exception:  # an optional connector failing to build must not break the others
            log.warning("connector %s unavailable", key, exc_info=True)
            continue
        if getattr(conn, "spec", None) is None or conn.spec.key != key:
            log.warning("connector %s has no matching spec; skipped", key)
            continue
        out[key] = conn
    return out


def catalog(connectors: dict[str, Connector]) -> list[dict[str, Any]]:
    return [c.spec.as_dict() for c in connectors.values()]


def request_values(spec: ConnectorSpec, credentials: dict[str, Any] | None, address: str | None,
                   api_key: str | None, api_secret: str | None) -> dict[str, Any]:
    """Merge the generic `credentials` dict with the legacy request fields (address / api_key / api_secret)."""
    values: dict[str, Any] = dict(credentials or {})
    names = {f.name for f in spec.fields}
    if address and spec.address_field:
        values.setdefault(spec.address_field, address)
    if api_key:
        if "api_key" not in names:
            raise SourceError(f"{spec.label} takes its fields in `credentials` (see GET /api/accounts/providers)")
        values.setdefault("api_key", api_key)
    if api_secret and "api_secret" in names:
        values.setdefault("api_secret", api_secret)
    return values
