"""For you (GET /api/foryou): what Sidereon leads with for THIS portfolio, with no settings.

A $1k crypto starter, a $100k stock portfolio and a Polymarket trader need different things:

    profile  size tier, mix (>= 60% of value in one bucket, else mixed), risk style from quant.risk_gamma(W)
             (growth < 2.75 <= balanced < 4.25 <= protect) and the order the app leads with (focus)
    upside   events whose good side lifts the holdings: gain = the better of impact_yes / impact_no (vs today's
             expected value), ranked by gain x sqrt(chance). Growth and balanced portfolios also get a boost: the
             outcome token of that good side, stake = clamp(cap x W, $5, $250) with cap = 8% / gamma. It is an
             upside bet at about the market's own price (expected cost = stake - calibrated chance x payout, shown),
             never protection and never advice.
    book     one row per prediction position: payout if right, market vs calibrated chance, hold / even / sell
             (calibrated chance above the price by > 2 points / below the bid by > 2 points / in between)
    idle     native SOL in a connected Solana wallet that earns nothing: liquid staking via one Jupiter swap
             SOL -> JupSOL (POST /api/foryou/stake builds it unsigned)
"""
from __future__ import annotations

import hashlib
import logging
import math
from datetime import UTC, datetime
from typing import Any

from app.core.cache import cached
from app.core.http import get_client
from app.domain.models import (
    BookPosition,
    Boost,
    ForYou,
    HedgeTx,
    Holding,
    IdleMoney,
    Market,
    MixShares,
    Portfolio,
    PortfolioProfile,
    PredictionBook,
    SimulationRequest,
    StakeRequest,
    UpsideIdea,
)
from app.providers.markets.base import days_until
from app.services import quant
from app.services.actions import action_path
from app.services.impact import half_spread_of
from app.services.plan import k_usd, short_event

log = logging.getLogger(__name__)

TTL = 300
TIERS = ((5_000.0, "starter"), (50_000.0, "growing"), (500_000.0, "established"))
BUCKET = {"equity": "stocks", "etf": "stocks", "crypto": "crypto", "stablecoin": "cash", "cash": "cash",
          "prediction": "predictions", "other": "other"}
MIX_SHARE = 0.6
FOCUS_BY_STYLE = {
    "growth": ("upside", "idle", "book", "protect"),
    "balanced": ("protect", "upside", "book", "idle"),
    "protect": ("protect", "book", "idle", "upside"),
}
MIX_WORDS = {"stocks": "mostly stocks", "crypto": "mostly crypto", "predictions": "prediction markets",
             "cash": "mostly cash", "mixed": "mixed"}

MAX_UPSIDE = 4
UPSIDE_MIN_USD = 5.0
UPSIDE_MIN_SHARE = 0.003  # a good outcome must lift the portfolio by 0.3% to be worth a card
UPSIDE_MIN_PROB = 0.05
MECHANICAL_WEIGHT = 0.8  # the holding's own price ladders rank a little lower than real-world events
BOOST_MIN_USD = 5.0  # Jupiter Prediction minimum order
BOOST_MAX_USD = 250.0
BOOST_MIN_WEALTH = 100.0
BOOST_PRICE = (0.03, 0.67)  # below: a lottery ticket; above: pays under 1.5x, too little to be an upside bet
BOOST_MAX_COST = 0.10  # no boost that loses more than 10% of the stake on average (overpriced long shots)
NO_SIDE_WEIGHT = 0.35  # "the bad thing does not happen" is mostly the flip side of a risk: catalysts rank first

COMMON_FIRST = {"recession", "government", "rate", "interest", "war", "ceasefire", "default", "crash",
                "shutdown", "tariffs", "inflation", "bank", "stock", "market", "crypto", "exchange", "hack"}
EDGE_POINTS = 0.02
SETTLING_DAYS = 7.0

