"""SQLite persistence (WAL) for accounts and holdings, scoped by session.

Connector credentials (API keys, tokens) are stored server-side only, in `accounts.secret_ref`, encrypted with Fernet
(see app/core/secrets.py; key from SIDEREON_SECRET_KEY or a gitignored key file next to the database). Rows sealed by
the older obfuscation scheme (`SecretBox`, "v1:") are re-encrypted on startup.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.secrets import CredentialVault, resolve_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id          TEXT PRIMARY KEY,
    session     TEXT NOT NULL,
    provider    TEXT NOT NULL,
    label       TEXT NOT NULL,
    address     TEXT,
    secret_ref  TEXT,
    status      TEXT NOT NULL DEFAULT 'ok',
    error       TEXT,
    last_synced TEXT NOT NULL,
    is_demo     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_accounts_session ON accounts(session);

CREATE TABLE IF NOT EXISTS holdings (
    id             TEXT PRIMARY KEY,
    account_id     TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    session        TEXT NOT NULL,
    symbol         TEXT NOT NULL,
    name           TEXT NOT NULL,
    asset_class    TEXT NOT NULL,
    quantity       REAL NOT NULL,
    price_usd      REAL NOT NULL DEFAULT 0,
    value_usd      REAL NOT NULL DEFAULT 0,
    change_24h_pct REAL,
    logo_url       TEXT,
    source         TEXT NOT NULL,
    price_key      TEXT,
    market_id      TEXT,
    entry_price    REAL,
    exit_price     REAL,
    cash_usd       REAL,
    opened_at      REAL
);
CREATE INDEX IF NOT EXISTS ix_holdings_session ON holdings(session);
CREATE INDEX IF NOT EXISTS ix_holdings_account ON holdings(account_id);

CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v BLOB
);

-- platform v3: Autopilot rules and the notifications they produce (docs/PLATFORM_V3.md)
CREATE TABLE IF NOT EXISTS autopilot_rules (
    id              TEXT PRIMARY KEY,
    session         TEXT NOT NULL,
    trigger_json    TEXT NOT NULL,
    actions_json    TEXT NOT NULL,
    enabled         INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL,
    last_checked_at TEXT,
    last_fired_at   TEXT
);
CREATE INDEX IF NOT EXISTS ix_autopilot_rules_session ON autopilot_rules(session);

CREATE TABLE IF NOT EXISTS notifications (
    id          TEXT PRIMARY KEY,
    session     TEXT NOT NULL,
    kind        TEXT NOT NULL,
    rule_id     TEXT,
    title       TEXT NOT NULL,
    caption     TEXT NOT NULL DEFAULT '',
    image       TEXT,
    action_json TEXT,
    created_at  TEXT NOT NULL,
    read        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_notifications_session ON notifications(session, created_at);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


@dataclass
class AccountRow:
    id: str
    session: str
    provider: str
    label: str
    address: str | None = None
    secret_ref: str | None = None
    status: str = "ok"
    error: str | None = None
    last_synced: str = field(default_factory=_now_iso)
    is_demo: bool = False
    created_at: str = field(default_factory=_now_iso)
    note: str | None = None  # last sync's "hidden" summary (dust/spam counts)


@dataclass
class HoldingRow:
    id: str
    account_id: str
    session: str
    symbol: str
    name: str
    asset_class: str
    quantity: float
    price_usd: float = 0.0
    value_usd: float = 0.0
    change_24h_pct: float | None = None
    logo_url: str | None = None
    source: str = "manual"
    price_key: str | None = None
    market_id: str | None = None
    entry_price: float | None = None
    exit_price: float | None = None
    cash_usd: float | None = None
    opened_at: float | None = None


class SecretBox:
    """Legacy (read-only use): symmetric obfuscation (SHAKE-256 keystream XOR + HMAC tag). See module docstring for the threat model."""

    def __init__(self, key: bytes) -> None:
        self._key = key

    def _stream(self, nonce: bytes, n: int) -> bytes:
        return hashlib.shake_256(self._key + nonce).digest(n)

    def seal(self, data: dict[str, Any]) -> str:
        raw = json.dumps(data).encode()
        nonce = secrets.token_bytes(12)
        body = bytes(a ^ b for a, b in zip(raw, self._stream(nonce, len(raw))))
        tag = hashlib.sha256(self._key + nonce + body).digest()[:12]
        return "v1:" + base64.urlsafe_b64encode(nonce + tag + body).decode()

    def open(self, token: str | None) -> dict[str, Any] | None:
        if not token or not token.startswith("v1:"):
            return None
        try:
            blob = base64.urlsafe_b64decode(token[3:])
        except (ValueError, TypeError):
            return None
        nonce, tag, body = blob[:12], blob[12:24], blob[24:]
        if hashlib.sha256(self._key + nonce + body).digest()[:12] != tag:
            return None
        raw = bytes(a ^ b for a, b in zip(body, self._stream(nonce, len(body))))
        return json.loads(raw)


class Database:
    """Thread-safe sqlite3 wrapper. Calls are short; services may call them directly from async code."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self.secrets = CredentialVault(resolve_key(self.path), legacy=SecretBox(self._secret_key()))
        self._reseal_legacy_secrets()
        self.accounts = AccountRepository(self)
        self.holdings = HoldingRepository(self)
        self.autopilot = AutopilotRuleRepository(self)
        self.notifications = NotificationRepository(self)

    def _migrate(self) -> None:
        """Additive column migrations for databases created by older builds."""
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(holdings)")}
        if "market_id" not in cols:
            self._conn.execute("ALTER TABLE holdings ADD COLUMN market_id TEXT")
        for col in ("entry_price", "exit_price", "cash_usd", "opened_at"):
            if col not in cols:
                self._conn.execute(f"ALTER TABLE holdings ADD COLUMN {col} REAL")
        # older builds could add the same wallet twice to a session (repeat connects, overlapping Phoenix links),
        # counting it twice: keep the first account per (session, provider, address); holdings cascade
        self._conn.execute(
            "DELETE FROM accounts WHERE address IS NOT NULL AND address != '' AND rowid NOT IN ("
            "SELECT MIN(rowid) FROM accounts WHERE address IS NOT NULL AND address != '' "
            "GROUP BY session, provider, address)"
        )
        acols = {r[1] for r in self._conn.execute("PRAGMA table_info(accounts)")}
        if "note" not in acols:
            self._conn.execute("ALTER TABLE accounts ADD COLUMN note TEXT")

    def _reseal_legacy_secrets(self) -> None:
        """Re-encrypt credentials written by the old obfuscation scheme with the Fernet vault."""
        rows = self.execute("SELECT id, secret_ref FROM accounts WHERE secret_ref LIKE 'v1:%'")
        for r in rows:
            data = self.secrets.open(r["secret_ref"])
            if data is not None:
                self.execute("UPDATE accounts SET secret_ref=? WHERE id=?", (self.secrets.seal(data), r["id"]))

    def _secret_key(self) -> bytes:
        """Key of the legacy v1 obfuscation (kept only to read and re-seal old rows)."""
        env = os.environ.get("SIDEREON_SECRET_KEY")
        if env:
            return hashlib.sha256(env.encode()).digest()
        key = self.get_meta("secret_key")
        if not key:
            key = secrets.token_bytes(32)
            self.set_meta("secret_key", key)
        return bytes(key)

    def get_meta(self, key: str) -> bytes | None:
        rows = self.execute("SELECT v FROM meta WHERE k=?", (key,))
        return rows[0][0] if rows else None

    def set_meta(self, key: str, value: bytes) -> None:
        self.execute("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))

    def execute(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchall()

    def transaction(self) -> _Tx:
        return _Tx(self)

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Tx:
    def __init__(self, db: Database) -> None:
        self.db = db

    def __enter__(self) -> sqlite3.Connection:
        self.db._lock.acquire()
        self.db._conn.execute("BEGIN")
        return self.db._conn

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.db._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.db._lock.release()


_ACCOUNT_COLS = [f for f in AccountRow.__dataclass_fields__]
_HOLDING_COLS = [f for f in HoldingRow.__dataclass_fields__]


def _account(row: sqlite3.Row) -> AccountRow:
    d = dict(row)
    d["is_demo"] = bool(d.get("is_demo"))
    return AccountRow(**{k: d[k] for k in _ACCOUNT_COLS})


def _holding(row: sqlite3.Row) -> HoldingRow:
    d = dict(row)
    return HoldingRow(**{k: d[k] for k in _HOLDING_COLS})


class AccountRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, acc: AccountRow) -> AccountRow:
        vals = [getattr(acc, c) for c in _ACCOUNT_COLS]
        vals[_ACCOUNT_COLS.index("is_demo")] = int(acc.is_demo)
        self.db.execute(
            f"INSERT INTO accounts ({','.join(_ACCOUNT_COLS)}) VALUES ({','.join('?' * len(_ACCOUNT_COLS))})", vals
        )
        return acc

    def get(self, session: str, account_id: str) -> AccountRow | None:
        rows = self.db.execute("SELECT * FROM accounts WHERE session=? AND id=?", (session, account_id))
        return _account(rows[0]) if rows else None

    def list(self, session: str) -> list[AccountRow]:
        rows = self.db.execute("SELECT * FROM accounts WHERE session=? ORDER BY created_at", (session,))
        return [_account(r) for r in rows]

    def update_status(self, account_id: str, status: str, error: str | None = None, synced: bool = False) -> None:
        if synced:
            self.db.execute(
                "UPDATE accounts SET status=?, error=?, last_synced=? WHERE id=?",
                (status, error, _now_iso(), account_id),
            )
        else:
            self.db.execute("UPDATE accounts SET status=?, error=? WHERE id=?", (status, error, account_id))

    def delete(self, session: str, account_id: str) -> bool:
        with self.db.transaction() as c:
            c.execute("DELETE FROM holdings WHERE session=? AND account_id=?", (session, account_id))
            cur = c.execute("DELETE FROM accounts WHERE session=? AND id=?", (session, account_id))
            return cur.rowcount > 0

    def delete_demo(self, session: str) -> None:
        with self.db.transaction() as c:
            c.execute(
                "DELETE FROM holdings WHERE account_id IN (SELECT id FROM accounts WHERE session=? AND is_demo=1)",
                (session,),
            )
            c.execute("DELETE FROM accounts WHERE session=? AND is_demo=1", (session,))

    def credentials(self, acc: AccountRow) -> dict[str, Any] | None:
        return self.db.secrets.open(acc.secret_ref)

    def set_credentials(self, account_id: str, creds: dict[str, Any]) -> None:
        self.db.execute("UPDATE accounts SET secret_ref=? WHERE id=?", (self.db.secrets.seal(creds), account_id))

    def set_note(self, account_id: str, note: str | None) -> None:
        self.db.execute("UPDATE accounts SET note=? WHERE id=?", (note, account_id))


class HoldingRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list(self, session: str) -> list[HoldingRow]:
        rows = self.db.execute("SELECT * FROM holdings WHERE session=? ORDER BY value_usd DESC", (session,))
        return [_holding(r) for r in rows]

    def for_account(self, account_id: str) -> list[HoldingRow]:
        rows = self.db.execute("SELECT * FROM holdings WHERE account_id=? ORDER BY value_usd DESC", (account_id,))
        return [_holding(r) for r in rows]

    def replace(self, account_id: str, holdings: list[HoldingRow]) -> None:
        """Atomically replace all holdings of one account (a sync result)."""
        sql = f"INSERT INTO holdings ({','.join(_HOLDING_COLS)}) VALUES ({','.join('?' * len(_HOLDING_COLS))})"
        with self.db.transaction() as c:
            c.execute("DELETE FROM holdings WHERE account_id=?", (account_id,))
            c.executemany(sql, [[getattr(h, k) for k in _HOLDING_COLS] for h in holdings])

    def update_logos(self, updates: list[tuple[str | None, str]]) -> None:
        """updates: (logo_url, holding_id)."""
        if not updates:
            return
        with self.db.transaction() as c:
            c.executemany("UPDATE holdings SET logo_url=? WHERE id=?", updates)

    def update_prices(self, updates: list[tuple[float, float, float | None, str]]) -> None:
        """updates: (price_usd, value_usd, change_24h_pct, holding_id)."""
        if not updates:
            return
        with self.db.transaction() as c:
            c.executemany("UPDATE holdings SET price_usd=?, value_usd=?, change_24h_pct=? WHERE id=?", updates)


# ------------------------------------------------------------------------------------------------ platform v3
@dataclass
class RuleRow:
    id: str
    session: str
    trigger_json: str
    actions_json: str
    enabled: bool = True
    created_at: str = field(default_factory=_now_iso)
    last_checked_at: str | None = None
    last_fired_at: str | None = None


@dataclass
class NotificationRow:
    id: str
    session: str
    kind: str
    title: str
    caption: str = ""
    rule_id: str | None = None
    image: str | None = None
    action_json: str | None = None
    created_at: str = field(default_factory=_now_iso)
    read: bool = False


_RULE_COLS = [f for f in RuleRow.__dataclass_fields__]
_NOTIF_COLS = [f for f in NotificationRow.__dataclass_fields__]


def _rule(row: sqlite3.Row) -> RuleRow:
    d = dict(row)
    d["enabled"] = bool(d.get("enabled"))
    return RuleRow(**{k: d[k] for k in _RULE_COLS})


def _notification(row: sqlite3.Row) -> NotificationRow:
    d = dict(row)
    d["read"] = bool(d.get("read"))
    return NotificationRow(**{k: d[k] for k in _NOTIF_COLS})


class AutopilotRuleRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, rule: RuleRow) -> RuleRow:
        vals = [getattr(rule, c) for c in _RULE_COLS]
        vals[_RULE_COLS.index("enabled")] = int(rule.enabled)
        self.db.execute(
            f"INSERT INTO autopilot_rules ({','.join(_RULE_COLS)}) VALUES ({','.join('?' * len(_RULE_COLS))})", vals
        )
        return rule

    def get(self, session: str, rule_id: str) -> RuleRow | None:
        rows = self.db.execute("SELECT * FROM autopilot_rules WHERE session=? AND id=?", (session, rule_id))
        return _rule(rows[0]) if rows else None

    def list(self, session: str) -> list[RuleRow]:
        rows = self.db.execute("SELECT * FROM autopilot_rules WHERE session=? ORDER BY created_at, id", (session,))
        return [_rule(r) for r in rows]

    def count(self, session: str) -> int:
        return int(self.db.execute("SELECT COUNT(*) FROM autopilot_rules WHERE session=?", (session,))[0][0])

    def update(self, rule: RuleRow) -> None:
        self.db.execute(
            "UPDATE autopilot_rules SET trigger_json=?, actions_json=?, enabled=?, last_checked_at=?, last_fired_at=? "
            "WHERE session=? AND id=?",
            (rule.trigger_json, rule.actions_json, int(rule.enabled), rule.last_checked_at, rule.last_fired_at,
             rule.session, rule.id),
        )

    def delete(self, session: str, rule_id: str) -> bool:
        with self.db.transaction() as c:
            return c.execute("DELETE FROM autopilot_rules WHERE session=? AND id=?", (session, rule_id)).rowcount > 0


