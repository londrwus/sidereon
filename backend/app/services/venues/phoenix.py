"""Phoenix perps (perp-api.phoenix.trade, keyless REST; docs.phoenix.trade): accounts, positions, protection terms and
unsigned transactions. Nothing is signed here.

Reads: markets (fees, lot sizes, leverage tiers, stock/commodity sessions), marks and 24 h change
(`/v1/markets/stats/latest`), 7-day funding (`/v1/funding/overview/{symbol}`), trader state
(`/v1/trader/state/{authority}`: collateral, margin, positions and their TP/SL per subaccount).

Onboarding without a referral code (docs: sdk/register): `POST /v1/exchange/build-register-ixs` returns the register +
delegated-onboard instructions; the user's wallet signs as fee payer; `POST /v1/exchange/send-register-ixs` adds the
Phoenix onboarder's signature, checks the onboarder pays no lamports and submits. The wallet therefore pays the network
fee and the trader account's rent (~0.028 SOL, 5,360 bytes, measured on mainnet simulation).

Deposits: the REST API has no deposit builder, so the three instructions of the Rise SDK's `buildDepositIxs` are built
here: create the PhUSD token account, Ember swaps wallet USDC 1:1 into PhUSD, `deposit_funds` into the default trader
account (accounts and discriminators as in @ellipsis-labs/rise 0.13 src/core/ixBuilders/{EmberDeposit,DepositFunds}).

Protection orders: isolated market orders that move margin from the cross account (`transferAmount`) with an attached
stop-loss and take-profit (`tpSl`), via the `-enhanced` builder that also returns the liquidation estimate; routed through
a Flight builder code when PHOENIX_BUILDER_AUTHORITY is set (off by default).
"""
from __future__ import annotations

import base64
import hashlib
import logging
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.cache import cached, get_cache
from app.core.http import get_client
from app.domain.models import HedgeQuote, PhoenixTerms, ScenarioPnl
from app.providers.prices.base import Quote

log = logging.getLogger(__name__)

PHX_BASE = "https://perp-api.phoenix.trade"
PROGRAM = "EtrnLzgbS7nMMy5fbD42kXiUzGg8XQzJ972Xtk1cjWih"
LOG_AUTHORITY = "GdxfTLSsdSY37G6fZoYtdGDSfgFnbT2EmRpuePZxWShS"
GLOBAL_CONFIG = "2zskx2iyCvb6Stg7RBZkt1f6MrF4dpYtMG3yMvKwqtUZ"
EMBER_PROGRAM = "EMBERpYNE6ehWmXymZZS2skiFmCa9V5dp14e1iduM5qy"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
SYSTEM_PROGRAM = "11111111111111111111111111111111"
MICRO = 1_000_000

LEVERAGE = 2.0  # protection runs at 2x isolated margin: far from liquidation for a hedge that is meant to sit
HORIZON_DAYS = 90
REGISTER_RENT_SOL = 0.028
STOP_FRACTION = 0.8  # the stop sits 80% of the way from entry to the liquidation price
SL_SLIPPAGE = 0.10  # Phoenix's default stop-loss slippage
TP_SLIPPAGE = 0.0025  # Phoenix's default take-profit slippage
MIN_TP_MOVE, MAX_TP_MOVE = 0.03, 0.5
MARGIN_BUFFER = 1.02
ISSUED_TTL_S = 300
COMPUTE_PRICE_MICROLAMPORTS = 20_000
ORDER_COMPUTE_UNITS = 450_000
DEPOSIT_COMPUTE_UNITS = 200_000


# ------------------------------------------------------------------------------------------------ parsing
def _f(x: Any, default: float = 0.0) -> float:
    if isinstance(x, dict):
        x = x.get("ui", x.get("value"))
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


@dataclass(frozen=True)
class PerpMarket:
    symbol: str
    name: str
    asset_class: str | None  # Phoenix's: crypto / equities / commodities / None (FX)
    base_decimals: int
    taker_fee: float
    max_leverage: float
    tiers: tuple[tuple[float, float], ...]  # (max size in base lots, max leverage)
    maintenance_share: float  # maintenance margin as a share of notional
    status: str
    session: str | None = None  # stocks/commodities: "open", "afterHours", ...; None for 24/7 markets
    band: tuple[float, float] | None = None
    logo: str | None = None

    @property
    def open(self) -> bool:
        return self.session in (None, "open")

    def lots(self, quantity: float) -> float:
        return abs(quantity) * 10 ** self.base_decimals

    def leverage_for(self, quantity: float) -> float:
        cap = self.max_leverage
        for size, lev in self.tiers:
            if self.lots(quantity) <= size:
                cap = lev
                break
        return max(min(LEVERAGE, cap), 1.0)


