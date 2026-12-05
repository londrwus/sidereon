"""Risk snapshot attestation: deterministic JSON summary -> sha256 -> SPL Memo payload (signed in the browser)."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from app.domain.models import Attestation, SimulationRequest

MEMO_MAX = 200


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def snapshot_hash(summary: dict) -> str:
    return hashlib.sha256(canonical_json(summary).encode()).hexdigest()


def build_memo(h: str, summary: dict) -> str:
    memo = (f"sidereon:v1:{h[:16]}:var95={summary['var95_usd']:.0f}:cvar95={summary['cvar95_usd']:.0f}"
            f":v={summary['total_value_usd']:.0f}:h={summary['horizon_days']}d:ev={len(summary['top_events'])}")
    for ev in summary["top_events"][:2]:
        candidate = memo + f":{ev['id'].split(':')[-1][:14]}@{ev['p']:.2f}"
        if len(candidate) <= MEMO_MAX:
            memo = candidate
    return memo[:MEMO_MAX]


class AttestServiceImpl:
    def __init__(self, container: Any) -> None:
        self.c = container

    async def attest(self, session: str, wallet: str | None) -> Attestation:
        risk = self.c.risk
        sim = await risk.simulate(session, SimulationRequest(horizon_days=90, paths=20000))
        events = await risk.event_risks(session, limit=5)
        portfolio = await self.c.portfolio.get_portfolio(session)
        now = datetime.now(UTC).replace(second=0, microsecond=0)
        summary = {
            "v": 1,
            "as_of": now.isoformat(),
            "wallet": wallet,
            "total_value_usd": round(portfolio.total_value_usd, 2),
            "holdings": sorted([[h.symbol, round(h.weight, 4)] for h in portfolio.holdings]),
            "horizon_days": sim.horizon_days,
            "paths": sim.paths,
            "engine": sim.engine,
            "var95_usd": round(sim.var95_usd, 2),
            "cvar95_usd": round(sim.cvar95_usd, 2),
            "prob_loss_10pct": round(sim.prob_loss_10pct, 4),
            "top_events": [{"id": e.market.id, "p": round(e.market.prob_yes, 3), "swing_usd": round(e.swing_usd, 2),
                            "severity": e.severity} for e in events],
        }
        h = snapshot_hash(summary)
        cluster = getattr(self.c.settings, "solana_cluster", "devnet")
        return Attestation(snapshot_hash=h, memo=build_memo(h, summary), summary=summary, created_at=now,
                           cluster="mainnet-beta" if cluster.startswith("mainnet") else "devnet")
