"""Manual entry: the user types symbols and quantities; pricing/resolution happens in the PortfolioService."""

from __future__ import annotations

from app.domain.models import ManualHolding
from app.providers.portfolio.base import (
    PositionDraft,
    SourceAccount,
    SourceError,
    merge_drafts,
)


def drafts_from_manual(holdings: list[ManualHolding]) -> list[PositionDraft]:
    drafts = [
        PositionDraft(symbol=h.symbol.strip().upper(), quantity=float(h.quantity))
        for h in holdings
        if h.symbol and h.symbol.strip() and h.quantity and h.quantity > 0
    ]
    if not drafts:
        raise SourceError("Add at least one holding with a symbol and a positive quantity")
    return merge_drafts(drafts)


class ManualSource:
    """Manual/CSV accounts have no remote state: a sync keeps their stored positions (prices refresh separately)."""

    provider = "manual"

    async def fetch(self, account: SourceAccount) -> list[PositionDraft]:
        return []
