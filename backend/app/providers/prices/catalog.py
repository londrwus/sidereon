"""Symbol catalog (built-in map + Yahoo search fallback) and `PriceBook`, which routes price keys to providers."""

from __future__ import annotations

import asyncio
import logging
import re

from app.providers.prices.base import (
    AssetInfo,
    PriceProvider,
    Quote,
    SymbolSearch,
    split_key,
)
from app.providers.prices.logos import CG_LOGOS

log = logging.getLogger(__name__)

_CG_IMG = "https://assets.coingecko.com/coins/images"

# symbol -> (name, asset_class, price_key, logo)
KNOWN: dict[str, tuple[str, str, str, str | None]] = {
    "BTC": ("Bitcoin", "crypto", "cg:bitcoin", f"{_CG_IMG}/1/large/bitcoin.png"),
    "WBTC": ("Wrapped Bitcoin", "crypto", "cg:bitcoin", f"{_CG_IMG}/1/large/bitcoin.png"),
    "CBBTC": ("Coinbase Wrapped BTC", "crypto", "cg:bitcoin", f"{_CG_IMG}/1/large/bitcoin.png"),
    "ETH": ("Ethereum", "crypto", "cg:ethereum", f"{_CG_IMG}/279/large/ethereum.png"),
    "WETH": ("Wrapped Ether", "crypto", "cg:ethereum", f"{_CG_IMG}/279/large/ethereum.png"),
    "SOL": ("Solana", "crypto", "cg:solana", f"{_CG_IMG}/4128/large/solana.png"),
    "JITOSOL": ("Jito Staked SOL", "crypto", "cg:jito-staked-sol", None),
    "MSOL": ("Marinade Staked SOL", "crypto", "cg:msol", None),
    "JUP": ("Jupiter", "crypto", "cg:jupiter-exchange-solana", None),
    "JTO": ("Jito", "crypto", "cg:jito-governance-token", None),
    "PYTH": ("Pyth Network", "crypto", "cg:pyth-network", None),
    "BONK": ("Bonk", "crypto", "cg:bonk", None),
    "WIF": ("dogwifhat", "crypto", "cg:dogwifcoin", None),
    "RAY": ("Raydium", "crypto", "cg:raydium", None),
    "DOGE": ("Dogecoin", "crypto", "cg:dogecoin", None),
    "XRP": ("XRP", "crypto", "cg:ripple", None),
    "ADA": ("Cardano", "crypto", "cg:cardano", None),
    "AVAX": ("Avalanche", "crypto", "cg:avalanche-2", None),
    "LINK": ("Chainlink", "crypto", "cg:chainlink", None),
    "DOT": ("Polkadot", "crypto", "cg:polkadot", None),
    "BNB": ("BNB", "crypto", "cg:binancecoin", None),
    "LTC": ("Litecoin", "crypto", "cg:litecoin", None),
    "HYPE": ("Hyperliquid", "crypto", "cg:hyperliquid", None),
    "SUI": ("Sui", "crypto", "cg:sui", None),
    "USDC": ("USD Coin", "stablecoin", "cg:usd-coin", None),
    "USDT": ("Tether", "stablecoin", "cg:tether", None),
    "PYUSD": ("PayPal USD", "stablecoin", "cg:paypal-usd", None),
    "DAI": ("Dai", "stablecoin", "cg:dai", None),
    "JUPUSD": ("Jupiter USD", "stablecoin", "usd:1", None),
    "USD": ("US Dollar", "cash", "usd:1", None),
    "GBP": ("British Pound", "cash", "yahoo:GBPUSD=X", None),
    "EUR": ("Euro", "cash", "yahoo:EURUSD=X", None),
    "NVDA": ("NVIDIA Corporation", "equity", "yahoo:NVDA", None),
    "TSLA": ("Tesla, Inc.", "equity", "yahoo:TSLA", None),
    "AAPL": ("Apple Inc.", "equity", "yahoo:AAPL", None),
    "MSFT": ("Microsoft Corporation", "equity", "yahoo:MSFT", None),
    "AMZN": ("Amazon.com, Inc.", "equity", "yahoo:AMZN", None),
    "GOOGL": ("Alphabet Inc.", "equity", "yahoo:GOOGL", None),
    "GOOG": ("Alphabet Inc.", "equity", "yahoo:GOOG", None),
    "META": ("Meta Platforms, Inc.", "equity", "yahoo:META", None),
    "AMD": ("Advanced Micro Devices", "equity", "yahoo:AMD", None),
    "NFLX": ("Netflix, Inc.", "equity", "yahoo:NFLX", None),
    "COIN": ("Coinbase Global", "equity", "yahoo:COIN", None),
    "MSTR": ("Strategy (MicroStrategy)", "equity", "yahoo:MSTR", None),
    "HOOD": ("Robinhood Markets", "equity", "yahoo:HOOD", None),
    "PLTR": ("Palantir Technologies", "equity", "yahoo:PLTR", None),
    "JPM": ("JPMorgan Chase & Co.", "equity", "yahoo:JPM", None),
    "XOM": ("Exxon Mobil", "equity", "yahoo:XOM", None),
    "SPY": ("SPDR S&P 500 ETF", "etf", "yahoo:SPY", None),
    "VOO": ("Vanguard S&P 500 ETF", "etf", "yahoo:VOO", None),
    "VTI": ("Vanguard Total Stock Market ETF", "etf", "yahoo:VTI", None),
    "QQQ": ("Invesco QQQ Trust", "etf", "yahoo:QQQ", None),
    "TLT": ("iShares 20+ Year Treasury Bond ETF", "etf", "yahoo:TLT", None),
    "GLD": ("SPDR Gold Shares", "etf", "yahoo:GLD", None),
    "IBIT": ("iShares Bitcoin Trust", "etf", "yahoo:IBIT", None),
    "VWRL": ("Vanguard FTSE All-World UCITS ETF", "etf", "yahoo:VWRL.L", None),
    "VUSA": ("Vanguard S&P 500 UCITS ETF", "etf", "yahoo:VUSA.L", None),
    "VWCE": ("Vanguard FTSE All-World UCITS ETF (Acc)", "etf", "yahoo:VWCE.DE", None),
    "IWDA": ("iShares Core MSCI World UCITS ETF", "etf", "yahoo:IWDA.AS", None),
    "CSPX": ("iShares Core S&P 500 UCITS ETF", "etf", "yahoo:CSPX.L", None),
}

