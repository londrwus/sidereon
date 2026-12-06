"""Yield and carry ideas for the user's own holdings, from live data. Informational only: the user signs every trade.

Three kinds, all sized to the portfolio (quant.risk_gamma: small portfolios lean to growth, large ones to protection):

carry         Phoenix perp funding, hourly; positive = longs pay shorts (Phoenix docs). The fundingRate field is
              percent on stock perps but 10^4 x the share on crypto perps, so its unit is inferred per market from
              fundingAmountPerUnit / markPrice (rate_scale). history h_i (hourly, as shares) -> funding_apy = mean(h) x 8760; daily averages d_j (24 h blocks, x 8760)
              t = funding_apy / (sd(d) / sqrt(n_days)); forward_apy = funding_apy x max(0, 1 - 1/t^2)  (James-Stein
              style shrink: a noisy history plans with less of its mean). same_sign_share = share of hours paying in
              the mean's direction. flip_risk: low (>= 80% same sign, t >= 3, no day against, >= 3 days of history),
              medium (>= 60%, t >= 1.5), else high (never shown).
              forward > 0: keep the holding and short an equal perp (delta neutral on the covered part, earns funding).
              forward < 0: sell the holding and hold a fully backed (1x) long perp instead (earns funding, keeps the
              price exposure; costs a spot round trip).
              fees_apy = (2 x taker fee [+ spot round trip for the long]) x 365 / HOLD_DAYS
              margin_cost_apy = stablecoin APY x margin / notional (the short's USDC margin no longer earns elsewhere)
              net_apy = |forward_apy| - fees_apy - margin_cost_apy; shown when >= MIN_CARRY_APY and flip risk != high.
              covered share of the holding = clip((gamma - 1.5) / 3, 0.25, 1) and <= 10% of the perp's open interest.
idle          stablecoins, cash and native SOL: Jupiter Lend (lite-api.jup.ag/lend/v1/earn/tokens, rates in bps) and
              Kamino's main market (api.kamino.finance .../reserves/metrics, supplyApy as a share), plus SOL liquid
              staking. planning_apy = base + rewards / 2 (rewards are temporary) - risk haircut; risk from pool size and
              utilisation (a nearly fully lent pool can delay withdrawals).
near-certain  high-probability prediction markets resolving within 30 days. fair = the fitted calibration of the
              market's mid (quant.calibrate, NOT clamped to the book: Market.prob_adj is clamped to [bid, ask], so it
              can never beat the ask), else Market.prob_adj; shrunk toward the ask by the market's confidence and capped
              at 1 - TAIL_FLOOR (resolution / dispute risk). Per $1 at ask a: shares = (1 - cost) / a,
              E[return] = fair x shares - 1, expected_apy = E[return] x 365 / (days + SETTLE_DAYS). Shown when
              expected_apy beats the USDC benchmark by MIN_EXCESS_APY. Stake = Kelly (E[return] / (shares - 1)) / gamma,
              capped by quant.kelly_scale's cap, 2% of the book's depth and NC_MAX_USD.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import statistics
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from app.core.cache import cached
from app.core.http import get_client
from app.domain.models import Holding, Market, Portfolio
from app.domain.yield_models import (
    CarryIdea,
    FundingStats,
    IdleYieldIdea,
    NearCertainIdea,
    YieldIdeas,
    YieldOption,
)
from app.providers.markets.base import days_until, normalize_category
from app.providers.prices.xstocks import xstock_underlying
from app.services import quant
from app.services.impact import half_spread_of
from app.services.venues.phoenix import PerpMarket, PhoenixClient

log = logging.getLogger(__name__)

HOURS_PER_YEAR = 8760.0
DAYS_PER_YEAR = 365.0

# ----------------------------------------------------------------------------- carry
HISTORY_HOURS = 24 * 14
MIN_HISTORY_HOURS = 24
LOW_FLIP_DAYS = 3  # less history than this is never "low" flip risk
HOLD_DAYS = 30.0  # fees are spread over an assumed one-month hold
SPOT_ROUND_TRIP = 0.004  # sell + rebuy the holding (swap fees and slippage) for the long-perp variant
MIN_CARRY_APY = 0.02
MIN_CARRY_USD = 5.0
MIN_NOTIONAL_USD = 50.0
OI_SHARE = 0.10  # never more than 10% of the perp's open interest: a bigger short moves the funding it is chasing
WRAPPED = {"WBTC": "BTC", "CBBTC": "BTC", "XBTC": "BTC", "TBTC": "BTC", "WETH": "ETH", "WSOL": "SOL"}
LSTS = {"JUPSOL", "JITOSOL", "MSOL", "BSOL", "BNSOL", "INF", "HSOL", "VSOL", "DSOL"}

# ----------------------------------------------------------------------------- idle money
JUP_LEND_URL = "https://lite-api.jup.ag/lend/v1/earn/tokens"
KAMINO_MAIN = "7u3HeHxYDLhnCoErrtycNokbQYbWGzLs6JSDqGAv5PfF"
KAMINO_URL = f"https://api.kamino.finance/kamino-market/{KAMINO_MAIN}/reserves/metrics"
RATES_TTL = 900
FUNDING_TTL = 1800
IDLE_MIN_USD = 10.0
SOL_RESERVE = 0.05
LOW_RISK_TVL = 20e6
MIN_TVL = 1e6
BUSY_UTILIZATION = 0.92
HAIRCUT = {"low": 0.0, "medium": 0.01, "high": 0.03}
USD_STABLES = {"USDC", "USDT", "PYUSD", "USDS", "USDG", "JUPUSD", "FDUSD", "USD1", "USDH", "CASH"}
MAJOR_STABLES = {"USDC", "USDT", "PYUSD"}  # same-asset deposits of these are "low" risk on a big pool
SWITCH_MIN_GAIN = 0.015  # a different stablecoin is listed only when it earns 1.5 points more
BENCHMARK_FALLBACK = 0.04
MIN_SUPPLY_APY = 0.001  # pools paying under 0.1% (collateral-only reserves) are not a yield option
STAKING_URL = "https://jup.ag/swap/SOL-JupSOL"

# ----------------------------------------------------------------------------- near-certain markets
NC_MAX_DAYS = 30.0
NC_MIN_DAYS = 1.0  # the last day is settlement, not carry
NC_ASK = (0.85, 0.985)
SETTLE_DAYS = 2.0  # resolution usually lands a day or two after the end date
EXEC_COST = 0.002
TAIL_FLOOR = 0.005  # no market is safer than 99.5%: oracle and dispute risk
MIN_EXCESS_APY = 0.03
NC_MIN_LIQUIDITY = 5_000.0
NC_DEPTH_SHARE = 0.02
NC_MIN_USD = 5.0
NC_MAX_USD = 1_000.0
NC_MAX = 5
NC_POOL_PAGES = 8

MAX_CARRY = 5


# =============================================================================================== helpers
def _num(x: Any, default: float | None = None) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _usd(x: float) -> str:
    return f"${x:,.0f}" if abs(x) >= 10 else f"${x:,.2f}"


def _pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f}%"


def hedge_share(gamma: float) -> float:
    """Share of a holding a carry idea covers: 25% for a growth portfolio (gamma 2), ~83% at gamma 4, all at 4.5+."""
    return round(min(max((gamma - 1.5) / 3.0, 0.25), 1.0), 4)


# =============================================================================================== carry
def rate_scale(points: Iterable[dict]) -> float:
    """What Phoenix's fundingRate field is in, as a multiple of the hourly rate expressed as a share.

    The field is not in one unit across markets: stock perps (NVDA: amount 0.004 at $135, fundingRate 0.00296) quote
    percent, crypto perps (BTC: amount 0.56 at $44,994, fundingRate 0.1245) quote 10^4 x the share. The ground truth
    is fundingAmountPerUnit / markPrice; it is coarsely rounded, so the field is used, rescaled by the power of ten that
    the median ratio snaps to (100 when nothing can be inferred: the documented percent)."""
    ratios = []
    for p in points or []:
        amount, mark, rate = _num(p.get("fundingAmountPerUnit")), _num(p.get("markPrice")), _num(p.get("fundingRate"))
        if amount and mark and rate and abs(amount) > 0 and mark > 0:
            ratios.append(rate / (amount / mark))
    ratios = [r for r in ratios if r > 0]
    if len(ratios) < 3:
        return 100.0
    return float(10 ** round(math.log10(statistics.median(ratios))))


def funding_stats(symbol: str, points: Iterable[dict], max_hours: int = HISTORY_HOURS) -> FundingStats | None:
    """Annualised funding summary from Phoenix /v1/funding/overview points (hourly; unit from rate_scale)."""
    points = list(points or [])
    scale = rate_scale(points)
    rows = sorted(((int(_num(p.get("timestamp"), 0) or 0), _num(p.get("fundingRate"))) for p in points),
                  key=lambda r: r[0])
    rates = [r / scale for _, r in rows if r is not None][-max_hours:]
    if len(rates) < MIN_HISTORY_HOURS:
        return None
    mean = sum(rates) / len(rates)
    apy = mean * HOURS_PER_YEAR
    sign = 1.0 if mean >= 0 else -1.0
    days = [rates[max(i - 24, 0):i] for i in range(len(rates), 0, -24)]
    daily = [sum(d) / len(d) * HOURS_PER_YEAR for d in days if len(d) >= 12]
    if len(daily) >= 2:
        sd = statistics.stdev(daily)
    else:  # one day: use the hourly spread scaled to a day (assumes independent hours, optimistic)
        sd = statistics.pstdev(rates) * HOURS_PER_YEAR / math.sqrt(24)
    se = sd / math.sqrt(max(len(daily), 1))
    t = abs(apy) / se if se > 1e-12 else 99.0
    shrink = max(0.0, 1.0 - 1.0 / t**2) if t > 0 else 0.0
    same = sum(1 for r in rates if r * sign > 0) / len(rates)
    worst = min(daily, key=lambda d: d * sign) if daily else apy
    if same >= 0.8 and t >= 3.0 and worst * sign >= 0 and len(daily) >= LOW_FLIP_DAYS:
        flip = "low"
    elif same >= 0.6 and t >= 1.5:
        flip = "medium"
    else:
        flip = "high"
    return FundingStats(symbol=symbol, hours=len(rates), funding_apy=round(apy, 5), forward_apy=round(apy * shrink, 5),
                        daily_vol_apy=round(sd, 5), same_sign_share=round(same, 4), worst_day_apy=round(worst, 5),
                        t_stat=round(min(t, 99.0), 2), flip_risk=flip)


def perp_symbol_for(h: Holding, listed: Iterable[str]) -> str | None:
    """The Phoenix perp that tracks the holding one-for-one (no sector proxies: a proxy is not delta neutral)."""
    if h.asset_class not in ("equity", "etf", "crypto") or h.source == "phoenix":
        return None
    listed = set(listed)
    sym = h.symbol.strip()
    up = sym.upper()
    for cand in (sym, up, xstock_underlying(sym), WRAPPED.get(up), "SOL" if up in LSTS else None):
        if cand and cand in listed:
            return cand
    return None


def worst_day(who: str, earned: float, hist: str) -> str:
    verb = "still earned" if earned >= 0 else "paid"
    return f"on the worst day {hist}, {who} {verb} {_pct(abs(earned))}/yr"


def carry_idea(h: Holding, market: PerpMarket, stats: FundingStats, gamma: float, stable_apy: float,
               open_interest_usd: float | None = None, staking_apy: float = 0.0) -> CarryIdea | None:
    """One carry idea for a holding, or None when it does not clear fees, margin cost and flip risk."""
    if stats.flip_risk == "high" or h.value_usd <= 0:
        return None
    short = stats.forward_apy > 0
    lst = h.symbol.upper() in LSTS
    if not short and lst:
        return None  # selling a staking token for a perp gives up the staking yield; not worth a card
    share = hedge_share(gamma)
    notional = h.value_usd * share
    capped = False
    if open_interest_usd and open_interest_usd > 0 and notional > OI_SHARE * open_interest_usd:
        notional, capped = OI_SHARE * open_interest_usd, True
    if notional < MIN_NOTIONAL_USD:
        return None
    qty = notional / h.price_usd if h.price_usd > 0 else 0.0
    if short:
        lev = market.leverage_for(qty)
        margin = notional / lev
        fees_apy = 2 * market.taker_fee * DAYS_PER_YEAR / HOLD_DAYS
        margin_cost = stable_apy * margin / notional
    else:
        margin = notional  # 1x: the sale proceeds back the long in full, so it cannot be liquidated by a normal move
        fees_apy = (2 * market.taker_fee + SPOT_ROUND_TRIP) * DAYS_PER_YEAR / HOLD_DAYS
        margin_cost = staking_apy if h.symbol.upper() in ("SOL", "WSOL") else 0.0
    net = abs(stats.forward_apy) - fees_apy - margin_cost
    yearly = net * notional
    if net < MIN_CARRY_APY or yearly < MIN_CARRY_USD:
        return None
    sym, perp = h.symbol, market.symbol
    earned = stats.worst_day_apy if short else -stats.worst_day_apy  # the worst day, from the idea's own side
    days = stats.hours / 24
    hist = f"over the last {days:.0f} days" if days >= 2 else f"over the last {stats.hours} hours"
    covered = f"{share:.0%} of your {sym}" if not capped else f"{_usd(notional)} of your {sym}"
    if short:
        line = f"One option: earn about {_pct(net)}/yr on {covered} by pairing it with a short {perp} perp on Phoenix"
        detail = (f"Shorts on Phoenix's {perp} perp have been paid {_pct(abs(stats.funding_apy))} a year in funding "
                  f"{hist}. Keeping your {sym} and shorting {_usd(notional)} of the perp ({lev:g}x, "
                  f"{_usd(margin)} USDC margin) cancels the price moves on that part, so what is left is the funding: "
                  f"about {_usd(yearly)}/yr after fees and the margin's lost USDC yield.")
        risks = [f"Funding can turn: then the short pays instead of earning ({worst_day('shorts', earned, hist)}).",
                 f"While it is open, gains on the covered {sym} are cancelled as well as losses.",
                 f"A sharp rise in {perp} eats the margin; the position closes itself before liquidation."]
        if lst:
            risks.append(f"Your {sym} keeps earning its staking yield on top; it tracks SOL closely but not exactly.")
    else:
        line = (f"One option: swap {covered} for a fully backed long {perp} perp and collect about {_pct(net)}/yr "
                f"in funding")
        detail = (f"Longs on Phoenix's {perp} perp have been paid {_pct(abs(stats.funding_apy))} a year {hist}. "
                  f"Selling {_usd(notional)} of {sym} and holding the same size as a 1x long keeps the same price "
                  f"exposure and adds the funding: about {_usd(yearly)}/yr after trading costs.")
        risks = [f"Funding can turn: then the long pays instead of earning ({worst_day('longs', earned, hist)}).",
                 f"Selling {sym} may be a taxable event, and the perp is a Phoenix position, not the {sym} itself."]
    if capped:
        risks.append(f"Sized to {OI_SHARE:.0%} of the perp's open interest: a bigger position would move the funding.")
    if not market.open:
        risks.append(f"The {perp} market is outside trading hours right now; funding still accrues.")
    return CarryIdea(
        holding_id=h.id, symbol=sym, perp_symbol=perp, side="short" if short else "long",
        notional_usd=round(notional, 2), hedge_share=share, funding_apy=stats.funding_apy,
        forward_apy=stats.forward_apy, fees_apy=round(fees_apy, 5), margin_usd=round(margin, 2),
        margin_cost_apy=round(margin_cost, 5), net_apy=round(net, 5), yearly_usd=round(yearly, 2),
        flip_risk=stats.flip_risk, same_sign_share=stats.same_sign_share, worst_day_apy=stats.worst_day_apy,
        capped_by_liquidity=capped, market_open=market.open, line=line, detail=detail, risks=risks)


def carry_ideas(portfolio: Portfolio, markets: dict[str, PerpMarket], funding: dict[str, FundingStats],
                gamma: float, stable_apy: float, open_interest_usd: dict[str, float] | None = None,
                staking_apy: float = 0.0) -> list[CarryIdea]:
    out: list[CarryIdea] = []
    for h in portfolio.holdings:
        sym = perp_symbol_for(h, markets)
        stats = funding.get(sym) if sym else None
        if stats is None:
            continue
        idea = carry_idea(h, markets[sym], stats, gamma, stable_apy, (open_interest_usd or {}).get(sym), staking_apy)
        if idea is not None:
            out.append(idea)
    out.sort(key=lambda c: (c.flip_risk != "low", -c.yearly_usd))
    return out[:MAX_CARRY]


# =============================================================================================== idle money
def _risk(tvl: float | None, util: float | None, asset: str) -> tuple[str, str]:
    lent = f" ({util:.0%} of it is lent out)" if util is not None else ""
    if tvl is None or tvl < MIN_TVL:
        return "high", "Small pool: little room to withdraw and thin track record."
    if util is not None and util >= BUSY_UTILIZATION:
        return "medium", f"Nearly all of the pool is lent out{lent}: withdrawals can wait until borrowers repay."
    if tvl >= LOW_RISK_TVL and (asset in MAJOR_STABLES or asset == "SOL"):
        return "low", f"Large pool{lent}; the risk is the lending contract itself. Withdraw any time."
    return "medium", f"Mid-sized pool{lent}; the risk is the lending contract and the token itself."


def _option(protocol: str, asset: str, base: float, reward: float, tvl: float | None, util: float | None,
            url: str | None) -> YieldOption:
    risk, note = _risk(tvl, util, asset)
    planning = base + reward / 2.0 - HAIRCUT[risk]
    return YieldOption(protocol=protocol, asset=asset, apy=round(base + reward, 5), base_apy=round(base, 5),
                       reward_apy=round(reward, 5), planning_apy=round(planning, 5),
                       tvl_usd=round(tvl, 0) if tvl is not None else None,
                       utilization=round(util, 4) if util is not None else None, risk=risk, risk_note=note, url=url)


def _asset(symbol: str) -> str:
    up = symbol.upper()
    return "SOL" if up in ("WSOL", "SOL") else up


def parse_jupiter_lend(rows: Any) -> list[YieldOption]:
    """lite-api.jup.ag/lend/v1/earn/tokens: rates in basis points (331 = 3.31%), totalAssets in base units."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        a = r.get("asset") or {}
        sym = a.get("symbol")
        base, reward = _num(r.get("supplyRate")), _num(r.get("rewardsRate"), 0.0)
        if not sym or base is None or (base + (reward or 0.0)) / 1e4 < MIN_SUPPLY_APY:
            continue
        dec = int(_num(a.get("decimals"), 6) or 6)
        tvl = (_num(r.get("totalAssets"), 0.0) or 0.0) / 10**dec * (_num(a.get("price"), 0.0) or 0.0)
        out.append(_option("jupiter_lend", _asset(sym), base / 1e4, (reward or 0.0) / 1e4, tvl, None,
                           "https://jup.ag/lend/earn"))
    return out