def parse_markets(rows: Any) -> dict[str, PerpMarket]:
    out: dict[str, PerpMarket] = {}
    for m in rows if isinstance(rows, list) else (rows or {}).get("markets", []):
        sym = m.get("symbol")
        if not sym:
            continue
        tiers = tuple((_f(t.get("maxSizeBaseLots")), _f(t.get("maxLeverage"), 1.0)) for t in m.get("leverageTiers") or [])
        max_lev = tiers[0][1] if tiers else 1.0
        maint = _f((m.get("riskFactors") or {}).get("maintenance"), 50.0) / 100.0
        meta = m.get("metadata") or {}
        cm = m.get("commodityMetadata") or {}
        band = cm.get("markPriceBand") or {}
        out[sym] = PerpMarket(
            symbol=sym, name=str(meta.get("name") or sym), asset_class=meta.get("assetClass"),
            base_decimals=int(m.get("baseLotsDecimals") or 0), taker_fee=_f(m.get("takerFee"), 0.0005),
            max_leverage=max_lev, tiers=tiers, maintenance_share=maint / max(max_lev, 1.0),
            status=str(m.get("marketStatus") or "unknown"), session=cm.get("status") if cm else None,
            band=(_f(band.get("min")), _f(band.get("max"))) if band.get("min") and band.get("max") else None,
            logo=meta.get("logoUri"),
        )
    return out


@dataclass
class PerpPosition:
    symbol: str
    qty: float  # signed base units: < 0 short
    entry: float
    mark: float
    upnl: float
    liquidation_price: float | None
    subaccount: int
    margin_usd: float
    stop_price: float | None = None
    take_profit_price: float | None = None
    sub_equity: float = 0.0  # portfolio value of its subaccount (collateral + open P&L)
    isolated: bool = False  # alone in an isolated subaccount (index > 0): sub_equity is this position's own
    deposit_slot: int | None = None  # isolated positions: slot of the subaccount's last deposit, made at open
    opened_at: float | None = None  # unix seconds of `deposit_slot`, filled by the caller (one RPC getBlockTime)

    @property
    def side(self) -> str:
        return "short" if self.qty < 0 else "long"

    @property
    def notional(self) -> float:
        return abs(self.qty) * self.mark

    @property
    def exit_price(self) -> float | None:
        """The price that closes it on its own: the stop-loss trigger, or liquidation when that comes first."""
        levels = [x for x in (self.stop_price, self.liquidation_price) if x and x > 0]
        if not levels:
            return None
        return min(levels) if self.qty < 0 else max(levels)


@dataclass
class TraderAccount:
    authority: str
    registered: bool
    state: str
    equity_usd: float = 0.0  # collateral + open P&L, all subaccounts
    free_usd: float = 0.0  # cross account USDC that can fund a new isolated position
    risk_tier: str = "safe"
    positions: list[PerpPosition] = field(default_factory=list)


def _trigger(rows: Any, tick_usd: float = 0.0) -> float | None:
    """First active trigger price. The API nests it as `trigger.triggerPriceTicks` (ticks -> USD via `tick_usd`); a flat
    `*Price` field is read as USD."""
    for t in rows or []:
        if not isinstance(t, dict) or t.get("status", "active") != "active":
            continue
        inner = t.get("trigger") if isinstance(t.get("trigger"), dict) else {}
        if tick_usd > 0 and (ticks := _f(inner.get("triggerPriceTicks"))) > 0:
            return round(ticks * tick_usd, 6)
        for k, v in {**t, **inner}.items():
            if "price" in k.lower() and "execution" not in k.lower() and "ticks" not in k.lower() and (p := _f(v)) > 0:
                return p
    return None


TIER_RANK = {"safe": 0, "atRisk": 1, "cancellable": 2, "liquidatable": 3, "backstopLiquidatable": 4, "highRisk": 5}


