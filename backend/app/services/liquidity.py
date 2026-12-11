"""Exit liquidity: can you actually get out of what you hold on Solana, and at what cost? (CoinGecko on-chain data)

For each Solana-held position (xStocks, SOL, SPL tokens) CoinGecko's on-chain API gives the token's pools, their
reserves and 24h volume. From them:

    exit cost       Jupiter's live quote for selling the whole position into USDC, as impact vs a ~$100 sale's price
                    (so a gap between price sources is not counted), else
                    an estimate from CoinGecko's exit pools: selling X into depth L (reserves of the pools pairing the
                    token with USDC/USDT/SOL, routed across them) with a constant-product model, shortfall vs spot =
                    X / (L/2 + X). Concentrated-liquidity pools are deeper near the price, so the estimate is
                    conservative.
    days to exit    X / (10% of the token's 24h volume): how long an orderly exit takes without being the market.
    premium         xStocks only: the on-chain price vs the underlying share's last price (Yahoo). Big gaps mean the
                    token is not tracking its share, which changes what a protection sized on the share covers.

The same depth caps automatic trims (services/trim.py: max_sale_for_impact), so Sidereon never proposes a sale that
would move the market more than MAX_AUTO_IMPACT.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.providers.prices.catalog import KNOWN_MINTS
from app.providers.prices.coingecko import ATTRIBUTION, ATTRIBUTION_URL, TokenDepth, get_coingecko
from app.providers.prices.xstocks import XSTOCKS

log = logging.getLogger(__name__)

PARTICIPATION = 0.10  # share of a day's volume an orderly exit may take
MAX_AUTO_IMPACT = 0.01  # automatic trims stay under 1% estimated price impact
PREMIUM_ALERT = 0.02  # an xStock 2% off its share is flagged
SKIP_CLASSES = {"cash", "stablecoin", "prediction"}
SOLANA_PROVIDERS = {"solana"}
_SYMBOL_MINTS = {sym: mint for mint, sym in KNOWN_MINTS.items()}

Level = Literal["deep", "ok", "thin", "illiquid", "unknown"]


def exit_cost_pct(value_usd: float, liquidity_usd: float) -> float:
    """Average shortfall vs spot when selling `value_usd` into pools holding `liquidity_usd` (both sides)."""
    if value_usd <= 0:
        return 0.0
    if liquidity_usd <= 0:
        return 1.0
    return value_usd / (liquidity_usd / 2.0 + value_usd)


def max_sale_for_impact(liquidity_usd: float, impact: float = MAX_AUTO_IMPACT) -> float:
    """Largest sale (USD) whose estimated shortfall stays at or under `impact` (inverse of exit_cost_pct)."""
    if liquidity_usd <= 0 or impact <= 0:
        return 0.0
    impact = min(impact, 0.99)
    return impact / (1.0 - impact) * liquidity_usd / 2.0


def days_to_exit(value_usd: float, volume_24h_usd: float, participation: float = PARTICIPATION) -> float | None:
    if volume_24h_usd <= 0:
        return None
    return value_usd / (participation * volume_24h_usd)


def level_of(cost: float | None) -> Level:
    if cost is None:
        return "unknown"
    if cost < 0.005:
        return "deep"
    if cost < 0.02:
        return "ok"
    if cost < 0.10:
        return "thin"
    return "illiquid"


def solana_mint(symbol: str, price_key: str | None) -> str | None:
    if price_key and price_key.startswith("jup:"):
        return price_key[4:]
    return _SYMBOL_MINTS.get(symbol.upper().removesuffix("-STAKED"))


class PoolRow(BaseModel):
    name: str
    dex: str
    liquidity_usd: float
    volume_24h_usd: float
    url: str


class LiquidityRow(BaseModel):
    holding_id: str
    symbol: str
    name: str
    mint: str
    value_usd: float
    price_usd: float | None = None  # CoinGecko on-chain price
    liquidity_usd: float | None = None
    volume_24h_usd: float | None = None
    exit_cost_pct: float | None = None
    exit_cost_usd: float | None = None
    days_to_exit: float | None = None
    max_clean_sale_usd: float | None = None  # largest sale under MAX_AUTO_IMPACT
    exit_cost_source: Literal["jupiter", "coingecko"] | None = None
    level: Level = "unknown"
    reference_symbol: str | None = None  # xStocks: the underlying share
    reference_price_usd: float | None = None
    premium_pct: float | None = None  # on-chain price / reference - 1
    pools: list[PoolRow] = []
    note: str
    coingecko_url: str | None = None


class LiquidityResponse(BaseModel):
    available: bool  # False without a CoinGecko key (on-chain data needs one)
    rows: list[LiquidityRow]
    solana_value_usd: float
    exit_cost_usd: float  # selling every Solana position at once, at the estimates above
    thin_count: int
    headline: str
    method: str
    source: str = ATTRIBUTION
    source_url: str = ATTRIBUTION_URL
    updated_at: datetime


def _money(x: float) -> str:
    if abs(x) >= 1e6:
        return f"${x / 1e6:,.1f}M"
    if abs(x) >= 10_000:
        return f"${x / 1e3:,.0f}k"
    return f"${x:,.0f}" if abs(x) >= 10 else f"${x:,.2f}"


def _unit_price(quote: dict | None) -> float | None:
    try:
        a_in, a_out = int(quote["inAmount"]), int(quote["outAmount"])  # type: ignore[index]
    except (KeyError, TypeError, ValueError):
        return None
    return a_out / a_in if a_in > 0 and a_out > 0 else None


def quoted_cost(value_usd: float, quote: dict | None, ref: dict | None = None) -> float | None:
    """Price impact of selling the whole position on Jupiter: how much worse its per-unit price is than a small
    reference sale's (`ref`), so a gap between price sources is never counted as impact. Without a reference,
    Jupiter's own priceImpactPct (often 0 on routes through prop AMMs). None without a usable quote."""
    if not quote or value_usd <= 0:
        return None
    full, small = _unit_price(quote), _unit_price(ref)
    if full is not None and small is not None:
        return min(max(1.0 - full / small, 0.0), 1.0)
    try:
        return min(max(float(quote["priceImpactPct"]), 0.0), 1.0)
    except (KeyError, TypeError, ValueError):
        return None