JUPSOL_MINT = "jupSoLaHXQiZZTSfEWMTRRgpnyFm8f6sZdosWBjx93v"
WSOL_MINT = "So11111111111111111111111111111111111111112"
SWAP_BASE = "https://lite-api.jup.ag/swap/v1"
SOL_RESERVE = 0.05  # native SOL left for fees
IDLE_MIN_USD = 10.0
STAKED_SHARE = 0.65  # share of SOL supply staked (validator inflation / staked share = staking yield)
APY_FALLBACK = 0.068
APY_RANGE = (0.03, 0.12)


# ----------------------------------------------------------------------------------------------- helpers
def _usd(x: float) -> str:
    return f"${x:,.0f}" if abs(x) >= 10 else f"${x:,.2f}"


def size_tier(total: float) -> str:
    return next((name for cap, name in TIERS if total < cap), "large")


def mix_shares(holdings: list[Holding]) -> tuple[MixShares, float]:
    """Shares of positive value per bucket, and the total they are shares of."""
    sums = {k: 0.0 for k in ("stocks", "crypto", "predictions", "cash", "other")}
    for h in holdings:
        if h.value_usd > 0:
            sums[BUCKET.get(h.asset_class, "other")] += h.value_usd
    total = sum(sums.values())
    if total <= 0:
        return MixShares(), 0.0
    return MixShares(**{k: round(v / total, 4) for k, v in sums.items()}), total


def mix_of(shares: MixShares) -> str:
    for key in ("stocks", "crypto", "predictions", "cash"):
        if getattr(shares, key) >= MIX_SHARE:
            return key
    return "mixed"


def why_line(style: str, mix: str) -> str:
    if mix == "predictions":
        return "Your bets first: payouts, fair odds, what settles soon."
    return {
        "growth": "Small portfolio: upside first, no pricey protection.",
        "balanced": "Protection when it is cheap, upside where it counts.",
        "protect": "Large portfolio: keeping what you have comes first.",
    }[style]


def focus_order(style: str, mix: str, has: dict[str, bool]) -> list[str]:
    order = list(FOCUS_BY_STYLE[style])
    if mix == "predictions":
        order.remove("book")
        order.insert(0, "book")
    return [k for k in order if has.get(k)]


def build_profile(portfolio: Portfolio, has: dict[str, bool] | None = None) -> PortfolioProfile:
    """Pure: the portfolio's profile. `has` = which focus parts have content (all, when unknown)."""
    shares, total = mix_shares(portfolio.holdings)
    gamma = quant.risk_gamma(total)
    style = quant.risk_style(gamma)
    mix = mix_of(shares)
    accounts = {a.id: a for a in portfolio.accounts}
    sol = sum(h.value_usd for h in portfolio.holdings
              if h.value_usd > 0 and getattr(accounts.get(h.account_id), "provider", None) == "solana")
    label = f"{style.capitalize()} · {k_usd(total)} · {MIX_WORDS[mix]}"
    if has is None:
        has = {"upside": True, "protect": True, "book": shares.predictions > 0, "idle": True}
    return PortfolioProfile(
        total_value_usd=round(total, 2), size_tier=size_tier(total), mix=mix, style=style,  # type: ignore[arg-type]
        gamma=gamma, stake_cap_share=round(quant.kelly_scale(gamma)[1], 4), shares=shares,
        on_solana_share=round(sol / total, 4) if total > 0 else 0.0, label=label, why=why_line(style, mix),
        focus=focus_order(style, mix, has),  # type: ignore[arg-type]
    )


def side_ask(m: Market, side: str) -> float:
    p = m.prob_yes if side == "yes" else 1.0 - m.prob_yes
    return float(min(max(p + half_spread_of(m), 0.01), 0.99))


def side_fair(m: Market, side: str) -> float:
    q = m.prob_adj if m.prob_adj is not None else m.prob_yes
    return float(min(max(q if side == "yes" else 1.0 - q, 0.0), 1.0))


def solana_executable(m: Market) -> bool:
    from app.services.hedge import jupiter_market_id

    return bool(m.solana and m.solana.tradable) and jupiter_market_id(m, m.id) is not None


