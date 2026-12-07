"""Demo portfolios: "maya" (~$128k, mixed, the default), "starter" (Sam, ~$1.2k crypto + a few shares), "stocks"
(Lena, ~$100k long-term stocks and ETFs) and "predictions" (Kai, a Polymarket book + USDC). Priced live through the PriceBook when possible; the static prices below are
the offline fallback (real prices, snapshot 2026-12-06) so the demo always renders."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.models import Market
from app.providers.markets.base import days_until
from app.providers.portfolio.base import PositionDraft
from app.providers.prices.markets import market_key, outcome_price, share_change_pct
from app.services.market_quality import is_live

DEMO_USER = "Maya"
PERSONAS = ("maya", "starter", "stocks", "predictions")
PERSONA_NAMES = {"maya": "Maya", "starter": "Sam", "stocks": "Lena", "predictions": "Kai"}


@dataclass
class DemoAccount:
    label: str
    provider: str
    address: str | None
    positions: list[PositionDraft] = field(default_factory=list)


def _p(
    symbol: str,
    qty: float,
    name: str,
    cls: str,
    key: str,
    price: float,
    chg: float | None = None,
    logo: str | None = None,
) -> PositionDraft:
    return PositionDraft(
        symbol=symbol,
        quantity=qty,
        name=name,
        asset_class=cls,
        price_key=key,
        price_usd=price,
        change_24h_pct=chg,
        logo_url=logo,
    )


_CG = "https://assets.coingecko.com/coins/images"


def demo_accounts(markets: list[Market] | None = None, persona: str = "maya") -> list[DemoAccount]:
    """The persona's accounts (unknown persona: Maya). With live markets, Maya and Kai get real Polymarket positions
    (see demo_prediction_drafts)."""
    if persona == "starter":
        return starter_accounts()
    if persona == "stocks":
        return stocks_accounts()
    if persona == "predictions":
        return predictions_accounts(markets or [])
    accounts = [
        DemoAccount(
            "Phantom",
            "solana",
            None,
            [
                _p("BTC", 0.43, "Bitcoin", "crypto", "cg:bitcoin", 46534.0, 4.98, f"{_CG}/1/large/bitcoin.png"),
                _p("JUP", 2000, "Jupiter", "crypto", "cg:jupiter-exchange-solana", 0.2141, 14.49),
                # xStock: a tokenized NVIDIA share held on Solana (prices/xstocks.py); can be trimmed via Jupiter
                _p("NVDAx", 15, "NVIDIA xStock", "equity", "jup:Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh", 138.81, -7.81),
            ],
        ),
        DemoAccount(
            "Solflare",
            "solana",
            None,
            [
                _p("SOL", 100, "Solana", "crypto", "cg:solana", 61.95, 9.14, f"{_CG}/4128/large/solana.png"),
                _p("USDC", 11500, "USD Coin", "stablecoin", "cg:usd-coin", 1.0, 0.0),
            ],
        ),
        DemoAccount(
            "Trading 212",
            "trading212",
            None,
            [
                _p("NVDA", 70, "NVIDIA Corporation", "equity", "yahoo:NVDA", 138.81, -7.81),
                _p("TSLA", 25, "Tesla, Inc.", "equity", "yahoo:TSLA", 410.65, -3.32),
            ],
        ),
        DemoAccount(
            "IBKR",
            "ibkr",
            None,
            [
                _p("VWRL", 300, "Vanguard FTSE All-World UCITS ETF", "etf", "yahoo:VWRL.L", 176.62, -1.19),
                _p("USD", 12400, "US Dollar cash", "cash", "usd:1", 1.0, 0.0),
            ],
        ),
    ]
    predictions = demo_prediction_drafts(markets or [])
    if predictions:
        accounts.append(DemoAccount("Polymarket", "polymarket", None, predictions))
    return accounts


def starter_accounts() -> list[DemoAccount]:
    """Sam (~$1.2k): a first crypto wallet, one tokenized share and a fractional Tesla share."""
    return [
        DemoAccount("Phantom", "solana", None, [
            _p("SOL", 6, "Solana", "crypto", "cg:solana", 61.95, 9.14, f"{_CG}/4128/large/solana.png"),
            _p("JUP", 800, "Jupiter", "crypto", "cg:jupiter-exchange-solana", 0.2141, 14.49),
            _p("NVDAx", 2, "NVIDIA xStock", "equity", "jup:Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh", 138.81, -7.81),
            _p("USDC", 120, "USD Coin", "stablecoin", "cg:usd-coin", 1.0, 0.0),
        ]),
        DemoAccount("Trading 212", "trading212", None, [
            _p("TSLA", 0.5, "Tesla, Inc.", "equity", "yahoo:TSLA", 410.65, -3.32),
        ]),
    ]


def stocks_accounts() -> list[DemoAccount]:
    """Lena (~$100k): a long-term stock and ETF portfolio at one broker, no crypto."""
    return [
        DemoAccount("IBKR", "ibkr", None, [
            _p("VWRL", 200, "Vanguard FTSE All-World UCITS ETF", "etf", "yahoo:VWRL.L", 176.62, -1.19),
            _p("AAPL", 60, "Apple Inc.", "equity", "yahoo:AAPL", 345.87, -0.28),
            _p("MSFT", 30, "Microsoft Corporation", "equity", "yahoo:MSFT", 450.0, -3.66),
            _p("NVDA", 80, "NVIDIA Corporation", "equity", "yahoo:NVDA", 138.81, -7.81),
            _p("JPM", 40, "JPMorgan Chase & Co.", "equity", "yahoo:JPM", 317.85, -0.95),
            _p("TLT", 100, "iShares 20+ Year Treasury Bond ETF", "etf", "yahoo:TLT", 80.51, 0.8),
            _p("USD", 8000, "US Dollar cash", "cash", "usd:1", 1.0, 0.0),
        ]),
    ]


def predictions_accounts(markets: list[Market]) -> list[DemoAccount]:
    """Kai (~$2.5k): a Polymarket book across themes plus USDC on Solana to trade with."""
    accounts = [DemoAccount("Phantom", "solana", None, [
        _p("USDC", 400, "USD Coin", "stablecoin", "cg:usd-coin", 1.0, 0.0),
    ])]
    book = demo_prediction_drafts(markets, specs=TRADER_PREDICTIONS)
    if book:
        accounts.append(DemoAccount("Polymarket", "polymarket", None, book))
    return accounts


# Small Polymarket book for the trader persona: (category keys, side, stake in USD). Picked from the live index at load
# time (the most traded open, undecided, binary market of each theme), so the links and prices are real.
DEMO_PREDICTIONS: list[tuple[tuple[str, ...], int, float]] = [
    (("economy",), 0, 450.0),
    (("crypto",), 1, 300.0),
    (("tech", "politics", "geopolitics"), 0, 250.0),
]
# Kai's book: more themes, bigger stakes (both sides held, so the read covers YES and NO positions)
TRADER_PREDICTIONS: list[tuple[tuple[str, ...], int, float]] = [
    (("economy",), 0, 500.0),
    (("crypto",), 1, 400.0),
    (("politics",), 0, 350.0),
    (("tech",), 0, 300.0),
    (("geopolitics",), 1, 300.0),
    (("sports", "culture"), 0, 250.0),
]
DEMO_PREDICTION_DAYS = (3.0, 240.0)


def _pickable(m: Market, now: datetime) -> bool:
    if m.venue != "polymarket" or not is_live(m, now) or not 0.12 <= m.prob_yes <= 0.88:
        return False
    if len(m.outcomes) != 2 or {o.name.lower() for o in m.outcomes} != {"yes", "no"}:
        return False
    days = days_until(m.end_date, now)
    return days is not None and DEMO_PREDICTION_DAYS[0] <= days <= DEMO_PREDICTION_DAYS[1]


def demo_prediction_drafts(markets: list[Market], now: datetime | None = None,
                           specs: list[tuple[tuple[str, ...], int, float]] | None = None) -> list[PositionDraft]:
    """2-3 small, real positions (one per theme, never two outcomes of one event); [] without a market index."""
    now = now or datetime.now(UTC)
    pool = sorted((m for m in markets if _pickable(m, now)), key=lambda m: m.volume_24h_usd, reverse=True)
    drafts: list[PositionDraft] = []
    used_events: set[str] = set()
    for cats, index, stake in (specs or DEMO_PREDICTIONS):
        m = next((x for x in pool if x.category in cats and (x.event_id or x.id) not in used_events), None)
        if m is None:
            continue
        used_events.add(m.event_id or m.id)
        price = outcome_price(m, index)
        drafts.append(
            PositionDraft(
                symbol=m.outcomes[index].name.upper(),
                quantity=float(max(1, round(stake / price))),
                name=m.question,
                asset_class="prediction",
                price_usd=price,
                change_24h_pct=share_change_pct(m, index),
                logo_url=m.image,
                price_key=market_key(m.id, index),
                market_id=m.id,
            )
        )
    return drafts