def row_for(h: Any, mint: str, depth: TokenDepth | None, ref_symbol: str | None, ref_price: float | None,
            quote: dict | None = None, ref: dict | None = None) -> LiquidityRow:
    """One holding's exit-liquidity read from its CoinGecko depth and an optional Jupiter quote (pure: no I/O)."""
    value = float(h.value_usd)
    base = dict(holding_id=h.id, symbol=h.symbol, name=h.name, mint=mint, value_usd=round(value, 2),
                reference_symbol=ref_symbol, reference_price_usd=ref_price)
    if depth is None:
        return LiquidityRow(**base, note="CoinGecko has no on-chain market for this token right now.")
    live = quoted_cost(value, quote, ref)
    cost = live if live is not None else exit_cost_pct(value, depth.liquidity_usd)
    how = "Jupiter quote" if live is not None else "estimate from CoinGecko pools"
    days = days_to_exit(value, depth.volume_24h_usd)
    premium = None
    if ref_price and depth.price_usd:
        premium = depth.price_usd / ref_price - 1.0
    lvl = level_of(cost)
    where = f"{_money(depth.liquidity_usd)} of pool liquidity, {_money(depth.volume_24h_usd)} traded in 24h"
    if lvl in ("deep", "ok"):
        moved = "under 0.1%" if cost < 0.001 else f"about {cost:.1%}"
        note = f"Selling all {_money(value)} now costs {moved} ({how}). {where}."
    else:
        note = (f"Selling all {_money(value)} at once would cost about {cost:.0%} ({how}; {where}). "
                + (f"An orderly exit at 10% of daily volume takes about {days:,.1f} days." if days is not None else
                   "There is almost no trading volume."))
    if premium is not None and ref_symbol:
        side = "above" if premium > 0 else "below"
        note += f" Trades {abs(premium):.1%} {side} {ref_symbol}'s last price."
        if abs(premium) >= PREMIUM_ALERT:
            note += " Protection sized on the share covers this token only up to that gap."
    return LiquidityRow(
        **base,
        price_usd=depth.price_usd,
        liquidity_usd=round(depth.liquidity_usd, 2),
        volume_24h_usd=round(depth.volume_24h_usd, 2),
        exit_cost_pct=round(cost, 6),
        exit_cost_usd=round(cost * value, 2),
        exit_cost_source="jupiter" if live is not None else "coingecko",
        days_to_exit=round(days, 2) if days is not None else None,
        max_clean_sale_usd=round(max_sale_for_impact(depth.liquidity_usd), 2),
        level=lvl,
        premium_pct=round(premium, 6) if premium is not None else None,
        pools=[PoolRow(name=p.name, dex=p.dex, liquidity_usd=round(p.reserve_usd, 2),
                       volume_24h_usd=round(p.volume_24h_usd, 2), url=p.url) for p in depth.pools[:3]],
        note=note,
        coingecko_url=f"https://www.coingecko.com/en/coins/{depth.coin_id}" if depth.coin_id else None,
    )


QUOTE_CONCURRENCY = 2  # Jupiter's keyless quote API is ~1 rps
QUOTE_TIMEOUT_S = 10.0
REF_SALE_USD = 100.0  # the small sale whose price is the no-impact reference