def parse_kamino(rows: Any, market: str = KAMINO_MAIN) -> list[YieldOption]:
    """api.kamino.finance/kamino-market/<market>/reserves/metrics: supplyApy as a share, USD totals."""
    best: dict[str, YieldOption] = {}
    for r in rows if isinstance(rows, list) else []:
        sym, apy = r.get("liquidityToken"), _num(r.get("supplyApy"))
        supply, borrow = _num(r.get("totalSupplyUsd"), 0.0) or 0.0, _num(r.get("totalBorrowUsd"), 0.0) or 0.0
        if not sym or apy is None or apy < MIN_SUPPLY_APY or supply <= 0:
            continue
        opt = _option("kamino", _asset(sym), apy, 0.0, supply, borrow / supply,
                      f"https://app.kamino.finance/lending/reserve/{market}/{r.get('reserve')}")
        if opt.asset not in best or (opt.tvl_usd or 0) > (best[opt.asset].tvl_usd or 0):
            best[opt.asset] = opt  # several reserves of one token: the main (largest) one
    return list(best.values())


def staking_option(apy: float) -> YieldOption:
    return YieldOption(protocol="liquid_staking", asset="SOL", apy=round(apy, 5), base_apy=round(apy, 5),
                       planning_apy=round(apy, 5), risk="low",
                       risk_note="Liquid staking (SOL -> JupSOL in one swap): validator and contract risk; swap back "
                                 "any time.", url=STAKING_URL)