def boost_for(m: Market, side: str, profile: PortfolioProfile, executable: bool) -> Boost | None:
    """A small upside bet on the outcome that lifts the holdings; None for protect-style portfolios, tiny
    portfolios, markets not tradable on Solana and prices outside BOOST_PRICE."""
    w = profile.total_value_usd
    if profile.style == "protect" or w < BOOST_MIN_WEALTH or not executable:
        return None
    price = side_ask(m, side)
    if not BOOST_PRICE[0] <= price <= BOOST_PRICE[1]:
        return None
    stake = min(max(profile.stake_cap_share * w, BOOST_MIN_USD), BOOST_MAX_USD)
    stake = float(max(BOOST_MIN_USD, round(stake / 5.0) * 5.0))  # round to $5: 5, 10, 25 ...
    shares = stake / price
    cost = stake - side_fair(m, side) * shares
    if cost > BOOST_MAX_COST * stake:
        return None
    return Boost(
        side=side,  # type: ignore[arg-type]
        price=round(price, 4), stake_usd=round(stake, 2), shares=round(shares, 2), payout_usd=round(shares, 2),
        multiple=round(1.0 / price, 2), expected_cost_usd=round(max(cost, 0.0), 2),
        executable_on_solana=True,
        action_path=f"{action_path(m.id)}?side={side}&amount={stake:g}",
    )


def outcome_label(question: str, side: str) -> str:
    """The good outcome in <= 30 chars: 'Fed cut in March' (YES) or 'No recession in 2027' (NO)."""
    if side == "yes":
        return short_event(question)
    s = short_event(question, 27)
    first = s.split(" ", 1)[0]
    if first[1:].islower() and first.lower() in COMMON_FIRST:
        s = s[0].lower() + s[1:]
    return f"No {s}"


def upside_ideas(events: list[Any], profile: PortfolioProfile, current: Any = None) -> list[UpsideIdea]:
    """Events (EventModel or EventRisk) whose good side lifts the holdings, best first.
    current(market_id) -> the index's fresh Market (tradability flag), or None."""
    w = profile.total_value_usd
    floor = max(UPSIDE_MIN_USD, UPSIDE_MIN_SHARE * w)
    scored: list[tuple[float, UpsideIdea]] = []
    seen: set[str] = set()
    for ev in events:
        m: Market = ev.market
        key = m.event_id or m.id
        if key in seen:
            continue
        side = "yes" if ev.impact_yes_usd >= ev.impact_no_usd else "no"
        gain = max(ev.impact_yes_usd, ev.impact_no_usd)
        prob = m.prob_yes if side == "yes" else 1.0 - m.prob_yes
        if gain < floor or prob < UPSIDE_MIN_PROB:
            continue
        ups = sorted(((e.impact_yes_usd if side == "yes" else e.impact_no_usd, e) for e in ev.exposures),
                     key=lambda t: -t[0])
        ups = [(g, e) for g, e in ups if g > 0][:3]
        if not ups:
            continue
        seen.add(key)
        fresh = current(m.id) if current else None
        idea = UpsideIdea(
            market_id=m.id, question=m.question, short=outcome_label(m.question, side), image=m.image, venue=m.venue,
            category=m.category, end_date=m.end_date, side=side,  # type: ignore[arg-type]
            prob=round(prob, 4), gain_usd=round(gain, 2), symbols=[e.symbol for _, e in ups],
            logos=[e.logo_url for _, e in ups],
            boost=boost_for(m, side, profile, solana_executable(fresh or m)),
        )
        weight = (MECHANICAL_WEIGHT if getattr(ev, "mechanical", False) else 1.0) * (1.0 if side == "yes" else NO_SIDE_WEIGHT)
        scored.append((gain * math.sqrt(prob) * weight, idea))
    scored.sort(key=lambda t: -t[0])
    return [i for _, i in scored[:MAX_UPSIDE]]


def held_index(h: Holding, m: Market | None) -> int:
    """0 = the market's first outcome (YES), 1 = the second (NO / the other team)."""
    sym = (h.symbol or "").strip().lower()
    if sym in ("no", "n"):
        return 1
    if m is not None and len(m.outcomes) == 2 and sym and m.outcomes[1].name.strip().lower() == sym:
        return 1
    return 0