def parse_trader(authority: str, body: Any, markets: dict[str, PerpMarket]) -> TraderAccount:
    snap = (body or {}).get("snapshot") or {}
    caps = snap.get("capabilities") or {}
    subs = snap.get("subaccounts") or []
    state = str(caps.get("state") or "uninitialized")
    acct = TraderAccount(authority=authority, registered=state != "uninitialized" and bool(subs), state=state)
    for sub in subs:
        idx = int(sub.get("subaccountIndex") or 0)
        margin = sub.get("margin") or {}
        sub_equity = _f(margin.get("portfolioValue"))
        acct.equity_usd += sub_equity
        deposit_slot = int(_f((sub.get("cooldownStatus") or {}).get("lastDepositSlot"))) or None
        isolated = idx > 0 and len([p for p in sub.get("positions") or [] if _f(p.get("basePositionLots"))]) == 1
        if idx == 0:
            acct.free_usd = _f(margin.get("withdrawableQuoteCollateral"))
        tier = str(margin.get("riskTier") or "safe")
        if TIER_RANK.get(tier, 1) > TIER_RANK.get(acct.risk_tier, 0):
            acct.risk_tier = tier
        per_market = margin.get("positions") or {}
        for p in sub.get("positions") or []:
            sym = str(p.get("symbol") or "")
            mk = markets.get(sym)
            lots = _f(p.get("basePositionLots"))
            if not sym or lots == 0:
                continue
            qty = lots / 10 ** (mk.base_decimals if mk else 0)
            entry = _f(p.get("entryPriceUsd"))
            pm = per_market.get(sym) or {}
            value = _f(pm.get("positionValue"))
            mark = abs(value / qty) if value and qty else entry
            liq = _f(pm.get("liquidationPrice")) or None
            ticks = _f(p.get("entryPriceTicks"))
            tick = entry / ticks if entry > 0 and ticks > 0 else 0.0
            acct.positions.append(PerpPosition(
                symbol=sym, qty=qty, entry=entry, mark=mark, upnl=qty * (mark - entry), liquidation_price=liq,
                subaccount=idx, margin_usd=_f(pm.get("initialMargin")),
                stop_price=_trigger(p.get("stopLossTriggers"), tick)
                or _trigger(p.get("conditionalStopLossTriggers"), tick),
                take_profit_price=_trigger(p.get("takeProfitTriggers"), tick)
                or _trigger(p.get("conditionalTakeProfitTriggers"), tick),
                sub_equity=sub_equity, isolated=isolated, deposit_slot=deposit_slot if isolated else None,
            ))
    return acct


# ------------------------------------------------------------------------------------------------ terms
def _usd(x: float) -> str:
    x = abs(x)
    return f"${x:,.0f}" if x >= 100 else f"${x:,.2f}"


def _price(x: float) -> float:
    """Round a trigger price to 5 significant digits (the API rounds to the market's tick)."""
    if x <= 0:
        return 0.0
    return round(x, max(0, 4 - math.floor(math.log10(x))))


def liquidation_estimate(mark: float, leverage: float, short: bool, maintenance_share: float) -> float:
    gap = 1.0 / leverage - maintenance_share
    return mark * (1 + gap) if short else mark * max(1 - gap, 0.0)


def auto_close(mark: float, liq: float | None, short: bool, move: float | None) -> tuple[float | None, float | None]:
    """(stop, take profit): stop well before liquidation; take profit once the protected move has happened."""
    stop = None
    if liq and liq > 0:
        stop = _price(mark + STOP_FRACTION * (liq - mark))
    tp = None
    if move:
        m = min(max(abs(move), MIN_TP_MOVE), MAX_TP_MOVE)
        tp = _price(mark * (1 - m) if short else mark * (1 + m))
    return stop, tp


def tp_sl_body(stop: float | None, tp: float | None, short: bool) -> dict | None:
    """Phoenix `tpSl` config. The close of a short is a buy: its stop may pay up to 10% above the trigger."""
    out: dict[str, float] = {}
    if stop:
        out["stopLossTriggerPrice"] = stop
        out["stopLossExecutionPrice"] = _price(stop * (1 + SL_SLIPPAGE) if short else stop * (1 - SL_SLIPPAGE))
    if tp:
        out["takeProfitTriggerPrice"] = tp
        out["takeProfitExecutionPrice"] = _price(tp * (1 + TP_SLIPPAGE) if short else tp * (1 - TP_SLIPPAGE))
    return out or None


def funding_phrase(per_day: float) -> str:
    if abs(per_day) < 0.01:
        return "funding is about zero right now"
    return f"{'costs' if per_day > 0 else 'earns'} about {_usd(per_day)}/day in funding while open"