def benchmark(options: list[YieldOption]) -> tuple[float, str]:
    """What a dollar earns parked in USDC: the best low-risk USDC option (base + half the rewards)."""
    usdc = [o for o in options if o.asset == "USDC" and o.risk == "low"]
    if not usdc:
        return BENCHMARK_FALLBACK, "USDC lending (typical rate; live rates unavailable)"
    o = max(usdc, key=lambda o: o.planning_apy)
    name = "Kamino" if o.protocol == "kamino" else "Jupiter Lend"
    return o.planning_apy, f"USDC on {name}"


def _switch(o: YieldOption, frm: str) -> YieldOption:
    return o.model_copy(update={
        "risk": "medium" if o.risk == "low" else o.risk,
        "planning_apy": round(o.planning_apy - (HAIRCUT["medium"] if o.risk == "low" else 0.0), 5),
        "risk_note": f"Needs a swap from {frm} to {o.asset} first, a different stablecoin with its own backing. "
                     + o.risk_note})


def idle_yield_ideas(portfolio: Portfolio, options: list[YieldOption], staking_apy: float | None) -> list[IdleYieldIdea]:
    """Best risk-labelled option per idle holding: stablecoins, cash and native SOL in a Solana wallet."""
    accounts = {a.id: a for a in portfolio.accounts}
    usable = [o for o in options if o.risk != "high"]
    by_asset: dict[str, list[YieldOption]] = {}
    for o in usable:
        by_asset.setdefault(o.asset, []).append(o)
    out: list[IdleYieldIdea] = []
    for h in portfolio.holdings:
        acc = accounts.get(h.account_id)
        up = _asset(h.symbol)
        needs_move = False
        value = h.value_usd
        if h.asset_class == "crypto" and up == "SOL":
            if acc is None or acc.provider != "solana":
                continue
            value = max(h.quantity - SOL_RESERVE, 0.0) * h.price_usd
            same = list(by_asset.get("SOL", []))
            if staking_apy:
                same.append(staking_option(staking_apy))
            alts: list[YieldOption] = []
        elif h.asset_class == "stablecoin" and up in USD_STABLES | {"EURC"}:
            same = list(by_asset.get(up, []))
            alts = [] if up == "EURC" else [_switch(o, h.symbol) for s in USD_STABLES - {up}
                                             for o in by_asset.get(s, [])]
        elif h.asset_class == "cash" and up in ("USD", "CASH", "USD CASH"):
            same, alts, needs_move = list(by_asset.get("USDC", [])), [], True
        else:
            continue
        if value < IDLE_MIN_USD or not (same or alts):
            continue
        same.sort(key=lambda o: o.planning_apy, reverse=True)
        best = same[0] if same else None
        alts = sorted((o for o in alts if best is None or o.planning_apy >= best.planning_apy + SWITCH_MIN_GAIN),
                      key=lambda o: o.planning_apy, reverse=True)[:2]
        if best is None:
            best, alts = alts[0], alts[1:]
        if best is None or best.planning_apy <= 0:
            continue
        yearly = value * best.planning_apy
        where = {"kamino": "lent on Kamino", "jupiter_lend": "lent on Jupiter Lend",
                 "liquid_staking": "staked as JupSOL"}[best.protocol]
        if needs_move:
            line = (f"One option: as USDC {where}, this cash could earn about {_usd(yearly)}/yr "
                    f"({_pct(best.planning_apy)}); your broker may already pay interest on it, so compare first")
        else:
            line = f"One option: your idle {h.symbol} could earn about {_usd(yearly)}/yr {where} ({_pct(best.planning_apy)})"
        out.append(IdleYieldIdea(holding_id=h.id, symbol=h.symbol, value_usd=round(value, 2), best=best,
                                 alternatives=same[1:3] + alts, yearly_usd=round(yearly, 2), needs_move=needs_move,
                                 line=line))
    out.sort(key=lambda i: -i.yearly_usd)
    return out


