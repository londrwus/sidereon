"""PortfolioService: accounts + holdings per session, live repricing (cached), weights and 24h change."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import UTC, datetime

import httpx

from app.core.db import AccountRow, Database, HoldingRow, get_db, new_id
from app.core.http import get_client
from app.domain.models import (
    Account,
    ConnectRequest,
    Holding,
    ManualAccountRequest,
    Portfolio,
)
from app.providers.portfolio.base import (
    PortfolioSource,
    PositionDraft,
    SourceAccount,
    SourceError,
)
from app.providers.portfolio.connectors import ConnectorContext
from app.providers.portfolio.csv_import import parse_csv
from app.providers.portfolio.demo import demo_accounts
from app.providers.portfolio.jupiter_predictions import JupiterBetPrices
from app.providers.portfolio.manual import drafts_from_manual
from app.providers.portfolio.polymarket_positions import PolymarketPositionsSource
from app.providers.portfolio.registry import build_connectors, request_values
from app.providers.portfolio.registry import catalog as connector_catalog
from app.providers.portfolio.solana_wallet import SolanaWalletSource
from app.providers.portfolio.trading212 import Trading212Source
from app.providers.prices.catalog import PriceBook, SymbolResolver
from app.providers.prices.coingecko import CoinGeckoPrices, CoinGeckoTokenPrices, SolanaTokenPrices, get_coingecko
from app.providers.prices.jupiter import JupiterPrices
from app.providers.prices.logos import LogoResolver
from app.providers.prices.markets import MarketSharePrices
from app.providers.prices.xstocks import xstock_symbol
from app.providers.prices.yahoo import YahooPrices
from app.services.venues.phoenix import PhoenixPrices

log = logging.getLogger(__name__)

PRICE_TIMEOUT_S = 8.0
LOGO_TIMEOUT_S = 3.0
LIVE_PROVIDERS = {"solana", "trading212", "polymarket"}
OFFLINE_PROVIDERS = {"csv", "manual", "ibkr", "coingecko", "demo"}


def holding_id(account_id: str, symbol: str) -> str:
    return "h_" + hashlib.sha1(f"{account_id}:{symbol}".encode()).hexdigest()[:16]


def draft_key(d: PositionDraft) -> str:
    """Identity of a position inside its account: the symbol, or for prediction shares (whose symbol is just the
    outcome, "YES") the outcome plus its market."""
    if d.asset_class == "prediction":
        return f"{d.symbol.upper()}:{d.market_id or d.price_key or d.name}"
    return d.symbol.upper()


DAY_S = 86_400.0
AUTO_SYNC_S = 300.0  # background resync age for keyless live sources (balances, positions)
AUTO_SYNC_PROVIDERS = frozenset({"solana", "phoenix", "jupiter", "polymarket", "evm", "bitcoin"})


def equity_of(h: HoldingRow) -> float:
    """What the user owns of a holding: its value, plus a perp's collateral leg (its value is the exposure)."""
    return h.value_usd + (h.cash_usd or 0.0)


def _short(addr: str) -> str:
    return f"{addr[:4]}…{addr[-4:]}" if len(addr) > 10 else addr


def _dt(iso: str) -> datetime:
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return datetime.now(UTC)



XSTOCK_BAND = 1.5  # an xStock tracks one share: a Jupiter quote outside 1/1.5x..1.5x of the share price is a thin pool


def xstock_base(symbol: str, price_key: str | None, asset_class: str | None) -> str | None:
    """'NVDAx' (priced on Jupiter, equity/ETF) -> 'NVDA'; None for anything else."""
    if asset_class not in ("equity", "etf") or not (price_key or "").startswith("jup:"):
        return None
    if len(symbol) < 2 or symbol[-1] not in "xX":
        return None
    return symbol[:-1].upper()