def build_terms(market: PerpMarket, mark: float, notional: float, short: bool, rate_pct_hour: float | None,
                move: float | None, horizon_days: int = HORIZON_DAYS, reopens: str | None = None) -> PhoenixTerms:
    """Plain-word protection terms. Funding: positive rate = longs pay shorts (docs: funding-rate)."""
    qty = notional / mark if mark else 0.0
    lev = market.leverage_for(qty)
    margin = notional / lev
    fees = 2 * market.taker_fee * notional
    rate = (rate_pct_hour or 0.0) / 100.0
    per_day = notional * rate * 24 * (-1.0 if short else 1.0)
    liq = liquidation_estimate(mark, lev, short, market.maintenance_share) if mark else None
    stop, tp = auto_close(mark, liq, short, move)
    note = None
    if not market.open:
        what = "stock market" if market.asset_class == "equities" else "market"
        note = f"The {market.symbol} {what} is closed: Phoenix prices it from its own order book until it " + (
            reopens or "reopens")
        if market.band:
            note += f", and trades stay between {_usd(market.band[0])} and {_usd(market.band[1])}"
        note += "."
    sym = market.symbol
    parts = [f"{funding_phrase(per_day).capitalize()}.", f"Needs {_usd(margin)} USDC margin at {lev:g}x."]
    if stop or tp:
        closes = []
        if stop:
            closes.append(f"{'rises' if short else 'falls'} to {_usd(stop)} (before liquidation"
                          + (f" at {_usd(liq)})" if liq else ")"))
        if tp:
            closes.append(f"{'falls' if short else 'rises'} to {_usd(tp)} (the move it protects against)")
        parts.append(f"Closes itself if {sym} " + " or ".join(closes) + ".")
    if note:
        parts.append(note)
    return PhoenixTerms(
        symbol=sym, side="short" if short else "long", notional_usd=round(notional, 2), leverage=lev,
        margin_usd=round(margin, 2), fees_usd=round(fees, 2), funding_usd_per_day=round(per_day, 4),
        funding_usd=round(per_day * horizon_days, 2), horizon_days=horizon_days,
        liquidation_price=_price(liq) if liq else None, stop_price=stop, take_profit_price=tp,
        market_open=market.open, market_note=note, summary=" ".join(parts),
    )


def apply_terms(q: HedgeQuote, terms: PhoenixTerms) -> HedgeQuote:
    """Funding over the horizon is a cost only when it is one (earned funding is not promised)."""
    extra = max(terms.funding_usd, 0.0)
    return q.model_copy(update={
        "cost_usd": round(q.cost_usd + extra, 2),
        "protected_loss_usd": round(q.protected_loss_usd - extra, 2),
        "hedged": ScenarioPnl(yes_usd=round(q.hedged.yes_usd - extra, 2), no_usd=round(q.hedged.no_usd - extra, 2)),
        "phoenix": terms,
        "note": f"{q.note} {terms.summary}".strip(),
    })


# ------------------------------------------------------------------------------------------------ instructions
def _pk(s: str):
    from solders.pubkey import Pubkey

    return Pubkey.from_string(s)


def _pda(seeds: list[bytes], program: str):
    from solders.pubkey import Pubkey

    return Pubkey.find_program_address(seeds, _pk(program))[0]


def disc(name: str) -> bytes:
    return hashlib.sha256(f"global:{name}".encode()).digest()[:8]


def ata(owner: str, mint: str) -> str:
    return str(_pda([bytes(_pk(owner)), bytes(_pk(TOKEN_PROGRAM)), bytes(_pk(mint))], ATA_PROGRAM))


def trader_pda(authority: str, pda_index: int = 0, subaccount: int = 0) -> str:
    return str(_pda([b"trader", bytes(_pk(authority)), bytes([pda_index]), bytes([subaccount])], PROGRAM))


def ember_state() -> str:
    return str(_pda([bytes(_pk(PROGRAM)), b"state"], EMBER_PROGRAM))


def ember_vault() -> str:
    return str(_pda([bytes(_pk(PROGRAM)), b"vault"], EMBER_PROGRAM))


def _ix(program: str, data: bytes, metas: list[tuple[str, bool, bool]]):
    from solders.instruction import AccountMeta, Instruction

    return Instruction(_pk(program), data, [AccountMeta(_pk(k), s, w) for k, s, w in metas])


def api_ix(ix: dict):
    return _ix(ix["programId"], bytes(ix["data"]), [(k["pubkey"], bool(k["isSigner"]), bool(k["isWritable"]))
                                                    for k in ix["keys"]])