# =============================================================================================== near-certain
def fair_yes(m: Market, days: float | None) -> float:
    """The model's chance of YES: the fitted calibration of the mid without the [bid, ask] clamp, else prob_adj."""
    q = quant.calibrate(m.prob_yes, normalize_category(m.category), days)
    return float(q if q is not None else (m.prob_adj if m.prob_adj is not None else m.prob_yes))


def _ask(m: Market, side: str) -> float:
    """Same as the For-you boost's price: the side's mid plus half the quoted spread (1c spread when unknown)."""
    p = m.prob_yes if side == "yes" else 1.0 - m.prob_yes
    return float(min(max(p + half_spread_of(m), 0.01), 0.99))


def near_certain_ideas(markets: Iterable[Market], benchmark_apy: float, gamma: float, wealth: float,
                       now: datetime | None = None) -> list[NearCertainIdea]:
    now = now or datetime.now(UTC)
    kelly, cap_share = quant.kelly_scale(gamma)
    best: dict[str, NearCertainIdea] = {}
    for m in markets:
        days = days_until(m.end_date, now)
        if days is None or not NC_MIN_DAYS <= days <= NC_MAX_DAYS or (m.liquidity_usd or 0) < NC_MIN_LIQUIDITY:
            continue
        q_yes = fair_yes(m, days)
        conf = min(max(float(m.confidence or 0.0), 0.0), 1.0)
        for side in ("yes", "no"):
            ask = _ask(m, side)
            if not NC_ASK[0] <= ask <= NC_ASK[1]:
                continue
            fair = q_yes if side == "yes" else 1.0 - q_yes
            fair = min(ask + conf * (fair - ask), 1.0 - TAIL_FLOOR)
            shares = (1.0 - EXEC_COST) / ask
            exp_ret = fair * shares - 1.0
            eff_days = days + SETTLE_DAYS
            exp_apy = exp_ret * DAYS_PER_YEAR / eff_days
            if exp_ret <= 0 or exp_apy < benchmark_apy + MIN_EXCESS_APY:
                continue
            f = exp_ret / (shares - 1.0) * kelly
            stake = min(wealth * f, wealth * cap_share, NC_DEPTH_SHARE * m.liquidity_usd, NC_MAX_USD)
            if stake < NC_MIN_USD:
                continue
            stake = float(max(NC_MIN_USD, math.floor(stake / 5.0) * 5.0))
            mid = m.prob_yes if side == "yes" else 1.0 - m.prob_yes
            other = "No" if side == "yes" else "Yes"
            right = shares - 1.0
            idea = NearCertainIdea(
                market_id=m.id, question=m.question, venue=m.venue, image=m.image, category=m.category,
                end_date=m.end_date, side=side, ask=round(ask, 4), market_chance=round(mid, 4),
                fair_chance=round(fair, 4), days=round(eff_days, 1), return_if_right=round(right, 5),
                expected_return=round(exp_ret, 5), expected_apy=round(exp_apy, 4), benchmark_apy=round(benchmark_apy, 4),
                stake_usd=stake, worst_case_usd=-stake,
                on_solana=bool(m.solana and m.solana.tradable) or m.venue == "world",
                line=(f"One option: {side.upper()} at {ask * 100:.1f}¢ pays {_pct(right)} in about {eff_days:.0f} days "
                      f"if it resolves as expected: about {_pct(exp_apy, 0)}/yr expected, vs {_pct(benchmark_apy)} in "
                      f"USDC"),
                tail_note=(f"If it resolves {other}, the whole {_usd(stake)} is lost. The market prices that at "
                           f"{_pct(1 - mid)}; our calibrated read is {_pct(1 - fair)}, including the chance of a "
                           f"disputed or delayed resolution."),
            )
            key = m.event_id or m.id
            if key not in best or idea.expected_apy > best[key].expected_apy:
                best[key] = idea
    ranked = sorted(best.values(), key=lambda i: (i.on_solana, (i.expected_apy - i.benchmark_apy) * math.sqrt(i.stake_usd)),
                    reverse=True)  # signable from a Solana wallet first
    return ranked[:NC_MAX]