# Solana mint -> symbol for well-known SPL tokens (wallet sync)
KNOWN_MINTS: dict[str, str] = {
    "So11111111111111111111111111111111111111112": "SOL",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo": "PYUSD",
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": "JUP",
    "jtojtomepa8beP8AuQc6eXt5FriJwfFMwQx2v2f9mCL": "JTO",
    "HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3": "PYTH",
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": "BONK",
    "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm": "WIF",
    "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R": "RAY",
    "J1toso1uCk3RLmjorhTtrVwY9HJ7X8V9yYac6Y7kGCPn": "JITOSOL",
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So": "MSOL",
    "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh": "WBTC",
    "cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij": "CBBTC",
    "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs": "WETH",
    "JuprjznTrTSp2UFa3ZBUFgwdAmtZCq4MQCwysN55USD": "JUPUSD",
}

STABLE_SYMBOLS = {"USDC", "USDT", "PYUSD", "DAI", "USDS", "USDE", "FDUSD", "JUPUSD", "USDG", "USD1"}
CASH_SYMBOLS = {"USD", "GBP", "EUR", "CHF", "JPY", "CAD", "AUD"}
_SYMBOL_RE = re.compile(r"^[A-Z0-9.\-=^]{1,15}$")


def known(symbol: str) -> AssetInfo | None:
    row = KNOWN.get(symbol.upper())
    if not row:
        return None
    name, cls, key, logo = row
    if logo is None and key.startswith("cg:"):
        logo = CG_LOGOS.get(key[3:])
    return AssetInfo(symbol=symbol.upper(), name=name, asset_class=cls, price_key=key, logo_url=logo)