class NotificationRepository:
    KEEP = 100  # newest notifications kept per session

    def __init__(self, db: Database) -> None:
        self.db = db

    def add_many(self, rows: list[NotificationRow]) -> None:
        if not rows:
            return
        sql = f"INSERT INTO notifications ({','.join(_NOTIF_COLS)}) VALUES ({','.join('?' * len(_NOTIF_COLS))})"
        with self.db.transaction() as c:
            c.executemany(sql, [[int(v) if k == "read" else v for k, v in ((k, getattr(n, k)) for k in _NOTIF_COLS)]
                                for n in rows])
            c.execute(
                "DELETE FROM notifications WHERE session=? AND id NOT IN (SELECT id FROM notifications WHERE session=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?)",
                (rows[0].session, rows[0].session, self.KEEP),
            )

    def list(self, session: str, limit: int = 30) -> list[NotificationRow]:
        rows = self.db.execute(
            "SELECT * FROM notifications WHERE session=? ORDER BY created_at DESC, rowid DESC LIMIT ?", (session, limit)
        )
        return [_notification(r) for r in rows]

    def mark_read(self, session: str, ids: list[str] | None) -> int:
        if ids is None:
            return len(self.db.execute("UPDATE notifications SET read=1 WHERE session=? AND read=0 RETURNING id",
                                       (session,)))
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        return len(self.db.execute(
            f"UPDATE notifications SET read=1 WHERE session=? AND id IN ({marks}) RETURNING id", (session, *ids)
        ))


_db: Database | None = None


def init_db(path: Path | str) -> Database:
    global _db
    if _db is None or str(_db.path) != str(path):
        _db = Database(path)
    return _db


def get_db() -> Database:
    global _db
    if _db is None:
        from app.core.config import get_settings

        _db = Database(get_settings().database_path)
    return _db