# =============================================================================================== assemble
def headline(carry: list[CarryIdea], idle: list[IdleYieldIdea], near: list[NearCertainIdea]) -> str:
    total = sum(c.yearly_usd for c in carry) + sum(i.yearly_usd for i in idle)
    if total >= 1:
        return f"Idle money and funding carry could add about {_usd(total)}/yr (risks on each card)"
    if near:
        return "No idle money to put to work; a few near-certain markets pay more than USDC"
    return "Nothing worth moving today"


def build_yield_ideas(portfolio: Portfolio, *, lending: list[YieldOption], staking_apy: float | None,
                      perp_markets: dict[str, PerpMarket], funding: dict[str, FundingStats],
                      open_interest_usd: dict[str, float] | None = None, markets: Iterable[Market] = (),
                      now: datetime | None = None, sources: dict[str, bool] | None = None) -> YieldIdeas:
    wealth = float(portfolio.total_value_usd or sum(h.value_usd for h in portfolio.holdings))
    gamma = quant.risk_gamma(wealth)
    bench, label = benchmark(lending)
    carry = carry_ideas(portfolio, perp_markets, funding, gamma, bench, open_interest_usd, staking_apy or 0.0)
    idle = idle_yield_ideas(portfolio, lending, staking_apy)
    near = near_certain_ideas(markets, bench, gamma, wealth, now) if wealth > 0 else []
    return YieldIdeas(style=quant.risk_style(gamma), gamma=gamma, benchmark_apy=round(bench, 5),
                      benchmark_label=label, carry=carry, idle=idle, near_certain=near,
                      headline=headline(carry, idle, near), sources=sources or {})


