"""Solana wallets (any number of addresses per account) via JSON-RPC; prices and token metadata from Jupiter.

Per sync:
- native SOL for every address in ONE `getMultipleAccounts` call (100 addresses per call);
- SPL Token and Token-2022 balances (`getTokenAccountsByOwner`, jsonParsed) per address and program;
- native stake accounts (`getProgramAccounts` on the Stake program, memcmp on the staker (offset 12) and withdrawer
  (offset 44) authorities, data sliced to zero bytes) valued in SOL as one "SOL-STAKED" holding;
- liquid staking tokens (jitoSOL, mSOL, bSOL, INF, JupSOL, ...) are ordinary SPL tokens priced by Jupiter Price v3;
- xStocks (tokenized shares, prices/xstocks.py) come back as equity/ETF holdings that match like the underlying.
Spam handling: tokens without a Jupiter price, or neither well-known nor Jupiter-verified, are hidden; so are
unknown tokens under $1 (dust; known coins count down to a cent), positions worth more than the token's whole pool
liquidity (unrealisable airdrops) and NFTs; the counts come back in the sync note.

RPC: SOLANA_RPC_URL (public mainnet by default) or Helius when HELIUS_API_KEY is set (both free). Calls run with a
small concurrency limit (higher on Helius) and retry with backoff on 429/5xx and RPC rate-limit errors so the public endpoint is not
hammered; a failing stake lookup never fails the wallet.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

import httpx

from app.core.config import Settings
from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.portfolio.connectors import (
    BaseConnector,
    ConnectorSpec,
    FieldSpec,
    SyncResult,
    gather_limited,
    short,
    skip_note,
    split_addresses,
)
from app.providers.portfolio.world_positions import scan_wallet
from app.providers.prices.catalog import KNOWN_MINTS, STABLE_SYMBOLS, known
from app.providers.prices.jupiter import JupiterPrices
from app.providers.prices.xstocks import XSTOCKS, xstock_from_meta

log = logging.getLogger(__name__)

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
STAKE_PROGRAM = "Stake11111111111111111111111111111111111111"
WSOL_MINT = "So11111111111111111111111111111111111111112"
STAKER_OFFSET = 12  # StakeStateV2: u32 enum tag, Meta{rent_exempt_reserve u64, staker Pubkey, withdrawer Pubkey}
WITHDRAWER_OFFSET = 44
MIN_VALUE_USD = 1.0  # unknown tokens below this are airdrop dust
MIN_KNOWN_USD = 0.01  # known coins (SOL, USDC, LSTs, xStocks) count down to a cent: small wallets are real money
MAX_MINTS = 150  # spam-airdropped wallets can hold thousands of junk mints
RPC_CONCURRENCY = 3  # public endpoint
HELIUS_CONCURRENCY = 4
HELIUS_MIN_INTERVAL_S = 0.22  # our Helius project allows 5 RPC (and 5 getProgramAccounts) req/s; stay under it
RPC_ATTEMPTS = 4
MULTI_ACCOUNTS_BATCH = 100

# Liquid staking tokens (priced by Jupiter like any SPL token; listed so they are never treated as spam)
LST_MINTS: dict[str, tuple[str, str]] = {
    "J1toso1uCk3RLmjorhTtrVwY9HJ7X8V9yYac6Y7kGCPn": ("JITOSOL", "Jito Staked SOL"),
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So": ("MSOL", "Marinade Staked SOL"),
    "bSo13r4TkiE4KumL71LsHTPpL2euBYLFx6h9HP3piy1": ("BSOL", "BlazeStake Staked SOL"),
    "5oVNBeEEQvYi1cX3ir8Dx5n1P7pdxydbGF2X4TxVusJm": ("INF", "Infinity (Sanctum)"),
    "jupSoLaHXQiZZTSfEWMTRRgpnyFm8f6sZdosWBjx93v": ("JUPSOL", "Jupiter Staked SOL"),
    "he1iusmfkpAdwvxLNGV8Y1iSbj4rUy6yMhEA3fotn9A": ("HSOL", "Helius Staked SOL"),
    "BNso1VUJnh4zcfpZa6986Ea66P6TCp59hvtNJ8b1X85": ("BNSOL", "Binance Staked SOL"),
    "Dso1bDeDjCQxTrWHqUUi63oBvV7Mdm6WaobLbQ7gnPQ": ("DSOL", "Drift Staked SOL"),
    "vSoLxydx6akxyMD9XEcPvGYNGq6Nn66oqVb3UkGkei7": ("VSOL", "The Vault Staked SOL"),
    "BonK1YhkXEGLZzwtcvRTip3gAL9nCeQD7ppZBLXhtTs": ("BONKSOL", "Bonk Staked SOL"),
    "picobAEvs6w7QEknPce34wAE4gknZA9v5tTonnmHYdX": ("PICOSOL", "Pico Staked SOL"),
}

SPEC = ConnectorSpec(
    key="solana",
    kind="wallet",
    label="Solana wallet",
    logo="https://coin-images.coingecko.com/coins/images/4128/large/solana.png",
    docs_url="https://solana.com/docs/rpc",
    address_field="addresses",
    fields=(
        FieldSpec(
            "addresses",
            "Wallet addresses",
            "textarea",
            help="One or more public addresses (Phantom, Solflare, Backpack, Ledger...), comma or newline separated",
            placeholder="7xKX...q9Fz",
        ),
    ),
    instructions=(
        "Paste your public wallet address(es); no keys or signatures are needed and nothing can be moved. "
        "Sidereon reads SOL, every SPL / Token-2022 token, native stake accounts and liquid staking tokens "
        "(jitoSOL, mSOL, bSOL, INF, JupSOL...). Tokens without a price or not verified by Jupiter and balances under "
        "$1 are hidden. Free: public Solana RPC (or your own free Helius key via HELIUS_API_KEY)."
    ),
)


def xstock_draft(mint: str, xs: tuple[str, str, str], qty: float, q: Any, m: Any) -> PositionDraft:
    """An xStock as a share of its underlying: symbol 'NVDAx', class equity/etf, priced on Jupiter."""
    token_symbol, underlying, cls = xs
    base = known(underlying)
    name = (m.name if m else None) or f"{base.name if base else underlying} xStock"
    return PositionDraft(
        symbol=token_symbol,
        quantity=qty,
        name=name,
        asset_class=cls,
        price_usd=q.price_usd,
        change_24h_pct=q.change_24h_pct,
        logo_url=(m.icon if m else None) or (base.logo_url if base else None),
        price_key=f"jup:{mint}",
    )


def rpc_url(settings: Settings) -> str:
    if settings.helius_api_key:
        return f"https://mainnet.helius-rpc.com/?api-key={settings.helius_api_key}"
    return settings.solana_rpc_url


def validate_address(address: str | None) -> str:
    address = (address or "").strip()
    try:
        from solders.pubkey import Pubkey

        Pubkey.from_string(address)
    except Exception as exc:  # solders raises various errors on bad input
        raise SourceError("Not a valid Solana address") from exc
    return address


def validate_addresses(raw: str | None) -> list[str]:
    addrs = split_addresses(raw)
    if not addrs:
        raise SourceError("Enter at least one Solana address")
    for a in addrs:
        try:
            validate_address(a)
        except SourceError:
            raise SourceError(f"Not a valid Solana address: {short(a)}") from None
    return addrs


class _RpcRateLimited(Exception):
    pass


class SolanaWalletSource(BaseConnector):
    provider = "solana"
    spec = SPEC

    def __init__(self, settings: Settings, http: httpx.AsyncClient, jupiter: JupiterPrices, sleep=None) -> None:
        self._url = rpc_url(settings)
        self._http = http
        self._jup = jupiter
        self._concurrency = HELIUS_CONCURRENCY if settings.helius_api_key else RPC_CONCURRENCY
        self._sem = asyncio.Semaphore(self._concurrency)
        self._min_interval = HELIUS_MIN_INTERVAL_S if settings.helius_api_key else 0.0
        self._pace_lock = asyncio.Lock()
        self._next_slot = 0.0
        self._sleep = sleep or asyncio.sleep
        self._world_key = getattr(settings, "world_api_key", None)

    # ------------------------------------------------------------------ connect form
    def validate(self, values: dict[str, str]) -> dict[str, str]:
        values["addresses"] = ",".join(validate_addresses(values.get("addresses")))
        return values

    def default_label(self, values: dict[str, str]) -> str:
        addrs = (values.get("address") or "").split(",")
        extra = f" +{len(addrs) - 1}" if len(addrs) > 1 else ""
        return f"Solana {short(addrs[0])}{extra}"

    # ------------------------------------------------------------------ RPC
    async def _pace(self) -> None:
        """Space request starts by the provider's per-second limit (no-op on the public endpoint)."""
        if not self._min_interval:
            return
        async with self._pace_lock:
            now = asyncio.get_running_loop().time()
            wait = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + self._min_interval
        if wait > 0:
            await self._sleep(wait)

    async def _rpc(self, method: str, params: list) -> Any:
        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        last: Exception | None = None
        for attempt in range(RPC_ATTEMPTS):
            try:
                async with self._sem:
                    await self._pace()
                    r = await self._http.post(self._url, json=payload)
                if r.status_code == 429 or r.status_code >= 500:
                    raise _RpcRateLimited(f"HTTP {r.status_code}")
                r.raise_for_status()
                body = r.json()
                err = body.get("error")
                if err:
                    if err.get("code") in (-32005, -32429, 429) or "rate" in str(err.get("message", "")).lower():
                        raise _RpcRateLimited(str(err.get("code")))
                    raise SourceError(f"Solana RPC error: {err.get('message', 'unknown')}")
                return body.get("result")
            except (httpx.HTTPError, ValueError, _RpcRateLimited) as exc:
                last = exc
                if attempt < RPC_ATTEMPTS - 1:
                    await self._sleep(min(6.0, 0.5 * 2**attempt) * (0.75 + random.random() * 0.5))
        raise SourceError(f"Solana RPC unavailable ({type(last).__name__}); try again shortly")

    async def _native_balances(self, owners: list[str]) -> dict[str, float]:
        out: dict[str, float] = {}
        for i in range(0, len(owners), MULTI_ACCOUNTS_BATCH):
            chunk = owners[i : i + MULTI_ACCOUNTS_BATCH]
            res = await self._rpc("getMultipleAccounts", [chunk, {"encoding": "base64", "dataSlice": {"offset": 0,
                                                                                                    "length": 0}}])
            for owner, acc in zip(chunk, (res or {}).get("value") or []):
                out[owner] = ((acc or {}).get("lamports") or 0) / 1e9
        return out

    async def _token_balances(self, owner: str, program: str) -> tuple[dict[str, float], int]:
        """mint -> ui amount for one owner and token program; plus the number of NFT-like (decimals 0) accounts."""
        res = await self._rpc("getTokenAccountsByOwner", [owner, {"programId": program}, {"encoding": "jsonParsed"}])
        out: dict[str, float] = {}
        nfts = 0
        for acc in (res or {}).get("value") or []:
            info = (((acc.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
            amt = info.get("tokenAmount") or {}
            mint = info.get("mint")
            ui = float(amt.get("uiAmountString") or amt.get("uiAmount") or 0)
            if not mint or ui <= 0:
                continue
            if not amt.get("decimals"):
                nfts += 1  # decimals 0 -> NFTs / non-fungible
                continue
            out[mint] = out.get(mint, 0.0) + ui
        return out, nfts

    async def _stake_lamports(self, owner: str) -> dict[str, int]:
        """stake account pubkey -> lamports for accounts whose staker or withdrawer authority is `owner`."""
        out: dict[str, int] = {}
        for offset in (STAKER_OFFSET, WITHDRAWER_OFFSET):
            res = await self._rpc(
                "getProgramAccounts",
                [
                    STAKE_PROGRAM,
                    {
                        "encoding": "base64",
                        "dataSlice": {"offset": 0, "length": 0},
                        "filters": [{"dataSize": 200}, {"memcmp": {"offset": offset, "bytes": owner}}],
                    },
                ],
            )
            for row in res or []:
                acct = row.get("account") or {}
                if row.get("pubkey"):
                    out[row["pubkey"]] = int(acct.get("lamports") or 0)
        return out

    # ------------------------------------------------------------------ fetch
    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        owners = validate_addresses(account.address)
        natives = await self._native_balances(owners)
        jobs = [self._token_balances(o, p) for o in owners for p in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM)]
        stake_jobs = [self._stake_lamports(o) for o in owners]
        results = await gather_limited(self._concurrency, [*jobs, *stake_jobs])
        token_res, stake_res = results[: len(jobs)], results[len(jobs) :]

        amounts: dict[str, float] = {}
        nfts = 0
        for res in token_res:
            if isinstance(res, BaseException):
                raise res if isinstance(res, SourceError) else SourceError("Solana RPC unavailable") from res
            bal, n = res
            nfts += n
            for mint, q in bal.items():
                amounts[mint] = amounts.get(mint, 0.0) + q
        sol = sum(natives.values())
        if sol > 0:
            amounts[WSOL_MINT] = amounts.get(WSOL_MINT, 0.0) + sol

        stakes: dict[str, int] = {}
        stake_failed = False
        for res in stake_res:
            if isinstance(res, BaseException):
                stake_failed = True
                log.info("stake account lookup failed: %s", type(res).__name__)
                continue
            stakes.update(res)
        staked_sol = sum(stakes.values()) / 1e9

        if not amounts and staked_sol <= 0:
            return SyncResult([], note=skip_note(nfts=nfts))

        trusted = set(KNOWN_MINTS) | set(LST_MINTS) | set(XSTOCKS)
        ranked = sorted(amounts, key=lambda m: (m not in trusted, -amounts[m]))
        mints, unchecked = ranked[:MAX_MINTS], len(ranked) - MAX_MINTS
        quote_mints = list(dict.fromkeys([*mints, WSOL_MINT])) if staked_sol > 0 else mints
        prices = await self._jup.quotes(quote_mints)
        # World outcome tokens are Token-2022 mints Jupiter does not price (jobs alternate SPL / Token-2022)
        t22 = {m for i, r in enumerate(token_res) if i % 2 and not isinstance(r, BaseException) for m in r[0]}
        world = await scan_wallet(self._http, self._world_key, owners, [m for m in mints if m in t22 and m not in prices],
                                  self._rpc)
        mints = [m for m in mints if m not in world.mints]
        need_meta = [
            m for m in mints if m not in KNOWN_MINTS and m in prices and prices[m].price_usd * amounts[m] >= MIN_VALUE_USD
        ]
        meta = await self._jup.token_meta(need_meta) if need_meta else {}

        drafts: list[PositionDraft] = []
        dust = spam = unpriced = illiquid = 0
        for mint in mints:
            qty = amounts[mint]
            q = prices.get(mint)
            sym = KNOWN_MINTS.get(mint) or (LST_MINTS[mint][0] if mint in LST_MINTS else None)
            info = known(sym) if sym else None
            m = meta.get(mint)
            xs = xstock_from_meta(mint, m.symbol if m else None, m.name if m else None, m.dev if m else None)
            floor = MIN_KNOWN_USD if mint in trusted or xs else MIN_VALUE_USD
            if xs and q is not None:
                if q.price_usd * qty < floor:
                    dust += 1
                    continue
                drafts.append(xstock_draft(mint, xs, qty, q, m))
                continue
            if q is None and not info:
                unpriced += 1
                continue
            if q is not None and q.price_usd * qty < floor:
                dust += 1
                continue
            if not sym and not (m and (m.verified or "lst" in m.tags)):
                spam += 1  # priced but unknown and unverified: airdropped junk / unvetted tokens
                continue
            if not sym and q is not None and m and m.liquidity_usd is not None and q.price_usd * qty > m.liquidity_usd:
                illiquid += 1  # worth more than all pool liquidity of the token: the price is not realisable
                continue
            symbol = sym or m.symbol.upper()
            name = (info.name if info else None) or (LST_MINTS[mint][1] if mint in LST_MINTS else None)
            cls = info.asset_class if info else ("stablecoin" if symbol in STABLE_SYMBOLS else "crypto")
            drafts.append(
                PositionDraft(
                    symbol=symbol,
                    quantity=qty,
                    name=name or (m.name if m else symbol),
                    asset_class=cls,
                    price_usd=q.price_usd if q else None,
                    change_24h_pct=q.change_24h_pct if q else None,
                    logo_url=(info.logo_url if info else None) or (m.icon if m else None),
                    price_key=f"jup:{mint}" if q else (info.price_key if info else None),
                )
            )

        if staked_sol > 0:
            q = prices.get(WSOL_MINT)
            sol_info = known("SOL")
            n = len(stakes)
            drafts.append(
                PositionDraft(
                    symbol="SOL-STAKED",
                    quantity=staked_sol,
                    name=f"Staked SOL ({n} stake account{'s' if n != 1 else ''})",
                    asset_class="crypto",
                    price_usd=q.price_usd if q else None,
                    change_24h_pct=q.change_24h_pct if q else None,
                    logo_url=sol_info.logo_url if sol_info else None,
                    price_key=f"jup:{WSOL_MINT}",
                )
            )
        note = skip_note(
            dust=dust, spam_tokens=spam, illiquid_tokens=illiquid, unpriced_tokens=unpriced + max(unchecked, 0),
            nfts=nfts,
        )
        if stake_failed:
            note = "; ".join(x for x in (note, "stake accounts unavailable from RPC") if x)
        if world.note:
            note = "; ".join(x for x in (note, world.note) if x)
        return SyncResult([*drafts, *world.drafts], note=note)
