from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel

from app.deps import Container, get_container, get_session
from app.domain.models import Attestation
from app.services.attest import ChainError, ReceiptItem, Verification

router = APIRouter(tags=["attest"])
SessionDep = Annotated[str, Depends(get_session)]
ContainerDep = Annotated[Container, Depends(get_container)]
Cluster = Literal["devnet", "mainnet-beta"]


class AttestRequest(BaseModel):
    wallet: str | None = None


class SignatureRequest(BaseModel):
    signature: str


class VerifyRequest(BaseModel):
    signature: str
    cluster: Cluster = "devnet"
    summary: dict | None = None


@router.post("/attest", response_model=Attestation)
async def attest(session: SessionDep, c: ContainerDep, req: Annotated[AttestRequest | None, Body()] = None):
    return await c.attest.attest(session, (req or AttestRequest()).wallet)


@router.post("/attest/{snapshot_hash}/signature")
async def attach_signature(snapshot_hash: str, req: SignatureRequest, c: ContainerDep):
    try:
        found = c.attest.record_signature(snapshot_hash, req.signature)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not found:
        raise HTTPException(404, "Unknown snapshot.")
    return {"ok": True}


@router.get("/attest/receipt/{snapshot_hash}")
async def receipt(snapshot_hash: str, c: ContainerDep):
    r = c.attest.receipt(snapshot_hash)
    if r is None:
        raise HTTPException(404, "Unknown snapshot.")
    return r


async def _verify(c: Container, signature: str, cluster: Cluster, summary: dict | None) -> Verification:
    try:
        out = await c.attest.verify(signature, cluster, summary)
        if out.status == "not_found":  # a link without ?cluster= (or the wrong one): try the other network once
            other: Cluster = "mainnet-beta" if cluster == "devnet" else "devnet"
            alt = await c.attest.verify(signature, other, summary)
            if alt.status != "not_found":
                return alt
        return out
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except ChainError as exc:
        raise HTTPException(502, str(exc)) from None


@router.get("/attest/verify/{signature}", response_model=Verification)
async def verify(signature: str, c: ContainerDep, cluster: Cluster = "devnet"):
    return await _verify(c, signature, cluster, None)


@router.post("/attest/verify", response_model=Verification)
async def verify_receipt(req: VerifyRequest, c: ContainerDep):
    summary = req.summary.get("summary", req.summary) if isinstance(req.summary, dict) else None
    return await _verify(c, req.signature, req.cluster, summary)


@router.get("/attest/history", response_model=list[ReceiptItem])
async def history(c: ContainerDep, wallet: Annotated[str, Query(min_length=32, max_length=44)], cluster: Cluster = "devnet"):
    try:
        return await c.attest.history(wallet, cluster)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except ChainError as exc:
        raise HTTPException(502, str(exc)) from None