def canonical_symbol(d: PositionDraft) -> str:
    """Upper-case tickers, except xStocks keep their lower-case suffix (NVDAx, CLSKx)."""
    known_sym = xstock_symbol(d.symbol)
    if known_sym:
        return known_sym
    if xstock_base(d.symbol, d.price_key, d.asset_class):
        return d.symbol[:-1].upper() + "x"
    return d.symbol.upper()

class PortfolioServiceImpl:
    def __init__(self, container) -> None:
        self.container = container
        self.settings = container.settings
        self._http: httpx.AsyncClient | None = None
        self._db: Database | None = None
        http = self.http
        self.yahoo = YahooPrices(http)
        self.cg = get_coingecko(self.settings)
        self.coingecko = CoinGeckoPrices(api=self.cg)
        self.jupiter = JupiterPrices(http)
        # Solana tokens (jup:<mint>): CoinGecko on-chain prices first, Jupiter Price for the rest
        self.solana_prices = SolanaTokenPrices(self.jupiter, self.cg)
        self.prices = PriceBook([self.yahoo, self.coingecko, self.solana_prices, CoinGeckoTokenPrices(self.cg),
                                 MarketSharePrices(self._indexed_market, self._live_market),
                                 PhoenixPrices(), JupiterBetPrices(http)])
        self.resolver = SymbolResolver(self.yahoo)
        self.logos = LogoResolver(http)
        self._logo_tasks: set[asyncio.Task] = set()
        self._auto_syncing: set[str] = set()  # account ids with a background resync in flight
        self.sources: dict[str, PortfolioSource] = {
            "solana": SolanaWalletSource(self.settings, http, self.solana_prices),  # CoinGecko first, then Jupiter
            "trading212": Trading212Source(http, self.yahoo),
            "polymarket": PolymarketPositionsSource(http),
        }
        # every connector of the gallery (brokers, wallets, exchanges): `prepare` validates connect forms,
        # `fetch` syncs; tests may swap entries of `sources` while `connectors` keeps the specs
        self.connectors = build_connectors(
            ConnectorContext(
                settings=self.settings, http=http, yahoo=self.yahoo, coingecko=self.coingecko,
                jupiter=self.jupiter, prices=self.prices,
            )
        )
        for key, conn in self.connectors.items():
            self.sources.setdefault(key, conn)

    # ---------------------------------------------------------------- market index (prediction positions)
    def _market_index(self):
        try:
            return self.container.market_index
        except Exception:  # noqa: BLE001 - containers without a market index (tests, CLI)
            return None

    def _indexed_market(self, market_id: str):
        idx = self._market_index()
        get = getattr(idx, "get_cached", None)
        return get(market_id) if get else None

    async def _live_market(self, market_id: str):
        """The market with its live venue quote (index `get`: cached ~15 s, fetched by id when not indexed)."""
        idx = self._market_index()
        return await idx.get(market_id) if idx is not None and getattr(idx, "indexed_count", 0) else None

    async def _live_markets(self) -> list:
        """Markets already in the index; never triggers an ingest (the demo must load instantly)."""
        idx = self._market_index()
        if idx is None or not getattr(idx, "indexed_count", 0):
            return []
        try:
            return await idx.all_markets()
        except Exception:
            log.warning("could not read markets for the demo", exc_info=True)
            return []

    # ---------------------------------------------------------------- logos
    async def _fill_logos(self, items: list, persist: bool = False) -> None:
        """Set logo_url on drafts/rows that lack one (cached lookups; slow hosts finish in the background)."""
        todo = [x for x in items if not x.logo_url and x.asset_class not in ("cash", "prediction")]
        if not todo:
            return
        task = asyncio.create_task(self.logos.logos([(x.symbol, x.asset_class, x.price_key) for x in todo]))
        self._logo_tasks.add(task)
        task.add_done_callback(self._logo_tasks.discard)
        try:
            urls = await asyncio.wait_for(asyncio.shield(task), LOGO_TIMEOUT_S)
        except TimeoutError:
            log.info("logo lookup still running; serving without the missing logos")
            return
        updates = []
        for x, url in zip(todo, urls):
            if url:
                x.logo_url = url
                if persist:
                    updates.append((url, x.id))
        if updates:
            try:
                self.db.holdings.update_logos(updates)
            except Exception:
                log.exception("could not persist logos")

    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = get_client("portfolio", timeout=self.settings.http_timeout_seconds)
        return self._http

    @property
    def db(self) -> Database:
        if self._db is None:
            self._db = get_db()
        return self._db

    # ---------------------------------------------------------------- read
    async def get_portfolio(self, session: str) -> Portfolio:
        accounts = self.db.accounts.list(session)
        holdings = self.db.holdings.list(session)
        self._auto_sync(accounts)
        await asyncio.gather(self._reprice(holdings), self._fill_logos(holdings, persist=True))
        return self._build(accounts, holdings)

    def _auto_sync(self, accounts: list[AccountRow]) -> None:
        """Live sources read keylessly (wallets, Phoenix, Jupiter, Polymarket) resync in the background once their
        last sync is AUTO_SYNC_S old, so balances and new or closed positions show up without a manual sync; prices
        reprice on every read anyway. Never blocks the read; one resync per account at a time."""
        now = datetime.now(UTC)
        for acc in accounts:
            if acc.is_demo or acc.provider not in AUTO_SYNC_PROVIDERS or acc.id in self._auto_syncing:
                continue
            last = _dt(acc.last_synced)
            if last is not None and (now - last).total_seconds() < AUTO_SYNC_S:
                continue
            self._auto_syncing.add(acc.id)

            async def run(a: AccountRow = acc) -> None:
                try:
                    await self._sync_row(a)
                    await self._link_phoenix(a)
                except Exception:
                    log.info("background sync of %s failed", a.id, exc_info=True)
                finally:
                    self._auto_syncing.discard(a.id)

            task = asyncio.create_task(run())
            self._logo_tasks.add(task)
            task.add_done_callback(self._logo_tasks.discard)

    async def _xstock_refs(self, items: list[tuple[str, str | None, str | None]]) -> dict[str, float]:
        """Share price of each xStock's underlying ({'NVDA': 182.1}), used to reject thin-pool Jupiter quotes."""
        bases = sorted({b for s, k, c in items if (b := xstock_base(s, k, c))})
        if not bases:
            return {}
        try:
            infos = await self.resolver.resolve_many(bases)
            keys = {b: i.price_key for b, i in infos.items() if i and i.price_key and not i.price_key.startswith("jup:")}
            quotes = await asyncio.wait_for(self.prices.quotes(list(set(keys.values()))), PRICE_TIMEOUT_S) if keys else {}
        except Exception:  # noqa: BLE001  the check is best-effort; Jupiter's price stands without it
            log.warning("xStock reference prices unavailable")
            return {}
        return {b: q.price_usd for b, k in keys.items() if (q := quotes.get(k)) and q.price_usd > 0}

    @staticmethod
    def _sane_price(symbol: str, price_key: str | None, asset_class: str | None, price: float,
                    refs: dict[str, float]) -> float:
        ref = refs.get(xstock_base(symbol, price_key, asset_class) or "")
        if ref and price > 0 and not (1 / XSTOCK_BAND <= price / ref <= XSTOCK_BAND):
            return ref
        return price

    async def _reprice(self, holdings: list[HoldingRow]) -> None:
        keys = [h.price_key for h in holdings if h.price_key]
        if not keys:
            return
        try:
            quotes = await asyncio.wait_for(self.prices.quotes(keys), PRICE_TIMEOUT_S)
        except TimeoutError:
            log.warning("price refresh timed out; using stored prices")
            return
        refs = await self._xstock_refs([(h.symbol, h.price_key, h.asset_class) for h in holdings])
        updates = []
        for h in holdings:
            q = quotes.get(h.price_key or "")
            if not q or q.price_usd <= 0:
                h.price_usd = self._sane_price(h.symbol, h.price_key, h.asset_class, h.price_usd, refs)
                h.value_usd = h.quantity * h.price_usd
                continue
            h.price_usd = self._sane_price(h.symbol, h.price_key, h.asset_class, q.price_usd, refs)
            h.change_24h_pct = q.change_24h_pct if q.change_24h_pct is not None else h.change_24h_pct
            h.value_usd = h.quantity * h.price_usd
            updates.append((h.price_usd, h.value_usd, h.change_24h_pct, h.id))
        try:
            self.db.holdings.update_prices(updates)
        except Exception:  # persisting refreshed prices is best-effort
            log.exception("could not persist refreshed prices")

    def _build(self, accounts: list[AccountRow], holdings: list[HoldingRow]) -> Portfolio:
        # perp shorts (and their cash leg) are real negative values; elsewhere a negative value is bad data
        total = sum(h.value_usd if h.source == "phoenix" else max(h.value_usd, 0.0) for h in holdings)
        now = datetime.now(UTC).timestamp()
        change_usd = 0.0
        out: list[Holding] = []
        for h in sorted(holdings, key=lambda x: -equity_of(x)):
            pnl = h.quantity * (h.price_usd - h.entry_price) if h.entry_price is not None else None
            if pnl is not None and h.opened_at and now - h.opened_at < DAY_S:
                change_usd += pnl  # opened today: its day is the move since entry, not the asset's 24h move
            elif h.change_24h_pct is not None and h.change_24h_pct > -100:
                change_usd += h.value_usd - h.value_usd / (1 + h.change_24h_pct / 100)
            equity = equity_of(h)
            out.append(
                Holding(
                    id=h.id,
                    account_id=h.account_id,
                    symbol=h.symbol,
                    name=h.name,
                    asset_class=h.asset_class,  # type: ignore[arg-type]
                    quantity=h.quantity,
                    price_usd=round(h.price_usd, 8),
                    value_usd=round(h.value_usd, 2),
                    weight=round(equity / total, 6) if total > 0 else 0.0,
                    change_24h_pct=round(h.change_24h_pct, 4) if h.change_24h_pct is not None else None,
                    logo_url=h.logo_url,
                    source=h.source,  # type: ignore[arg-type]
                    market_id=h.market_id,
                    equity_usd=round(equity, 2),
                    entry_price_usd=h.entry_price,
                    pnl_usd=round(pnl, 4) if pnl is not None else None,
                    exit_price_usd=h.exit_price,
                    opened_at=datetime.fromtimestamp(h.opened_at, UTC) if h.opened_at else None,
                )
            )
        per_acc: dict[str, list[Holding]] = {}
        for h in out:
            per_acc.setdefault(h.account_id, []).append(h)
        accs = [self._account_model(a, per_acc.get(a.id, [])) for a in accounts]
        prev = total - change_usd
        return Portfolio(
            accounts=accs,
            holdings=out,
            total_value_usd=round(total, 2),
            change_24h_usd=round(change_usd, 2),
            change_24h_pct=round(change_usd / prev * 100, 4) if prev > 0 else 0.0,
        )

    @staticmethod
    def _account_model(a: AccountRow, holdings: list[Holding]) -> Account:
        return Account(
            id=a.id,
            provider=a.provider,  # type: ignore[arg-type]
            label=a.label,
            address=a.address,
            status=a.status,  # type: ignore[arg-type]
            error=a.error,
            last_synced=_dt(a.last_synced),
            holdings_count=len(holdings),
            value_usd=round(sum(h.equity_usd if h.equity_usd is not None else h.value_usd for h in holdings), 2),
            note=a.note,
        )

    async def _account_out(self, session: str, account_id: str) -> Account:
        acc = self.db.accounts.get(session, account_id)
        if acc is None:
            raise LookupError("account not found")
        rows = self.db.holdings.for_account(account_id)
        await asyncio.gather(self._reprice(rows), self._fill_logos(rows, persist=True))
        hs = self._build([acc], rows).holdings
        return self._account_model(acc, hs)

    async def price_keys(self, session: str) -> dict[str, str | None]:
        """holding id -> internal price key (portfolio history needs the series behind each holding)."""
        return {h.id: h.price_key for h in self.db.holdings.list(session)}

    # ---------------------------------------------------------------- write
    async def _store(self, acc: AccountRow, drafts: list[PositionDraft]) -> None:
        need = [d.symbol for d in drafts
                if d.asset_class != "prediction" and (not d.asset_class or not d.name or not d.price_key)]
        infos = await self.resolver.resolve_many(need) if need else {}
        for d in drafts:
            info = infos.get(d.symbol.upper())
            if info:
                d.name = d.name or info.name
                d.asset_class = d.asset_class or info.asset_class
                d.price_key = d.price_key or info.price_key
                d.logo_url = d.logo_url or info.logo_url
        await self._fill_logos(drafts)
        keys = [d.price_key for d in drafts if d.price_key]
        quotes = {}
        if keys:
            try:
                quotes = await asyncio.wait_for(self.prices.quotes(keys), PRICE_TIMEOUT_S)
            except TimeoutError:
                log.warning("pricing timed out while storing %s", acc.id)
        refs = await self._xstock_refs([(d.symbol, d.price_key, d.asset_class) for d in drafts])
        rows: list[HoldingRow] = []
        for d in drafts:
            q = quotes.get(d.price_key or "")
            price = q.price_usd if q and q.price_usd > 0 else (d.price_usd or 0.0)
            price = self._sane_price(d.symbol, d.price_key, d.asset_class, price, refs)
            chg = q.change_24h_pct if q and q.change_24h_pct is not None else d.change_24h_pct
            rows.append(
                HoldingRow(
                    id=holding_id(acc.id, draft_key(d)),
                    account_id=acc.id,
                    session=acc.session,
                    symbol=canonical_symbol(d),
                    name=d.name or d.symbol.upper(),
                    asset_class=d.asset_class or "other",
                    quantity=d.quantity,
                    price_usd=price,
                    value_usd=price * d.quantity,
                    change_24h_pct=chg,
                    logo_url=d.logo_url,
                    source=acc.provider,
                    price_key=d.price_key,
                    market_id=d.market_id,
                    entry_price=d.entry_price,
                    exit_price=d.exit_price,
                    cash_usd=d.cash_usd,
                    opened_at=d.opened_at,
                )
            )
        self.db.holdings.replace(acc.id, rows)

    async def load_demo(self, session: str, persona: str = "maya") -> Portfolio:
        self.db.accounts.delete_demo(session)
        for demo in demo_accounts(await self._live_markets(), persona):
            acc = self.db.accounts.add(
                AccountRow(
                    id=new_id("acc"),
                    session=session,
                    provider=demo.provider,
                    label=demo.label,
                    address=demo.address,
                    is_demo=True,
                )
            )
            await self._store(acc, [PositionDraft(**p.__dict__) for p in demo.positions])
        return await self.get_portfolio(session)

    async def clear_demo(self, session: str) -> Portfolio:
        """Drops the session's demo accounts (leaving a demo for the user's own portfolio)."""
        self.db.accounts.delete_demo(session)
        return await self.get_portfolio(session)

    def providers_catalog(self) -> list[dict]:
        """Connectors gallery: kind, label, logo, form fields and instructions per provider (no secrets)."""
        return connector_catalog(self.connectors)

    async def connect(self, session: str, req: ConnectRequest) -> Account:
        provider = req.provider
        connector = self.connectors.get(provider)
        if provider in ("csv", "manual"):
            raise SourceError(f"Use /accounts/{'import-csv' if provider == 'csv' else 'manual'} for {provider}")
        if provider == "demo":
            raise SourceError("Use POST /portfolio/demo to load the demo portfolio")
        if connector is None:
            raise SourceError(f"Live connection for '{provider}' is not supported yet; export a CSV and import it")
        values = request_values(connector.spec, req.credentials, req.address, req.api_key, req.api_secret)
        prepared = connector.prepare(values, req.label)
        self.db.accounts.delete_demo(session)
        if prepared.address:
            same = next((a for a in self.db.accounts.list(session)
                         if a.provider == provider and a.address == prepared.address), None)
            if same is not None:
                return await self.sync(session, same.id)
        acc = AccountRow(
            id=new_id("acc"),
            session=session,
            provider=provider,
            label=prepared.label,
            address=prepared.address,
            secret_ref=self.db.secrets.seal(prepared.credentials) if prepared.credentials else None,
            status="syncing",
        )
        self.db.accounts.add(acc)
        await self._sync_row(acc)
        await self._link_phoenix(acc)
        return await self._account_out(session, acc.id)

    async def _sync_row(self, acc: AccountRow) -> None:
        source = self.sources.get(acc.provider)
        if acc.is_demo or source is None:
            self.db.accounts.update_status(acc.id, "ok", None, synced=True)
            return
        creds = self.db.accounts.credentials(acc)
        try:
            drafts = await source.fetch(SourceAccount(address=acc.address, credentials=creds))
            await self._store(acc, drafts)
            self.db.accounts.set_note(acc.id, getattr(drafts, "note", None))
        except SourceError as exc:
            self.db.accounts.update_status(acc.id, "error", str(exc), synced=False)
            return
        except Exception as exc:  # never let one broken account break the portfolio
            log.exception("sync failed for %s", acc.id)
            self.db.accounts.update_status(acc.id, "error", f"Sync failed: {type(exc).__name__}", synced=False)
            return
        if creds and creds != self.db.accounts.credentials(acc):
            self.db.accounts.set_credentials(acc.id, creds)  # e.g. a detected live/demo environment
        self.db.accounts.update_status(acc.id, "ok", None, synced=True)

    async def import_csv(self, session: str, content: bytes, label: str | None) -> Account:
        if not content:
            raise SourceError("Empty file")
        if len(content) > 5 * 1024 * 1024:
            raise SourceError("File too large (max 5 MB)")
        drafts = parse_csv(content)
        self.db.accounts.delete_demo(session)
        acc = self.db.accounts.add(
            AccountRow(id=new_id("acc"), session=session, provider="csv", label=label or "CSV import")
        )
        await self._store(acc, drafts)
        return await self._account_out(session, acc.id)

    async def add_manual(self, session: str, req: ManualAccountRequest) -> Account:
        drafts = drafts_from_manual(req.holdings)
        self.db.accounts.delete_demo(session)
        acc = self.db.accounts.add(
            AccountRow(id=new_id("acc"), session=session, provider="manual", label=req.label or "Manual")
        )
        await self._store(acc, drafts)
        return await self._account_out(session, acc.id)

    async def remove(self, session: str, account_id: str) -> None:
        if not self.db.accounts.delete(session, account_id):
            raise LookupError("account not found")

    async def sync(self, session: str, account_id: str) -> Account:
        acc = self.db.accounts.get(session, account_id)
        if acc is None:
            raise LookupError("account not found")
        await self._sync_row(acc)
        await self._link_phoenix(acc)
        return await self._account_out(session, account_id)

    async def _link_phoenix(self, acc: AccountRow) -> None:
        """A Solana wallet that trades on Phoenix or bets on Jupiter brings those positions along as linked accounts."""
        if acc.provider != "solana" or not acc.address or acc.is_demo:
            return
        from app.providers.portfolio import jupiter_predictions, phoenix_positions

        wallets = acc.address.split(",")[:5]
        for name, link in (("phoenix", phoenix_positions.link_wallets), ("jupiter", jupiter_predictions.link_wallets)):
            try:
                await link(self, acc.session, wallets)
            except Exception:
                log.warning("%s link failed for %s", name, acc.id, exc_info=True)