def book_row(h: Holding, m: Market | None, now: datetime) -> BookPosition:
    idx = held_index(h, m)
    side = "yes" if idx == 0 else "no"
    chance = float(min(max(h.price_usd, 0.0), 1.0))
    fair = side_fair(m, side) if m is not None and m.prob_adj is not None else None
    bid = chance - (half_spread_of(m) if m is not None else 0.01)
    if fair is None:
        read, line = "even", "No fair-odds model for this one"
    elif fair > chance + EDGE_POINTS:
        read, line = "hold", f"Fair odds {fair:.0%} vs {chance:.0%} price"
    elif fair < bid - EDGE_POINTS:
        read, line = "sell", f"Price {chance:.0%} above fair {fair:.0%}"
    else:
        mult = 1.0 / chance if chance > 0 else 0.0
        read, line = "even", (f"Fair price · pays {mult:.1f}x if right" if mult >= 1.05 else "Fair price, nearly certain")
    payout = max(h.quantity, 0.0)
    ends = days_until(m.end_date, now) if m is not None else None
    return BookPosition(
        holding_id=h.id, market_id=h.market_id, question=(m.question if m else h.name), image=(m.image if m else None)
        or h.logo_url, outcome=h.symbol, shares=round(h.quantity, 2), value_usd=round(h.value_usd, 2),
        price=round(chance, 4), payout_usd=round(payout, 2), profit_if_right_usd=round(payout - h.value_usd, 2),
        chance=round(chance, 4), fair_chance=round(fair, 4) if fair is not None else None,
        expected_usd=round((fair if fair is not None else chance) * payout, 2),
        ends_in_days=round(ends, 1) if ends is not None else None, category=m.category if m else None,
        read=read, read_line=line,  # type: ignore[arg-type]
    )


def prediction_book(holdings: list[Holding], markets: dict[str, Market], now: datetime | None = None) -> PredictionBook | None:
    now = now or datetime.now(UTC)
    rows = [book_row(h, markets.get(h.market_id or ""), now) for h in holdings
            if h.asset_class == "prediction" and h.quantity > 0]
    if not rows:
        return None
    rows.sort(key=lambda r: -r.value_usd)
    value = sum(r.value_usd for r in rows)
    payout = sum(r.payout_usd for r in rows)
    soon = [r for r in rows if r.ends_in_days is not None and r.ends_in_days <= SETTLING_DAYS]
    by_cat: dict[str, float] = {}
    for r in rows:
        by_cat[r.category or "other"] = by_cat.get(r.category or "other", 0.0) + r.value_usd
    top = max(by_cat, key=by_cat.get) if by_cat else None
    n = len(rows)
    headline = f"{n} bet{'s' if n != 1 else ''} · pays up to {k_usd(payout)}"
    if soon:
        headline += f" · {len(soon)} settle{'s' if len(soon) == 1 else ''} this week"
    return PredictionBook(
        positions=rows, value_usd=round(value, 2), max_payout_usd=round(payout, 2),
        expected_usd=round(sum(r.expected_usd for r in rows), 2), settling_7d=len(soon),
        settling_7d_usd=round(sum(r.value_usd for r in soon), 2), top_category=top,
        top_category_share=round(by_cat[top] / value, 4) if top and value > 0 else 0.0, headline=headline,
    )


def owners_of(address: str | None) -> list[str]:
    from app.providers.portfolio.solana_wallet import validate_addresses

    if not address:
        return []
    try:
        return validate_addresses(address)
    except Exception:  # noqa: BLE001
        return []


