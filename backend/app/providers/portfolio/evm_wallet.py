"""EVM wallets (Ethereum, Base, Arbitrum, Optimism, Polygon), keyless and free.

Per chain and address the full token list comes from the chain's public Blockscout explorer API v2
(`/api/v2/addresses/{addr}` for the native coin, `/api/v2/addresses/{addr}/tokens?type=ERC-20` for tokens, sorted by
fiat value so paging stops at dust). Several Blockscout hosts sit behind a Cloudflare browser challenge for some
networks/IPs (403 HTML) and the multichain `api.blockscout.com` needs a key; for those the chain falls back to a public
JSON-RPC node: native balance plus `balanceOf` for a curated list of major tokens (stablecoins, wrapped ETH/BTC, chain
tokens), so the main holdings still sync.

Pricing: known symbols (catalog) and curated tokens carry a CoinGecko price key; other tokens use Blockscout's
`exchange_rate` (CoinGecko-sourced) as a fixed `usd:<price>` key, which refreshes on every sync. Hidden and counted in
the account note: scam-flagged tokens, tokens without a price, dust (< $1), and illiquid airdrops (worth more than the
token's whole 24h volume, or trading under $1k a day).
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from dataclasses import dataclass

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
    short,
    skip_note,
    split_addresses,
)
from app.providers.prices.catalog import STABLE_SYMBOLS, known
from app.providers.prices.coingecko import token_key

log = logging.getLogger(__name__)

_ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
MIN_VALUE_USD = 1.0
MAX_TOKEN_PAGES = 4
BLOCKSCOUT_BUDGET_S = 20.0  # per chain+address; an overloaded explorer falls back to RPC instead of stalling the sync
BLOCKSCOUT_TIMEOUT_S = 10.0
RPC_BATCH = 10  # some public nodes (Optimism) refuse batches over 10 calls
CONCURRENCY = 4
ILLIQUID_MIN_USD = 1000.0
LOW_VOLUME_USD = 1000.0  # tokens trading less than this a day are dead airdrops, not sellable holdings
BALANCE_OF = "0x70a08231"

# Blockscout symbols that are the same asset as a catalog symbol (bridged / wrapped variants)
SYMBOL_ALIASES = {"USDC.E": "USDC", "USDBC": "USDC", "USD₮0": "USDT", "USDT0": "USDT", "WPOL": "POL", "WMATIC": "POL"}
EXTRA_KEYS = {  # symbols the catalog does not know -> CoinGecko ids
    "POL": ("Polygon Ecosystem Token", "cg:polygon-ecosystem-token"),
    "MATIC": ("Polygon Ecosystem Token", "cg:polygon-ecosystem-token"),
    "ARB": ("Arbitrum", "cg:arbitrum"),
    "OP": ("Optimism", "cg:optimism"),
    "AERO": ("Aerodrome Finance", "cg:aerodrome-finance"),
    "CBETH": ("Coinbase Wrapped Staked ETH", "cg:coinbase-wrapped-staked-eth"),
}


@dataclass(frozen=True)
class Token:
    address: str
    symbol: str
    decimals: int


@dataclass(frozen=True)
class Chain:
    key: str
    label: str
    blockscout: str | None
    rpcs: tuple[str, ...]
    native_symbol: str
    tokens: tuple[Token, ...]


CHAINS: tuple[Chain, ...] = (
    Chain(
        "ethereum",
        "Ethereum",
        "https://eth.blockscout.com",
        ("https://ethereum-rpc.publicnode.com",),
        "ETH",
        (
            Token("0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", "USDC", 6),
            Token("0xdAC17F958D2ee523a2206206994597C13D831ec7", "USDT", 6),
            Token("0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2", "WETH", 18),
            Token("0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599", "WBTC", 8),
            Token("0x6B175474E89094C44Da98b954EedeAC495271d0F", "DAI", 18),
            Token("0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf", "CBBTC", 8),
        ),
    ),
    Chain(
        "base",
        "Base",
        "https://base.blockscout.com",
        ("https://mainnet.base.org", "https://base-rpc.publicnode.com"),
        "ETH",
        (
            Token("0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "USDC", 6),
            Token("0xd9aAEc86B65D86f6A7B5B1b0c42FFA531710b6CA", "USDC", 6),  # USDbC
            Token("0x4200000000000000000000000000000000000006", "WETH", 18),
            Token("0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf", "CBBTC", 8),
            Token("0x50c5725949A6F0c72E6C4a641F24049A917DB0Cb", "DAI", 18),
            Token("0x940181a94A35A4569E4529A3CDfB74e38FD98631", "AERO", 18),
            Token("0x2Ae3F1Ec7F1F5012CFEab0185bfc7aa3cf0DEc22", "CBETH", 18),
        ),
    ),
    Chain(
        "arbitrum",
        "Arbitrum",
        "https://arbitrum.blockscout.com",
        ("https://arb1.arbitrum.io/rpc", "https://arbitrum-one-rpc.publicnode.com"),
        "ETH",
        (
            Token("0xaf88d065e77c8cC2239327C5EDb3A432268e5831", "USDC", 6),
            Token("0xFF970A61A04b1cA14834A43f5dE4533eBDDB5CC8", "USDC", 6),  # USDC.e
            Token("0xFd086bC7CD5C481DCC9C85ebE478A1C0b69FCbb9", "USDT", 6),
            Token("0x82aF49447D8a07e3bd95BD0d56f35241523fBab1", "WETH", 18),
            Token("0x912CE59144191C1204E64559FE8253a0e49E6548", "ARB", 18),
            Token("0x2f2a2543B76A4166549F7aaB2e75Bef0aefC5B0f", "WBTC", 8),
            Token("0xDA10009cBd5D07dd0CeCc66161FC93D7c9000da1", "DAI", 18),
        ),
    ),
    Chain(
        "optimism",
        "Optimism",
        "https://explorer.optimism.io",  # Blockscout (optimism.blockscout.com redirects here)
        ("https://mainnet.optimism.io", "https://optimism-rpc.publicnode.com"),
        "ETH",
        (
            Token("0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85", "USDC", 6),
            Token("0x7F5c764cBc14f9669B88837ca1490cCa17c31607", "USDC", 6),  # USDC.e
            Token("0x94b008aA00579c1307B0EF2c499aD98a8ce58e58", "USDT", 6),
            Token("0x4200000000000000000000000000000000000006", "WETH", 18),
            Token("0x4200000000000000000000000000000000000042", "OP", 18),
            Token("0xDA10009cBd5D07dd0CeCc66161FC93D7c9000da1", "DAI", 18),
        ),
    ),
    Chain(
        "polygon",
        "Polygon",
        "https://polygon.blockscout.com",
        ("https://polygon-bor-rpc.publicnode.com",),
        "POL",
        (
            Token("0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359", "USDC", 6),
            Token("0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174", "USDC", 6),  # USDC.e
            Token("0xc2132D05D31c914a87C6611C10748AEb04B58e8F", "USDT", 6),
            Token("0x7ceB23fD6bC0adD59E62ac25578270cFf1b9f619", "WETH", 18),
            Token("0x1BFD67037B42Cf73acF2047067bd4F2C47D9BfD6", "WBTC", 8),
            Token("0x8f3Cf7ad23Cd3CaDbD9735AFf958023239c6A063", "DAI", 18),
            Token("0x0d500B1d8E8eF31E21C99d1Db9A6444d3ADf1270", "POL", 18),  # WPOL
        ),
    ),
)

SPEC = ConnectorSpec(
    key="evm",
    kind="wallet",
    label="EVM wallet",
    logo="https://coin-images.coingecko.com/coins/images/279/large/ethereum.png",
    docs_url="https://docs.blockscout.com/devs/apis/rest",
    address_field="addresses",
    fields=(
        FieldSpec(
            "addresses",
            "Wallet addresses",
            type="textarea",
            help="One or more public 0x addresses (comma or newline separated). Read-only: no keys or seed phrase.",
            placeholder="0x…",
        ),
    ),
    instructions=(
        "Paste the public address of each wallet (MetaMask, Rabby, Coinbase Wallet, Ledger…): 0x followed by 40 hex "
        "characters. Sidereon reads balances on Ethereum, Base, Arbitrum, Optimism and Polygon from public block "
        "explorers (Blockscout) and public RPC nodes. Never paste a private key or seed phrase. Tokens without a "
        "market price, scam-flagged tokens and dust under $1 are hidden."
    ),
)


def validate_evm_addresses(raw: str | None) -> list[str]:
    addrs = split_addresses(raw)
    if not addrs:
        raise SourceError("Enter at least one 0x wallet address")
    bad = [a for a in addrs if not _ADDRESS.match(a)]
    if bad:
        raise SourceError(f"Not a valid EVM address: {bad[0][:48]} (expected 0x followed by 40 hex characters)")
    return list(dict.fromkeys(a.lower() for a in addrs))


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def _price_key(symbol: str) -> tuple[str | None, str | None, str | None, str]:
    """symbol -> (name, price_key, logo, asset_class) from the catalog / extra ids (Nones when unknown)."""
    info = known(symbol)
    if info:
        return info.name, info.price_key, info.logo_url, info.asset_class
    if symbol in EXTRA_KEYS:
        name, key = EXTRA_KEYS[symbol]
        return name, key, None, "crypto"
    if symbol in STABLE_SYMBOLS:
        return None, "usd:1", None, "stablecoin"
    return None, None, None, "crypto"


class _Tally:
    def __init__(self) -> None:
        self.spam = 0
        self.unpriced = 0
        self.dust = 0
        self.illiquid = 0
        self.failed_chains: set[str] = set()
        self.ok_chains: set[str] = set()


class _Unavailable(Exception):
    """Blockscout host unusable from here (challenge page, paywall, outage): use the RPC fallback."""


class EvmWalletSource(BaseConnector):
    provider = "evm"
    spec = SPEC

    def __init__(self, ctx: ConnectorContext, chains: tuple[Chain, ...] = CHAINS) -> None:
        self._ctx = ctx
        self._http: httpx.AsyncClient = ctx.http
        self._chains = chains

    # ------------------------------------------------------------------ connect form
    def validate(self, values: dict[str, str]) -> dict[str, str]:
        values["addresses"] = ",".join(validate_evm_addresses(values.get("addresses")))
        return values

    def default_label(self, values: dict[str, str]) -> str:
        addrs = (values.get("address") or "").split(",")
        extra = f" +{len(addrs) - 1}" if len(addrs) > 1 else ""
        return f"EVM {short(addrs[0])}{extra}" if addrs and addrs[0] else "EVM wallet"

    # ------------------------------------------------------------------ fetch
    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        addrs = validate_evm_addresses(account.address)
        tally = _Tally()
        jobs = [self._scan(chain, addr, tally) for chain in self._chains for addr in addrs]
        results = await gather_limited(CONCURRENCY, jobs)
        drafts: list[PositionDraft] = []
        for res in results:
            if isinstance(res, BaseException):
                log.info("evm scan failed: %s", type(res).__name__)
                continue
            drafts.extend(res)
        if not tally.ok_chains:
            raise SourceError("Could not reach any EVM explorer or RPC node; try again shortly")
        drafts = await self._finalise(drafts, tally)
        note = skip_note(dust=tally.dust, spam=tally.spam, unpriced=tally.unpriced, illiquid=tally.illiquid)
        failed = sorted(tally.failed_chains - tally.ok_chains)
        if failed:
            note = "; ".join(x for x in (note, f"{', '.join(failed)} unreachable") if x)
        return SyncResult(merge_drafts(drafts), note=note)

    async def _scan(self, chain: Chain, addr: str, tally: _Tally) -> list[PositionDraft]:
        if chain.blockscout:
            local = _Tally()
            try:
                out = await asyncio.wait_for(self._blockscout(chain, addr, local), BLOCKSCOUT_BUDGET_S)
            except (_Unavailable, TimeoutError) as exc:
                log.info("blockscout %s unavailable (%s); using RPC", chain.key, type(exc).__name__)
            else:
                tally.spam += local.spam
                tally.unpriced += local.unpriced
                tally.dust += local.dust
                tally.illiquid += local.illiquid
                tally.ok_chains.add(chain.label)
                return out
        try:
            out = await self._rpc_scan(chain, addr)
        except _Unavailable:
            tally.failed_chains.add(chain.label)
            return []
        tally.ok_chains.add(chain.label)
        return out

    # ------------------------------------------------------------------ Blockscout
    async def _bs_get(self, url: str, params: dict | None = None) -> dict:
        try:
            r = await request_with_retry(
                self._http,
                "GET",
                url,
                params=params,
                attempts=2,
                headers={"accept": "application/json"},
                timeout=BLOCKSCOUT_TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            raise _Unavailable(type(exc).__name__) from exc
        if r.status_code == 404:
            return {}
        if r.status_code >= 400 or "json" not in r.headers.get("content-type", ""):
            raise _Unavailable(f"HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as exc:
            raise _Unavailable("bad JSON") from exc
        return data if isinstance(data, dict) else {}

    async def _blockscout(self, chain: Chain, addr: str, tally: _Tally) -> list[PositionDraft]:
        base = f"{chain.blockscout}/api/v2/addresses/{addr}"
        info = await self._bs_get(base)
        drafts: list[PositionDraft] = []
        native = _num(info.get("coin_balance"))
        if native:
            qty = native / 1e18
            rate = _num(info.get("exchange_rate"))
            drafts.append(self._draft(chain.native_symbol, qty, rate, None, None))
        params: dict = {"type": "ERC-20"}
        for _ in range(MAX_TOKEN_PAGES):
            page = await self._bs_get(f"{base}/tokens", params)
            for item in page.get("items") or []:
                d = self._token_draft(item, tally, chain.key)
                if d:
                    drafts.append(d)
            nxt = page.get("next_page_params")
            if not nxt:
                break
            fiat = _num(nxt.get("fiat_value"))
            if fiat is not None and fiat < MIN_VALUE_USD:
                break  # items are sorted by fiat value: the rest is dust / unpriced
            params = {"type": "ERC-20", **nxt}
        return drafts

    def _token_draft(self, item: dict, tally: _Tally, chain: str | None = None) -> PositionDraft | None:
        tok = item.get("token") or {}
        if tok.get("type") not in (None, "ERC-20"):
            return None
        if tok.get("is_scam") or (tok.get("reputation") not in (None, "ok")):
            tally.spam += 1
            return None
        raw, dec = _num(item.get("value")), _num(tok.get("decimals"))
        if not raw or dec is None:
            return None
        qty = raw / 10 ** int(dec)
        rate = _num(tok.get("exchange_rate"))
        if not rate or rate <= 0:
            tally.unpriced += 1
            return None
        value = qty * rate
        if value < MIN_VALUE_USD:
            tally.dust += 1
            return None
        vol = _num(tok.get("volume_24h"))
        if vol is not None and (vol < LOW_VOLUME_USD or (value > ILLIQUID_MIN_USD and value > vol)):
            tally.illiquid += 1
            return None
        sym = str(tok.get("symbol") or "").strip().upper()
        if not sym or len(sym) > 20:
            tally.spam += 1
            return None
        address = tok.get("address_hash") or tok.get("address")
        live_key = token_key(chain, str(address)) if chain and address else None
        return self._draft(sym, qty, rate, tok.get("name"), tok.get("icon_url"), live_key)

    @staticmethod
    def _draft(symbol: str, qty: float, rate: float | None, name: str | None, icon: str | None,
               live_key: str | None = None) -> PositionDraft:
        sym = SYMBOL_ALIASES.get(symbol.upper(), symbol.upper())
        kname, key, logo, cls = _price_key(sym)
        if key is None:  # outside the catalog: CoinGecko by contract (live price + history), else the sync's rate
            key = live_key or (f"usd:{rate:.10g}" if rate else None)
        return PositionDraft(
            symbol=sym,
            quantity=qty,
            name=kname or name or sym,
            asset_class=cls,
            price_usd=rate,
            logo_url=logo or icon,
            price_key=key,
        )

    # ------------------------------------------------------------------ RPC fallback
    async def _rpc_batch(self, chain: Chain, calls: list[tuple[str, list]]) -> list:
        last: Exception | None = None
        for url in chain.rpcs:
            try:
                out: list = []
                for i in range(0, len(calls), RPC_BATCH):
                    chunk = calls[i : i + RPC_BATCH]
                    body = [{"jsonrpc": "2.0", "id": j, "method": m, "params": p} for j, (m, p) in enumerate(chunk)]
                    r = await request_with_retry(self._http, "POST", url, json=body, attempts=3)
                    if r.status_code >= 400:
                        raise _Unavailable(f"HTTP {r.status_code}")
                    data = r.json()
                    if not isinstance(data, list):
                        raise _Unavailable("batch refused")
                    by_id = {x.get("id"): x.get("result") for x in data if isinstance(x, dict)}
                    out.extend(by_id.get(j) for j in range(len(chunk)))
                return out
            except (httpx.HTTPError, ValueError, _Unavailable) as exc:
                last = exc
                continue
        raise _Unavailable(type(last).__name__ if last else "no RPC")

    async def _rpc_scan(self, chain: Chain, addr: str) -> list[PositionDraft]:
        word = "0" * 24 + addr[2:].lower()
        calls: list[tuple[str, list]] = [("eth_getBalance", [addr, "latest"])]
        calls += [("eth_call", [{"to": t.address, "data": BALANCE_OF + word}, "latest"]) for t in chain.tokens]
        res = await self._rpc_batch(chain, calls)
        drafts: list[PositionDraft] = []

        def hexint(v) -> int:
            try:
                return int(v, 16) if isinstance(v, str) and v not in ("0x", "") else 0
            except ValueError:
                return 0

        bal = hexint(res[0])
        if bal:
            drafts.append(self._draft(chain.native_symbol, bal / 1e18, None, None, None))
        for tok, v in zip(chain.tokens, res[1:]):
            raw = hexint(v)
            if raw:
                drafts.append(self._draft(tok.symbol, raw / 10**tok.decimals, None, None, None))
        return drafts

    # ------------------------------------------------------------------ dust filter for RPC-sourced rows
    async def _finalise(self, drafts: list[PositionDraft], tally: _Tally) -> list[PositionDraft]:
        """Price the merged positions that came without a price (RPC fallback) and drop the dust."""
        merged = merge_drafts(drafts)
        keys = [d.price_key for d in merged if d.price_usd is None and d.price_key]
        quotes: dict = {}
        prices = self._ctx.prices
        if keys and prices is not None:
            try:
                quotes = await prices.quotes(keys)
            except Exception:  # pricing is best effort; PortfolioService reprices anyway
                log.info("evm dust pricing failed", exc_info=True)
        out: list[PositionDraft] = []
        for d in merged:
            q = quotes.get(d.price_key or "")
            price = d.price_usd if d.price_usd is not None else (q.price_usd if q else None)
            if price is not None and d.quantity * price < MIN_VALUE_USD:
                tally.dust += 1
                continue
            if q and d.price_usd is None:
                d.price_usd = q.price_usd
                d.change_24h_pct = q.change_24h_pct
            out.append(d)
        return out
