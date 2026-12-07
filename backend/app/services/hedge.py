"""Hedge sizing, quotes and unsigned transactions (methodology section 5.3; integrations doc sections 3.1, 4.1).

Outcome hedge: dollar delta of the event D = sum_i V_i Delta_i. Buy h = coverage * |D| shares on the side that pays
in the bad state (YES if D < 0). One share's payoff differs by $1 between states, so h does not depend on price; with
coverage 1 and price = p the portfolio is locked at today's expected value:
    YES: (1-p) D + h - h p = 0      NO: -p D - h p = 0          (D < 0, h = |D|)
Without a chosen coverage the size is cost-aware (quant/03 section 4.2, gamma = quant.risk_gamma(W): 2 at $1k, 4 at $100k):
    theta* = 1 - W (c' - q) / (gamma q (1-q) |D|) clipped to [0, 1]
W = portfolio value, c' = ask incl. fees, q = calibrated probability of the bad side. theta* = 0: not worth insuring.
Perp hedge (Phoenix): notional N = coverage * |D| / |Delta_perp| on the perp whose underlying moves with the loss
(short if it falls in the bad state); the same lock-in algebra holds with the perp's event move.
Nothing is ever signed server-side: transactions are returned unsigned for the user's wallet.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import math
from typing import Any

from app.core.cache import cached
from app.core.http import get_client
from app.domain.models import (
    HedgeQuote,
    HedgeQuoteRequest,
    HedgeTx,
    HedgeTxRequest,
    Market,
    ScenarioPnl,
)
from app.providers.markets.polymarket import jupiter_throttle
from app.services.impact import half_spread_of, impact_identity
from app.services.matching import get_factor_graph
from app.services.quant import hedge_theta
from app.services.trim import TrimService
from app.services.venues.phoenix import PhoenixVenue
from app.services.venues.world import WorldVenue

log = logging.getLogger(__name__)

JUP_BASE = "https://api.jup.ag/prediction/v1"
JUP_LOOKUP_TIMEOUT_S = 6.0
PHX_BASE = "https://perp-api.phoenix.trade"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
JUP_MIN_ORDER = 5.0
DEFAULT_BUDGET_SHARE = 0.02
PERP_LEVERAGE = 2.0
PERP_COVERAGE = 0.5  # perps keep a half hedge when no coverage is given (theta* is derived for outcome tokens)
OUTCOME_FEE = 0.0  # per-share trading fee on outcome tokens on top of the spread (Polymarket-backed: none today)


_jup_throttle = jupiter_throttle  # shared with the market index: one 0.5 rps budget per process


def jupiter_market_id(market: Market | None, market_id: str) -> str | None:
    """'polymarket:123' -> 'POLY-123'; 'jupiter:POLY-123' -> 'POLY-123'. Kalshi-backed buys are disabled."""
    if market_id.startswith("jupiter:"):
        rest = market_id.split(":", 1)[1]
        return rest if rest.startswith(("POLY-", "BISON-")) else None
    if market_id.startswith("polymarket:"):
        rest = market_id.split(":", 1)[1]
        return f"POLY-{rest}" if rest.isdigit() else None
    return None


class VenueClient:
    """Keyless reads/builds against Jupiter Prediction and Phoenix perps, cached."""

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout

    async def _get(self, url: str) -> Any:
        r = await get_client("venues", follow_redirects=False).get(url, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    async def _post(self, url: str, body: dict) -> tuple[int, Any]:
        r = await get_client("venues", follow_redirects=False).post(url, json=body, timeout=self.timeout)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"error": r.text[:300]}

    async def jupiter_market(self, jup_id: str) -> dict | None:
        async def fetch():
            try:
                async with _jup_throttle:
                    data = await self._get(f"{JUP_BASE}/markets/{jup_id}")
                return {"status": data.get("status"), "provider": data.get("provider"), "pricing": data.get("pricing")}
            except Exception:  # noqa: BLE001
                log.info("jupiter market %s unavailable", jup_id)
                return {"status": "unknown"}

        return await cached(f"hedge:jup:market:{jup_id}", 600, fetch)

    async def jupiter_order(self, body: dict) -> tuple[int, Any]:
        async with _jup_throttle:
            return await self._post(f"{JUP_BASE}/orders", body)

    async def phoenix_markets(self) -> dict[str, dict]:
        async def fetch():
            try:
                data = await self._get(f"{PHX_BASE}/v1/view/exchange/markets")
            except Exception:  # noqa: BLE001
                log.info("phoenix markets unavailable")
                return None
            rows = data if isinstance(data, list) else data.get("markets", [])
            return {m["symbol"]: {"status": m.get("marketStatus"), "taker_fee": m.get("takerFee", 0.0005),
                                  "name": (m.get("metadata") or {}).get("name"),
                                  "asset_class": (m.get("metadata") or {}).get("assetClass")}
                    for m in rows if m.get("symbol")}

        return await cached("hedge:phx:markets", 3600, fetch) or {}

    async def phoenix_mark(self, symbol: str) -> float | None:
        async def fetch():
            try:
                data = await self._get(f"{PHX_BASE}/v1/market/{symbol}/mark-price")
                return {"price": float(data["markPrice"]["price"])}
            except Exception:  # noqa: BLE001
                return None

        res = await cached(f"hedge:phx:mark:{symbol}", 30, fetch)
        return res["price"] if res else None

    async def phoenix_order_ixs(self, body: dict) -> tuple[int, Any]:
        return await self._post(f"{PHX_BASE}/v1/ix/place-isolated-market-order", body)


def outcome_price(dollar_delta: float, market: Market) -> tuple[str, float, float]:
    """(side, price c' per share incl. spread and fees, q = calibrated probability of that side) for the side that
    pays in the bad state."""
    side = "yes" if dollar_delta < 0 else "no"
    p = market.prob_yes
    price = float(min(max((p if side == "yes" else 1 - p) + half_spread_of(market) + OUTCOME_FEE, 0.01), 0.99))
    p_adj = float(market.prob_adj if market.prob_adj is not None else p)
    q = min(max(p_adj if side == "yes" else 1.0 - p_adj, 0.0), 1.0)
    return side, price, q


def outcome_theta(dollar_delta: float, market: Market, wealth: float, gamma: float | None = None) -> float:
    """Cost-aware share of the swing worth covering (quant/03 section 4.2):
    theta* = 1 - W (c' - q) / (gamma q (1-q) |D|) in [0, 1]. A fairly priced hedge (c' = q) is worth a full cover;
    insurance priced above q only pays when the event moves a large part of total wealth W."""
    _, price, q = outcome_price(dollar_delta, market)
    return hedge_theta(wealth, price, q, dollar_delta, gamma)


def size_outcome_hedge(dollar_delta: float, market: Market, coverage: float | None,
                       cap_usd: float | None, wealth: float | None = None) -> tuple[str, float, float, bool]:
    """(side, price, shares, capped) for an outcome hedge: h = coverage * |D| shares of the side that pays in the bad
    state, bought at the ask (mid + half spread + fee), sized down to cap_usd of premium, floored to cents. coverage
    None = automatic: theta* for total wealth `wealth` (0 = not worth insuring). Shared by the hedge quote and the
    hedged simulation so both describe the same position."""
    side, price, _ = outcome_price(dollar_delta, market)
    if coverage is None:
        coverage = outcome_theta(dollar_delta, market, max(float(wealth or 0.0), 0.0))
    shares = coverage * abs(dollar_delta)
    capped = False
    if cap_usd and shares * price > cap_usd:
        shares, capped = cap_usd / price, True
    return side, price, math.floor(shares * 100) / 100, capped


def _usd(x: float) -> str:
    return f"${abs(x):,.0f}" if abs(x) >= 10 else f"${abs(x):,.2f}"


class HedgeServiceImpl:
    def __init__(self, container: Any, venues: VenueClient | None = None) -> None:
        self.c = container
        self.graph = get_factor_graph()
        self.venues = venues or VenueClient()
        self.trim = TrimService(container)
        self.world = WorldVenue(container)
        self.phoenix = PhoenixVenue(container)

    @property
    def risk(self):
        return self.c.risk

    # ------------------------------------------------------------ quotes
    async def quote(self, session: str, req: HedgeQuoteRequest) -> HedgeQuote:
        """coverage None = automatic: outcome hedges get the cost-aware size theta*, perps a half hedge."""
        coverage = None if req.coverage is None else float(min(max(req.coverage, 0.05), 1.0))
        if req.instrument == "trim":
            a, ev, market = await self._event(session, req.market_id)
            return await self.trim.quote(session, a, ev, market, coverage)
        if req.instrument == "perp":
            cov = PERP_COVERAGE if coverage is None else coverage
            if req.market_id.startswith("phoenix:"):
                return await self._perp_price_hedge(session, req.market_id.split(":", 1)[1].upper(), cov)
            return await self._perp_event_hedge(session, req.market_id, cov, req.budget_usd)
        return await self._outcome_hedge(session, req.market_id, coverage, req.budget_usd)

    async def _event(self, session: str, market_id: str):
        a, ev = await self.risk.event_for_market(session, market_id)
        if ev is None:
            try:
                market = await self.c.market_index.get(market_id)
            except Exception:  # noqa: BLE001
                market = None
            if market is None:
                raise LookupError(f"unknown market {market_id}")
            return a, None, market
        return a, ev, ev.market

    async def _outcome_hedge(self, session: str, market_id: str, coverage: float | None,
                             budget: float | None) -> HedgeQuote:
        a, ev, market = await self._event(session, market_id)
        p = market.prob_yes
        if ev is None or abs(ev.dollar_delta) < 1.0:
            return HedgeQuote(instrument="outcome", market_id=market.id, question=market.question, side="yes",
                              venue=market.venue, shares=0, price=round(p, 4), cost_usd=0, payout_usd=0,
                              protected_loss_usd=0, coverage=0, unhedged=ScenarioPnl(yes_usd=0, no_usd=0),
                              hedged=ScenarioPnl(yes_usd=0, no_usd=0), executable_on_solana=False,
                              note="Your holdings have no meaningful exposure to this event, so no hedge is needed.",
                              theta=0.0, expected_cost_usd=0.0)
        d = ev.dollar_delta
        wealth = max(a.total, 0.0)
        cap = budget if budget is not None else DEFAULT_BUDGET_SHARE * wealth
        theta = outcome_theta(d, market, wealth)
        side, price, shares, capped = size_outcome_hedge(d, market, coverage, cap, wealth=wealth)
        _, _, q_bad = outcome_price(d, market)
        cost = shares * price
        if shares <= 0:
            bad = "YES" if side == "yes" else "NO"
            return HedgeQuote(
                instrument="outcome", market_id=market.id, question=market.question, side=side,  # type: ignore[arg-type]
                venue=market.venue, shares=0, price=round(price, 4), cost_usd=0, payout_usd=0, protected_loss_usd=0,
                coverage=0, unhedged=ScenarioPnl(yes_usd=round(ev.impact_yes_usd, 2), no_usd=round(ev.impact_no_usd, 2)),
                hedged=ScenarioPnl(yes_usd=round(ev.impact_yes_usd, 2), no_usd=round(ev.impact_no_usd, 2)),
                executable_on_solana=False, theta=0.0, expected_cost_usd=0.0,
                note=(f"Not worth covering at {price * 100:.0f}c: a {bad} outcome moves about {_usd(abs(d))} "
                      f"({abs(d) / max(wealth, 1.0):.1%} of your portfolio), and at this price protection costs more "
                      f"than that risk is worth to a portfolio of your size."))
        unhedged = ScenarioPnl(yes_usd=round(ev.impact_yes_usd, 2), no_usd=round(ev.impact_no_usd, 2))
        hy = ev.impact_yes_usd - cost + (shares if side == "yes" else 0.0)
        hn = ev.impact_no_usd - cost + (shares if side == "no" else 0.0)
        executable, exec_note = await self._jupiter_executable(market, cost)
        venue = "jupiter" if executable else market.venue
        if not executable and (world := await self.world.executable(market)) is not None:
            executable, exec_note = world
            venue = "world" if executable else market.venue
        bad = "YES" if side == "yes" else "NO"
        note = (f"Buy {shares:,.0f} {bad} shares at {price * 100:.0f}c. If the event resolves {bad} (the outcome that "
                f"hurts you) they pay {_usd(shares)}, offsetting {min(shares / abs(d), 1):.0%} of the swing; otherwise "
                f"you lose the {_usd(cost)} premium, which is roughly what the market already expects.")
        if capped:
            note += (f" Sized down to your {_usd(cap)} budget." if budget is not None else
                     f" Capped at {_usd(cap)}, the default budget of {DEFAULT_BUDGET_SHARE:.0%} of your portfolio.")
        note += " " + exec_note
        return HedgeQuote(
            instrument="outcome", market_id=market.id, question=market.question, side=side,  # type: ignore[arg-type]
            venue=venue, shares=round(shares, 2), price=round(price, 4),  # type: ignore[arg-type]
            cost_usd=round(cost, 2), payout_usd=round(shares, 2), protected_loss_usd=round(shares - cost, 2),
            coverage=round(min(shares / abs(d), 1.0), 4), unhedged=unhedged,
            hedged=ScenarioPnl(yes_usd=round(hy, 2), no_usd=round(hn, 2)), executable_on_solana=executable,
            note=note.strip(), theta=round(theta, 4), expected_cost_usd=round(shares * (price - q_bad), 2),
        )

    async def _jupiter_executable(self, market: Market, cost: float) -> tuple[bool, str]:
        jup_id = jupiter_market_id(market, market.id)
        if jup_id is None:
            if market.venue == "kalshi":
                return False, "Kalshi-backed buys are disabled on Solana today; trade it on Kalshi directly."
            return False, "This market is not tradable on Solana; view it on the venue."
        ok = await self.solana_tradable(market)
        if not ok:
            return False, "Not currently open on Jupiter Prediction."
        if cost < JUP_MIN_ORDER:
            return True, f"Executable on Solana via Jupiter Prediction (minimum order ${JUP_MIN_ORDER:.0f})."
        return True, "Executable on Solana via Jupiter Prediction (Polymarket-backed, USDC)."

    async def solana_tradable(self, market: Market) -> bool:
        """Jupiter-listed and open. The index flag is trusted when set; otherwise one throttled point lookup (cached
        10 min) decides, and the verdict is written back to the index so every view agrees."""
        if market.venue == "world":
            return bool(market.solana and market.solana.tradable)
        jup_id = jupiter_market_id(market, market.id)
        if jup_id is None:
            return False
        current = self.c.market_index.get_cached(market.id) if hasattr(self.c.market_index, "get_cached") else None
        flag = (current or market).solana
        if flag is not None and flag.tradable:
            return True
        try:
            info = await asyncio.wait_for(self.venues.jupiter_market(jup_id), JUP_LOOKUP_TIMEOUT_S)
        except TimeoutError:
            # Jupiter is slow or rate-limited: let the user try; the order call itself reports a closed market
            log.info("jupiter lookup for %s timed out; treating as tradable", jup_id)
            return True
        status = (info or {}).get("status")
        ok = status == "open"
        if status not in (None, "unknown"):
            try:
                self.c.market_index.mark_tradable(market.id, ok)
            except Exception:
                log.debug("mark_tradable unavailable", exc_info=True)
        return ok

    async def _listed(self) -> dict[str, dict]:
        listed = await self.venues.phoenix_markets()
        if listed:
            return listed
        fallback = {"SPY", "QQQ", "TLT", "GOLD", "SILVER", "WTIOIL", "BTC", "ETH", "SOL", "NVDA", "TSLA", "AAPL", "MSFT",
                    "AMZN", "GOOGL", "META", "COIN", "MSTR", "HOOD", "AMD", "TSM"}
        return {s: {"status": "unknown", "taker_fee": 0.0005} for s in fallback}

    async def _perp_event_hedge(self, session: str, market_id: str, coverage: float,
                                budget: float | None) -> HedgeQuote:
        a, ev, market = await self._event(session, market_id)
        listed = await self._listed()
        if ev is None or abs(ev.dollar_delta) < 1.0:
            raise LookupError("no exposure to hedge for this event")
        d = ev.dollar_delta
        p = market.prob_yes
        impact = self.risk.impact
        best: tuple[str, float, float] | None = None  # symbol, delta_perp, score
        for e in ev.exposures:
            h = next((h for h in a.holdings if h.id == e.holding_id), None)
            if h is None:
                continue
            sym = self.graph.phoenix_symbol(a.profiles[h.id], set(listed))
            if not sym:
                continue
            prof = self.graph.profile_for_symbol(sym)
            dp = impact.estimate_prior(market, prof).delta
            if abs(dp) < 0.003:
                continue
            score = abs(e.delta * h.value_usd) * (1.0 if math.copysign(1, dp) == math.copysign(1, d) else 0.5)
            if best is None or score > best[2]:
                best = (sym, dp, score)
        if best is None:
            raise LookupError("no Phoenix perp moves with this event")
        sym, dp, _ = best
        notional = coverage * abs(d) / abs(dp)
        notional = min(notional, coverage * a.total * 1.5)
        short = math.copysign(1, dp) == math.copysign(1, d)
        mark = await self.venues.phoenix_mark(sym)
        fee_rate = float(listed.get(sym, {}).get("taker_fee") or 0.0005)
        fees = 2 * fee_rate * notional
        sign = -1.0 if short else 1.0
        my, mn = impact_identity(p, dp)
        perp_yes, perp_no = sign * notional * my, sign * notional * mn
        side = "yes" if d < 0 else "no"
        # What the perp makes in the bad case (the event's side that hurts the holdings), not the YES-vs-NO swing.
        gain = max(0.0, perp_yes if side == "yes" else perp_no)
        direction = "Short" if short else "Long"
        note = (f"{direction} {_usd(notional)} of the {sym} perp on Phoenix. {sym} moves about {dp:+.1%} between YES and "
                f"NO on this event, so if {side.upper()} happens the position gains about {_usd(gain)}, "
                f"offsetting part of the loss on your holdings. Costs about {_usd(fees)} in taker fees plus hourly funding; "
                f"needs ~{_usd(notional / PERP_LEVERAGE)} USDC margin at {PERP_LEVERAGE:.0f}x. "
                f"Unlike an outcome token it also hedges unrelated moves in {sym}.")
        q = HedgeQuote(
            instrument="perp", market_id=market.id, question=market.question, side=side,  # type: ignore[arg-type]
            venue="phoenix", shares=round(notional / mark, 4) if mark else 0.0, price=round(mark or 0.0, 4),
            cost_usd=round(fees, 2), payout_usd=round(gain, 2),
            protected_loss_usd=round(gain - fees, 2), coverage=round(coverage, 4),
            unhedged=ScenarioPnl(yes_usd=round(ev.impact_yes_usd, 2), no_usd=round(ev.impact_no_usd, 2)),
            hedged=ScenarioPnl(yes_usd=round(ev.impact_yes_usd + perp_yes - fees, 2),
                               no_usd=round(ev.impact_no_usd + perp_no - fees, 2)),
            executable_on_solana=sym in listed and listed[sym].get("status") in ("active", "unknown") and bool(mark),
            perp_symbol=sym, perp_notional_usd=round(notional, 2), note=note,
        )
        return await self.phoenix.enrich(q, short, abs(dp))

    async def _perp_price_hedge(self, session: str, symbol: str, coverage: float) -> HedgeQuote:
        """Plain price hedge: short the perp against the holdings that move with it (beta-weighted)."""
        a = await self.risk.analysis(session)
        listed = await self._listed()
        if symbol not in listed:
            raise LookupError(f"{symbol} is not listed on Phoenix")
        und = self.graph.profile_for_symbol(symbol)
        profiles = [a.profiles[h.id] for h in a.holdings]
        cov = self.risk.cov_model.build(profiles + [und], risks=[a.risks.get(h.id) for h in a.holdings] + [None],
                                        horizon_days=90)
        var_u = max(cov[-1, -1], 1e-8)
        exposure = sum(h.value_usd * cov[i, -1] / var_u for i, h in enumerate(a.holdings))
        if exposure <= 0:
            raise LookupError(f"your holdings do not move with {symbol}")
        notional = coverage * exposure
        mark = await self.venues.phoenix_mark(symbol)
        fee_rate = float(listed.get(symbol, {}).get("taker_fee") or 0.0005)
        fees = 2 * fee_rate * notional
        move = und.vol * math.sqrt(90 / 365)
        unhedged = ScenarioPnl(yes_usd=round(-exposure * move, 2), no_usd=round(exposure * move, 2))
        hedged = ScenarioPnl(yes_usd=round(-exposure * move + notional * move - fees, 2),
                             no_usd=round(exposure * move - notional * move - fees, 2))
        note = (f"Short {_usd(notional)} of the {symbol} perp on Phoenix against the {_usd(exposure)} of your portfolio "
                f"that moves with {symbol}. Scenario: {symbol} falls (YES) or rises (NO) by one typical 90-day move "
                f"({move:.0%}). Costs about {_usd(fees)} in fees plus funding.")
        q = HedgeQuote(
            instrument="perp", market_id=f"phoenix:{symbol}", question=f"Will {symbol} fall over the next 90 days?",
            side="yes", venue="phoenix", shares=round(notional / mark, 4) if mark else 0.0, price=round(mark or 0, 4),
            cost_usd=round(fees, 2), payout_usd=round(notional * move, 2),
            protected_loss_usd=round(notional * move - fees, 2), coverage=round(coverage, 4), unhedged=unhedged,
            hedged=hedged, executable_on_solana=bool(mark), perp_symbol=symbol,
            perp_notional_usd=round(notional, 2), note=note,
        )
        return await self.phoenix.enrich(q, True, move)

    # ------------------------------------------------------------ transactions (unsigned)
    async def build_transaction(self, session: str, req: HedgeTxRequest) -> HedgeTx:
        try:
            from solders.pubkey import Pubkey

            Pubkey.from_string(req.wallet)
        except Exception:  # noqa: BLE001
            return HedgeTx(transaction_b64=None, venue="phoenix" if req.instrument == "perp" else "jupiter",
                           note="That is not a valid Solana wallet address.")
        if req.instrument == "trim":
            a, ev, _ = await self._event(session, req.market_id)
            return await self.trim.transaction(session, a, ev, req)
        if req.instrument == "perp":
            return await self._perp_tx(session, req)
        return await self._outcome_tx(req)

    async def _outcome_tx(self, req: HedgeTxRequest) -> HedgeTx:
        try:
            market = await self.c.market_index.get(req.market_id)
        except Exception:  # noqa: BLE001
            market = None
        if req.venue == "world" or (market is not None and market.venue == "world"):
            return await self.world.transaction(req, market)
        jup_id = jupiter_market_id(market, req.market_id)
        if jup_id is None:
            return HedgeTx(transaction_b64=None, venue=market.venue if market else "polymarket",
                           note="This market cannot be bought on Solana today (only Polymarket-backed markets via "
                                "Jupiter Prediction). Open it on the venue instead.")
        p = market.prob_yes if market else 0.5
        price = p if req.side == "yes" else 1 - p
        deposit = max(JUP_MIN_ORDER, round(req.shares * price * 1.01, 2))
        body = {"ownerPubkey": req.wallet, "marketId": jup_id, "isYes": req.side == "yes", "isBuy": True,
                "depositAmount": str(round(deposit * 1_000_000)), "depositMint": USDC_MINT}
        try:
            status, data = await self.venues.jupiter_order(body)
        except Exception as exc:  # noqa: BLE001
            return HedgeTx(transaction_b64=None, venue="jupiter", note=f"Jupiter Prediction is unreachable ({exc}).")
        tx = data.get("transaction") if isinstance(data, dict) else None
        if status < 300 and tx:
            order = data.get("order") or {}
            note = (f"Unsigned order for {deposit:,.2f} USDC of {req.side.upper()} on {jup_id}. "
                    f"Sign in your wallet; Jupiter fills it on mainnet.")
            if order.get("contractsDecimal"):
                note += f" Contracts: {order['contractsDecimal']}."
            return HedgeTx(transaction_b64=tx, venue="jupiter", note=note)
        msg = (data.get("message") or data.get("error") or data.get("code")) if isinstance(data, dict) else str(data)
        hint = {"INSUFFICIENT_FUNDS": " The wallet needs at least the order amount in USDC plus a little SOL.",
                "unsupported_region": " Jupiter rejects orders from this region."}
        extra = next((v for k, v in hint.items() if k in str(data)), "")
        return HedgeTx(transaction_b64=None, venue="jupiter",
                       note=f"Jupiter could not build the order: {str(msg).rstrip('.')}.{extra}")

    async def _perp_tx(self, session: str, req: HedgeTxRequest) -> HedgeTx:
        if req.market_id.startswith("phoenix:"):
            symbol, short = req.market_id.split(":", 1)[1].upper(), True
            mark = await self.venues.phoenix_mark(symbol)
            quantity = req.shares
            terms = None
        else:
            q = await self.quote(session, HedgeQuoteRequest(instrument="perp", market_id=req.market_id))
            symbol, mark = q.perp_symbol or "", q.price
            short = q.phoenix.side == "short" if q.phoenix else "Short" in q.note
            quantity = req.shares or q.shares
            terms = q.phoenix
        if not symbol or not mark:
            return HedgeTx(transaction_b64=None, venue="phoenix", note="Phoenix mark price unavailable right now.")
        try:
            res = await self.phoenix.order_tx(req.wallet, symbol, short, quantity, mark, terms)
        except Exception as exc:
            log.warning("phoenix order build failed", exc_info=True)
            return HedgeTx(transaction_b64=None, venue="phoenix", note=f"Phoenix is unreachable ({exc}).")
        return HedgeTx(transaction_b64=res.transaction_b64, venue="phoenix", note=res.note)

    async def _assemble(self, ixs: list[dict], wallet: str) -> str:
        from solders.hash import Hash
        from solders.instruction import AccountMeta, Instruction
        from solders.message import Message
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction

        instructions = [
            Instruction(Pubkey.from_string(ix["programId"]), bytes(ix["data"]),
                        [AccountMeta(Pubkey.from_string(k["pubkey"]), bool(k["isSigner"]), bool(k["isWritable"]))
                         for k in ix["keys"]])
            for ix in ixs
        ]
        settings = self.c.settings
        rpc = settings.solana_rpc_url
        if getattr(settings, "helius_api_key", None):
            rpc = f"https://mainnet.helius-rpc.com/?api-key={settings.helius_api_key}"
        r = await get_client("solana-rpc", follow_redirects=False).post(rpc, timeout=8.0, json={
            "jsonrpc": "2.0", "id": 1, "method": "getLatestBlockhash", "params": [{"commitment": "confirmed"}]})
        blockhash = r.json()["result"]["value"]["blockhash"]
        payer = Pubkey.from_string(wallet)
        msg = Message.new_with_blockhash(instructions, payer, Hash.from_string(blockhash))
        tx = Transaction.new_unsigned(msg)
        return base64.b64encode(bytes(tx)).decode()