def deposit_instructions(authority: str, amount_micro: int, keys: dict) -> list:
    """USDC in the wallet -> collateral of the default trader account (Rise SDK buildDepositIxs)."""
    if amount_micro <= 0:
        raise ValueError("deposit amount must be positive")
    mint = keys["canonicalMint"]
    ph_ata, usdc_ata = ata(authority, mint), ata(authority, USDC_MINT)
    amount = amount_micro.to_bytes(8, "little")
    create = _ix(ATA_PROGRAM, bytes([1]), [(authority, True, True), (ph_ata, False, True), (authority, False, False),
                                           (mint, False, False), (SYSTEM_PROGRAM, False, False),
                                           (TOKEN_PROGRAM, False, False)])
    ember = _ix(EMBER_PROGRAM, disc("deposit") + amount, [
        (authority, True, False), (ember_state(), False, False), (USDC_MINT, False, False), (mint, False, True),
        (usdc_ata, False, True), (ph_ata, False, True), (ember_vault(), False, True), (TOKEN_PROGRAM, False, False)])
    deposit = _ix(PROGRAM, disc("deposit_funds") + amount, [
        (PROGRAM, False, False), (LOG_AUTHORITY, False, False), (GLOBAL_CONFIG, False, True),
        (authority, True, False), (ph_ata, False, True), (trader_pda(authority), False, True),
        (keys["globalVault"], False, True), (TOKEN_PROGRAM, False, False),
        *[(k, False, True) for k in keys.get("globalTraderIndex") or []],
        *[(k, False, True) for k in keys.get("activeTraderBuffer") or []]])
    return [create, ember, deposit]


def compute_budget(units: int) -> list:
    from solders.compute_budget import set_compute_unit_limit, set_compute_unit_price

    return [set_compute_unit_limit(units), set_compute_unit_price(COMPUTE_PRICE_MICROLAMPORTS)]


def unsigned_tx(instructions: list, payer: str, blockhash: str) -> str:
    from solders.hash import Hash
    from solders.message import Message
    from solders.transaction import Transaction

    msg = Message.new_with_blockhash(instructions, _pk(payer), Hash.from_string(blockhash))
    return base64.b64encode(bytes(Transaction.new_unsigned(msg))).decode()


def message_bytes(raw: bytes) -> bytes:
    """Message part of a wire transaction: skip the compact-u16 signature count and the signatures."""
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


def builder_fields() -> dict:
    """Flight builder code (docs: builder-codes), off unless PHOENIX_BUILDER_AUTHORITY is set."""
    auth = (os.environ.get("PHOENIX_BUILDER_AUTHORITY") or "").strip()
    if not auth:
        return {}
    out = {"flightBuilderAuthority": auth}
    collector = (os.environ.get("PHOENIX_BUILDER_FEE_TRADER") or "").strip()
    if collector:
        out["flightFeeCollectorTrader"] = collector
    return out


