"""Phoenix perps in-app: account status, one-signature onboarding, USDC deposit, linking positions into the portfolio.
Transactions come back unsigned (or are forwarded after the user's wallet signed them); services/venues/phoenix.py."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.deps import Container, get_container, get_session
from app.providers.portfolio.base import SourceError
from app.providers.portfolio.solana_wallet import validate_address

router = APIRouter(prefix="/phoenix", tags=["phoenix"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]


class WalletRequest(BaseModel):
    wallet: str = Field(max_length=64)


class SubmitRequest(WalletRequest):
    transaction_b64: str = Field(max_length=4096)


class DepositRequest(WalletRequest):
    amount_usd: float = Field(gt=0, le=1_000_000)


def _wallet(raw: str) -> str:
    try:
        return validate_address(raw)
    except SourceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def _call(coro) -> Any:
    try:
        return await coro
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/account")
async def account(c: ContainerDep, wallet: str = Query(..., max_length=64), fresh: bool = False) -> dict[str, Any]:
    """Trader account of `wallet`: registered?, equity, free USDC in Phoenix, wallet SOL/USDC, open positions."""
    return await _call(c.hedge.phoenix.account(_wallet(wallet), fresh=fresh))


@router.post("/register")
async def register(req: WalletRequest, c: ContainerDep) -> dict[str, Any]:
    """Unsigned account-opening transaction: the wallet signs as fee payer, Phoenix co-signs on submit."""
    return await _call(c.hedge.phoenix.register_tx(_wallet(req.wallet)))


@router.post("/register/submit")
async def submit_register(req: SubmitRequest, c: ContainerDep) -> dict[str, Any]:
    return await _call(c.hedge.phoenix.submit_register(_wallet(req.wallet), req.transaction_b64))


@router.post("/deposit")
async def deposit(req: DepositRequest, c: ContainerDep) -> dict[str, Any]:
    """Unsigned USDC deposit from the wallet into its Phoenix account."""
    return await _call(c.hedge.phoenix.deposit_tx(_wallet(req.wallet), req.amount_usd))


@router.post("/link")
async def link(req: WalletRequest, session: SessionDep, c: ContainerDep) -> dict[str, Any]:
    """Bring the wallet's Phoenix positions into this session's portfolio (resyncs when already linked)."""
    from app.providers.portfolio.phoenix_positions import link_wallets

    ids = await link_wallets(c.portfolio, session, [_wallet(req.wallet)], c.hedge.phoenix.client, explicit=True)
    return {"linked": ids}
