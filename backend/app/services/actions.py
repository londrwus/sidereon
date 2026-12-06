"""Solana Actions (Blinks) and Solana Pay transaction requests for outcome-token protection.

One URL serves both specs: GET /api/actions/protect/{market_id}?side=yes returns an ActionGetResponse (it carries the
`label` and `icon` a Solana Pay wallet reads), POST {account} returns {transaction, message}. Transactions come from
HedgeServiceImpl.build_transaction (Jupiter Prediction, unsigned); nothing is signed server-side.
"""
from __future__ import annotations

import math
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel

from app.domain.models import HedgeTxRequest, Market
from app.services.hedge import JUP_MIN_ORDER, jupiter_market_id

ACTION_VERSION = "2.4"
MAINNET_CAIP2 = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
PRESET_USD = (10, 25, 50)
MAX_USD = 10_000.0
FALLBACK_ICON = "/assets/paintings/foresight-800.webp"
ORDER_SLIPPAGE = 1.01  # _outcome_tx deposits shares * price * 1.01


class ActionError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class ActionParameter(BaseModel):
    type: str = "number"
    name: str
    label: str
    required: bool = True
    min: float | None = None
    max: float | None = None


class LinkedAction(BaseModel):
    type: Literal["transaction"] = "transaction"
    label: str
    href: str
    parameters: list[ActionParameter] | None = None


class ActionLinks(BaseModel):
    actions: list[LinkedAction]


class ActionErrorBody(BaseModel):
    message: str


class ActionGetResponse(BaseModel):
    type: Literal["action"] = "action"
    icon: str
    title: str
    description: str
    label: str
    disabled: bool = False
    links: ActionLinks | None = None
    error: ActionErrorBody | None = None


class ActionPostResponse(BaseModel):
    type: Literal["transaction"] = "transaction"
    transaction: str
    message: str


class ShareLinks(BaseModel):
    """What the app shows in "Share as Blink" / "Sign on phone"."""
    market_id: str
    side: Literal["yes", "no"]
    amount_usd: float
    action_url: str
    blink_url: str
    solana_pay_url: str
    public: bool
    note: str | None = None


def is_public(base: str) -> bool:
    host = base.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
    return base.startswith("https://") and host not in ("localhost", "127.0.0.1", "0.0.0.0", "[::1]") \
        and not host.endswith(".local")


def action_path(market_id: str) -> str:
    return f"/api/actions/protect/{quote(market_id, safe='')}"


def action_url(base: str, market_id: str, side: str, amount: float | None = None) -> str:
    url = f"{base.rstrip('/')}{action_path(market_id)}?side={side}"
    return url if amount is None else f"{url}&amount={_amount_str(amount)}"


def _amount_str(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:.2f}"


def parse_amount(raw: str | float | None) -> float:
    try:
        amount = float(raw) if raw is not None and str(raw).strip() else math.nan
    except ValueError:
        amount = math.nan
    if not math.isfinite(amount):
        raise ActionError("Enter a dollar amount.")
    if amount < JUP_MIN_ORDER:
        raise ActionError(f"The smallest order is ${JUP_MIN_ORDER:.0f}.")
    if amount > MAX_USD:
        raise ActionError(f"The largest order here is ${MAX_USD:,.0f}.")
    return round(amount, 2)


def parse_side(raw: str | None) -> Literal["yes", "no"]:
    side = (raw or "yes").strip().lower()
    if side not in ("yes", "no"):
        raise ActionError("side must be yes or no.")
    return side  # type: ignore[return-value]


def side_price(market: Market, side: str) -> float:
    p = market.prob_yes if side == "yes" else 1.0 - market.prob_yes
    return float(min(max(p, 0.01), 0.99))


class ActionsService:
    def __init__(self, container: Any) -> None:
        self.c = container

    async def _market(self, market_id: str) -> Market:
        try:
            market = await self.c.market_index.get(market_id)
        except Exception:  # noqa: BLE001
            market = None
        if market is None:
            raise ActionError("This market is not available.", status=404)
        return market

    async def _tradable(self, market: Market) -> bool:
        if jupiter_market_id(market, market.id) is None:
            return False
        try:
            return bool(await self.c.hedge.solana_tradable(market))
        except Exception:  # noqa: BLE001
            return False

    async def get(self, base: str, market_id: str, side_raw: str | None) -> ActionGetResponse:
        side = parse_side(side_raw)
        market = await self._market(market_id)
        price = side_price(market, side)
        word = side.upper()
        icon = market.image if (market.image or "").startswith("https://") else f"{base.rstrip('/')}{FALLBACK_ICON}"
        title = f"{market.question.rstrip()} · {word} {price * 100:.0f}%"
        description = (f"Protection that pays $1 per share if this resolves {word}. "
                       f"Today the market puts {word} at {price * 100:.0f}%. "
                       f"Bought on Jupiter Prediction with USDC. You sign in your own wallet.")
        label = f"Buy {word}"
        if not await self._tradable(market):
            return ActionGetResponse(icon=icon, title=title, description=description, label=label, disabled=True,
                                     error=ActionErrorBody(message="Not open on Jupiter Prediction right now."))
        href = action_url(base, market.id, side)
        actions = [LinkedAction(label=f"${usd}", href=f"{href}&amount={usd}") for usd in PRESET_USD]
        actions.append(LinkedAction(
            label=label, href=f"{href}&amount={{amount}}",
            parameters=[ActionParameter(name="amount", label="Amount in USD", min=JUP_MIN_ORDER, max=MAX_USD)]))
        return ActionGetResponse(icon=icon, title=title, description=description, label=label,
                                 links=ActionLinks(actions=actions))

    async def post(self, market_id: str, side_raw: str | None, amount_raw: str | float | None,
                   account: str | None) -> ActionPostResponse:
        side = parse_side(side_raw)
        amount = parse_amount(amount_raw)
        if not account:
            raise ActionError("Connect a wallet first.")
        market = await self._market(market_id)
        if not await self._tradable(market):
            raise ActionError("Not open on Jupiter Prediction right now.")
        price = side_price(market, side)
        shares = amount / (price * ORDER_SLIPPAGE)
        tx = await self.c.hedge.build_transaction(
            "actions", HedgeTxRequest(instrument="outcome", market_id=market.id, side=side, shares=shares,
                                      wallet=account))
        if not tx.transaction_b64:
            raise ActionError(tx.note, status=422)
        return ActionPostResponse(
            transaction=tx.transaction_b64,
            message=f"${amount:,.2f} of {side.upper()} protection on “{market.question.rstrip()}”. "
                    f"Pays about ${shares:,.0f} if it resolves {side.upper()}.")

    def share(self, base: str, market_id: str, side_raw: str | None, amount_raw: str | float | None) -> ShareLinks:
        side = parse_side(side_raw)
        amount = parse_amount(amount_raw if amount_raw not in (None, "") else PRESET_USD[1])
        url = action_url(base, market_id, side, amount)
        public = is_public(base)
        note = None if public else ("Wallets and X can only open public https links. "
                                    "Set PUBLIC_BASE_URL to your deployed site to share.")
        return ShareLinks(
            market_id=market_id, side=side, amount_usd=amount, action_url=url,
            blink_url=f"https://dial.to/?action={quote('solana-action:' + action_url(base, market_id, side), safe='')}",
            solana_pay_url=f"solana:{quote(url, safe='')}", public=public, note=note)