# ------------------------------------------------------------------------------------------------ client
class PhoenixClient:
    """Keyless Phoenix REST reads and instruction builders. `cache=False` (tests) skips the shared cache."""

    def __init__(self, http: httpx.AsyncClient | None = None, timeout: float = 8.0, cache: bool = True) -> None:
        self._http = http
        self.timeout = timeout
        self.cache = cache

    @property
    def http(self) -> httpx.AsyncClient:
        return self._http or get_client("phoenix", follow_redirects=False)

    async def _cached(self, key: str, ttl: int, fetch):
        return await (cached(key, ttl, fetch) if self.cache else fetch())

    async def get(self, path: str, params: dict | None = None) -> Any:
        r = await self.http.get(f"{PHX_BASE}{path}", params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    async def post(self, path: str, body: dict) -> tuple[int, Any]:
        r = await self.http.post(f"{PHX_BASE}{path}", json=body, timeout=self.timeout)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"error": r.text[:300]}

    async def markets(self) -> dict[str, PerpMarket]:
        async def fetch():
            try:
                return await self.get("/v1/view/exchange/markets")
            except Exception:  # noqa: BLE001
                log.info("phoenix markets unavailable")
                return None

        return parse_markets(await self._cached("phx:markets:v2", 600, fetch) or [])

    async def stats(self) -> dict[str, dict]:
        async def fetch():
            try:
                body = await self.get("/v1/markets/stats/latest")
            except Exception:  # noqa: BLE001
                return None
            return {m["symbol"]: m for m in body.get("markets") or [] if m.get("symbol")}

        return await self._cached("phx:stats", 30, fetch) or {}

    async def funding_rate(self, symbol: str) -> float | None:
        """Average hourly funding rate (percent) over the last 7 days."""
        async def fetch():
            try:
                body = await self.get(f"/v1/funding/overview/{symbol}")
            except Exception:  # noqa: BLE001
                return None
            from app.services.yield_ideas import rate_scale

            points = (body.get("points") or [])[-168:]
            # fundingRate is percent on stock perps but 10^4 x the share on crypto perps: normalise to percent
            to_pct = 100.0 / rate_scale(points)
            rates = [_f(p.get("fundingRate"), math.nan) * to_pct for p in points]
            rates = [r for r in rates if math.isfinite(r)]
            return {"rate": sum(rates) / len(rates)} if rates else None

        res = await self._cached(f"phx:funding:{symbol}", 1800, fetch)
        return res["rate"] if res else None

    async def reopens(self, symbol: str) -> str | None:
        """'reopens in 12 h' for stock/commodity perps outside market hours."""
        async def fetch():
            try:
                return await self.get(f"/v1/market/{symbol}/next-market-calendar-transition")
            except Exception:  # noqa: BLE001
                return None

        body = await self._cached(f"phx:calendar:{symbol}", 600, fetch)
        if not body or body.get("nextMarketState") != "open":
            return None
        try:
            from datetime import UTC, datetime

            at = datetime.fromisoformat(str(body["utcNextTransition"]))
            hours = (at - datetime.now(UTC)).total_seconds() / 3600
        except (KeyError, ValueError):
            return None
        if hours <= 0:
            return None
        return f"reopens in {hours:.0f} h" if hours >= 1 else f"reopens in {hours * 60:.0f} min"

    async def trader_raw(self, authority: str, fresh: bool = False) -> Any:
        async def fetch():
            return await self.get(f"/v1/trader/state/{authority}")

        return await (fetch() if fresh or not self.cache else cached(f"phx:trader:{authority}", 15, fetch))

    async def trader(self, authority: str, fresh: bool = False) -> TraderAccount:
        body = await self.trader_raw(authority, fresh)
        return parse_trader(authority, body, await self.markets())

    async def exchange_keys(self) -> dict:
        async def fetch():
            return await self.get("/v1/view/exchange/keys")

        return await self._cached("phx:keys", 3600, fetch)

    async def build_register(self, authority: str) -> tuple[int, Any]:
        return await self.post("/v1/exchange/build-register-ixs", {"traderAuthority": authority,
                                                                   "txFeePayer": authority})

    async def send_register(self, authority: str, tx_b64: str) -> tuple[int, Any]:
        return await self.post("/v1/exchange/send-register-ixs", {"transaction": tx_b64, "traderAuthority": authority,
                                                                  "txFeePayer": authority})

    async def order(self, body: dict) -> tuple[int, Any]:
        return await self.post("/v1/ix/place-isolated-market-order-enhanced", body)


class PhoenixPrices:
    """Price provider for "phx:<SYMBOL>" keys: Phoenix mark prices and 24 h change (one call for all markets)."""

    scheme = "phx"

    def __init__(self, client: PhoenixClient | None = None) -> None:
        self.client = client or PhoenixClient()

    async def quotes(self, ids: list[str]) -> dict[str, Quote]:
        stats = await self.client.stats()
        out: dict[str, Quote] = {}
        for sym in ids:
            s = stats.get(sym)
            mark = _f((s or {}).get("mark_price"))
            if mark <= 0:
                continue
            prev = _f(s.get("prev_day_mark_price"))
            out[sym] = Quote(price_usd=mark, change_24h_pct=(mark / prev - 1) * 100 if prev > 0 else None)
        return out


# ------------------------------------------------------------------------------------------------ venue
@dataclass
class OrderResult:
    transaction_b64: str | None
    note: str
    step: str | None = None  # "register" | "deposit": what the wallet has to do first
    deposit_usd: float | None = None
    terms: PhoenixTerms | None = None