class LiquidityService:
    def __init__(self, container: Any, quoter: Any = None) -> None:
        """`quoter(mint, qty) -> Jupiter quote | None` (default: the trim service's cached swap quote)."""
        self.c = container
        self._quoter = quoter

    async def _quotes(self, targets: list[tuple[Any, str]]) -> dict[str, tuple[dict | None, dict | None]]:
        """holding id -> (Jupiter quote selling all of it, quote selling ~REF_SALE_USD of it)."""
        quoter = self._quoter
        if quoter is None:
            from app.services.trim import TrimService

            quoter = TrimService(self.c).swap_quote
        sem = asyncio.Semaphore(QUOTE_CONCURRENCY)

        async def one(mint: str, qty: float) -> dict | None:
            async with sem:
                try:
                    return await asyncio.wait_for(quoter(mint, qty), QUOTE_TIMEOUT_S)
                except Exception:  # noqa: BLE001 - the CoinGecko estimate stands in
                    log.info("exit quote for %s unavailable", mint, exc_info=True)
                    return None

        async def pair(h: Any, mint: str) -> tuple[dict | None, dict | None]:
            qty = float(h.quantity)
            full = await one(mint, qty)
            if full is None or h.value_usd <= 2 * REF_SALE_USD:
                return full, None
            return full, await one(mint, qty * REF_SALE_USD / h.value_usd)

        res = await asyncio.gather(*(pair(h, m) for h, m in targets))
        return {h.id: q for (h, _), q in zip(targets, res)}

    async def targets(self, session: str) -> list[tuple[Any, str]]:
        """(holding, mint) for every position held in a Solana wallet account."""
        portfolio = await self.c.portfolio.get_portfolio(session)
        keys = await self.c.portfolio.price_keys(session)
        providers = {a.id: a.provider for a in portfolio.accounts}
        out = []
        for h in portfolio.holdings:
            if h.asset_class in SKIP_CLASSES or h.value_usd <= 0:
                continue
            if providers.get(h.account_id) not in SOLANA_PROVIDERS:
                continue
            mint = solana_mint(h.symbol, keys.get(h.id))
            if mint:
                out.append((h, mint))
        return out

    async def _references(self, mints: list[str]) -> dict[str, tuple[str, float | None]]:
        """xStock mint -> (underlying ticker, its price)."""
        und = {m: XSTOCKS[m][1] for m in mints if m in XSTOCKS}
        if not und:
            return {}
        prices = getattr(self.c.portfolio, "prices", None)
        quotes = {}
        if prices is not None:
            try:
                quotes = await prices.quotes([f"yahoo:{t}" for t in set(und.values())])
            except Exception:  # noqa: BLE001
                log.info("xStock reference prices unavailable", exc_info=True)
        return {m: (t, (q.price_usd if (q := quotes.get(f"yahoo:{t}")) else None)) for m, t in und.items()}

    async def for_session(self, session: str) -> LiquidityResponse:
        api = get_coingecko()
        targets = await self.targets(session)
        mints = [m for _, m in targets]
        depths, refs, quotes = await asyncio.gather(api.depths(mints), self._references(mints),
                                                    self._quotes(targets))
        rows = []
        for h, mint in targets:
            ref_sym, ref_price = refs.get(mint, (None, None))
            full, small = quotes.get(h.id, (None, None))
            rows.append(row_for(h, mint, depths.get(mint), ref_sym, ref_price, full, small))
        rows.sort(key=lambda r: -(r.exit_cost_usd or 0.0) - r.value_usd * 1e-9)
        total = sum(r.value_usd for r in rows)
        exit_usd = sum(r.exit_cost_usd or 0.0 for r in rows)
        thin = [r for r in rows if r.level in ("thin", "illiquid")]
        if not api.keyed:
            headline = "Exit liquidity needs CoinGecko's on-chain data (set COINGECKO_API_KEY)."
        elif not rows:
            headline = "Nothing held in a Solana wallet to check."
        elif thin:
            worst = thin[0]
            headline = (f"{worst.symbol} is thin: selling all of it would cost about {worst.exit_cost_pct:.0%}"
                        + (f", and {len(thin) - 1} more position{'s' if len(thin) > 2 else ''} too." if len(thin) > 1
                           else "."))
        else:
            cost = "under $1" if exit_usd < 1 else f"about {_money(exit_usd)}"
            headline = (f"You can exit all {_money(total)} on Solana for {cost} in price impact "
                        f"({exit_usd / total:.2%}).") if total else "Nothing to exit."
        return LiquidityResponse(
            available=api.keyed,
            rows=rows,
            solana_value_usd=round(total, 2),
            exit_cost_usd=round(exit_usd, 2),
            thin_count=len(thin),
            headline=headline,
            method=("Cost of selling each whole position into USDC now: Jupiter's live quote, else a constant-product "
                    "estimate on the reserves of the CoinGecko pools pairing it with USDC/USDT/SOL. Orderly exit at "
                    "10% of those pools' 24h volume. xStocks vs their share's last price. Pool data by CoinGecko API."),
            updated_at=datetime.now(UTC),
        )
