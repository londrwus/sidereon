"""Solana wallet via JSON-RPC (getBalance + getTokenAccountsByOwner for Token and Token-2022), Jupiter metadata/prices."""

from __future__ import annotations

import asyncio
import logging

import httpx

from app.core.config import Settings
from app.providers.portfolio.base import PositionDraft, SourceAccount, SourceError
from app.providers.prices.catalog import KNOWN_MINTS, STABLE_SYMBOLS, known
from app.providers.prices.jupiter import JupiterPrices

log = logging.getLogger(__name__)

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
WSOL_MINT = "So11111111111111111111111111111111111111112"
MIN_VALUE_USD = 0.5
MAX_MINTS = 150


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


class SolanaWalletSource:
    provider = "solana"

    def __init__(self, settings: Settings, http: httpx.AsyncClient, jupiter: JupiterPrices) -> None:
        self._url = rpc_url(settings)
        self._http = http
        self._jup = jupiter

    async def _rpc(self, method: str, params: list) -> dict:
        try:
            r = await self._http.post(self._url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            r.raise_for_status()
            body = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceError(f"Solana RPC unavailable ({type(exc).__name__})") from exc
        if body.get("error"):
            raise SourceError(f"Solana RPC error: {body['error'].get('message', 'unknown')}")
        return body.get("result") or {}

    async def _token_balances(self, owner: str, program: str) -> dict[str, float]:
        res = await self._rpc("getTokenAccountsByOwner", [owner, {"programId": program}, {"encoding": "jsonParsed"}])
        out: dict[str, float] = {}
        for acc in res.get("value") or []:
            info = (((acc.get("account") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
            amt = info.get("tokenAmount") or {}
            mint = info.get("mint")
            if not mint or not amt.get("decimals"):
                continue  # decimals 0 -> NFTs / non-fungible
            ui = float(amt.get("uiAmountString") or amt.get("uiAmount") or 0)
            if ui > 0:
                out[mint] = out.get(mint, 0.0) + ui
        return out

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        owner = validate_address(account.address)
        bal, spl, t22 = await asyncio.gather(
            self._rpc("getBalance", [owner]),
            self._token_balances(owner, TOKEN_PROGRAM),
            self._token_balances(owner, TOKEN_2022_PROGRAM),
        )
        amounts: dict[str, float] = {}
        for src in (spl, t22):
            for mint, q in src.items():
                amounts[mint] = amounts.get(mint, 0.0) + q
        lamports = bal.get("value") if isinstance(bal, dict) else bal
        sol = (lamports or 0) / 1e9
        if sol > 0:
            amounts[WSOL_MINT] = amounts.get(WSOL_MINT, 0.0) + sol
        if not amounts:
            return []

        known_first = sorted(amounts, key=lambda m: (m not in KNOWN_MINTS, -amounts[m]))
        mints = known_first[:MAX_MINTS]  # spam-airdropped wallets can hold thousands of junk mints
        prices = await self._jup.quotes(mints)
        unknown = [
            m
            for m in mints
            if m not in KNOWN_MINTS and m in prices and prices[m].price_usd * amounts[m] >= MIN_VALUE_USD
        ]
        meta = await self._jup.token_meta(unknown) if unknown else {}

        drafts: list[PositionDraft] = []
        for mint, qty in amounts.items():
            q = prices.get(mint)
            sym = KNOWN_MINTS.get(mint)
            info = known(sym) if sym else None
            m = meta.get(mint)
            if not sym and not m:
                continue  # unlisted / spam token
            if q is None and not info:
                continue
            symbol = sym or m.symbol.upper()
            if q is not None and q.price_usd * qty < MIN_VALUE_USD:
                continue
            cls = info.asset_class if info else ("stablecoin" if symbol in STABLE_SYMBOLS else "crypto")
            drafts.append(
                PositionDraft(
                    symbol=symbol,
                    quantity=qty,
                    name=info.name if info else m.name,
                    asset_class=cls,
                    price_usd=q.price_usd if q else None,
                    change_24h_pct=q.change_24h_pct if q else None,
                    logo_url=(info.logo_url if info else None) or (m.icon if m else None),
                    price_key=f"jup:{mint}" if q else (info.price_key if info else None),
                )
            )
        return drafts
