"""Centralised exchanges through CCXT (open source, MIT): Binance, Coinbase Advanced, Kraken, OKX, Bybit.

The user creates a READ-ONLY API key on the exchange (no trading, no withdrawals) and pastes it here; we call
`fetch_balance()` (plus the funding wallet where the exchange keeps one) and turn every non-zero asset into a holding.
Exchange asset codes are normalised (Kraken XXBT/XBT -> BTC, staking suffixes like ETH2.S / DOT.F -> base asset),
known coins/stablecoins/fiat get their catalog price key, the rest a Yahoo `<SYM>-USD` fallback plus the exchange's own
USDT/USD ticker price. Dust under $1 and unpriceable leftovers are hidden and counted in the account note.

Errors never echo CCXT's message text (it can contain signed request URLs); only the exception type is reported.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorContext,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    skip_note,
)
from app.providers.prices.catalog import CASH_SYMBOLS, STABLE_SYMBOLS, known

log = logging.getLogger(__name__)

EXCHANGE_KEYS = ("binance", "coinbase", "kraken", "okx", "bybit")
MIN_VALUE_USD = 1.0
TIMEOUT_MS = 15_000
_CG = "https://coin-images.coingecko.com/markets/images"

_KEY = FieldSpec("api_key", "API key", type="password", secret=True, help="Read-only API key")
_SECRET = FieldSpec("secret", "API secret", type="password", secret=True, help="Shown once when the key is created")

_RO = (
    "Give the key READ permission only: no trading, no withdrawals, no transfers. Optionally restrict it to this "
    "server's IP. Keys are stored encrypted and never shown again."
)

SPECS: dict[str, ConnectorSpec] = {
    "binance": ConnectorSpec(
        key="binance",
        kind="exchange",
        label="Binance",
        logo=f"{_CG}/52/large/binance.jpg",
        docs_url="https://www.binance.com/en/support/faq/how-to-create-api-keys-on-binance-360002502072",
        fields=(_KEY, _SECRET),
        instructions=(
            "Binance > Profile > API Management > Create API > System generated. Keep only 'Enable Reading' "
            "ticked (leave Spot & Margin trading, Futures and Withdrawals off). " + _RO + " Spot and Funding "
            "wallets are read; Binance.US accounts are not supported by this connector."
        ),
    ),
    "coinbase": ConnectorSpec(
        key="coinbase",
        kind="exchange",
        label="Coinbase",
        logo=f"{_CG}/23/large/Coinbase_Coin_Primary.png",
        docs_url="https://docs.cdp.coinbase.com/coinbase-app/authentication-authorization/api-key-authentication",
        fields=(
            FieldSpec(
                "api_key",
                "API key name",
                type="text",
                secret=True,
                help="Looks like organizations/<org-id>/apiKeys/<key-id>",
                placeholder="organizations/…/apiKeys/…",
            ),
            FieldSpec(
                "secret",
                "Private key",
                type="textarea",
                secret=True,
                help="The full EC private key, including the BEGIN/END lines",
                placeholder="-----BEGIN EC PRIVATE KEY-----",
            ),
        ),
        instructions=(
            "Coinbase Developer Platform (portal.cdp.coinbase.com) > API keys > Create API key (Secret API key, "
            "ECDSA). Select your portfolio and give it 'View' permission only (no Trade, no Transfer). Paste the key "
            "name and the whole private key. " + _RO
        ),
    ),
    "kraken": ConnectorSpec(
        key="kraken",
        kind="exchange",
        label="Kraken",
        logo=f"{_CG}/29/large/kraken.jpg",
        docs_url="https://support.kraken.com/articles/360000919966-how-to-create-an-api-key",
        fields=(_KEY, FieldSpec("secret", "Private key", type="password", secret=True, help="Kraken's private key")),
        instructions=(
            "Kraken > Settings > Connections & API > Create API key. Tick only 'Query Funds' (and optionally "
            "'Query Open Orders & Trades'); leave deposits, withdrawals and trading unticked. " + _RO + " Staked and "
            "opt-in rewards balances are counted as the underlying coin."
        ),
    ),
    "okx": ConnectorSpec(
        key="okx",
        kind="exchange",
        label="OKX",
        logo=f"{_CG}/96/large/WeChat_Image_20220117220452.png",
        docs_url="https://www.okx.com/docs-v5/en/#overview-v5-api-key-creation",
        fields=(
            _KEY,
            _SECRET,
            FieldSpec(
                "password", "Passphrase", type="password", secret=True, help="The passphrase you set for the key"
            ),
        ),
        instructions=(
            "OKX > Profile > API keys > Create API key (API trading). Set a passphrase and choose 'Read' permission "
            "only (not Trade, not Withdraw). " + _RO + " Trading and Funding accounts are read."
        ),
    ),
    "bybit": ConnectorSpec(
        key="bybit",
        kind="exchange",
        label="Bybit",
        logo=f"{_CG}/698/large/bybit_spot.png",
        docs_url="https://www.bybit.com/en/help-center/article/How-to-create-your-API-key",
        fields=(_KEY, _SECRET),
        instructions=(
            "Bybit > Account > API > Create New Key > System-generated API keys > API Transaction. Choose "
            "'Read-Only' permissions. " + _RO + " Unified Trading and Funding accounts are read."
        ),
    ),
}

# exchanges with a separate funding wallet that the default fetch_balance() does not include
SECONDARY_TYPES: dict[str, tuple[str, ...]] = {"binance": ("funding",), "okx": ("funding",), "bybit": ("funding",)}

_KRAKEN_CODES = {
    "XBT": "BTC",
    "XXBT": "BTC",
    "XETH": "ETH",
    "ETH2": "ETH",
    "XXDG": "DOGE",
    "XDG": "DOGE",
    "ZUSD": "USD",
    "ZEUR": "EUR",
    "ZGBP": "GBP",
    "ZCAD": "CAD",
    "ZJPY": "JPY",
    "ZCHF": "CHF",
    "XXRP": "XRP",
    "XLTC": "LTC",
    "XXLM": "XLM",
    "XETC": "ETC",
    "XZEC": "ZEC",
    "XXMR": "XMR",
}
_STAKING_SUFFIX = re.compile(r"^(.+)\.(S|F|M|P|B|HOLD)$", re.IGNORECASE)
_SYMBOL = re.compile(r"^[A-Z0-9]{1,15}$")


def normalise_symbol(code: str, exchange: str = "") -> str:
    """Exchange asset code -> plain ticker: 'XXBT' -> 'BTC', 'ETH2.S' -> 'ETH', 'DOT.F' -> 'DOT', 'usdt' -> 'USDT'."""
    c = (code or "").strip().upper()
    m = _STAKING_SUFFIX.match(c)
    if m:
        c = m.group(1)
    if exchange == "kraken" or c in ("XXBT", "XBT", "ETH2"):
        c = _KRAKEN_CODES.get(c, c)
    if exchange == "binance" and c.startswith("LD") and len(c) > 3:  # Simple Earn flexible ("LDBTC")
        c = c[2:]
    return c


def price_key_for(sym: str) -> tuple[str | None, str | None, str]:
    """-> (price_key, name, asset_class) using the same rules as the SymbolResolver, plus a Yahoo crypto fallback."""
    info = known(sym)
    if info:
        return info.price_key, info.name, info.asset_class
    if sym in STABLE_SYMBOLS:
        return "usd:1", sym, "stablecoin"
    if sym in CASH_SYMBOLS:
        return ("usd:1" if sym == "USD" else f"yahoo:{sym}USD=X"), sym, "cash"
    return f"yahoo:{sym}-USD", None, "crypto"


def _default_factory(exchange: str, config: dict[str, Any]):
    import ccxt.async_support as ccxt_async

    return getattr(ccxt_async, exchange)(config)


class CcxtExchangeSource(BaseConnector):
    def __init__(
        self,
        ctx: ConnectorContext,
        exchange: str,
        factory: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> None:
        if exchange not in SPECS:
            raise ValueError(f"unsupported exchange {exchange}")
        self.provider = exchange
        self.spec = SPECS[exchange]
        self._ctx = ctx
        self._factory = factory or _default_factory

    # ------------------------------------------------------------------ connect form
    def validate(self, values: dict[str, str]) -> dict[str, str]:
        secret = values.get("secret", "")
        if "\\n" in secret and "-----BEGIN" in secret:  # PEM pasted with escaped newlines
            values["secret"] = secret.replace("\\n", "\n")
        if self.provider == "coinbase" and "-----BEGIN" not in values.get("secret", ""):
            raise SourceError("Coinbase needs the full private key including the -----BEGIN … KEY----- line")
        for k in ("api_key", "password"):
            if k in values and any(ch.isspace() for ch in values[k]):
                raise SourceError(f"{self.spec.label} {k.replace('_', ' ')} must not contain spaces")
        return values

    # ------------------------------------------------------------------ fetch
    def _config(self, creds: dict[str, Any]) -> dict[str, Any]:
        cfg: dict[str, Any] = {
            "apiKey": creds.get("api_key"),
            "secret": creds.get("secret"),
            "enableRateLimit": True,
            "timeout": TIMEOUT_MS,
        }
        if creds.get("password"):
            cfg["password"] = creds["password"]
        if self.provider == "binance":
            cfg["options"] = {"defaultType": "spot"}
        return cfg

    def _error(self, exc: BaseException) -> SourceError:
        import ccxt

        label = self.spec.label
        if isinstance(exc, ccxt.AuthenticationError):  # includes PermissionDenied, AccountSuspended
            return SourceError(
                f"{label} rejected the API key ({type(exc).__name__}); check key, secret"
                f"{', passphrase' if self.provider == 'okx' else ''} and that it has read permission"
            )
        if isinstance(exc, ccxt.NetworkError):  # includes DDoSProtection, RateLimitExceeded, RequestTimeout
            return SourceError(f"{label} unreachable or rate limited ({type(exc).__name__}); retry in a minute")
        if isinstance(exc, ccxt.BaseError):
            return SourceError(f"{label} refused the request ({type(exc).__name__})")
        return SourceError(f"{label} sync failed ({type(exc).__name__})")

    async def _balances(self, creds: dict[str, Any]) -> tuple[dict[str, float], dict[str, float]]:
        """-> (asset -> total quantity, symbol -> exchange price in USD(T) for unpriced fallbacks)."""
        ex = self._factory(self.provider, self._config(creds))
        totals: dict[str, float] = {}
        try:
            try:
                main = await ex.fetch_balance()
            except Exception as exc:  # noqa: BLE001 - mapped to a safe, user-facing error
                raise self._error(exc) from None
            self._add(totals, main)
            for t in SECONDARY_TYPES.get(self.provider, ()):
                try:
                    self._add(totals, await ex.fetch_balance({"type": t}))
                except Exception as exc:  # noqa: BLE001 - secondary wallets are best effort
                    log.info("%s %s balance skipped (%s)", self.provider, t, type(exc).__name__)
            tickers = await self._exchange_prices(ex, list(totals))
        finally:
            try:
                await ex.close()
            except Exception as exc:  # noqa: BLE001 - closing is best effort
                log.debug("%s close failed (%s)", self.provider, type(exc).__name__)
        return totals, tickers

    def _add(self, totals: dict[str, float], balance: dict[str, Any]) -> None:
        total = (balance or {}).get("total") or {}
        for code, qty in total.items():
            try:
                q = float(qty or 0)
            except (TypeError, ValueError):
                continue
            if q <= 0:
                continue
            sym = normalise_symbol(code, self.provider)
            if not _SYMBOL.match(sym):
                continue
            totals[sym] = totals.get(sym, 0.0) + q

    async def _exchange_prices(self, ex: Any, symbols: list[str]) -> dict[str, float]:
        """Last price vs USDT/USD/USDC from the exchange itself for coins the catalog cannot price."""
        wanted = [s for s in symbols if not known(s) and s not in STABLE_SYMBOLS and s not in CASH_SYMBOLS]
        markets = getattr(ex, "markets", None) or {}
        pairs: dict[str, str] = {}
        for s in wanted:
            for quote in ("USDT", "USD", "USDC"):
                if f"{s}/{quote}" in markets:
                    pairs[f"{s}/{quote}"] = s
                    break
        if not pairs:
            return {}
        try:
            tickers = await ex.fetch_tickers(list(pairs))
        except Exception as exc:  # noqa: BLE001 - optional enrichment
            log.info("%s tickers skipped (%s)", self.provider, type(exc).__name__)
            return {}
        out: dict[str, float] = {}
        for pair, t in (tickers or {}).items():
            last = (t or {}).get("last") or (t or {}).get("close")
            if pair in pairs and last:
                out[pairs[pair]] = float(last)
        return out

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        creds = account.credentials or {}
        if not creds.get("api_key") or not creds.get("secret"):
            raise SourceError(f"{self.spec.label} needs an API key and secret")
        totals, ex_prices = await self._balances(creds)
        rows: list[PositionDraft] = []
        for sym, qty in totals.items():
            key, name, cls = price_key_for(sym)
            rows.append(
                PositionDraft(
                    symbol=sym,
                    quantity=qty,
                    name=name,
                    asset_class=cls,
                    price_usd=ex_prices.get(sym),
                    price_key=key,
                    logo_url=(known(sym).logo_url if known(sym) else None),
                )
            )
        quotes: dict = {}
        prices = self._ctx.prices
        keys = [d.price_key for d in rows if d.price_key]
        if keys and prices is not None:
            try:
                quotes = await prices.quotes(keys)
            except Exception:  # pricing is best effort; the service reprices anyway
                log.info("%s dust pricing failed", self.provider, exc_info=True)
        dust = unpriced = 0
        out: list[PositionDraft] = []
        for d in rows:
            q = quotes.get(d.price_key or "")
            price = q.price_usd if q and q.price_usd > 0 else d.price_usd
            if price is None:
                if d.asset_class == "crypto" and not known(d.symbol):
                    unpriced += 1
                    continue
            elif d.quantity * price < MIN_VALUE_USD:
                dust += 1
                continue
            if d.price_usd is None and q:
                d.price_usd = q.price_usd
                d.change_24h_pct = q.change_24h_pct
            if d.name is None:
                d.name = d.symbol
            out.append(d)
        return SyncResult(out, note=skip_note(dust=dust, unpriced=unpriced))