# =============================================================================================== live fetch
async def _get_json(url: str, name: str = "yield", timeout: float = 10.0) -> Any:
    r = await get_client(name, follow_redirects=False).get(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


async def lending_options() -> tuple[list[YieldOption], dict[str, bool]]:
    """Live Jupiter Lend + Kamino main-market supply rates (cached 15 min each; a feed that fails is skipped)."""
    async def jup() -> list[dict] | None:
        try:
            return [o.model_dump() for o in parse_jupiter_lend(await _get_json(JUP_LEND_URL))] or None
        except Exception:
            log.info("yield: jupiter lend unavailable", exc_info=True)
            return None

    async def kamino() -> list[dict] | None:
        try:
            return [o.model_dump() for o in parse_kamino(await _get_json(KAMINO_URL))] or None
        except Exception:
            log.info("yield: kamino unavailable", exc_info=True)
            return None

    j, k = await asyncio.gather(cached("yield:jup-lend:v1", RATES_TTL, jup), cached("yield:kamino:v1", RATES_TTL, kamino))
    opts = [YieldOption.model_validate(o) for o in (j or []) + (k or [])]
    return opts, {"jupiter_lend": bool(j), "kamino": bool(k)}


async def funding_history(client: PhoenixClient, symbol: str, retries: int = 3) -> list[dict] | None:
    """Raw hourly points of /v1/funding/overview/<symbol>. Phoenix allows ~8 quick calls, then answers 429 with a
    Retry-After (2 s): wait it out a few times instead of dropping the market."""
    from app.services.venues.phoenix import PHX_BASE

    for attempt in range(retries + 1):
        try:
            r = await client.http.get(f"{PHX_BASE}/v1/funding/overview/{symbol}", timeout=client.timeout)
        except Exception:  # noqa: BLE001
            return None
        if r.status_code == 429 and attempt < retries:
            wait = _num(r.headers.get("retry-after"), 2.0) or 2.0
            await asyncio.sleep(min(max(wait, 0.5), 5.0))
            continue
        if r.status_code >= 300:
            return None
        try:
            return (r.json() or {}).get("points") or []
        except ValueError:
            return None
    return None


async def funding_for(client: PhoenixClient, symbol: str) -> FundingStats | None:
    async def fetch() -> dict | None:
        points = await funding_history(client, symbol)
        s = funding_stats(symbol, points) if points else None
        return s.model_dump() if s else None

    res = await (cached(f"yield:phx:funding:v2:{symbol}", FUNDING_TTL, fetch) if client.cache else fetch())
    return FundingStats.model_validate(res) if res else None


async def funding_many(client: PhoenixClient, symbols: Iterable[str], limit: int = 6) -> dict[str, FundingStats]:
    """Funding stats for several perps, a few requests at a time (Phoenix rate-limits bursts)."""
    sem = asyncio.Semaphore(limit)

    async def one(s: str) -> FundingStats | None:
        async with sem:
            return await funding_for(client, s)

    syms = list(symbols)
    res = await asyncio.gather(*(one(s) for s in syms))
    return {s: f for s, f in zip(syms, res) if f is not None}


async def near_certain_pool(index: Any, now: datetime | None = None) -> list[Market]:
    """Live markets ending within NC_MAX_DAYS, soonest first (explore's 'ending' sort, paged)."""
    now = now or datetime.now(UTC)
    if not hasattr(index, "explore"):
        from app.services.market_quality import is_live

        return [m for m in await index.all_markets() if is_live(m, now)
                and (days_until(m.end_date, now) or NC_MAX_DAYS + 1) <= NC_MAX_DAYS]
    out: list[Market] = []
    for page in range(NC_POOL_PAGES):
        rows, total = await index.explore(sort="ending", limit=100, offset=page * 100)
        out.extend(rows)
        last = days_until(rows[-1].end_date, now) if rows else None
        if not rows or (page + 1) * 100 >= total or (last is not None and last > NC_MAX_DAYS):
            break
    return out


class YieldIdeasService:
    """Live yield ideas for a session's portfolio. Every feed is optional: a missing one drops its ideas only."""

    TTL = 300

    def __init__(self, container: Any, phoenix: PhoenixClient | None = None) -> None:
        self.c = container
        self.phoenix = phoenix or PhoenixClient()

    async def ideas(self, session: str) -> YieldIdeas:
        portfolio: Portfolio = await self.c.portfolio.get_portfolio(session)
        tag = hashlib.sha1(repr(sorted((h.id, round(h.value_usd, 0)) for h in portfolio.holdings)).encode()).hexdigest()

        async def compute() -> dict:
            return (await self.for_portfolio(portfolio)).model_dump(mode="json")

        return YieldIdeas.model_validate(await cached(f"yield:ideas:v1:{tag[:16]}", self.TTL, compute))

    async def staking_apy(self) -> float | None:
        try:
            from app.services.profile import ForYouService

            return await ForYouService(self.c).staking_apy()
        except Exception:
            log.info("yield: staking apy unavailable", exc_info=True)
            return None

    async def _carry_inputs(self, portfolio: Portfolio) -> tuple[dict, dict, dict]:
        try:
            markets = await self.phoenix.markets()
        except Exception:  # noqa: BLE001
            return {}, {}, {}
        wanted = sorted({s for h in portfolio.holdings if (s := perp_symbol_for(h, markets))})
        if not wanted:
            return markets, {}, {}
        stats_rows, funding = await asyncio.gather(self.phoenix.stats(), funding_many(self.phoenix, wanted))
        oi = {}
        for s in wanted:
            row = stats_rows.get(s) or {}
            o, mark = _num(row.get("open_interest"), 0.0) or 0.0, _num(row.get("mark_price"), 0.0) or 0.0
            if o > 0 and mark > 0:
                oi[s] = o * mark
        return markets, funding, oi

    async def _pool(self) -> list[Market]:
        idx = getattr(self.c, "market_index", None)
        if idx is None:
            return []
        try:
            return await near_certain_pool(idx)
        except Exception:
            log.info("yield: market pool unavailable", exc_info=True)
            return []

    async def for_portfolio(self, portfolio: Portfolio) -> YieldIdeas:
        (lending, sources), staking, (perps, funding, oi), pool = await asyncio.gather(
            lending_options(), self.staking_apy(), self._carry_inputs(portfolio), self._pool())
        sources = {**sources, "phoenix": bool(perps), "staking": staking is not None, "markets": bool(pool)}
        return build_yield_ideas(portfolio, lending=lending, staking_apy=staking, perp_markets=perps, funding=funding,
                                 open_interest_usd=oi, markets=pool, sources=sources)