class SymbolResolver:
    """symbol -> AssetInfo: built-in map first, then a search provider (Yahoo), else an unpriced 'other' asset."""

    def __init__(self, search: SymbolSearch | None = None) -> None:
        self._search = search

    async def resolve(self, symbol: str) -> AssetInfo:
        sym = symbol.strip().upper()
        hit = known(sym)
        if hit:
            return hit
        if sym in STABLE_SYMBOLS:
            return AssetInfo(sym, sym, "stablecoin", "usd:1")
        if sym in CASH_SYMBOLS:
            return AssetInfo(sym, sym, "cash", f"yahoo:{sym}USD=X")
        if self._search and _SYMBOL_RE.match(sym):
            try:
                found = await self._search.search(sym)
            except Exception:  # search is best-effort
                log.exception("symbol search failed for %s", sym)
                found = None
            if found:
                return found
        return AssetInfo(sym, sym, "other", None)

    async def resolve_many(self, symbols: list[str]) -> dict[str, AssetInfo]:
        uniq = sorted({s.strip().upper() for s in symbols if s and s.strip()})
        infos = await asyncio.gather(*(self.resolve(s) for s in uniq))
        return dict(zip(uniq, infos))


def _default_fallbacks() -> dict[str, str]:
    """CoinGecko 429s often when keyless: fall back to Yahoo's crypto pairs (BTC-USD) and $1 for stablecoins."""
    out: dict[str, str] = {}
    for sym, (_, cls, key, _) in KNOWN.items():
        if not key.startswith("cg:") or key in out:
            continue
        out[key] = "usd:1" if cls == "stablecoin" else f"yahoo:{sym}-USD"
    out["cg:bitcoin"] = "yahoo:BTC-USD"
    out["cg:ethereum"] = "yahoo:ETH-USD"
    out["cg:jupiter-exchange-solana"] = "jup:JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
    return out


class PriceBook:
    """Routes price keys ("<scheme>:<id>") to the provider that owns the scheme and merges the results.
    Keys a provider could not price are retried once through `fallbacks` (e.g. cg:solana -> yahoo:SOL-USD)."""

    def __init__(self, providers: list[PriceProvider], fallbacks: dict[str, str] | None = None) -> None:
        self._providers = {p.scheme: p for p in providers}
        self._fallbacks = _default_fallbacks() if fallbacks is None else fallbacks

    async def _route(self, keys: set[str]) -> dict[str, Quote]:
        by_scheme: dict[str, list[str]] = {}
        out: dict[str, Quote] = {}
        for key in keys:
            scheme, ident = split_key(key)
            if scheme == "usd":
                try:
                    out[key] = Quote(price_usd=float(ident or 1), change_24h_pct=0.0)
                except ValueError:
                    pass
                continue
            by_scheme.setdefault(scheme, []).append(ident)
        schemes = [s for s in by_scheme if s in self._providers]
        results = await asyncio.gather(
            *(self._providers[s].quotes(by_scheme[s]) for s in schemes), return_exceptions=True
        )
        for scheme, res in zip(schemes, results):
            if isinstance(res, BaseException):
                log.warning("price provider %s failed: %s", scheme, res)
                continue
            for ident, q in res.items():
                out[f"{scheme}:{ident}"] = q
        return out

    async def quotes(self, keys: list[str]) -> dict[str, Quote]:
        wanted = {k for k in keys if k}
        out = await self._route(wanted)
        retry = {k: self._fallbacks[k] for k in wanted - out.keys() if k in self._fallbacks}
        if retry:
            alt = await self._route(set(retry.values()))
            for key, fb in retry.items():
                if fb in alt:
                    out[key] = alt[fb]
        return out