def idle_money(portfolio: Portfolio, apy: float) -> list[IdleMoney]:
    """Native SOL in Solana wallets (not staked SOL, not liquid-staking tokens)."""
    accounts = {a.id: a for a in portfolio.accounts}
    out: list[IdleMoney] = []
    for h in portfolio.holdings:
        acc = accounts.get(h.account_id)
        if h.symbol.upper() != "SOL" or h.asset_class != "crypto" or acc is None or acc.provider != "solana":
            continue
        amount = h.quantity - SOL_RESERVE
        value = amount * h.price_usd
        if amount <= 0 or value < IDLE_MIN_USD:
            continue
        yearly = value * apy
        owners = owners_of(acc.address)
        out.append(IdleMoney(
            holding_id=h.id, symbol="SOL", value_usd=round(value, 2), kind="stake_sol", apy=round(apy, 4),
            yearly_usd=round(yearly, 2), line=f"Idle SOL could earn ~{_usd(yearly)}/yr staked",
            amount=round(amount, 4), output_symbol="JupSOL", wallet=owners[0] if owners else None,
        ))
    return out


def headline(profile: PortfolioProfile, upside: list[UpsideIdea], book: PredictionBook | None,
             good: float | None, bad: float | None) -> str:
    if profile.mix == "predictions" and book is not None:
        return book.headline
    if profile.style == "growth":
        if upside:
            u = upside[0]
            return f"{u.short}: +{k_usd(u.gain_usd)} for you if it happens"
        if good is not None:
            return f"Good case in 90 days: +{k_usd(good)}"
    if profile.style == "protect" and bad is not None:
        return f"Bad case in 90 days: −{k_usd(bad)}"
    if good is not None and bad is not None:
        return f"90 days: +{k_usd(good)} good case, −{k_usd(bad)} bad case"
    return "Nothing urgent for you today"