class PhoenixVenue:
    """What the hedge service and /api/phoenix use: terms for quotes, account view, unsigned transactions."""

    def __init__(self, container: Any = None, client: PhoenixClient | None = None) -> None:
        self.c = container
        self.client = client or PhoenixClient()

    # ---------------------------------------------------------------- terms
    async def terms(self, symbol: str, notional: float, short: bool, mark: float | None = None,
                    move: float | None = None) -> PhoenixTerms | None:
        markets = await self.client.markets()
        market = markets.get(symbol)
        if market is None or notional <= 0:
            return None
        if not mark:
            mark = _f((await self.client.stats()).get(symbol, {}).get("mark_price")) or None
        if not mark:
            return None
        rate = await self.client.funding_rate(symbol)
        reopens = None if market.open else await self.client.reopens(symbol)
        return build_terms(market, mark, notional, short, rate, move, reopens=reopens)

    async def enrich(self, q: HedgeQuote, short: bool, move: float | None) -> HedgeQuote:
        """Add funding, margin, auto-close and market hours to a Phoenix perp quote; the quote stands without them."""
        if not q.perp_symbol or not q.perp_notional_usd:
            return q
        try:
            terms = await self.terms(q.perp_symbol, q.perp_notional_usd, short, q.price or None, move)
        except Exception:
            log.warning("phoenix terms unavailable for %s", q.perp_symbol, exc_info=True)
            return q
        return apply_terms(q, terms) if terms else q

    # ---------------------------------------------------------------- RPC
    def _rpc_url(self) -> str:
        settings = getattr(self.c, "settings", None)
        if settings is None:
            from app.core.config import get_settings

            settings = get_settings()
        from app.providers.portfolio.solana_wallet import rpc_url

        return rpc_url(settings)

    async def _rpc(self, method: str, params: list) -> Any:
        r = await get_client("solana-rpc", follow_redirects=False).post(
            self._rpc_url(), timeout=8.0, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        body = r.json()
        if body.get("error"):
            raise RuntimeError(str(body["error"].get("message") or body["error"]))
        return body.get("result")

    async def blockhash(self) -> str:
        return (await self._rpc("getLatestBlockhash", [{"commitment": "confirmed"}]))["value"]["blockhash"]

    async def wallet_balances(self, wallet: str) -> tuple[float | None, float | None]:
        """(SOL, USDC) in the wallet; None when the RPC does not answer."""
        sol = usdc = None
        try:
            sol = (await self._rpc("getBalance", [wallet]))["value"] / 1e9
            res = await self._rpc("getTokenAccountsByOwner", [wallet, {"mint": USDC_MINT}, {"encoding": "jsonParsed"}])
            usdc = sum(_f(((a.get("account") or {}).get("data") or {}).get("parsed", {}).get("info", {})
                          .get("tokenAmount", {}).get("uiAmountString")) for a in (res or {}).get("value") or [])
        except Exception:  # noqa: BLE001
            log.info("wallet balances unavailable for %s", wallet[:6])
        return sol, usdc

    async def _remember(self, tx_b64: str) -> None:
        digest = hashlib.sha256(message_bytes(base64.b64decode(tx_b64))).hexdigest()
        await get_cache().set(f"phx:issued:{digest}", {"at": time.time()}, ISSUED_TTL_S)

    async def _issued(self, tx_b64: str) -> bool:
        try:
            digest = hashlib.sha256(message_bytes(base64.b64decode(tx_b64, validate=True))).hexdigest()
        except (ValueError, TypeError):
            return False
        return await get_cache().get(f"phx:issued:{digest}") is not None

    # ---------------------------------------------------------------- onboarding
    async def register_tx(self, wallet: str) -> dict:
        status, data = await self.client.build_register(wallet)
        if status >= 300 or not isinstance(data, dict) or not data.get("instructions"):
            msg = data.get("error") if isinstance(data, dict) else str(data)
            raise RuntimeError(f"Phoenix could not prepare the account: {str(msg).rstrip('.')}.")
        tx = unsigned_tx([api_ix(ix) for ix in data["instructions"]], wallet, await self.blockhash())
        await self._remember(tx)
        return {"transaction_b64": tx, "trader_pda": data.get("traderPda"), "rent_sol": REGISTER_RENT_SOL,
                "note": f"One signature opens your Phoenix account. Phoenix co-signs it; your wallet pays the network "
                        f"fee and about {REGISTER_RENT_SOL:.3f} SOL of account rent."}

    async def submit_register(self, wallet: str, signed_b64: str) -> dict:
        if not await self._issued(signed_b64):
            raise PermissionError("Only account transactions prepared by Sidereon in the last few minutes can be sent.")
        status, data = await self.client.send_register(wallet, signed_b64)
        if status >= 300 or not isinstance(data, dict) or not data.get("signature"):
            msg = data.get("error") if isinstance(data, dict) else str(data)
            raise RuntimeError(f"Phoenix did not accept the account transaction: {str(msg).rstrip('.')}.")
        await get_cache().delete(f"phx:trader:{wallet}")
        return {"signature": data["signature"], "trader_pda": data.get("traderPda")}

    async def deposit_tx(self, wallet: str, amount_usd: float) -> dict:
        amount = round(amount_usd * MICRO)
        if amount < MICRO // 100:
            raise ValueError("Deposit at least $0.01.")
        trader = await self.client.trader(wallet, fresh=True)
        if not trader.registered:
            raise LookupError("Open your Phoenix account first.")
        keys = await self.client.exchange_keys()
        ixs = compute_budget(DEPOSIT_COMPUTE_UNITS) + deposit_instructions(wallet, amount, keys)
        tx = unsigned_tx(ixs, wallet, await self.blockhash())
        return {"transaction_b64": tx, "amount_usd": round(amount / MICRO, 2),
                "note": f"Moves {_usd(amount / MICRO)} USDC from your wallet into your Phoenix account."}

    # ---------------------------------------------------------------- orders
    async def order_tx(self, wallet: str, symbol: str, short: bool, quantity: float, mark: float,
                       terms: PhoenixTerms | None = None) -> OrderResult:
        if quantity <= 0 or mark <= 0:
            return OrderResult(None, "Nothing to protect at this size.")
        notional = quantity * mark
        try:
            trader = await self.client.trader(wallet, fresh=True)
        except Exception:  # noqa: BLE001
            trader = None
        if trader is not None and not trader.registered:
            return OrderResult(None, "Open your Phoenix account first: one signature, then protect.", step="register")
        if terms is None:
            terms = await self.terms(symbol, notional, short, mark)
        market = (await self.client.markets()).get(symbol)
        lev = terms.leverage if terms else (market.leverage_for(quantity) if market else LEVERAGE)
        margin = notional / lev
        fees = 2 * (market.taker_fee if market else 0.0005) * notional
        needed = margin * MARGIN_BUFFER + fees
        if trader is not None and trader.free_usd < needed:
            short_by = math.ceil((needed - trader.free_usd) * 100) / 100
            return OrderResult(None, f"Add {_usd(short_by)} USDC to your Phoenix account first, then protect.",
                               step="deposit", deposit_usd=short_by, terms=terms)
        body = {"authority": wallet, "symbol": symbol, "side": "ask" if short else "bid", "quantity": round(quantity, 6),
                "transferAmount": round(margin * MARGIN_BUFFER * MICRO), "targetLeverage": lev, **builder_fields()}
        stop, tp = (terms.stop_price, terms.take_profit_price) if terms else (None, None)
        status, data = await self.client.order({**body, **({"tpSl": t} if (t := tp_sl_body(stop, tp, short)) else {})})
        if status >= 300:
            msg = str(data.get("error") if isinstance(data, dict) else data)
            if "not found" in msg.lower():
                return OrderResult(None, "Open your Phoenix account first: one signature, then protect.",
                                   step="register")
            if "insufficient transferable" in msg.lower():
                return OrderResult(None, "Add USDC to your Phoenix account first, then protect.", step="deposit",
                                   deposit_usd=round(needed, 2), terms=terms)
            return OrderResult(None, f"Phoenix could not build the order: {msg.rstrip('.')}.", terms=terms)
        ixs = data.get("instructions") if isinstance(data, dict) else data
        liq = _f(data.get("estimatedLiquidationPriceUsd")) if isinstance(data, dict) else 0.0
        tx = unsigned_tx(compute_budget(ORDER_COMPUTE_UNITS) + [api_ix(ix) for ix in ixs or []], wallet,
                         await self.blockhash())
        side = "short" if short else "long"
        note = (f"Unsigned {side} of {quantity:g} {symbol} with {_usd(margin)} USDC margin ({lev:g}x). "
                f"Sign in your wallet.")
        if stop or tp:
            note += " Closes itself" + (f" at {_usd(stop)}" if stop else "") + (" or" if stop and tp else "") + \
                (f" at {_usd(tp)}" if tp else "") + "."
        if liq > 0:
            note += f" Liquidation near {_usd(liq)}."
        return OrderResult(tx, note, terms=terms)

    # ---------------------------------------------------------------- account view
    async def account(self, wallet: str, fresh: bool = False) -> dict:
        trader = await self.client.trader(wallet, fresh=fresh)
        markets = await self.client.markets()
        sol, usdc = await self.wallet_balances(wallet)
        return {
            "wallet": wallet, "registered": trader.registered, "state": trader.state,
            "equity_usd": round(trader.equity_usd, 2), "free_usd": round(trader.free_usd, 2),
            "risk_tier": trader.risk_tier, "wallet_sol": sol, "wallet_usdc": usdc,
            "register_rent_sol": REGISTER_RENT_SOL,
            "positions": [{
                "symbol": p.symbol, "name": markets[p.symbol].name if p.symbol in markets else p.symbol,
                "logo": markets[p.symbol].logo if p.symbol in markets else None, "side": p.side,
                "size": round(abs(p.qty), 8), "entry_price": p.entry, "mark_price": round(p.mark, 6),
                "notional_usd": round(p.notional, 2), "pnl_usd": round(p.upnl, 2),
                "liquidation_price": p.liquidation_price, "stop_price": p.stop_price,
                "take_profit_price": p.take_profit_price, "isolated": p.subaccount > 0,
                "market_open": markets[p.symbol].open if p.symbol in markets else True,
            } for p in trader.positions],
        }
