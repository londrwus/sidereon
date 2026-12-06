"""Risk receipts.

Stamp: deterministic JSON summary -> sha256 -> SPL Memo payload (signed in the browser). The full summary is kept in
SQLite keyed by its hash, and the user can download it as a receipt file.

Verify: read the memo transaction from the chain, recompute the hash of the summary (ours, or a receipt file the
caller pastes) and check it against the memo. The block time is the proof of when the risk was seen.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from app.core.db import Database, get_db
from app.domain.models import Attestation, SimulationRequest

log = logging.getLogger(__name__)

MEMO_MAX = 200
MEMO_PROGRAMS = {"MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"}
MEMO_RE = re.compile(r"sidereon:v1:([0-9a-f]{16})(?::[^\s\";]*)?")
SIG_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{64,90}$")
ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
CLOCK_SKEW = timedelta(minutes=10)

Cluster = Literal["devnet", "mainnet-beta"]
Rpc = Callable[[str, str, list], Awaitable[Any]]

RECEIPTS_SQL = """
CREATE TABLE IF NOT EXISTS receipts (
    hash        TEXT PRIMARY KEY,
    prefix      TEXT NOT NULL,
    session     TEXT,
    wallet      TEXT,
    summary     TEXT NOT NULL,
    memo        TEXT NOT NULL,
    cluster     TEXT NOT NULL,
    signature   TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS receipts_prefix ON receipts(prefix);
CREATE INDEX IF NOT EXISTS receipts_signature ON receipts(signature);
"""


def _plain(obj: Any) -> Any:
    """Whole floats -> ints, so a receipt that went through JavaScript (1200.0 -> 1200) hashes the same."""
    if isinstance(obj, float) and obj.is_integer():
        return int(obj)
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    return obj


def canonical_json(obj: Any) -> str:
    return json.dumps(_plain(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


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


def find_memo(text: str | None) -> str | None:
    m = MEMO_RE.search(text or "")
    return m.group(0) if m else None


def parse_memo(memo: str) -> dict | None:
    """'sidereon:v1:<hash16>:var95=..:cvar95=..:v=..:h=90d:ev=5:<event>@0.25' -> fields (None if not ours)."""
    parts = memo.split(":")
    if len(parts) < 3 or parts[0] != "sidereon" or parts[1] != "v1" or not re.fullmatch(r"[0-9a-f]{16}", parts[2]):
        return None
    out: dict[str, Any] = {"hash_prefix": parts[2], "events": []}
    for p in parts[3:]:
        if "=" in p:
            k, _, v = p.partition("=")
            try:
                out[k] = int(v[:-1]) if k == "h" and v.endswith("d") else float(v)
            except ValueError:
                out[k] = v
        elif "@" in p:
            ev, _, prob = p.rpartition("@")
            try:
                out["events"].append({"id": ev, "p": float(prob)})
            except ValueError:
                pass
    return out


def cluster_rpc_url(settings: Any, cluster: Cluster) -> str:
    key = getattr(settings, "helius_api_key", None)
    if cluster == "mainnet-beta":
        return f"https://mainnet.helius-rpc.com/?api-key={key}" if key else settings.solana_rpc_url
    return f"https://devnet.helius-rpc.com/?api-key={key}" if key else "https://api.devnet.solana.com"


def explorer_tx(sig: str, cluster: Cluster) -> str:
    return f"https://explorer.solana.com/tx/{sig}" + ("" if cluster == "mainnet-beta" else "?cluster=devnet")


class ChainError(RuntimeError):
    """RPC failure; the message never carries the RPC URL (it holds the API key)."""


class Check(BaseModel):
    label: str
    ok: bool


class Verification(BaseModel):
    status: Literal["match", "mismatch", "unknown", "not_a_receipt", "not_found"]
    signature: str
    cluster: Cluster
    explorer_url: str
    block_time: datetime | None = None
    slot: int | None = None
    signer: str | None = None
    memo: str | None = None
    memo_fields: dict | None = None
    snapshot_hash: str | None = None
    summary: dict | None = None
    source: Literal["receipt", "sidereon", "none"] = "none"
    checks: list[Check] = []


class ReceiptItem(BaseModel):
    signature: str
    cluster: Cluster
    block_time: datetime | None
    memo: str
    memo_fields: dict
    known: bool
    failed: bool = False
    explorer_url: str


class AttestServiceImpl:
    def __init__(self, container: Any, db: Database | None = None, rpc: Rpc | None = None) -> None:
        self.c = container
        self._db = db
        self._rpc = rpc
        self._ready = False

    @property
    def db(self) -> Database:
        if self._db is None:
            own = getattr(self.c, "db", None)
            if own is None and getattr(self.c.settings, "database_path", None) is None:
                own = Database(":memory:")
            self._db = own or get_db()
        if not self._ready:
            for stmt in filter(str.strip, RECEIPTS_SQL.split(";")):
                self._db.execute(stmt)
            self._ready = True
        return self._db

    def _cluster(self) -> Cluster:
        return "mainnet-beta" if getattr(self.c.settings, "solana_cluster", "devnet").startswith("mainnet") else "devnet"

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
                            "severity": e.severity, "q": e.market.question[:140]} for e in events],
        }
        h = snapshot_hash(summary)
        memo = build_memo(h, summary)
        cluster = self._cluster()
        self.db.execute(
            "INSERT OR IGNORE INTO receipts (hash, prefix, session, wallet, summary, memo, cluster, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (h, h[:16], session, wallet, canonical_json(summary), memo, cluster, now.isoformat()),
        )
        return Attestation(snapshot_hash=h, memo=memo, summary=summary, created_at=now, cluster=cluster)

    def record_signature(self, snapshot_hash: str, signature: str) -> bool:
        if not SIG_RE.match(signature):
            raise ValueError("Not a Solana transaction signature.")
        rows = self.db.execute("SELECT signature FROM receipts WHERE hash=?", (snapshot_hash,))
        if not rows:
            return False
        if rows[0]["signature"] is None:
            self.db.execute("UPDATE receipts SET signature=? WHERE hash=?", (signature, snapshot_hash))
        return True

    def receipt(self, snapshot_hash: str) -> dict | None:
        rows = self.db.execute("SELECT * FROM receipts WHERE hash=?", (snapshot_hash,))
        if not rows:
            return None
        r = rows[0]
        return {"v": 1, "snapshot_hash": r["hash"], "memo": r["memo"], "cluster": r["cluster"],
                "signature": r["signature"], "summary": json.loads(r["summary"])}

    async def _call(self, cluster: Cluster, method: str, params: list) -> Any:
        if self._rpc is not None:
            return await self._rpc(cluster, method, params)
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        try:
            async with httpx.AsyncClient(timeout=12.0) as http:
                res = await http.post(cluster_rpc_url(self.c.settings, cluster), json=body)
            data = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("solana rpc %s on %s failed: %s", method, cluster, type(exc).__name__)
            raise ChainError("The Solana network did not answer. Try again in a moment.") from None
        if data.get("error"):
            if data["error"].get("code") == -32602:
                raise ValueError("That does not look like a Solana transaction signature or address.")
            log.info("solana rpc %s on %s error: %s", method, cluster, data["error"].get("message"))
            raise ChainError("The Solana network rejected the request.")
        return data.get("result")

    @staticmethod
    def _tx_memo(tx: dict) -> tuple[str | None, str | None]:
        """(sidereon memo, first signer) from a jsonParsed transaction."""
        msg = (tx.get("transaction") or {}).get("message") or {}
        signer = next((k.get("pubkey") for k in msg.get("accountKeys", []) if isinstance(k, dict) and k.get("signer")),
                      None)
        for ix in msg.get("instructions", []):
            if ix.get("programId") in MEMO_PROGRAMS or ix.get("program") == "spl-memo":
                memo = find_memo(ix.get("parsed") if isinstance(ix.get("parsed"), str) else None)
                if memo:
                    return memo, signer
        for line in (tx.get("meta") or {}).get("logMessages") or []:
            if "Memo" in line:
                memo = find_memo(line)
                if memo:
                    return memo, signer
        return None, signer

    def _stored(self, prefix: str, memo: str) -> dict | None:
        for r in self.db.execute("SELECT hash, summary FROM receipts WHERE prefix=?", (prefix,)):
            summary = json.loads(r["summary"])
            if build_memo(r["hash"], summary) == memo:
                return {"hash": r["hash"], "summary": summary}
        return None

    async def verify(self, signature: str, cluster: Cluster = "devnet", summary: dict | None = None) -> Verification:
        signature = signature.strip()
        if not SIG_RE.match(signature):
            raise ValueError("That does not look like a Solana transaction signature.")
        out = Verification(status="not_found", signature=signature, cluster=cluster,
                           explorer_url=explorer_tx(signature, cluster))
        tx = await self._call(cluster, "getTransaction", [
            signature, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0, "commitment": "confirmed"}])
        if not tx:
            return out
        memo, signer = self._tx_memo(tx)
        bt = tx.get("blockTime")
        out.block_time = datetime.fromtimestamp(bt, UTC) if bt else None
        out.slot = tx.get("slot")
        out.signer = signer
        fields = parse_memo(memo) if memo else None
        if not memo or not fields:
            out.status = "not_a_receipt"
            return out
        out.memo, out.memo_fields = memo, fields
        failed = bool((tx.get("meta") or {}).get("err"))

        if summary is not None:
            out.source = "receipt"
            h = snapshot_hash(summary)
            try:
                rebuilt = build_memo(h, summary)
            except (KeyError, TypeError, ValueError, AttributeError):
                rebuilt = None
        else:
            stored = self._stored(fields["hash_prefix"], memo)
            if stored is None:
                out.status = "unknown"
                out.checks = [Check(label="Receipt is on Solana", ok=not failed),
                              Check(label="Snapshot file needed to check", ok=False)]
                return out
            out.source = "sidereon"
            summary, h = stored["summary"], snapshot_hash(stored["summary"])
            rebuilt = build_memo(h, summary)
            if h != stored["hash"]:
                rebuilt = None
            if signer and h == stored["hash"]:
                self.db.execute("UPDATE receipts SET signature=? WHERE hash=? AND signature IS NULL", (signature, h))

        out.snapshot_hash, out.summary = h, summary
        as_of = _parse_dt(summary.get("as_of")) if isinstance(summary, dict) else None
        wallet = summary.get("wallet") if isinstance(summary, dict) else None
        checks = [
            Check(label="Transaction confirmed on Solana", ok=not failed),
            Check(label="Fingerprint matches the snapshot", ok=h[:16] == fields["hash_prefix"]),
            Check(label="Memo matches the snapshot numbers", ok=rebuilt == memo),
        ]
        if as_of and out.block_time:
            checks.append(Check(label="Stamped after the snapshot was taken", ok=as_of <= out.block_time + CLOCK_SKEW))
        if wallet:
            checks.append(Check(label="Signed by the wallet in the snapshot", ok=wallet == signer))
        out.checks = checks
        out.status = "match" if all(c.ok for c in checks) else "mismatch"
        return out

    async def history(self, wallet: str, cluster: Cluster = "devnet", limit: int = 200) -> list[ReceiptItem]:
        if not ADDR_RE.match(wallet or ""):
            raise ValueError("Not a Solana address.")
        sigs = await self._call(cluster, "getSignaturesForAddress", [wallet, {"limit": max(1, min(limit, 1000))}]) or []
        items: list[ReceiptItem] = []
        for s in sigs:
            memo = find_memo(s.get("memo"))
            fields = parse_memo(memo) if memo else None
            if not memo or not fields:
                continue
            bt = s.get("blockTime")
            items.append(ReceiptItem(
                signature=s["signature"], cluster=cluster, block_time=datetime.fromtimestamp(bt, UTC) if bt else None,
                memo=memo, memo_fields=fields, known=self._stored(fields["hash_prefix"], memo) is not None,
                failed=bool(s.get("err")), explorer_url=explorer_tx(s["signature"], cluster)))
        items.sort(key=lambda i: i.block_time or datetime.min.replace(tzinfo=UTC), reverse=True)
        return items


def _parse_dt(v: Any) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)