# ----------------------------------------------------------------------------------------------- service
class ForYouService:
    def __init__(self, container: Any) -> None:
        self.c = container

    async def profile(self, session: str) -> PortfolioProfile:
        return build_profile(await self.c.portfolio.get_portfolio(session))

    async def foryou(self, session: str) -> ForYou:
        a = await self.c.risk.analysis(session, fast=True)
        portfolio: Portfolio = a.portfolio
        tag = hashlib.sha1(repr(sorted((h.id, round(h.quantity, 4)) for h in portfolio.holdings)).encode()).hexdigest()[:12]

        async def compute() -> dict:
            return (await self._compute(session, a)).model_dump(mode="json")

        gamma = quant.risk_gamma(mix_shares(portfolio.holdings)[1])  # the risk key ignores prices; the style does not
        return ForYou.model_validate(await cached(f"foryou:v2:{a.key}:{tag}:{gamma}", TTL, compute))

    async def _compute(self, session: str, a: Any) -> ForYou:
        portfolio: Portfolio = a.portfolio
        base = build_profile(portfolio)
        idx = self.c.market_index
        current = idx.get_cached if hasattr(idx, "get_cached") else None
        upside = upside_ideas(a.events, base, current) if a.holdings else []

        markets: dict[str, Market] = {}
        for h in portfolio.holdings:
            if h.asset_class == "prediction" and h.market_id and h.market_id not in markets:
                m = current(h.market_id) if current else None
                if m is None:
                    try:
                        m = await idx.get(h.market_id)
                    except Exception:  # noqa: BLE001
                        m = None
                if m is not None:
                    markets[h.market_id] = m
        book = prediction_book(portfolio.holdings, markets)
        idle = idle_money(portfolio, await self.staking_apy()) if any(
            h.symbol.upper() == "SOL" for h in portfolio.holdings) else []

        good = bad = None
        risky = [h for h in a.holdings if h.asset_class not in ("cash", "stablecoin", "prediction")]
        if risky:
            try:
                sim = await self.c.risk.simulate(session, SimulationRequest(horizon_days=90), fast=True)
                good = round(max(sim.percentiles["p90"] - sim.start_value_usd, 0.0), 2)
                bad = round(max(sim.start_value_usd - sim.percentiles["p5"], 0.0), 2)
            except Exception:
                log.info("foryou: no simulation", exc_info=True)
        has = {"upside": bool(upside), "protect": bool(risky), "book": book is not None, "idle": bool(idle)}
        profile = build_profile(portfolio, has)
        return ForYou(profile=profile, headline=headline(profile, upside, book, good, bad), upside=upside, book=book,
                      idle=idle, good_case_usd=good, bad_case_usd=bad)

    # ------------------------------------------------------------------ staking
    async def _rpc(self, method: str, params: list) -> Any:
        from app.providers.portfolio.solana_wallet import rpc_url

        r = await get_client("solana-rpc", follow_redirects=False).post(
            rpc_url(self.c.settings), timeout=8.0, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        r.raise_for_status()
        return r.json().get("result")

    async def staking_apy(self) -> float:
        """Approximate SOL staking yield: validator inflation / staked share (cached 6 h, fallback 6.8%)."""
        async def fetch() -> float:
            res = await self._rpc("getInflationRate", [])
            v = float(res["validator"]) / STAKED_SHARE
            return min(max(v, APY_RANGE[0]), APY_RANGE[1])

        try:
            return float(await cached("foryou:apy", 6 * 3600, fetch))
        except Exception:
            log.info("foryou: staking yield unavailable", exc_info=True)
            return APY_FALLBACK

    async def stake_tx(self, session: str, req: StakeRequest) -> HedgeTx:
        """Unsigned Jupiter swap SOL -> JupSOL for an idle SOL holding of this session."""
        def no(note: str) -> HedgeTx:
            return HedgeTx(transaction_b64=None, venue="jupiter", note=note)

        portfolio = await self.c.portfolio.get_portfolio(session)
        h = next((x for x in portfolio.holdings if x.id == req.holding_id), None)
        acc = next((x for x in portfolio.accounts if h is not None and x.id == h.account_id), None)
        if h is None or acc is None or h.symbol.upper() != "SOL" or acc.provider != "solana":
            return no("Only native SOL in a connected Solana wallet can be staked here.")
        owners = owners_of(acc.address)
        if not owners:
            return no("This is the demo wallet. Connect your own wallet to stake.")
        if req.wallet not in owners:
            return no(f"Your SOL is in another wallet ({owners[0][:4]}…{owners[0][-4:]}). Connect that wallet to sign.")
        try:
            lamports = int((await self._rpc("getBalance", [req.wallet]) or {}).get("value", 0))
        except Exception as exc:  # noqa: BLE001
            return no(f"Solana RPC unavailable ({type(exc).__name__}).")
        free = lamports / 1e9 - SOL_RESERVE
        amount = min(req.amount if req.amount and req.amount > 0 else h.quantity - SOL_RESERVE, free)
        if amount <= 0:
            return no("This wallet has no SOL to spare after fees.")
        client = get_client("venues", follow_redirects=False)
        try:
            r = await client.get(f"{SWAP_BASE}/quote", timeout=8.0, params={
                "inputMint": WSOL_MINT, "outputMint": JUPSOL_MINT, "amount": str(int(amount * 1e9)),
                "slippageBps": 30})
            q = r.json() if r.status_code < 300 else None
            if not q:
                return no("Jupiter could not quote SOL -> JupSOL right now.")
            body = {"quoteResponse": q, "userPublicKey": req.wallet, "wrapAndUnwrapSol": True,
                    "dynamicComputeUnitLimit": True,
                    "prioritizationFeeLamports": {"priorityLevelWithMaxLamports": {"maxLamports": 200_000,
                                                                                   "priorityLevel": "medium"}}}
            r = await client.post(f"{SWAP_BASE}/swap", json=body, timeout=10.0)
            data = r.json()
        except Exception as exc:  # noqa: BLE001
            return no(f"Jupiter Swap is unreachable ({type(exc).__name__}).")
        tx = data.get("swapTransaction") if isinstance(data, dict) else None
        if r.status_code >= 300 or not tx:
            return no("Jupiter could not build the swap.")
        out = int(q.get("outAmount", 0)) / 1e9
        return HedgeTx(transaction_b64=tx, venue="jupiter",
                       note=f"Unsigned swap: {amount:,.4g} SOL for about {out:,.4g} JupSOL (liquid staking). "
                            f"Sign in your wallet; swap back any time.")
