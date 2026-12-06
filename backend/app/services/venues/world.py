"""Protection bought on World (world.xyz): outcome tokens on Solana via World's Order API, submitted through Lander.

Flow (docs.world.xyz/recipes/trade-from-a-browser): the server asks `GET quote-api.world.xyz/order` for an unsigned
transaction (USDC in, the YES/NO outcome mint out; World routes USDC -> CASH -> outcome in one transaction), the user
partially signs it in their own wallet, and the server forwards the signed bytes to Lander, which adds World's
signature and lands it. The API key stays server-side; nothing is signed here. The send route only forwards
transactions whose message this server built in the last few minutes, so it is not an open relay for the key.

A market routes to World when it is a World market, or when an indexed World market asks the same question (twins).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import logging
from typing import Any

import httpx

from app.core.cache import get_cache
from app.core.http import get_client
from app.domain.models import HedgeTx, HedgeTxRequest, Market
from app.providers.markets.world import CASH_MINT, DECIMALS
from app.services.outcomes import solana_tradable, twins

log = logging.getLogger(__name__)

ORDER_URL = "https://quote-api.world.xyz/order"
LANDER_URL = "https://lander.world.xyz"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SLIPPAGE_BUFFER = 0.02  # USDC sent above shares x ask, so the full size still fills after a small move
MIN_ORDER_USD = 1.0
ISSUED_TTL_S = 300  # the order's blockhash expires well before this
MAX_TX_BYTES = 4096
NOT_CONNECTED = ("World trading switches on as soon as Sidereon's World API access is approved; until then open the "
                 "market on world.xyz.")
ERRORS = {
    "route_not_found": "World has no liquidity on that side right now. Try a smaller size or later.",
    "leg_price_at_limit": "That side is priced at the $1 limit on World, so there is nothing to buy.",
    "insufficient": "The wallet needs the order amount in USDC plus a little SOL for fees.",
    "invalid_fee_account": "The builder fee account is misconfigured; protection is still possible without it.",
}


def message_bytes(raw: bytes) -> bytes:
    """Message part of a wire transaction (legacy or versioned): skip the compact-u16 signature count and signatures,
    which are the only bytes the wallet changes."""
    n = shift = i = 0
    while True:
        if i >= len(raw) or i > 2:
            raise ValueError("bad signature count")
        b = raw[i]
        n |= (b & 0x7F) << shift
        i += 1
        if not b & 0x80:
            break
        shift += 7
    start = i + 64 * n
    if n == 0 or start >= len(raw):
        raise ValueError("truncated transaction")
    return raw[start:]


def _digest(raw: bytes) -> str:
    return hashlib.sha256(message_bytes(raw)).hexdigest()


def _error_note(status: int, data: Any) -> str:
    text = str(data).lower()
    for code, note in ERRORS.items():
        if code in text:
            return note
    if status in (401, 403):
        return "World rejected Sidereon's API key; open the market on world.xyz meanwhile."
    if status == 429:
        return "World is rate limiting right now; try again in a few seconds."
    msg = (data.get("msg") or data.get("message") or data.get("code")) if isinstance(data, dict) else text[:200]
    return f"World could not build the order: {str(msg).rstrip('.')}."


class WorldVenue:
    def __init__(self, container: Any, timeout: float = 10.0) -> None:
        self.c = container
        self.timeout = timeout

    @property
    def _settings(self):
        return self.c.settings

    @property
    def api_key(self) -> str | None:
        return (getattr(self._settings, "world_api_key", None) or "").strip() or None

    @property
    def enabled(self) -> bool:
        return self.api_key is not None

    def _fee_params(self) -> dict[str, str]:
        scale = int(getattr(self._settings, "world_platform_fee_scale", 0) or 0)
        account = getattr(self._settings, "world_fee_account", None)
        if 0 < scale <= 999 and account:
            return {"platformFeeScale": str(scale), "feeAccount": account}
        return {}

    def status(self) -> dict[str, Any]:
        return {"venue": "world", "enabled": self.enabled, "trading": self.enabled,
                "builder_fee": bool(self.enabled and self._fee_params()), "settlement_mint": CASH_MINT}

    # ------------------------------------------------------------ routing
    async def route(self, market: Market | None) -> Market | None:
        """The World market a protection on `market` buys: itself, or a tradable World twin from the index."""
        if market is None or not self.enabled:
            return None
        if market.venue == "world":
            return market if solana_tradable(market) else None
        try:
            pool = await self.c.market_index.all_markets()
        except Exception:  # noqa: BLE001 - routing is best-effort
            return None
        cands = [w for w in pool if w.venue == "world" and solana_tradable(w) and twins(market, w)]
        return max(cands, key=lambda w: w.volume_24h_usd, default=None)

    async def executable(self, market: Market) -> tuple[bool, str] | None:
        """(executable, note) when World decides this market's protection; None when World has nothing to offer."""
        if market.venue == "world" and not self.enabled:
            return False, NOT_CONNECTED
        target = await self.route(market)
        if target is None:
            return (False, "This World market is not open for trading right now.") if market.venue == "world" else None
        where = "" if target.id == market.id else f" on the matching World market ({target.question})"
        return True, f"Executable on Solana via World{where}: pay in USDC, outcome tokens settle in CASH."

    # ------------------------------------------------------------ transactions
    async def _fresh(self, market: Market) -> Market:
        try:
            return await self.c.market_index.get(market.id) or market
        except Exception:  # noqa: BLE001
            return market

    async def transaction(self, req: HedgeTxRequest, market: Market | None) -> HedgeTx:
        if not self.enabled:
            return HedgeTx(transaction_b64=None, venue="world", note=NOT_CONNECTED)
        target = await self.route(market)
        if target is None or target.solana is None:
            return HedgeTx(transaction_b64=None, venue="world", note="No open World market for this event right now.")
        target = await self._fresh(target)
        mint = target.solana.yes_mint if req.side == "yes" else target.solana.no_mint
        if not mint:
            return HedgeTx(transaction_b64=None, venue="world", note="World has not published that outcome token yet.")
        p = target.prob_yes if req.side == "yes" else 1.0 - target.prob_yes
        ask = min(p + (target.spread or 0.0) / 2.0, 0.99)
        usd = max(MIN_ORDER_USD, round(req.shares * ask * (1 + SLIPPAGE_BUFFER), 2))
        params = {"userPublicKey": req.wallet, "inputMint": USDC_MINT, "outputMint": mint,
                  "amount": str(round(usd * DECIMALS)), "dynamicComputeUnitLimit": "true",
                  # wallet-adapter (web3.js 1.x) cannot deserialize v1 messages; v0 is the API default
                  "transactionVersion": "v0", **self._fee_params()}
        try:
            r = await get_client("world", follow_redirects=False).get(
                ORDER_URL, params=params, headers={"x-api-key": self.api_key}, timeout=self.timeout)
            data = r.json() if r.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            return HedgeTx(transaction_b64=None, venue="world", note=f"World is unreachable ({type(exc).__name__}).")
        tx = data.get("transaction") if isinstance(data, dict) else None
        if r.status_code >= 300 or not tx:
            return HedgeTx(transaction_b64=None, venue="world", note=_error_note(r.status_code, data))
        try:
            await get_cache().set(f"world:issued:{_digest(base64.b64decode(tx))}", 1, ttl=ISSUED_TTL_S)
        except (ValueError, binascii.Error):
            return HedgeTx(transaction_b64=None, venue="world", note="World returned an unreadable transaction.")
        out = (float(data.get("outAmount") or 0) / DECIMALS) or req.shares
        side = req.side.upper()
        note = (f"Unsigned World order: {usd:,.2f} USDC for about {out:,.0f} {side} tokens on \"{target.question}\". "
                f"Sign in your wallet; Sidereon hands it to World's Lander to land on Solana.")
        fee = data.get("platformFee") or {}
        if fee.get("amount"):
            note += f" Includes a {float(fee['amount']) / DECIMALS:,.2f} USDC app fee."
        return HedgeTx(transaction_b64=tx, venue="world", note=note)

    async def send(self, signed_b64: str) -> str:
        """Forward a wallet-signed World order to Lander; returns the transaction signature."""
        if not self.enabled:
            raise PermissionError(NOT_CONNECTED)
        try:
            raw = base64.b64decode(signed_b64, validate=True)
            digest = _digest(raw)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Not a valid base64 Solana transaction.") from exc
        if len(raw) > MAX_TX_BYTES:
            raise ValueError("Transaction too large.")
        cache = get_cache()
        if not await cache.get(f"world:issued:{digest}"):
            raise ValueError("Unknown or expired World order; build a new one and sign again.")
        body = {"jsonrpc": "2.0", "id": 1, "method": "sendTransaction",
                "params": [signed_b64, {"encoding": "base64", "skipPreflight": True}]}
        try:
            r = await get_client("world", follow_redirects=False).post(
                LANDER_URL, json=body, headers={"x-api-key": self.api_key}, timeout=self.timeout)
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ConnectionError(f"World's Lander is unreachable ({type(exc).__name__}).") from exc
        if r.status_code >= 300 or not isinstance(data, dict) or data.get("error") or not data.get("result"):
            err = data.get("error") if isinstance(data, dict) else data
            msg = err.get("message") if isinstance(err, dict) else str(err or r.status_code)
            raise ValueError(f"Lander rejected the transaction: {msg}")
        await cache.delete(f"world:issued:{digest}")
        return str(data["result"])
