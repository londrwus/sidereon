"""Trim protection: sell part of a position held in a connected Solana wallet into USDC through Jupiter Swap.

The third protection next to outcome tokens (Jupiter Prediction) and perps (Phoenix). Selling a fraction f of holding h
removes f of its event impact in both outcomes:
    hedged_yes = impact_yes - f * e_yes - cost        hedged_no = impact_no - f * e_no - cost
Size: f = coverage * |D| / |e_yes - e_no| on the wallet position that loses most in the bad outcome (it also gives up
that part of the upside). Automatic (coverage None): TRIM_COVERAGE like perps, at most TRIM_AUTO_SHARE of the position,
a small step; a chosen coverage may sell up to TRIM_MAX_SHARE.
cost = the swap's real cost (Jupiter quote: value sold minus USDC received, at least the quoted price impact)
+ network fee; without a Jupiter quote, the price impact estimated from CoinGecko's pool reserves.
Liquidity-aware: an automatic trim never sells more than CoinGecko's on-chain depth absorbs under 1% estimated impact
(services/liquidity.py: max_sale_for_impact).
Only positions in a Solana wallet account qualify, and the transaction is only built for the wallet that holds them.
Nothing is signed server-side.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

from app.core.cache import cached
from app.core.http import get_client
from app.domain.models import Exposure, HedgeQuote, HedgeTx, HedgeTxRequest, Holding, ScenarioPnl
from app.providers.portfolio.solana_wallet import WSOL_MINT, rpc_url, validate_addresses
from app.providers.prices.catalog import KNOWN_MINTS
from app.providers.prices.coingecko import get_coingecko
from app.providers.prices.xstocks import XSTOCK_DECIMALS, XSTOCKS
from app.services.liquidity import MAX_AUTO_IMPACT, exit_cost_pct, max_sale_for_impact

log = logging.getLogger(__name__)

SWAP_BASE = "https://lite-api.jup.ag/swap/v1"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
MIN_TRIM_USD = 0.5  # below this a trim sells dust and changes nothing visible
TRIM_COVERAGE = 0.5
TRIM_AUTO_SHARE = 0.25
TRIM_MAX_SHARE = 0.5
SLIPPAGE_BPS = 50
NETWORK_FEE_USD = 0.002  # base fee + a modest priority fee
SOL_RESERVE = 0.02  # native SOL kept for fees when trimming SOL
FALLBACK_COST_RATE = 0.003  # swap cost assumed when Jupiter cannot quote right now
TRIMMABLE = ("equity", "etf", "crypto")
_SYMBOL_MINTS = {sym: mint for mint, sym in KNOWN_MINTS.items()}


@dataclass
class TrimTarget:
    holding: Holding
    exposure: Exposure
    mint: str
    owners: list[str]  # wallet addresses of the account that holds it ([] for the demo wallet)


def mint_of(holding: Holding, price_key: str | None) -> str | None:
    if price_key and price_key.startswith("jup:"):
        return price_key[4:]
    return _SYMBOL_MINTS.get(holding.symbol.upper())


def is_xstock(mint: str) -> bool:
    return mint in XSTOCKS


def trim_fraction(dollar_delta: float, exposure: Exposure, coverage: float | None) -> tuple[float, float]:
    """(share of the position to sell so `coverage` of the event swing goes away, the cap that applied)."""
    swing = abs(exposure.impact_yes_usd - exposure.impact_no_usd)
    cap = TRIM_AUTO_SHARE if coverage is None else TRIM_MAX_SHARE
    if swing <= 0 or abs(dollar_delta) <= 0:
        return 0.0, cap
    cov = TRIM_COVERAGE if coverage is None else coverage
    return float(min(cov * abs(dollar_delta) / swing, cap)), cap


def _usd(x: float) -> str:
    return f"${abs(x):,.0f}" if abs(x) >= 10 else f"${abs(x):,.2f}"


class TrimService:
    def __init__(self, container: Any) -> None:
        self.c = container

    # ------------------------------------------------------------ targets
    async def target(self, session: str, a: Any, ev: Any) -> TrimTarget | None:
        """The Solana-wallet position that loses most in the bad outcome, or None."""
        keys = await self.c.portfolio.price_keys(session)
        accounts = {acc.id: acc for acc in a.portfolio.accounts}
        d = ev.dollar_delta
        best: TrimTarget | None = None
        best_swing = 0.0
        for e in ev.exposures:
            h = next((x for x in a.holdings if x.id == e.holding_id), None)
            acc = accounts.get(h.account_id) if h else None
            if h is None or acc is None or acc.provider != "solana" or h.asset_class not in TRIMMABLE:
                continue
            if h.symbol.upper() == "SOL-STAKED" or h.quantity <= 0:
                continue
            swing = e.impact_yes_usd - e.impact_no_usd
            if swing == 0 or math.copysign(1, swing) != math.copysign(1, d):
                continue  # gains in the bad outcome: selling it would add risk
            mint = mint_of(h, keys.get(h.id))
            if not mint or mint == USDC_MINT:
                continue
            if abs(swing) > best_swing:
                try:
                    owners = validate_addresses(acc.address) if acc.address else []
                except Exception:  # noqa: BLE001
                    owners = []
                best, best_swing = TrimTarget(h, e, mint, owners), abs(swing)
        return best

    # ------------------------------------------------------------ chain + Jupiter
    async def _rpc(self, method: str, params: list) -> Any:
        r = await get_client("solana-rpc", follow_redirects=False).post(
            rpc_url(self.c.settings), timeout=8.0, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        r.raise_for_status()
        return r.json().get("result")

    async def decimals(self, mint: str) -> int:
        if mint in XSTOCKS:
            return XSTOCK_DECIMALS
        if mint == WSOL_MINT:
            return 9

        async def fetch():
            res = await self._rpc("getTokenSupply", [mint])
            return {"d": int(res["value"]["decimals"])}

        return int((await cached(f"trim:decimals:{mint}", 86400, fetch))["d"])

    async def balance(self, owner: str, mint: str) -> float:
        """What `owner` holds of `mint` right now (native SOL minus a fee reserve for WSOL)."""
        if mint == WSOL_MINT:
            res = await self._rpc("getBalance", [owner, {"commitment": "confirmed"}])
            return max(int(res["value"]) / 1e9 - SOL_RESERVE, 0.0)
        res = await self._rpc("getTokenAccountsByOwner",
                              [owner, {"mint": mint}, {"encoding": "jsonParsed", "commitment": "confirmed"}])
        total = 0.0
        for acc in (res or {}).get("value", []):
            amt = acc["account"]["data"]["parsed"]["info"]["tokenAmount"]
            total += float(amt.get("uiAmount") or 0.0)
        return total

    async def swap_quote(self, mint: str, qty: float) -> dict | None:
        """Jupiter Swap quote for selling `qty` tokens into USDC (cached 20 s); None when unavailable."""
        dec = await self.decimals(mint)
        amount = int(qty * 10**dec)
        if amount <= 0:
            return None

        async def fetch():
            r = await get_client("venues", follow_redirects=False).get(f"{SWAP_BASE}/quote", timeout=8.0, params={
                "inputMint": mint, "outputMint": USDC_MINT, "amount": str(amount), "slippageBps": SLIPPAGE_BPS})
            if r.status_code >= 300:
                log.info("jupiter swap quote %s: %s", r.status_code, r.text[:200])
                return None
            return r.json()

        try:
            return await cached(f"trim:quote:{mint}:{amount}", 20, fetch)
        except Exception:
            log.info("jupiter swap quote unavailable", exc_info=True)
            return None

    # ------------------------------------------------------------ quote
    async def quote(self, session: str, a: Any, ev: Any, market: Any, coverage: float | None) -> HedgeQuote:
        if ev is None or abs(ev.dollar_delta) < 1.0:
            raise LookupError("no exposure to trim for this event")
        t = await self.target(session, a, ev)
        if t is None:
            raise LookupError("none of the positions this event hits are in a Solana wallet")
        d = ev.dollar_delta
        f, cap = trim_fraction(d, t.exposure, coverage)
        h, e = t.holding, t.exposure
        if coverage is None and f * abs(e.impact_yes_usd - e.impact_no_usd) < MIN_TRIM_USD:
            f, cap = trim_fraction(d, e, 1.0)  # a small wallet: the automatic size would sell dust, so offer the most allowed
        depth = None
        try:
            depth = await get_coingecko().token_depth(t.mint)
        except Exception:  # noqa: BLE001 - depth only refines the size
            log.info("coingecko depth unavailable for %s", t.mint, exc_info=True)
        liq_capped = False
        if depth is not None and coverage is None and h.value_usd > 0:
            clean = max_sale_for_impact(depth.liquidity_usd)
            if f * h.value_usd > clean:  # keep an automatic trim from moving a thin market
                f, liq_capped = clean / h.value_usd, True
        qty = f * h.quantity
        sell_usd = f * h.value_usd
        q = await self.swap_quote(t.mint, qty)
        out_usd = int(q["outAmount"]) / 1e6 if q else None
        impact_pct = float(q.get("priceImpactPct") or 0.0) if q else None
        if out_usd is not None:  # the worse of: value received vs today's price, Jupiter's price impact
            swap_cost = max(sell_usd - out_usd, sell_usd * max(impact_pct or 0.0, 0.0), 0.0)
        elif depth is not None:  # no Jupiter quote: the impact CoinGecko's pool reserves imply
            swap_cost = sell_usd * exit_cost_pct(sell_usd, depth.liquidity_usd)
        else:
            swap_cost = sell_usd * FALLBACK_COST_RATE
        cost = swap_cost + NETWORK_FEE_USD
        removed = f * abs(e.impact_yes_usd - e.impact_no_usd)
        if sell_usd < MIN_TRIM_USD or removed < MIN_TRIM_USD:
            raise LookupError("the trim would be too small to change this outcome")
        side = "yes" if d < 0 else "no"
        bad = "YES" if side == "yes" else "NO"
        hy = ev.impact_yes_usd - f * e.impact_yes_usd - cost
        hn = ev.impact_no_usd - f * e.impact_no_usd - cost
        executable = bool(t.owners) and q is not None
        note = (f"Sell {qty:,.4g} {h.symbol} ({_usd(sell_usd)}, {f:.0%} of it) for USDC on Jupiter. If {bad} happens "
                f"you lose about {_usd(removed)} less. You also give up that part of {h.symbol}'s upside. "
                + ("Swap cost under 1¢" if cost < 0.01 else f"Swap cost about {_usd(cost)}")
                + (f" ({impact_pct:.2%} price impact)." if impact_pct is not None
                   else " (estimate: Jupiter could not quote right now)."))
        if not t.owners:
            note += " This is the demo wallet: connect a wallet that holds it to sign."
        if is_xstock(t.mint):
            note += " xStocks are not available to US persons."
        if liq_capped and depth is not None:
            note += (f" Kept to {_usd(sell_usd)} so the sale moves the price under {MAX_AUTO_IMPACT:.0%}: "
                     f"{h.symbol} has {_usd(depth.liquidity_usd)} of pool liquidity (data by CoinGecko API).")
        elif f >= cap - 1e-9:
            note += f" Kept to {cap:.0%} of the position."
        return HedgeQuote(
            instrument="trim", market_id=market.id, question=market.question, side=side,  # type: ignore[arg-type]
            venue="jupiter", shares=round(qty, 6), price=round(h.price_usd, 4), cost_usd=round(cost, 2),
            payout_usd=round(removed, 2), protected_loss_usd=round(removed - cost, 2),
            coverage=round(min(removed / abs(d), 1.0), 4),
            unhedged=ScenarioPnl(yes_usd=round(ev.impact_yes_usd, 2), no_usd=round(ev.impact_no_usd, 2)),
            hedged=ScenarioPnl(yes_usd=round(hy, 2), no_usd=round(hn, 2)), executable_on_solana=executable,
            trim_symbol=h.symbol, trim_usd=round(sell_usd, 2), note=note,
        )

    # ------------------------------------------------------------ transaction (unsigned)
    async def transaction(self, session: str, a: Any, ev: Any, req: HedgeTxRequest) -> HedgeTx:
        t = await self.target(session, a, ev) if ev is not None else None
        if t is None:
            return HedgeTx(transaction_b64=None, venue="jupiter",
                           note="None of the positions this event hits are in a Solana wallet.")
        sym = t.holding.symbol
        if not t.owners:
            return HedgeTx(transaction_b64=None, venue="jupiter",
                           note=f"This is the demo wallet. Connect a wallet that holds {sym} to sign the trim.")
        if req.wallet not in t.owners:
            return HedgeTx(transaction_b64=None, venue="jupiter",
                           note=f"Your {sym} is in another wallet ({t.owners[0][:4]}…{t.owners[0][-4:]}). "
                                f"Connect that wallet to sign.")
        try:
            held = await self.balance(req.wallet, t.mint)
        except Exception as exc:  # noqa: BLE001
            return HedgeTx(transaction_b64=None, venue="jupiter", note=f"Solana RPC unavailable ({type(exc).__name__}).")
        qty = min(req.shares, held)
        if qty <= 0:
            return HedgeTx(transaction_b64=None, venue="jupiter", note=f"This wallet holds no {sym} right now.")
        q = await self.swap_quote(t.mint, qty)
        if q is None:
            return HedgeTx(transaction_b64=None, venue="jupiter", note="Jupiter could not quote this swap right now.")
        body = {"quoteResponse": q, "userPublicKey": req.wallet, "wrapAndUnwrapSol": True,
                "dynamicComputeUnitLimit": True,
                "prioritizationFeeLamports": {"priorityLevelWithMaxLamports": {"maxLamports": 200_000,
                                                                               "priorityLevel": "medium"}}}
        try:
            r = await get_client("venues", follow_redirects=False).post(f"{SWAP_BASE}/swap", json=body, timeout=10.0)
            data = r.json()
        except Exception as exc:  # noqa: BLE001
            return HedgeTx(transaction_b64=None, venue="jupiter", note=f"Jupiter Swap is unreachable ({exc}).")
        tx = data.get("swapTransaction") if isinstance(data, dict) else None
        if r.status_code >= 300 or not tx:
            msg = (data.get("error") or data.get("message")) if isinstance(data, dict) else str(data)
            return HedgeTx(transaction_b64=None, venue="jupiter", note=f"Jupiter could not build the swap: {msg}.")
        out = int(q["outAmount"]) / 1e6
        note = f"Unsigned swap: {qty:,.4g} {sym} for about {out:,.2f} USDC on Jupiter. Sign in your wallet."
        if qty < req.shares:
            note += f" Sized to the {held:,.4g} {sym} this wallet holds."
        return HedgeTx(transaction_b64=tx, venue="jupiter", note=note)
